# 请求字段和参照关系

- `beam` 读取 station, energy，关联 无外部记录。示例请求 `{"ref": "beam-7", "station": "B7", "energy": 840}`。
- `policy` 读取 beam_key, edition, active，关联 beams。示例请求 `{"ref": "policy-7", "beam_key": "beam-7", "edition": 3, "active": true, "beams": "beam-7"}`。
- `team` 读取 team, policy_key, allowed，关联 policies。示例请求 `{"ref": "team-7", "team": "氢谱组", "policy_key": "policy-7", "allowed": true, "policies": "policy-7"}`。
- `proposal` 读取 team_key, beam_key, hours，关联 teams, beams。示例请求 `{"ref": "proposal-7", "team_key": "team-7", "beam_key": "beam-7", "hours": 6, "teams": "team-7", "beams": "beam-7"}`。
- `answer` 读取 proposal_key, evidence, cited，关联 proposals。示例请求 `{"ref": "answer-7", "proposal_key": "proposal-7", "evidence": "P7-3", "cited": true, "proposals": "proposal-7"}`。
