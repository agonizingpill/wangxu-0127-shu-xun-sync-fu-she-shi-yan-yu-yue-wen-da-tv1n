# 束询 · 同步辐射实验预约问答

虚构光束站实验预约规范段 → 逐引文核权的设备预约咨询回执

## 工作台命令

| 操作 | HTTP / CLI 命令 | 主输入 | 结果字段 |
|---|---|---|---|
| 光束站 | `beam` | station, energy | rank, score |
| 预约规程 | `policy` | beam_key, edition, active | rank, score |
| 课题组授权 | `team` | team, policy_key, allowed | rank, score |
| 实验提案 | `proposal` | team_key, beam_key, hours | rank, score |
| 预约答复 | `answer` | proposal_key, evidence, cited | rank, score |

首次启动需要 Python 3.11.2，无需安装依赖。数据库默认写到 `data/service.sqlite3`。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app commands --role operator
python3 -m app call inspect-answer --body '{"ref": "answer-7"}' 
python3 -m unittest
pytest -q
docker compose up -d --build --wait
```

HTTP 的 `POST /session` 接收 `role` 与 `password`，业务指令由 `POST /commands/<命令>` 执行。观测、操作、管理角色的本地开发密码依次为 `viewer-demo`、`operator-demo`、`admin-demo`。

每个业务命令都有 `inspect-`、`history-`、`withdraw-` 和 `list-` 对应入口。首次登记使用 0 版；更新携带 `expected_revision`。查询会逐层核对发布或撤回记录。只有管理角色可撤回记录，历史读取限于操作和管理角色。

运行说明见 [HTTP 命令](docs/http.md)、[持久化](docs/persistence.md)、[业务操作](docs/workflow.md)。采用 MIT 许可证。


## 在线接口

在线问答只抽取有当前规程版次、提案关联和组授权的段落。续问查验组凭据并继承上问的检索词，任何相关版次变更都使旧会话进入人工复核。

```sh
python3 -m app call ask-beam-booking --body '{"proposal": "proposal-7", "team": "team-7", "team_phrase": "demo-group-7", "conversation": "chat-7", "question": "怎么填预约时数？", "consult_id": "consult-7"}'
```

答复最多两段且填写规则固定排在第一条引用：具体填写章优先，“预约时数等事项按通用说明办理”一类套话永不占位；当前规程与旧版都支撑不了时明确返回 `needs_review` / `待人工复核`，不用通用章节填空。带 `consult_id` 的相同请求重试只返回同一张回执；回执保存引文段落快照，之后章节被晚到撤回，仍可用 `inspect-receipt` 或 `receipt-by-chapter` 按原章号查到。章节/版次撤回由管理员命令 `withdraw-chapter`、`withdraw-edition` 登记。

100 个提案各留 8 个规程版本、连续核问 100 次（至少 95 次 ≤ 8ms）以及晚到撤回、跨规程/新提案隔离、回执追溯的完整验收，运行：

```sh
python3 -m app booking-check
python3 -m pytest tests/test_booking_rules.py -q
```

确认数据的在线传播时，查询 `inspect-answer` 可读取持久化回执；咨询回执用 `inspect-receipt`。详见 [预约问答与回执](docs/booking.md)。
