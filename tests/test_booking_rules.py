"""验收题述的预约问答增强：填写规则优先、两段取舍、100×8 版本与 8ms、
晚到撤回隔离、回执幂等与按原章号追溯、无支撑时人工复核。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from runtime import storage, dispatch
from runtime.errors import BusinessError
from domain import booking_rules, booking_scenario
from domain import policies, teams, proposals
from domain.booking_dialogue import ask


class BookingRuleUnitTests(unittest.TestCase):
    def test_generic_boilerplate_is_classified_general(self):
        self.assertEqual(
            booking_rules.classify_paragraph(
                '预约时数等事项按通用说明办理；未尽事宜按通用须知执行。'),
            'general',
        )

    def test_concrete_fill_and_reschedule_classified(self):
        self.assertEqual(
            booking_rules.classify_paragraph(booking_scenario.fill_paragraph(8), 'fill'),
            'fill',
        )
        self.assertEqual(
            booking_rules.classify_paragraph(booking_scenario.change_paragraph(8), 'reschedule'),
            'reschedule',
        )
        # 既有夹具 P7-3 把填写与改时写在同一句，仍应以填写章身份排第一。
        self.assertEqual(
            booking_rules.classify_paragraph('预约时数填写本次上机窗口，排班确认后可改。'),
            'fill',
        )

    def test_intent_detection(self):
        self.assertTrue(booking_rules.classify_intent('预约时数怎么填？')['fill'])
        self.assertTrue(booking_rules.classify_intent('排班确认后怎么改时间？')['reschedule'])
        self.assertTrue(booking_rules.classify_intent('还要呢', '预约时数')['fill'])


class BookingScenarioCase(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'booking.sqlite3'
        self.conn = storage.connect(self.path)
        booking_scenario.seed_world(self.conn, proposal_count=5)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def body(self, index=1, *, consult, question='预约时数怎么填？', conversation=None,
             proposal=None, team=booking_scenario.TEAM_MAIN,
             phrase=booking_scenario.PHRASE_MAIN):
        return {
            'proposal': proposal or f'proposal-bk-{index:03d}',
            'team': team,
            'team_phrase': phrase,
            'conversation': conversation or f'chat-test-{index}-{consult}',
            'question': question,
            'consult_id': consult,
        }

    def promote_edition_eight(self):
        policies.apply(self.conn, {
            'ref': booking_scenario.POLICY_MAIN, 'beam_key': booking_scenario.BEAM_MAIN,
            'edition': 8, 'active': True, 'beams': booking_scenario.BEAM_MAIN,
            'expected_revision': 7, 'source': 'regulator'}, 'admin')
        teams.apply(self.conn, {
            'ref': booking_scenario.TEAM_MAIN, 'team': '百谱组',
            'policy_key': booking_scenario.POLICY_MAIN, 'allowed': True,
            'policies': booking_scenario.POLICY_MAIN, 'expected_revision': 1,
            'source': 'operator'}, 'operator')
        for index in range(1, 6):
            proposals.apply(self.conn, {
                'ref': f'proposal-bk-{index:03d}', 'team_key': booking_scenario.TEAM_MAIN,
                'beam_key': booking_scenario.BEAM_MAIN,
                'hours': booking_scenario.proposal_hours(index),
                'teams': booking_scenario.TEAM_MAIN, 'beams': booking_scenario.BEAM_MAIN,
                'expected_revision': 1}, 'operator')
        self.conn.commit()

    def test_fill_rule_first_two_paragraphs_and_consult_idempotency(self):
        body = self.body(1, consult='C-IDEM-1')
        first = ask(self.conn, body, 'viewer')
        self.assertEqual(first['status'], 'answered')
        self.assertEqual(first['policy_revision'], 7)
        self.assertEqual(
            [c['section'] for c in first['citations']],
            [booking_scenario.FILL_SECTION, booking_scenario.CHANGE_SECTION],
        )
        self.assertEqual(first['citations'][0]['kind'], 'fill')
        self.assertEqual(first['paragraphs'][0], booking_scenario.fill_paragraph(7))
        self.assertLessEqual(len(first['paragraphs']), 2)
        self.assertNotIn('按通用说明办理', first['answer'])
        self.assertTrue(first['receipt'].startswith('RCP-'))

        # 同一咨询号 + 同一请求重试：返回原回执，不重复落单。
        retry = ask(self.conn, dict(body), 'viewer')
        self.assertEqual(retry, first)
        again = ask(self.conn, dict(body), 'viewer')
        self.assertEqual(again['receipt'], first['receipt'])
        rows = self.conn.execute(
            'SELECT COUNT(*) AS n FROM booking_receipts WHERE consult_id=?',
            ('C-IDEM-1',)).fetchone()
        self.assertEqual(rows['n'], 1)
        citation_rows = self.conn.execute(
            'SELECT COUNT(*) AS n FROM booking_receipt_citations c '
            'JOIN booking_receipts r ON r.receipt=c.receipt WHERE r.consult_id=?',
            ('C-IDEM-1',)).fetchone()
        self.assertEqual(citation_rows['n'], 2)

        # 咨询号别名同样生效；同号不同请求必须冲突而不是覆盖。
        alias_body = self.body(2, consult='', conversation='chat-alias')
        alias_body['consult'] = 'C-ALIAS-1'
        alias_first = ask(self.conn, alias_body, 'viewer')
        self.assertEqual(alias_first['consult_id'], 'C-ALIAS-1')
        self.assertEqual(ask(self.conn, dict(alias_body), 'viewer'), alias_first)
        conflict_body = dict(body, question='完全不同的问题内容？')
        with self.assertRaises(BusinessError) as caught:
            ask(self.conn, conflict_body, 'viewer')
        self.assertEqual(caught.exception.code, 'consult_reused')

    def test_late_withdrawal_isolation_and_receipts_keep_original_chapter(self):
        old_body = self.body(1, consult='C-OLD-ED7', conversation='chat-old')
        old = ask(self.conn, old_body, 'viewer')
        old_fill_text = booking_scenario.fill_paragraph(7)
        self.assertEqual(old['citations'][0]['edition'], 7)
        old_receipt = old['receipt']

        # 新版第 8 版生效并重新绑定授权后，晚到的第 7 版整版撤回记录才送达。
        self.promote_edition_eight()
        withdrawal = booking_rules.withdraw_edition(self.conn, {
            'policy': booking_scenario.POLICY_MAIN, 'edition': 7,
            'reason': '新版生效后晚到的旧版撤回记录', 'source': 'archive'}, 'admin')
        self.assertEqual(withdrawal['chapters_marked'], 5)
        self.conn.commit()

        # 撤回后用同一咨询号重试，仍原样返回第 7 版旧回执（按原章号内容）。
        replayed = ask(self.conn, dict(old_body), 'viewer')
        self.assertEqual(replayed, old)
        self.assertEqual(replayed['receipt'], old_receipt)
        self.assertEqual(replayed['citations'][0]['edition'], 7)
        self.assertEqual(replayed['paragraphs'][0], old_fill_text)

        # 早先回执按原章号 BK-2 仍可查到，快照是第 7 版文本，不受撤回影响。
        hits = booking_rules.receipts_by_chapter(self.conn, {
            'chapter': booking_scenario.FILL_SECTION,
            'policy': booking_scenario.POLICY_MAIN, 'edition': 7}, 'viewer')
        self.assertEqual(len(hits['receipts']), 1)
        self.assertEqual(hits['receipts'][0]['consult_id'], 'C-OLD-ED7')
        self.assertEqual(hits['receipts'][0]['paragraph'], old_fill_text)
        inspected = booking_rules.inspect_receipt(
            self.conn, {'ref': old_receipt}, 'viewer')
        self.assertEqual(inspected['status'], 'answered')
        self.assertTrue(any(
            c['section'] == 'BK-2' and c['edition'] == 7
            and c['paragraph'] == old_fill_text for c in inspected['citations']))

        # 撤回后再问仍停在第 7 版、且没有第 8 版上下文的新咨询：不得引用已撤回章节。
        after = ask(self.conn, self.body(2, consult='C-AFTER-WD', conversation='chat-after'),
                    'viewer')
        # 该请求的提案 2 已在 promote 中重绑到 rev2，当前有效版是第 8 版。
        self.assertEqual(after['status'], 'answered')
        self.assertTrue(all(c['edition'] == 8 for c in after['citations']))
        self.assertEqual(after['citations'][0]['section'], 'BK-2')
        self.assertEqual(after['paragraphs'][0], booking_scenario.fill_paragraph(8))
        self.assertNotIn(old_fill_text, after['answer'])

    def test_other_policy_and_new_proposal_never_cite_withdrawn_chapters(self):
        self.promote_edition_eight()
        booking_rules.withdraw_edition(self.conn, {
            'policy': booking_scenario.POLICY_MAIN, 'edition': 7,
            'reason': 'late', 'source': 'archive'}, 'admin')
        self.conn.commit()

        other = ask(self.conn, {
            'proposal': 'proposal-ot-001', 'team': booking_scenario.TEAM_OT,
            'team_phrase': booking_scenario.PHRASE_OT, 'conversation': 'chat-ot',
            'question': '预约时数怎么填？', 'consult_id': 'C-OT-1'}, 'viewer')
        self.assertEqual(other['status'], 'answered')
        self.assertEqual(other['policy_revision'], 4)
        self.assertEqual(other['citations'][0]['policy'], booking_scenario.POLICY_OT)
        self.assertEqual(other['citations'][0]['section'], 'OT-2')
        self.assertTrue(all(c['policy'] != booking_scenario.POLICY_MAIN
                            or c['edition'] != 7 for c in other['citations']))

        new_proposal = proposals.apply(self.conn, {
            'ref': 'proposal-bk-101', 'team_key': booking_scenario.TEAM_MAIN,
            'beam_key': booking_scenario.BEAM_MAIN, 'hours': 20,
            'teams': booking_scenario.TEAM_MAIN, 'beams': booking_scenario.BEAM_MAIN},
            'operator')
        self.assertEqual(new_proposal['revision'], 1)
        new_answer = ask(self.conn, {
            'proposal': 'proposal-bk-101', 'team': booking_scenario.TEAM_MAIN,
            'team_phrase': booking_scenario.PHRASE_MAIN, 'conversation': 'chat-new',
            'question': '预约时数应该怎么填写？', 'consult_id': 'C-NEW-101'}, 'viewer')
        self.assertEqual(new_answer['status'], 'answered')
        self.assertEqual([c['section'] for c in new_answer['citations']],
                         ['BK-2', 'BK-3'])
        self.assertTrue(all(c['edition'] == 8 for c in new_answer['citations']))

    def test_unsupported_question_is_manual_review_not_generic_filler(self):
        result = ask(self.conn, {
            'proposal': 'proposal-gap-001', 'team': booking_scenario.TEAM_GAP,
            'team_phrase': booking_scenario.PHRASE_GAP, 'conversation': 'chat-gap',
            'question': '预约时数怎么填？', 'consult_id': 'C-GAP-1'}, 'viewer')
        self.assertEqual(result['status'], 'needs_review')
        self.assertTrue(result['manual_review'])
        self.assertEqual(result['citations'], [])
        self.assertEqual(result['answer'], '')
        self.assertNotIn('按通用说明办理', result.get('answer', ''))
        # 人工复核结论同样留回执，重试返回同一结论。
        retry = ask(self.conn, {
            'proposal': 'proposal-gap-001', 'team': booking_scenario.TEAM_GAP,
            'team_phrase': booking_scenario.PHRASE_GAP, 'conversation': 'chat-gap',
            'question': '预约时数怎么填？', 'consult_id': 'C-GAP-1'}, 'viewer')
        self.assertEqual(retry, result)

    def test_conversation_digest_fallback_dedup_without_consult_field(self):
        body = {
            'proposal': 'proposal-bk-002', 'team': booking_scenario.TEAM_MAIN,
            'team_phrase': booking_scenario.PHRASE_MAIN,
            'conversation': 'chat-fallback-dedup', 'question': '预约时数怎么填？',
        }
        first = ask(self.conn, dict(body), 'viewer')
        retry = ask(self.conn, dict(body), 'viewer')
        self.assertEqual(retry, first)
        count = self.conn.execute(
            'SELECT COUNT(*) AS n FROM booking_receipts WHERE conversation=?',
            ('chat-fallback-dedup',)).fetchone()['n']
        self.assertEqual(count, 1)
        # 同一会话里问题不同的后续追问是新请求，正常检索而非返回旧回执。
        follow = ask(self.conn, {**body, 'question': '还要呢'}, 'viewer')
        self.assertEqual(follow['status'], 'answered')
        self.assertEqual(follow['citations'][0]['section'], 'BK-2')
        count_after = self.conn.execute(
            'SELECT COUNT(*) AS n FROM booking_receipts WHERE conversation=?',
            ('chat-fallback-dedup',)).fetchone()['n']
        self.assertEqual(count_after, 2)

    def test_new_commands_are_registered_and_admin_only_withdrawal(self):
        seeded = dispatch.invoke('booking-scenario', {'proposals': 3, 'editions': 8},
                                 'operator', str(self.path))
        self.assertEqual(seeded['status'], 'already_seeded')
        chapter = dispatch.invoke('receipt-by-chapter',
                                  {'chapter': 'BK-2', 'policy': booking_scenario.POLICY_MAIN},
                                  'viewer', str(self.path))
        self.assertIn('receipts', chapter)
        with self.assertRaises(BusinessError) as forbidden:
            dispatch.invoke('withdraw-edition', {
                'policy': booking_scenario.POLICY_MAIN, 'edition': 7},
                'viewer', str(self.path))
        self.assertEqual(forbidden.exception.status, 403)
        self.assertEqual(forbidden.exception.code, 'forbidden')
        done = dispatch.invoke('withdraw-chapter', {
            'policy': booking_scenario.POLICY_MAIN, 'edition': 8, 'section': 'BK-1',
            'reason': 'test'}, 'admin', str(self.path))
        self.assertEqual(done['status'], 'withdrawn')


class FullAcceptancePerformanceTests(unittest.TestCase):
    def test_100_proposals_8_editions_100_queries_8ms_sla(self):
        report = booking_scenario.run_check()
        self.assertTrue(report['ok'], msg=__import__('json').dumps(
            [c for c in report['checks'] if not c['ok']], ensure_ascii=False, indent=2))
        sla = report['summary']['sla']
        self.assertEqual(sla['calls'], 100)
        # 题述门槛：连续 100 次核问至少 95 次在 8ms 内返回完整答复。
        self.assertGreaterEqual(sla['within_8ms'], 95, msg=sla)
        dispatch_sla = report['summary']['dispatch_sla']
        self.assertGreaterEqual(dispatch_sla['within_8ms'], 95, msg=dispatch_sla)


if __name__ == '__main__':
    unittest.main()
