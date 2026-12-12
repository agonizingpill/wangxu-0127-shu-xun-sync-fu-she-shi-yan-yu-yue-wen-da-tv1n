# 业务操作路径

虚构光束站实验预约规范段 → 逐引文核权的设备预约咨询回执

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `beam` | `{"rank": 1, "score": 84}` |
| beams | `policy` | `{"rank": 1, "score": 100}` |
| policies | `team` | `{"rank": 1, "score": 96}` |
| teams、beams | `proposal` | `{"rank": 1, "score": 96}` |
| proposals | `answer` | `{"rank": 1, "score": 100}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。
