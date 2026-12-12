"""100 个提案 × 8 个规程版本的验收场景与连续核问计时。

运行 ``python3 -m app booking-check``（或 ``python3 scripts/verify_booking.py``）
会在一次性临时库中完整重演题述链路：

1. 主规程保留 8 个版次的章节（套话章 BK-1、填写章 BK-2、改时章 BK-3、
   跨夜签收 BK-4、取消 BK-5），另有“另一项规程”policy-ot 与新旧版都
   支持不了的 policy-gap；
2. 先在第 7 版下发出一张旧回执，再发布第 8 版并重新绑定组授权与提案版本；
3. 对 100 个提案连续核问 100 次，统计 8ms 内完整答复数量（门槛 95）；
4. 送达第 7 版的晚到撤回记录，随后问另一项规程、提交新提案，
   确认不再引用已撤回章节；
5. 同一咨询号重试返回原回执、不重复生成；旧回执仍可按原章号查到；
6. 新旧版都支撑不了的问题明确转待人工复核，且不引用通用套话。
"""
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from runtime import dispatch, storage
from domain import beams, policies, teams, proposals
from domain.booking_dialogue import ask, team_proof
from domain import booking_rules

PROPOSAL_COUNT = 100
EDITION_COUNT = 8
SLA_SECONDS = 0.008
SLA_REQUIRED = 95

BEAM_MAIN = 'beam-bk'
POLICY_MAIN = 'policy-bk'
TEAM_MAIN = 'team-bk'
PHRASE_MAIN = 'phrase-bk-demo'

BEAM_OT = 'beam-ot'
POLICY_OT = 'policy-ot'
TEAM_OT = 'team-ot'
PHRASE_OT = 'phrase-ot-demo'

BEAM_GAP = 'beam-gap'
POLICY_GAP = 'policy-gap'
TEAM_GAP = 'team-gap'
PHRASE_GAP = 'phrase-gap-demo'

FILL_SECTION = 'BK-2'
CHANGE_SECTION = 'BK-3'
GENERAL_SECTION = 'BK-1'

QUESTION_TEMPLATES = (
    '预约时数怎么填？',
    '请问预约时数应该如何填写？',
    '预约时数的具体填写规则是什么？',
    '提交提案时预约时数填多少？',
    '预约时数填报有哪些要求？',
    '怎样填写预约时数才能直接办理？',
    '预约时数可以填几个小时？',
    '提案里的预约时数应当怎么填？',
    '预约时数填写时要注意什么？',
    '麻烦说明预约时数的填写办法',
)


def proposal_hours(index):
    """1..44 的确定性工时，全部落在提案 1..48 与第 8 版上限内。"""
    return (index * 13) % 44 + 1


def question_for(index):
    base = QUESTION_TEMPLATES[(index - 1) % len(QUESTION_TEMPLATES)]
    if index % 7 == 0:
        return f'{base}（本次申请{proposal_hours(index)}小时）'
    return base


def fill_paragraph(edition):
    cap = 12 + 4 * edition  # 第 8 版上限 44 小时
    return (
        f'第{edition}版《预约时数填写规则》：预约时数按本次排班确认的上机窗口实际时长填写，'
        f'以小时为单位填写正整数，不足一小时按一小时计；本版单次提案可填 1 至 {cap} 小时，'
        f'跨午夜窗口须按前后两段分别填写并注明分界时刻。'
    )


def change_paragraph(edition):
    return (
        f'第{edition}版《排班确认后改时办法》：排班确认后如需改时，须在开机前不少于 2 小时'
        f'凭咨询号提交改时申请，注明原章号与原回执，经值班长确认后按新窗口执行；'
        f'改时不改变已发回执按原章号查询的效力。'
    )


GENERAL_PARAGRAPH = '预约时数等事项按通用说明办理；本规程未列明的事项，一律参照通用预约须知执行。'
NIGHT_PARAGRAPH = (
    '跨夜预约（当日22:00至次日06:00）须在提案中注明值班签收人，'
    '由值班长在排班确认时签收，未签收不得开机。'
)
CANCEL_PARAGRAPH = (
    '取消已确认排班须在开机前4小时告知值班台，取消后原预约时数额度释放回课题组，'
    '可重新提交提案。'
)

