# 请求字段和参照关系

- `beam` 读取 station, energy，关联 无外部记录。示例请求 `{"ref": "beam-7", "station": "B7", "energy": 840}`。
- `policy` 读取 beam_key, edition, active，关联 beams。示例请求 `{"ref": "policy-7", "beam_key": "beam-7", "edition": 3, "active": true, "beams": "beam-7"}`。
- `team` 读取 team, policy_key, allowed，关联 policies。示例请求 `{"ref": "team-7", "team": "氢谱组", "policy_key": "policy-7", "allowed": true, "policies": "policy-7"}`。
- `proposal` 读取 team_key, beam_key, hours，关联 teams, beams。示例请求 `{"ref": "proposal-7", "team_key": "team-7", "beam_key": "beam-7", "hours": 6, "teams": "team-7", "beams": "beam-7"}`。
- `answer` 读取 proposal_key, evidence, cited，关联 proposals。示例请求 `{"ref": "answer-7", "proposal_key": "proposal-7", "evidence": "P7-3", "cited": true, "proposals": "proposal-7"}`。

## 预约问答增强命令

- `ask-beam-booking`（所有角色）在既有五字段外接受可选咨询号 `consult_id`（别名 `consult_no`、`consult_number`、`consultation_id`、`consult`、`ticket_no` 等）。响应含 `receipt`、`consult_id`、`answer`（至多两段）、`paragraphs`、`citations[{section, edition, policy, kind, record_revision}]`；无具体支撑时为 `status="needs_review"`、`manual_review=true`、`review_label="待人工复核"`。
- `inspect-receipt`（所有角色）：`{"ref": "RCP-..."}` 或 `{"consult_id": "C-..."}`，返回回执主记录与引文快照。
- `receipt-by-chapter`（所有角色）：`{"chapter": "BK-2", "policy": "policy-bk", "edition": 7}`（`chapter` 也接受 `section`），按原章号反查全部历史回执。
- `list-chapters`（所有角色）：`{"policy": "policy-bk", "edition": 8}` 列出章节主题与撤回标记。
- `withdraw-chapter` / `withdraw-edition`（仅 admin）：`{"policy": "policy-bk", "edition": 7, "section": "BK-2", "reason": "..."}`；版次撤回用 `"section": "*"` 或直接调用 `withdraw-edition`。撤回记录精确到 `(policy, edition, section)`，不影响已发回执。
- `booking-scenario`（operator/admin）：`{"proposals": 100, "editions": 8}` 幂等装载 100×8 验收场景。完整自检用 `python3 -m app booking-check`。
