# 预约问答的章节核权、回执与版本撤回

`ask-beam-booking` 在“提案 → 课题组授权 → 当前有效规程版次 → 光束站”逐层核权的
基础上，保证答复可直接办事、可追溯、可重试、可在版本撤回后保持历史回执可读。

## 答复规则

- 检索只读取提案所属课题组当前有效规程版次（`policies_current` 未撤回、
  `active=1`，且光束站与组授权版本链完整）下的章节。
- 章节按主题分类：`fill`（预约时数填写规则）、`reschedule`（排班确认后的改时办法）、
  `signoff`（跨夜签收等）、`general`（“预约时数等事项按通用说明办理”一类套话）、`other`。
- 问“预约时数怎么填”时，第一条引用必须是具体填写章；普通套话永不进入答复，
  也不允许在缺少具体段落时拿来兜底。
- 答复最多两段（回执引文表 `position` 仅 0/1，存储层强制）：第一段为填写规则；
  第二段仅在当前版次确有与问题同词相关的改时章时附带，由检索器按主题取舍。
- 当前版次（及任何旧版）都没有可直接办理的段落时，返回
  `status="needs_review"`、`manual_review=true`、`review_label="待人工复核"`、
  `citations=[]`，并照样落一张复核回执。

请求体在既有 `proposal / team / team_phrase / conversation / question` 之外，
可携带咨询号 `consult_id`（兼容 `consult_no / consult_number / consultation_id /
consult / ticket_no` 等别名）。响应新增 `receipt`（回执号）、`consult_id`、
`paragraphs`，每条 citation 新增 `policy` 与 `kind`。

## 回执与幂等

- 每次得到 `answered` 或 `needs_review` 结论都会写 `booking_receipts` 与
  `booking_receipt_citations`，回执保存首次答复的完整 JSON 与逐章段落快照。
- 同一咨询号 + 同一请求摘要重试：原样返回首次回执，不重复生成；同咨询号但请求体
  不同返回 `409 consult_reused`。
- 未带咨询号时，退化为“同 `conversation` + 同请求摘要”的重试去重；
  同一会话的不同追问（如“还要呢”）仍是新请求。
- 回执查询（所有角色可读）：

```sh
python3 -m app call inspect-receipt --body '{"consult_id": "C-0001"}'
python3 -m app call inspect-receipt --body '{"ref": "RCP-XXXXXXXXXXXXXXXXXXXX"}'
python3 -m app call receipt-by-chapter --body '{"chapter": "BK-2", "policy": "policy-bk", "edition": 7}'
```

按原章号查询只读取回执快照，不受章节随后撤回影响。

## 晚到的旧版撤回

撤回记录按 `(policy, edition, section)` 精确生效；`section="*"` 表示整版撤回。
撤回写入 `booking_section_withdrawals` 并把 `booking_evidence.withdrawn` 置 1，
新问答的候选 SQL 同时排除标记列与撤回事件：

```sh
# 仅撤回某一章（管理员）
python3 -m app call withdraw-chapter --role admin \
  --body '{"policy":"policy-bk","edition":7,"section":"BK-2","reason":"late retraction"}'
# 晚到的整版旧版撤回记录（管理员）
python3 -m app call withdraw-edition --role admin \
  --body '{"policy":"policy-bk","edition":7,"reason":"新版生效后晚到的旧版撤回记录"}'
```

撤回旧版后：问另一项规程、提交新提案再问，都只引用各自当前有效版次的未撤回章节；
此前已发出的回执仍可经 `inspect-receipt` / `receipt-by-chapter` 按原章号与原版次查到。

> 注意：本服务的修订链是逐层钉版本的——发布新规程修订后，组授权与提案需要按
> `expected_revision` 重新登记到新修订，`read_live` 链才会继续放行；
> 带咨询号的精确重试优先于会话版本闸，始终返回原回执。

## 100 提案 × 8 版本验收场景

`domain.booking_scenario` 构造 100 个提案、主规程 8 个版次（每版 5 章：
套话 BK-1、填写 BK-2、改时 BK-3、跨夜签收 BK-4、取消 BK-5），
另建“另一项规程” `policy-ot` 与新旧版都支撑不了的 `policy-gap`，并完整重演：
第 7 版旧回执 → 发布第 8 版并重绑授权/提案 → 连续核问 100 次计时 →
送达第 7 版晚到撤回 → 跨规程/新提案核问 → 回执按原章号追溯 → 人工复核 →
经 dispatch 独立连接再跑 100 次计时。

```sh
python3 -m app booking-check                 # 一次性临时库，输出 JSON 报告，全过退出码 0
python3 scripts/verify_booking.py /tmp/scenario.sqlite3
# 或把场景装进指定库后用 HTTP/CLI 自行核问：
python3 -m app --database /tmp/scenario.sqlite3 call booking-scenario --role operator \
  --body '{"proposals": 100, "editions": 8}'
```

验收门槛：100 次连续核问至少 95 次在 8ms 内返回完整答复；场景内置断言
18 项全部通过。直接处理器路径在本机约 0.2ms 中位、100/100 ≤ 8ms；
经 `dispatch`/HTTP（连接池 + WAL `synchronous=NORMAL`）约 0.5–0.8ms 中位、
100/100 ≤ 8ms。