OT_GENERAL = '另一项规程通用条款：预约时数等事项按通用说明办理。'
OT_FILL = 'OT规程填写规则：预约时数填写为本课题实际占用光束时间的整数小时数，最小单位1小时，最长不超过24小时。'
OT_CHANGE = 'OT规程改时办法：排班确认后的改时申请须经OT值班长确认，原回执章号继续有效。'
GAP_OLD = '春季停机检修期间不安排光束线实验，检修计划另行通知。'
GAP_NEW_GENERAL = '预约时数等事项按通用说明办理，其他未尽事宜参照通用须知。'


def add_chapter(conn, policy, edition, section, paragraph, *, kind='clause',
                 topic='', boilerplate=0, min_hours=1, answer_ref='booking-catalog'):
    conn.execute(
        """INSERT OR REPLACE INTO booking_evidence
           (policy, edition, section, paragraph, min_hours, answer_ref,
            kind, topic, boilerplate, withdrawn)
           VALUES (?,?,?,?,?,?,?,?,?,0)""",
        (policy, edition, section, paragraph, min_hours, answer_ref,
         kind, topic, boilerplate),
    )


def _apply_chain(conn, module, record):
    return module.apply(conn, record, 'operator')


def seed_world(conn, *, proposal_count=PROPOSAL_COUNT, edition_count=EDITION_COUNT):
    """建立完整场景数据。主规程 initially 生效到第 7 版，第 8 版章节先留存。"""
    already = conn.execute(
        "SELECT 1 FROM booking_evidence WHERE policy=? AND section=?",
        (POLICY_MAIN, FILL_SECTION),
    ).fetchone()
    if already is not None:
        return {'status': 'already_seeded', 'proposals': proposal_count,
                'editions': edition_count}

    beams.apply(conn, {'ref': BEAM_MAIN, 'station': 'B10', 'energy': 900}, 'operator')
    beams.apply(conn, {'ref': BEAM_OT, 'station': 'BOT', 'energy': 720}, 'operator')
    beams.apply(conn, {'ref': BEAM_GAP, 'station': 'BG', 'energy': 500}, 'operator')

    # 主规程：修订链 revision 1..7 对应版次 1..7（第 1 版按领域规则不能 active）。
    policies.apply(conn, {
        'ref': POLICY_MAIN, 'beam_key': BEAM_MAIN, 'edition': 1, 'active': False,
        'beams': BEAM_MAIN, 'source': 'regulator'}, 'operator')
    for edition in range(2, 8):
        policies.apply(conn, {
            'ref': POLICY_MAIN, 'beam_key': BEAM_MAIN, 'edition': edition, 'active': True,
            'beams': BEAM_MAIN, 'expected_revision': edition - 1, 'source': 'regulator'},
            'operator')

    # 8 个版次的章节全部留档（含尚未生效的第 8 版）。
    for edition in range(1, edition_count + 1):
        add_chapter(conn, POLICY_MAIN, edition, GENERAL_SECTION, GENERAL_PARAGRAPH,
                    kind='general', topic='general', boilerplate=1)
        add_chapter(conn, POLICY_MAIN, edition, FILL_SECTION, fill_paragraph(edition),
                    kind='fill', topic='fill_hours')
        add_chapter(conn, POLICY_MAIN, edition, CHANGE_SECTION, change_paragraph(edition),
                    kind='reschedule', topic='reschedule_after_confirm')
        add_chapter(conn, POLICY_MAIN, edition, 'BK-4', NIGHT_PARAGRAPH,
                    kind='signoff', topic='cross_night', min_hours=8)
        add_chapter(conn, POLICY_MAIN, edition, 'BK-5', CANCEL_PARAGRAPH,
                    kind='other', topic='cancel')

    # 另一项规程（当前第 4 版）。
    policies.apply(conn, {
        'ref': POLICY_OT, 'beam_key': BEAM_OT, 'edition': 4, 'active': True,
        'beams': BEAM_OT, 'source': 'regulator'}, 'operator')
    for section, text, kind, bp in (
        ('OT-1', OT_GENERAL, 'general', 1),
        ('OT-2', OT_FILL, 'fill', 0),
        ('OT-3', OT_CHANGE, 'reschedule', 0),
    ):
        add_chapter(conn, POLICY_OT, 4, section, text, kind=kind, boilerplate=bp)
    for edition in range(1, 4):
        add_chapter(conn, POLICY_OT, edition, 'OT-2',
                    f'OT第{edition}版填写规则：预约时数按整数小时填写。', kind='fill')

    # 新旧版都支撑不了“预约时数怎么填”的规程：旧版讲检修，新版只剩套话。
    policies.apply(conn, {
        'ref': POLICY_GAP, 'beam_key': BEAM_GAP, 'edition': 2, 'active': True,
        'beams': BEAM_GAP, 'source': 'regulator'}, 'operator')
    add_chapter(conn, POLICY_GAP, 1, 'GAP-1', GAP_OLD, kind='other')
    add_chapter(conn, POLICY_GAP, 2, 'GAP-2', GAP_NEW_GENERAL,
                kind='general', boilerplate=1)

    # 课题组授权与验权口令。
    teams.apply(conn, {
        'ref': TEAM_MAIN, 'team': '百谱组', 'policy_key': POLICY_MAIN,
        'allowed': True, 'policies': POLICY_MAIN, 'source': 'operator'}, 'operator')
    teams.apply(conn, {
        'ref': TEAM_OT, 'team': '另一线站组', 'policy_key': POLICY_OT,
        'allowed': True, 'policies': POLICY_OT, 'source': 'operator'}, 'operator')
    teams.apply(conn, {
        'ref': TEAM_GAP, 'team': '待复核组', 'policy_key': POLICY_GAP,
        'allowed': True, 'policies': POLICY_GAP, 'source': 'operator'}, 'operator')
    conn.executemany('INSERT OR IGNORE INTO team_access(team, proof) VALUES(?,?)', [
        (TEAM_MAIN, team_proof(TEAM_MAIN, PHRASE_MAIN)),
        (TEAM_OT, team_proof(TEAM_OT, PHRASE_OT)),
        (TEAM_GAP, team_proof(TEAM_GAP, PHRASE_GAP)),
    ])

    # 100 个提案（此时绑定第 7 版规程对应的组授权 revision 1）。
    for index in range(1, proposal_count + 1):
        ref = f'proposal-bk-{index:03d}'
        proposals.apply(conn, {
            'ref': ref, 'team_key': TEAM_MAIN, 'beam_key': BEAM_MAIN,
            'hours': proposal_hours(index), 'teams': TEAM_MAIN,
            'beams': BEAM_MAIN}, 'operator')
    proposals.apply(conn, {
        'ref': 'proposal-ot-001', 'team_key': TEAM_OT, 'beam_key': BEAM_OT,
        'hours': 10, 'teams': TEAM_OT, 'beams': BEAM_OT}, 'operator')
    proposals.apply(conn, {
        'ref': 'proposal-gap-001', 'team_key': TEAM_GAP, 'beam_key': BEAM_GAP,
        'hours': 6, 'teams': TEAM_GAP, 'beams': BEAM_GAP}, 'operator')
    return {'status': 'seeded', 'proposals': proposal_count, 'editions': edition_count}


