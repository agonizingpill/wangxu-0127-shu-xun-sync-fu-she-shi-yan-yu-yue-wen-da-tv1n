"""Recheck team authorization and matching policy evidence for each dialogue turn."""
from collections import Counter
from hashlib import sha256
from hmac import compare_digest
import re
import unicodedata

from domain import answers, beams, policies, proposals, teams
from domain.contract import require_text


def terms(query):
    text = unicodedata.normalize('NFKC', query).casefold()
    return Counter(re.findall(r'[a-z0-9]+|[\u3400-\u9fff]', text))


def team_proof(team, phrase):
    return sha256((team + '\0' + phrase).encode()).hexdigest()


def fallback(reason):
    return {'status': 'needs_review', 'reason': reason, 'citations': []}


def ask(conn, body, role):
    proposal_key = require_text(body, 'proposal', limit=80)
    claim = require_text(body, 'team', limit=80)
    token = require_text(body, 'team_phrase', limit=120)
    tracking = require_text(body, 'conversation', limit=80)
    question = require_text(body, 'question', limit=250)
    selected = proposals.read_live(conn, proposal_key)
    grant = teams.read_live(conn, claim)
    if selected is None or grant is None or not grant['allowed'] or selected['teams_ref'] != claim:
        return fallback('team_scope_or_proposal_inactive')
    proof = conn.execute('SELECT proof FROM team_access WHERE team=?', (claim,)).fetchone()
    if proof is None or not compare_digest(proof['proof'], team_proof(claim, token)):
        return fallback('team_proof_mismatch')
    policy = policies.read_live(conn, grant['policies_ref'])
    beam = beams.read_live(conn, selected['beams_ref'])
    if not policy['active'] or policy['beams_ref'] != beam['ref']:
        return fallback('policy_not_in_force')
    before = conn.execute('SELECT * FROM booking_dialogue WHERE tracking=?', (tracking,)).fetchone()
    basis = (proposal_key, claim, policy['revision'], grant['revision'], selected['revision'])
    if before is not None and tuple(before[key] for key in ('proposal','team','policy_rev','grant_rev','proposal_rev')) != basis:
        return fallback('conversation_version_changed')
    query = terms(question)
    if before is not None and bool(query.keys() & {'还', '它', 'else', 'that'}):
        query.update(terms(before['previous_question']))
    rows = conn.execute(
        '''SELECT r.paragraph,r.section,r.answer_ref FROM booking_evidence AS r
        WHERE r.policy=? AND r.edition=? AND r.min_hours<=?
        ORDER BY r.section''', (policy['ref'], policy['edition'], selected['hours']),
    )
    eligible = []
    for row in rows:
        evidence = answers.read_live(conn, row['answer_ref'])
        if evidence is None or not evidence['cited'] or evidence['proposals_ref'] != proposal_key:
            continue
        document = terms(row['paragraph'])
        score = sum(min(freq, document[word]) for word, freq in query.items())
        if score:
            eligible.append((score, row['section'], row['paragraph'], evidence['revision']))
    if not eligible:
        return fallback('no_supported_section')
    eligible.sort(key=lambda record: (-record[0], record[1]))
    conn.execute('INSERT INTO booking_dialogue VALUES(?,?,?,?,?,?,?) ON CONFLICT(tracking) DO UPDATE SET previous_question=excluded.previous_question',
                 (tracking, *basis, question))
    return {'status': 'answered', 'beam': beam['station'], 'policy_revision': policy['edition'],
            'answer': ' '.join(entry[2] for entry in eligible[:2]),
            'citations': [{'section': section, 'edition': policy['edition'], 'record_revision': revision}
                          for _, section, _, revision in eligible[:2]]}
