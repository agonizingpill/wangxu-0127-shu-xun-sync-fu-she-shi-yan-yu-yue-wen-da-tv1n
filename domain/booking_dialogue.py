"""Recheck team authorization and matching policy evidence for each dialogue turn.

在线预约问答的入口处理器：

* 沿用既有“提案 → 课题组授权 → 当前有效规程版次 → 光束站”的逐层核权；
* 检索与两段取舍交给 :mod:`domain.booking_rules`，保证具体填写规则第一条、
  普通套话不占位、无具体支撑时转人工复核；
* 每个得到办理结论的咨询都生成不可变回执；同一咨询号的相同请求重试时
  直接返回原回执，不重复落单。
"""
from hashlib import sha256
from hmac import compare_digest

from domain import answers, beams, policies, proposals, teams
from domain import booking_rules
from domain.contract import require_text
from runtime.errors import BusinessError


def terms(query):
    """字符级词频，保留给旧调用方与既有测试使用。"""
    return booking_rules.terms(query)


def team_proof(team, phrase):
    return sha256((team + '\0' + phrase).encode()).hexdigest()


def fallback(reason):
    return {'status': 'needs_review', 'reason': reason, 'citations': []}


def _record_revision(conn, slot, policy_revision):
    answer_ref = slot.get('answer_ref')
    if answer_ref:
        row = answers.current(conn, answer_ref)
        if row is not None:
            return row['revision']
    return policy_revision


def ask(conn, body, role):
    proposal_key = require_text(body, 'proposal', limit=80)
    claim = require_text(body, 'team', limit=80)
    token = require_text(body, 'team_phrase', limit=120)
    tracking = require_text(body, 'conversation', limit=80)
    question = require_text(body, 'question', limit=250)
    consult_id = booking_rules.extract_consult(body)
    digest = booking_rules.request_digest(body)

    selected = proposals.read_live(conn, proposal_key)
    grant = teams.read_live(conn, claim)
    if selected is None or grant is None or not grant['allowed'] or selected['teams_ref'] != claim:
        return fallback('team_scope_or_proposal_inactive')
    proof = conn.execute('SELECT proof FROM team_access WHERE team=?', (claim,)).fetchone()
    if proof is None or not compare_digest(proof['proof'], team_proof(claim, token)):
        return fallback('team_proof_mismatch')
    policy = policies.read_live(conn, grant['policies_ref'])
    beam = beams.read_live(conn, selected['beams_ref'])
    if policy is None or beam is None or not policy['active'] or policy['beams_ref'] != beam['ref']:
        return fallback('policy_not_in_force')

    # 同一咨询号的重试优先于会话版本闸：请求摘要一致就原样返回首次回执，
    # 即使规程版次/授权版本在此期间发生过变化（重试不是新一轮追问）。
    if consult_id:
        existing = booking_rules.find_receipt_by_consult(conn, consult_id)
        if existing is not None:
            if existing['request_digest'] != digest:
                raise BusinessError(
                    'Consult number was already used with a different request',
                    409, code='consult_reused',
                )
            return booking_rules.replay_receipt(existing)
    else:
        # 调用方未显式给咨询号时，退化为“同一会话号 + 同一请求”的重试去重。
        existing = booking_rules.find_receipt_by_conversation_request(
            conn, tracking, digest)
        if existing is not None:
            return booking_rules.replay_receipt(existing)

    before = conn.execute('SELECT * FROM booking_dialogue WHERE tracking=?', (tracking,)).fetchone()
    basis = (proposal_key, claim, policy['revision'], grant['revision'], selected['revision'])
    if before is not None and tuple(before[key] for key in ('proposal', 'team', 'policy_rev', 'grant_rev', 'proposal_rev')) != basis:
        return fallback('conversation_version_changed')

    query = terms(question)
    inherited_question = ''
    if before is not None and bool(query.keys() & {'还', '它', 'else', 'that'}):
        inherited_question = before['previous_question']
        query.update(terms(inherited_question))

    slots = booking_rules.select_slots(
        conn,
        policy_ref=policy['ref'],
        edition=policy['edition'],
        hours=selected['hours'],
        query_counter=query,
        question=question,
        inherited_question=inherited_question,
    )

    if not slots:
        # 当前有效规程（以及任何旧版）都没有可直接办事的具体段落：
        # 明确标记待人工复核，绝不拿通用套话章节填空。
        result = {
            'status': 'needs_review',
            'reason': 'no_supported_section',
            'manual_review': True,
            'review_label': '待人工复核',
            'message': '当前有效规程没有可直接办理的对应段落，已转人工复核',
            'beam': beam['station'],
            'policy_revision': policy['edition'],
            'answer': '',
            'paragraphs': [],
            'citations': [],
        }
        booking_rules.store_receipt(
            conn, consult_id=consult_id, digest=digest, body=body,
            status='needs_review', result=result, slots=(),
            reason='no_supported_section', beam=beam['station'],
            policy_ref=policy['ref'], policy_edition=policy['edition'], answer='',
        )
        return result

    conn.execute(
        'INSERT INTO booking_dialogue VALUES(?,?,?,?,?,?,?) '
        'ON CONFLICT(tracking) DO UPDATE SET previous_question=excluded.previous_question',
        (tracking, *basis, question),
    )

    citations = [
        {
            'section': slot['section'],
            'edition': slot['edition'],
            'policy': slot['policy'],
            'kind': slot['kind'],
            'record_revision': _record_revision(conn, slot, policy['revision']),
        }
        for slot in slots
    ]
    answer = '\n'.join(slot['paragraph'] for slot in slots)
    result = {
        'status': 'answered',
        'beam': beam['station'],
        'policy_revision': policy['edition'],
        'answer': answer,
        'paragraphs': [slot['paragraph'] for slot in slots],
        'citations': citations,
    }
    booking_rules.store_receipt(
        conn, consult_id=consult_id, digest=digest, body=body,
        status='answered', result=result, slots=slots,
        beam=beam['station'], policy_ref=policy['ref'],
        policy_edition=policy['edition'], answer=answer,
    )
    return result