def seed_command(conn, body, role):
    proposal_count = int(body.get('proposals', PROPOSAL_COUNT)) if body.get('proposals') is not None else PROPOSAL_COUNT
    edition_count = int(body.get('editions', EDITION_COUNT)) if body.get('editions') is not None else EDITION_COUNT
    if not (1 <= proposal_count <= 1000 and 1 <= edition_count <= 100):
        raise ValueError('proposals must be 1..1000 and editions 1..100')
    return seed_world(conn, proposal_count=proposal_count, edition_count=edition_count)


def _stats(durations):
    ordered = sorted(durations)
    count = len(ordered)
    return {
        'calls': count,
        'min_ms': round(ordered[0] * 1000, 4),
        'median_ms': round(ordered[count // 2] * 1000, 4),
        'p95_ms': round(ordered[min(count - 1, int(round(0.95 * (count - 1))))] * 1000, 4),
        'max_ms': round(ordered[-1] * 1000, 4),
        'within_8ms': sum(1 for value in ordered if value <= SLA_SECONDS),
        'sla_required': SLA_REQUIRED,
        'sla_limit_ms': 8,
    }


def _base_body(index, *, consult, conversation=None, question=None):
    return {
        'proposal': f'proposal-bk-{index:03d}',
        'team': TEAM_MAIN,
        'team_phrase': PHRASE_MAIN,
        'conversation': conversation or f'chat-perf-{index:03d}',
        'question': question or question_for(index),
        'consult_id': consult,
    }


def execute_checks(conn, db_path=None):
    checks = []

    def check(name, ok, detail=None):
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail})
        return bool(ok)

    seed_info = seed_world(conn)
    conn.commit()
    check('scenario_seeded_100x8', seed_info['status'] in ('seeded', 'already_seeded'), seed_info)

    # --- 旧版（第 7 版）生效期间发出的回执 ---
    old_body = {
        'proposal': 'proposal-bk-001', 'team': TEAM_MAIN, 'team_phrase': PHRASE_MAIN,
        'conversation': 'chat-old-ed7', 'question': '预约时数怎么填？',
        'consult_id': 'C-OLD-ED7',
    }
    old = ask(conn, old_body, 'viewer')
    old_e7_fill = fill_paragraph(7)
    check('old_edition_receipt_issued',
          old.get('status') == 'answered' and old.get('policy_revision') == 7
          and old['citations'][0]['section'] == FILL_SECTION
          and old['citations'][0]['edition'] == 7
          and old['paragraphs'][0] == old_e7_fill,
          {'status': old.get('status'), 'edition': old.get('policy_revision'),
           'first': old['citations'][:1]})
    old_receipt_ref = old.get('receipt')

    # --- 第 8 版生效，并逐层重新绑定组授权与 100 个提案 ---
    pub = policies.apply(conn, {
        'ref': POLICY_MAIN, 'beam_key': BEAM_MAIN, 'edition': 8, 'active': True,
        'beams': BEAM_MAIN, 'expected_revision': 7, 'source': 'regulator'}, 'admin')
    team_repin = teams.apply(conn, {
        'ref': TEAM_MAIN, 'team': '百谱组', 'policy_key': POLICY_MAIN,
        'allowed': True, 'policies': POLICY_MAIN, 'expected_revision': 1,
        'source': 'regulator'}, 'operator')
    for index in range(1, PROPOSAL_COUNT + 1):
        proposals.apply(conn, {
            'ref': f'proposal-bk-{index:03d}', 'team_key': TEAM_MAIN,
            'beam_key': BEAM_MAIN, 'hours': proposal_hours(index),
            'teams': TEAM_MAIN, 'beams': BEAM_MAIN, 'expected_revision': 1}, 'operator')
    conn.commit()
    check('new_edition_published_and_repinned',
          pub['edition'] == 8 and pub['revision'] == 8 and team_repin['revision'] == 2,
          {'policy_revision': pub['revision'], 'team_revision': team_repin['revision']})

    # 预热（不计入 100 次核问）。
    ask(conn, _base_body(1, consult='C-WARM-001', conversation='chat-warm-001',
                         question='预约时数怎么填？'), 'viewer')

    # --- 连续核问 100 次并计时 ---
    durations = []
    answers = []
    for index in range(1, PROPOSAL_COUNT + 1):
        body = _base_body(index, consult=f'C-PERF-{index:04d}')
        started = time.perf_counter()
        result = ask(conn, body, 'viewer')
        durations.append(time.perf_counter() - started)
        answers.append((body, result))
    conn.commit()

    stats = _stats(durations)
    check('latency_at_least_95_of_100_within_8ms', stats['within_8ms'] >= SLA_REQUIRED, stats)

    all_answered = all(r.get('status') == 'answered' for _, r in answers)
    check('all_100_answered_from_current_edition', all_answered,
          {'unanswered': [b['consult_id'] for b, r in answers if r.get('status') != 'answered'][:5]})

    fill_ok = True
    ordering_detail = []
    for body, result in answers:
        citations = result.get('citations', [])
        ok = (
            citations and citations[0]['section'] == FILL_SECTION
            and citations[0]['edition'] == 8 and citations[0]['kind'] == 'fill'
            and len(citations) <= 2
            and all(c['edition'] == 8 for c in citations)
            and all(c['section'] != GENERAL_SECTION for c in citations)
            and result.get('paragraphs')
            and result['paragraphs'][0] == fill_paragraph(8)
            and GENERAL_PARAGRAPH not in result.get('answer', '')
            and fill_paragraph(7) not in result.get('answer', '')
        )
        if len(citations) == 2:
            ok = ok and citations[1]['section'] == CHANGE_SECTION and citations[1]['kind'] == 'reschedule'
        if not ok:
            fill_ok = False
            ordering_detail.append({'consult': body['consult_id'],
                                   'citations': citations,
                                   'answer_head': result.get('answer', '')[:60]})
    check('fill_rule_first_boilerplate_never_cited', fill_ok, ordering_detail[:5])

    max_two = all(len(r.get('citations', [])) <= 2 and len(r.get('paragraphs', [])) <= 2
                  for _, r in answers)
    check('reply_at_most_two_paragraphs', max_two)

    receipt_count = conn.execute(
        "SELECT COUNT(*) AS n FROM booking_receipts WHERE consult_id LIKE 'C-PERF-%'").fetchone()['n']
    citation_count = conn.execute(
        """SELECT COUNT(*) AS n FROM booking_receipt_citations c
           JOIN booking_receipts r ON r.receipt=c.receipt
           WHERE r.consult_id LIKE 'C-PERF-%'""").fetchone()['n']
    check('one_receipt_per_consult', receipt_count == 100 and citation_count == 200,
          {'receipts': receipt_count, 'citations': citation_count})

    # --- 同一咨询号重试：原样返回原回执，不重复生成 ---
    first_body, first_result = answers[0]
    retry1 = ask(conn, first_body, 'viewer')
    retry2 = ask(conn, first_body, 'viewer')
    dup_count = conn.execute(
        "SELECT COUNT(*) AS n FROM booking_receipts WHERE consult_id=?",
        (first_body['consult_id'],)).fetchone()['n']
    check('consult_retry_returns_original_receipt',
          retry1 == first_result and retry2 == first_result
          and retry1['receipt'] == first_result['receipt'] and dup_count == 1,
          {'same_payload': retry1 == first_result, 'receipt': retry1.get('receipt'),
           'rows': dup_count})

    # --- 晚到的旧版（第 7 版）撤回记录送达 ---
    withdrawal = booking_rules.withdraw_edition(conn, {
        'policy': POLICY_MAIN, 'edition': 7,
        'reason': '新版生效后晚到的旧版撤回记录', 'source': 'regulator-archive'}, 'admin')
    duplicate_delivery = booking_rules.withdraw_edition(conn, {
        'policy': POLICY_MAIN, 'edition': 7,
        'reason': '重复投递的同一撤回记录', 'source': 'regulator-archive'}, 'admin')
    conn.commit()
    check('late_old_edition_withdrawal_recorded',
          withdrawal['scope'] == 'edition' and withdrawal['chapters_marked'] == 5
          and duplicate_delivery['status'] == 'withdrawn', withdrawal)
    withdrawn_left = conn.execute(
        "SELECT COUNT(*) AS n FROM booking_evidence WHERE policy=? AND edition=7 AND withdrawn=1",
        (POLICY_MAIN,)).fetchone()['n']
    check('old_edition_chapters_marked_withdrawn', withdrawn_left == 5, {'marked': withdrawn_left})

    # 撤回后重试旧咨询号：咨询号幂等优先于会话版本闸，仍返回第 7 版原回执。
    old_retry = ask(conn, old_body, 'viewer')
    check('earlier_receipt_replay_after_withdrawal',
          old_retry == old and old_retry['receipt'] == old_receipt_ref
          and old_retry['citations'][0]['edition'] == 7,
          {'receipt': old_retry.get('receipt'),
           'first_edition': old_retry['citations'][0].get('edition') if old_retry.get('citations') else None})

    # --- 接着问另一项规程 ---
    ot_body = {
        'proposal': 'proposal-ot-001', 'team': TEAM_OT, 'team_phrase': PHRASE_OT,
        'conversation': 'chat-ot', 'question': '预约时数怎么填？', 'consult_id': 'C-OT-001',
    }
    ot = ask(conn, ot_body, 'viewer')
    ot_ok = (ot.get('status') == 'answered' and ot.get('policy_revision') == 4
             and ot['citations'][0]['policy'] == POLICY_OT
             and ot['citations'][0]['section'] == 'OT-2'
             and all(c['policy'] != POLICY_MAIN and c['edition'] != 7 for c in ot['citations']))
    check('other_policy_skips_withdrawn_chapters', ot_ok,
          {'status': ot.get('status'), 'citations': ot.get('citations')})

    # --- 提交新提案后再问主规程 ---
    new_proposal = proposals.apply(conn, {
        'ref': 'proposal-bk-101', 'team_key': TEAM_MAIN, 'beam_key': BEAM_MAIN,
        'hours': 20, 'teams': TEAM_MAIN, 'beams': BEAM_MAIN}, 'operator')
    new_body = {
        'proposal': 'proposal-bk-101', 'team': TEAM_MAIN, 'team_phrase': PHRASE_MAIN,
        'conversation': 'chat-new-101', 'question': '预约时数应该怎么填写？',
        'consult_id': 'C-NEW-101',
    }
    new_answer = ask(conn, new_body, 'viewer')
    new_ok = (new_proposal['revision'] == 1 and new_answer.get('status') == 'answered'
              and [c['section'] for c in new_answer['citations']] == [FILL_SECTION, CHANGE_SECTION]
              and all(c['edition'] == 8 for c in new_answer['citations'])
              and fill_paragraph(7) not in new_answer.get('answer', ''))
    check('new_proposal_uses_current_edition_only', new_ok,
          {'proposal_rev': new_proposal['revision'], 'citations': new_answer.get('citations')})
    conn.commit()

    # --- 早先回执按原章号仍查得到（撤回不影响回执快照）---
    inspected = booking_rules.inspect_receipt(conn, {'consult_id': 'C-OLD-ED7'}, 'viewer')
    chapter_hits = booking_rules.receipts_by_chapter(conn, {'chapter': FILL_SECTION}, 'viewer')
    old_hits = [row for row in chapter_hits['receipts']
                if row['consult_id'] == 'C-OLD-ED7' and row['edition'] == 7]
    filtered = booking_rules.receipts_by_chapter(conn, {
        'chapter': FILL_SECTION, 'policy': POLICY_MAIN, 'edition': 7}, 'viewer')
    old_snapshot_ok = (
        inspected['status'] == 'answered'
        and any(c['edition'] == 7 and c['section'] == FILL_SECTION
                and c['paragraph'] == old_e7_fill for c in inspected['citations'])
        and len(old_hits) == 1 and old_hits[0]['paragraph'] == old_e7_fill
        and len(filtered['receipts']) == 1
        and filtered['receipts'][0]['consult_id'] == 'C-OLD-ED7'
    )
    check('earlier_receipt_findable_by_original_chapter', old_snapshot_ok,
          {'inspected_citations': inspected.get('citations'),
           'chapter_hits': len(chapter_hits['receipts']),
           'filtered_hits': len(filtered['receipts'])})

    # --- 新旧版都支持不了：待人工复核，不用通用章节填空 ---
    gap_body = {
        'proposal': 'proposal-gap-001', 'team': TEAM_GAP, 'team_phrase': PHRASE_GAP,
        'conversation': 'chat-gap', 'question': '预约时数怎么填？', 'consult_id': 'C-GAP-001',
    }
    gap = ask(conn, gap_body, 'viewer')
    gap_ok = (gap.get('status') == 'needs_review' and gap.get('manual_review') is True
              and gap.get('citations') == [] and GENERAL_PARAGRAPH not in gap.get('answer', '')
              and GAP_NEW_GENERAL not in gap.get('answer', ''))
    check('unsupported_question_marked_manual_review', gap_ok,
          {'status': gap.get('status'), 'reason': gap.get('reason'),
           'manual_review': gap.get('manual_review')})
    conn.commit()

    # --- 经 dispatch（每次调用独立连接 + 提交）的服务路径计时抽样 100 次 ---
    dispatch_durations = []
    dispatch_ok = True
    for index in range(1, PROPOSAL_COUNT + 1):
        body = _base_body(index, consult=f'C-DISP-{index:04d}',
                           conversation=f'chat-disp-{index:03d}')
        started = time.perf_counter()
        outcome = dispatch.invoke('ask-beam-booking', body, 'viewer', db_path)
        dispatch_durations.append(time.perf_counter() - started)
        if outcome.get('status') != 'answered' or outcome['citations'][0]['section'] != FILL_SECTION:
            dispatch_ok = False
    dispatch_stats = _stats(dispatch_durations)
    check('dispatch_path_100_calls_complete', dispatch_ok, dispatch_stats)
    check('dispatch_latency_at_least_95_of_100_within_8ms',
          dispatch_stats['within_8ms'] >= SLA_REQUIRED, dispatch_stats)

    return {
        'ok': all(item['ok'] for item in checks),
        'summary': {
            'proposals': PROPOSAL_COUNT,
            'editions_retained': EDITION_COUNT,
            'continuous_queries': PROPOSAL_COUNT,
            'sla': stats,
            'dispatch_sla': dispatch_stats,
        },
        'checks': checks,
    }


def run_check(database=None):
    temporary = None
    if database is None:
        temporary = TemporaryDirectory(prefix='booking-check-')
        database = str(Path(temporary.name) / 'booking-check.sqlite3')
    conn = storage.connect(database)
    try:
        report = execute_checks(conn, db_path=database)
        conn.commit()
        return report
    finally:
        conn.close()
        if temporary is not None:
            temporary.cleanup()


def main():
    report = run_check()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
