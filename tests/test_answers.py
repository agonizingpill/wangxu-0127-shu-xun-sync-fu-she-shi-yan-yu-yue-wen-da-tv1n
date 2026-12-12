"""Business and revision contract for 预约答复."""
from domain import answers
from runtime.errors import BusinessError
from tests.support import BusinessCase


class AnswersTests(BusinessCase):
    kind = 'answers'

    def test_seeded_record_applies_domain_rules(self):
        row = answers.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(row["status"], "current")
        self.assertEqual(row["revision"], 1)
        for field, expected in {'rank': 1, 'score': 100}.items():
            self.assertEqual(row[field], expected, field)

    def test_dirty_input_domain_branch(self):
        with self.assertRaises(BusinessError) as failure:
            answers.apply(self.conn, {**self.payload, **{'evidence': 'x'}, "ref": "dirty"}, "operator")
        self.assertEqual(failure.exception.code, "domain_rejection")
        self.assertIsNone(answers.current(self.conn, "dirty"))

    def test_rejects_field_of_wrong_type(self):
        payload = {**self.payload, "ref": "wrong-type", 'proposal_key': None}
        with self.assertRaises(BusinessError) as failure:
            answers.apply(self.conn, payload, "operator")
        self.assertEqual(failure.exception.status, 400)
        self.assertIsNone(answers.current(self.conn, "wrong-type"))

    def test_stale_editor_does_not_replace_current_revision(self):
        with self.assertRaises(BusinessError) as failure:
            answers.apply(self.conn, self.payload, "operator")
        self.assertEqual(failure.exception.code, "stale_revision")
        self.assertEqual(answers.current(self.conn, self.payload["ref"])["revision"], 1)

    def test_revision_chain_retains_source_and_paginates(self):
        ref = self.payload["ref"]
        row = answers.apply(self.conn, {**self.payload, "expected_revision": 1, "source": "proof review"}, "operator")
        self.assertEqual((row["revision"], row["prior"], row["source"]), (2, 1, "proof review"))
        history = answers.history(self.conn, {"ref": ref, "before_revision": 2, "limit": 1}, "operator")
        self.assertEqual([previous["revision"] for previous in history["revisions"]], [1])
        entries = answers.available(self.conn, {"limit": 1}, "viewer")
        self.assertEqual(entries["after"], ref)
        self.assertFalse(answers.available(self.conn, {"after": ref}, "viewer")["entries"])

    def test_withdrawal_closes_reference_and_erases_public_fields(self):
        ref = self.payload["ref"]
        result = answers.withdraw(self.conn, {"ref": ref, "expected_revision": 1, "reason": "source withdrawn"}, "admin")
        self.assertEqual(result["revision"], 2)
        self.assertEqual(answers.inspect(self.conn, {"ref": ref}, "viewer")["status"], "unavailable")
        self.assertEqual(answers.available(self.conn, {}, "viewer")["entries"], [])
        with self.assertRaises(BusinessError) as failure:
            answers.apply(self.conn, {**self.payload, "expected_revision": 2}, "operator")
        self.assertEqual(failure.exception.code, "withdrawn")

    def test_stale_parent_hides_derived_record(self):
        from domain import proposals
        reference = self.payload['proposals']
        proposals.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "field correction"}, "admin")
        inspected = answers.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(inspected, {"ref": self.payload["ref"], "revision": 1, "status": "unavailable"})
        self.assertEqual(answers.available(self.conn, {}, "viewer")["entries"], [])

    def test_live_domain_outcome(self):
        from domain import booking_dialogue

        result = booking_dialogue.ask(self.conn, {'proposal': 'proposal-7', 'team': 'team-7', 'team_phrase': 'demo-group-7', 'conversation': 'chat-7', 'question': '怎么填预约时数？'}, "viewer")
        for field, expected in {'status': 'answered', 'beam': 'B7', 'policy_revision': 3}.items():
            self.assertEqual(result[field], expected, field)

    def test_live_dirty_request(self):
        from domain import booking_dialogue

        result = booking_dialogue.ask(self.conn, {'proposal': 'proposal-7', 'team': 'team-7', 'team_phrase': 'wrong-proof', 'conversation': 'chat-7', 'question': '怎么填预约时数？'}, "viewer")
        for field, expected in {'status': 'needs_review', 'reason': 'team_proof_mismatch', 'citations': []}.items():
            self.assertEqual(result[field], expected, field)

    def test_source_change_for_live_command(self):
        from domain import booking_dialogue
        from domain.seed import MODULES, samples

        first_name = next(iter(MODULES))
        source = MODULES[first_name]
        reference = samples()[first_name]["ref"]
        source.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "retracted"}, "admin")
        result = booking_dialogue.ask(self.conn, {'proposal': 'proposal-7', 'team': 'team-7', 'team_phrase': 'demo-group-7', 'conversation': 'chat-7', 'question': '怎么填预约时数？'}, "viewer")
        self.assertNotEqual(result, {'status': 'answered', 'beam': 'B7', 'policy_revision': 3})
        self.assertNotEqual(result['status'], 'answered')

    def test_followup_uses_prior_topic_and_revocation_hides_text(self):
        from domain import teams
        from domain.booking_dialogue import ask
        body = {'proposal': 'proposal-7', 'team': 'team-7', 'team_phrase': 'demo-group-7',
                'conversation': 'test-thread', 'question': '预约时数'}
        previous = ask(self.conn, body, 'viewer')
        self.assertEqual(previous['citations'][0]['section'], 'P7-3')
        followup = ask(self.conn, {**body, 'question': '还要呢'}, 'viewer')
        self.assertEqual(followup['citations'], previous['citations'])
        teams.withdraw(self.conn, {'ref': 'team-7', 'expected_revision': 1, 'reason': 'team left'}, 'admin')
        denied = ask(self.conn, body, 'viewer')
        self.assertEqual(denied['citations'], [])
        self.assertNotIn('answer', denied)
