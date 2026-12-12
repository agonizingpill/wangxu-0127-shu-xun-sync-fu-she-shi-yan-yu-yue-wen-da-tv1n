"""CLI and HTTP command table for 束询 · 同步辐射实验预约问答."""
from domain import beams, policies, teams, proposals, answers

ALL = ("viewer", "operator", "admin")
TEAM = ("operator", "admin")
ADMIN = ("admin",)

OPERATIONS = {
    'beam': (beams.apply, TEAM),
    'inspect-beam': (beams.inspect, ALL),
    'history-beam': (beams.history, TEAM),
    'withdraw-beam': (beams.withdraw, ADMIN),
    'list-beam': (beams.available, ALL),
    'policy': (policies.apply, TEAM),
    'inspect-policy': (policies.inspect, ALL),
    'history-policy': (policies.history, TEAM),
    'withdraw-policy': (policies.withdraw, ADMIN),
    'list-policy': (policies.available, ALL),
    'team': (teams.apply, TEAM),
    'inspect-team': (teams.inspect, ALL),
    'history-team': (teams.history, TEAM),
    'withdraw-team': (teams.withdraw, ADMIN),
    'list-team': (teams.available, ALL),
    'proposal': (proposals.apply, TEAM),
    'inspect-proposal': (proposals.inspect, ALL),
    'history-proposal': (proposals.history, TEAM),
    'withdraw-proposal': (proposals.withdraw, ADMIN),
    'list-proposal': (proposals.available, ALL),
    'answer': (answers.apply, TEAM),
    'inspect-answer': (answers.inspect, ALL),
    'history-answer': (answers.history, TEAM),
    'withdraw-answer': (answers.withdraw, ADMIN),
    'list-answer': (answers.available, ALL),
}

# Reads and policy-sensitive outcomes observe the newest upstream versions.
NO_REPLAY = frozenset({
    'inspect-beam',
    'history-beam',
    'withdraw-beam',
    'list-beam',
    'policy',
    'inspect-policy',
    'history-policy',
    'withdraw-policy',
    'list-policy',
    'team',
    'inspect-team',
    'history-team',
    'withdraw-team',
    'list-team',
    'proposal',
    'inspect-proposal',
    'history-proposal',
    'withdraw-proposal',
    'list-proposal',
    'answer',
    'inspect-answer',
    'history-answer',
    'withdraw-answer',
    'list-answer',
})


from domain import booking_dialogue
OPERATIONS['ask-beam-booking'] = (booking_dialogue.ask, ('viewer', 'operator', 'admin'))
NO_REPLAY = NO_REPLAY | {'ask-beam-booking'}
