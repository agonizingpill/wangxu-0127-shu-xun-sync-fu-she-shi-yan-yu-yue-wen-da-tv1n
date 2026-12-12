"""Install stable fixtures and replay the actual command handlers."""
import json
from pathlib import Path

from domain import beams, policies, teams, proposals, answers
from domain.booking_dialogue import team_proof
from runtime.errors import BusinessError

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "desk.json"
MODULES = {
    'beams': beams,
    'policies': policies,
    'teams': teams,
    'proposals': proposals,
    'answers': answers,
}


def samples():
    return json.loads(DATA.read_text(encoding="utf-8"))


def seed(conn):
    source = samples()
    for key, module in MODULES.items():
        record = source[key]
        if module.current(conn, record["ref"]) is None:
            module.apply(conn, record, "operator")
    conn.execute('INSERT OR IGNORE INTO team_access VALUES(?,?)', ('team-7', team_proof('team-7', 'demo-group-7')))
    conn.executemany(
        'INSERT OR IGNORE INTO booking_evidence '
        '(policy, edition, section, paragraph, min_hours, answer_ref) '
        'VALUES (?,?,?,?,?,?)', [
        ('policy-7', 3, 'P7-3', '预约时数填写本次上机窗口，排班确认后可改。', 2, 'answer-7'),
        ('policy-7', 3, 'P7-4', '跨夜预约需要值班签收。', 8, 'answer-7'),
    ])
    return {"examples": len(source), "desk": 'answer-7'}


def demo(conn):
    source = samples()
    target = source['answers']["ref"]
    clean = answers.inspect(conn, {"ref": target}, "viewer")
    changed = {**source['teams'], **{'allowed': False}, "ref": "correction-example"}
    dirty = teams.apply(conn, changed, "operator")
    reference = source['beams']["ref"]
    stop = beams.withdraw(conn, {"ref": reference, "expected_revision": 1, "reason": "source change"}, "admin")
    now = answers.inspect(conn, {"ref": target}, "viewer")
    return {"result": clean, "dirty": dirty, "source_revision": stop, "current_view": now}
