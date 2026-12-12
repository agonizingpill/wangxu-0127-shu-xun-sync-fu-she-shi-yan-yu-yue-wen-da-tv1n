"""规程章节的主题核权、两段取舍、晚到撤回与咨询回执。

本模块是 ``ask-beam-booking`` 的领域内核：

* 检索只认提案所属课题组当前有效规程版次的章节；
* 具体可办事的填写规则永远占第一条引用，普通套话（“按通用说明办理”一类）
  既不能排第一，也不能在缺少具体段落时拿来填空——那种情况一律转人工复核；
* 答复至多两段，第二段由主题相关性决定是否附带“排班确认后的改时办法”；
* 章节级/版次级撤回记录按 (policy, edition, section) 精确生效，
  不影响已发出回执的不可变快照与按原章号查询；
* 同一咨询号 + 同一请求只生成一张回执，重试原样返回。
"""
from collections import Counter
from hashlib import sha256
import json
import re
import secrets
import unicodedata

from domain.contract import require_int, require_text
from runtime.errors import BusinessError

# 请求里可能出现的咨询号字段名（规范名在前，兼容不同调用方的命名）。
CONSULT_FIELDS = (
    "consult_id", "consult_no", "consult_number", "consultation_id",
    "consultation_no", "consultation_number", "consultNo", "consultationId",
    "consultationNo", "consult", "inquiry_id", "inquiry_no",
    "ticket_no", "ticket",
)

# 普通套话的标志性措辞：命中即视为通用说明，不能作为办事依据引用。
GENERAL_PHRASES = (
    "按通用说明办理", "通用说明办理", "等事项按通用", "按通用说明",
    "按通用规定", "按通用须知", "按通用办法", "通用说明", "通用规定",
    "未尽事宜按通用", "参照通用", "按通用流程",
)

# 强改时措辞（优先于“小时/时数”等弱标记，避免把改时章误判成填写章）。
RESCHEDULE_PHRASES = (
    "排班确认后", "确认后改时", "改时", "改期", "改约", "改窗口",
    "改时间", "调整时间", "调整时段", "调整预约时间", "换时段", "换时间",
    "重新排班", "变更预约", "变更时间", "延后", "推迟上机",
)
SIGNOFF_PHRASES = ("值班签收", "签收", "跨夜", "值班长签收")
# 强填写动作词：段落的主句动作是“怎么填时数”时优先归为填写章
# （即使句尾附带“排班确认后可改”之类的改时说明，如既有夹具 P7-3）。
FILL_STRONG_PHRASES = ("填写", "填报", "填列", "填好", "怎么填", "如何填", "申报")
FILL_WEAK_PHRASES = (
    "预约时数", "时数", "时长", "机时", "工时", "小时为单位", "整数小时",
)
FILL_PHRASES = FILL_STRONG_PHRASES + FILL_WEAK_PHRASES

FILL_INTENT_WORDS = (
    "预约时数", "时数", "时长", "机时", "工时", "小时", "填", "申报",
    "多少", "几",
)
RESCHEDULE_INTENT_WORDS = (
    "改时", "改期", "改约", "改时间", "调整", "换时段", "换时间",
    "排班确认", "重新排班", "变更", "延后", "推迟", "改窗口",
)

CANDIDATE_SQL = """
SELECT e.policy, e.edition, e.section, e.paragraph, e.min_hours,
       e.answer_ref,
       COALESCE(e.kind, 'clause') AS kind,
       COALESCE(e.topic, '') AS topic,
       COALESCE(e.boilerplate, 0) AS boilerplate,
       COALESCE(e.withdrawn, 0) AS withdrawn,
       EXISTS (
           SELECT 1 FROM booking_section_withdrawals w
           WHERE w.policy = e.policy AND w.edition = e.edition
             AND (w.section = e.section OR w.section = '*')
       ) AS withdrawal_record
FROM booking_evidence AS e
WHERE e.policy = ? AND e.edition = ? AND e.min_hours <= ?
ORDER BY e.section
"""


def terms(query):
    """NFKC 归一化后的字符/字母数字词频（与既有问答检索保持一致）。"""
    text = unicodedata.normalize("NFKC", query or "").casefold()
    return Counter(re.findall(r"[a-z0-9]+|[㐀-鿿]", text))  # U+3400..U+9FFF


def normalize_text(value):
    return unicodedata.normalize("NFKC", value or "").casefold()


def extract_consult(body):
    for name in CONSULT_FIELDS:
        value = body.get(name)
        if isinstance(value, str) and value.strip():
            return unicodedata.normalize("NFC", value).strip()[:120]
    return ""


def request_digest(body):
    encoded = json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def is_general_text(text):
    folded = normalize_text(text)
    return any(phrase in folded for phrase in GENERAL_PHRASES)


def classify_paragraph(paragraph, stored_kind="clause", boilerplate=0):
    """把章节段落归到 fill / reschedule / signoff / general / other。"""
    if boilerplate or is_general_text(paragraph):
        return "general"
    if stored_kind in ("fill", "reschedule", "signoff", "other"):
        return stored_kind
    folded = normalize_text(paragraph)
    if any(phrase in folded for phrase in FILL_STRONG_PHRASES):
        return "fill"
    if any(phrase in folded for phrase in RESCHEDULE_PHRASES):
        return "reschedule"
    if any(phrase in folded for phrase in SIGNOFF_PHRASES):
        return "signoff"
    if any(phrase in folded for phrase in FILL_WEAK_PHRASES):
        return "fill"
    return "other"


def classify_intent(*texts):
    question = normalize_text(" ".join(text or "" for text in texts))
    wants_fill = any(word in question for word in FILL_INTENT_WORDS)
    wants_reschedule = any(word in question for word in RESCHEDULE_INTENT_WORDS)
    # “怎么填预约时数”以填写为主意图；同时出现改时词时才是改时意图。
    if wants_fill and any(word in question for word in ("怎么填", "如何填", "填写", "填报")):
        return {"fill": True, "reschedule": wants_reschedule}
    return {"fill": wants_fill, "reschedule": wants_reschedule}


def overlap_score(query_counter, paragraph):
    document = terms(paragraph)
    return sum(min(freq, document[word]) for word, freq in query_counter.items())


def _rank_key(candidate):
    return (-candidate["score"], candidate["section"])


def _best(pool):
    return sorted(pool, key=_rank_key)[0] if pool else None


def select_slots(conn, *, policy_ref, edition, hours, query_counter,
                 question="", inherited_question=""):
    """选出至多两段答复槽位；没有任何具体支撑段落时返回 None。

    返回的每个槽位是带段落快照的字典，供回执持久化与响应构造使用。
    """
    rows = conn.execute(
        CANDIDATE_SQL, (policy_ref, edition, int(hours)),
    ).fetchall()
    candidates = []
    for row in rows:
        if row["withdrawn"] or row["withdrawal_record"]:
            continue
        kind = classify_paragraph(
            row["paragraph"], row["kind"], row["boilerplate"],
        )
        if kind == "general":
            # 套话永远不进入办事答复，也不允许作为兜底填空。
            continue
        score = overlap_score(query_counter, row["paragraph"])
        if score <= 0:
            continue
        candidates.append({
            "policy": row["policy"],
            "edition": row["edition"],
            "section": row["section"],
            "paragraph": row["paragraph"],
            "kind": kind,
            "score": score,
            "answer_ref": row["answer_ref"],
        })
    if not candidates:
        return None

    intent = classify_intent(question, inherited_question)
    fill_pool = [item for item in candidates if item["kind"] == "fill"]
    change_pool = [item for item in candidates if item["kind"] == "reschedule"]

    slots = []
    if intent["fill"]:
        primary = _best(fill_pool) or _best(candidates)
        slots.append(primary)
        second = _best(change_pool)
        if second is not None and second["section"] != primary["section"]:
            # 系统判断第二段：只有当前版次确实有与问题同词的改时章时才附带。
            slots.append(second)
    elif intent["reschedule"]:
        primary = _best(change_pool) or _best(candidates)
        slots.append(primary)
        second = _best(fill_pool)
        if second is not None and second["section"] != primary["section"]:
            slots.append(second)
    else:
        # 无明确意图时按相关度取前两段，但强制具体填写章排在套话/其他之前。
        ranked = sorted(candidates, key=_rank_key)
        slots = ranked[:2]
        if len(slots) == 2 and slots[1]["kind"] == "fill" and slots[0]["kind"] != "fill":
            slots.reverse()

    # 去重并严格限制两段。
    unique = []
    seen = set()
    for slot in slots:
        key = (slot["policy"], slot["edition"], slot["section"])
        if key not in seen:
            seen.add(key)
            unique.append(slot)
    return unique[:2] or None


# ---------------------------------------------------------------------------
# 回执持久化与查询
# ---------------------------------------------------------------------------

def new_receipt_ref():
    return "RCP-" + secrets.token_hex(10).upper()


def store_receipt(conn, *, consult_id, digest, body, status, result, slots=(),
                   reason=None, beam=None, policy_ref=None, policy_edition=None,
                   answer=""):
    """写入回执主表与引文快照；result 会被补上 receipt/consult_id 并原样存档。"""
    if not consult_id:
        consult_id = "AUTO-" + secrets.token_hex(8).upper()
    receipt_ref = new_receipt_ref()
    result["receipt"] = receipt_ref
    result["consult_id"] = consult_id
    payload = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    conn.execute(
        """INSERT INTO booking_receipts
           (receipt, consult_id, request_digest, operation, proposal, team,
            conversation, question, status, reason, beam, policy_ref,
            policy_edition, answer, payload)
           VALUES (:receipt, :consult_id, :digest, 'ask-beam-booking',
                   :proposal, :team, :conversation, :question, :status,
                   :reason, :beam, :policy_ref, :policy_edition, :answer, :payload)""",
        {
            'receipt': receipt_ref, 'consult_id': consult_id, 'digest': digest,
            'proposal': body.get("proposal", ""), 'team': body.get("team", ""),
            'conversation': body.get("conversation", ""), 'question': body.get("question", ""),
            'status': status, 'reason': reason, 'beam': beam,
            'policy_ref': policy_ref, 'policy_edition': policy_edition,
            'answer': answer, 'payload': payload,
        },
    )
    for position, slot in enumerate(slots[:2]):
        conn.execute(
            """INSERT INTO booking_receipt_citations
               (receipt, position, policy, edition, section, kind, paragraph)
               VALUES (?,?,?,?,?,?,?)""",
            (receipt_ref, position, slot["policy"], slot["edition"],
             slot["section"], slot["kind"], slot["paragraph"]),
        )
    return receipt_ref


def find_receipt_by_consult(conn, consult_id):
    return conn.execute(
        "SELECT * FROM booking_receipts WHERE consult_id=?", (consult_id,),
    ).fetchone()


def find_receipt_by_conversation_request(conn, conversation, digest):
    """没有显式咨询号时，用会话号 + 完整请求摘要识别完全相同的重试。

    同一 session 里问题不同的后续追问摘要不同，不会命中，仍走正常检索。
    """
    return conn.execute(
        """SELECT * FROM booking_receipts
           WHERE conversation=? AND request_digest=?
           ORDER BY created_at DESC, receipt DESC LIMIT 1""",
        (conversation, digest),
    ).fetchone()


def replay_receipt(row):
    return json.loads(row["payload"])


def _receipt_with_citations(conn, row):
    citations = conn.execute(
        """SELECT position, policy, edition, section, kind, paragraph
           FROM booking_receipt_citations WHERE receipt=? ORDER BY position""",
        (row["receipt"],),
    ).fetchall()
    result = dict(row)
    result["citations"] = [dict(item) for item in citations]
    result.pop("payload", None)
    return result


def inspect_receipt(conn, body, role):
    reference = require_text(body, "ref", limit=120, default="", allow_empty=True)
    if not reference:
        reference = require_text(body, "receipt", limit=120, default="", allow_empty=True)
    if not reference:
        reference = require_text(body, "consult_id", limit=120, default="", allow_empty=True)
    if not reference:
        raise BusinessError("ref, receipt or consult_id is required", 400,
                            code="invalid_field")
    row = conn.execute(
        "SELECT * FROM booking_receipts WHERE receipt=? OR consult_id=?",
        (reference, reference),
    ).fetchone()
    if row is None:
        raise BusinessError("Receipt does not exist", 404, code="not_found")
    return _receipt_with_citations(conn, row)


def receipts_by_chapter(conn, body, role):
    chapter = require_text(body, "chapter", limit=80, default="", allow_empty=True)
    if not chapter:
        chapter = require_text(body, "section", limit=80, default="", allow_empty=True)
    if not chapter:
        raise BusinessError("chapter or section is required", 400, code="invalid_field")
    policy = require_text(body, "policy", limit=80, default="", allow_empty=True)
    edition = body.get("edition")
    if edition is not None:
        edition = require_int(body, "edition", 1, 100)
    sql = """
        SELECT r.receipt, r.consult_id, r.status, r.reason, r.created_at,
               c.position, c.policy, c.edition, c.section, c.kind, c.paragraph
        FROM booking_receipt_citations AS c
        JOIN booking_receipts AS r ON r.receipt = c.receipt
        WHERE c.section = ?
    """
    params = [chapter]
    if policy:
        sql += " AND c.policy = ?"
        params.append(policy)
    if edition is not None:
        sql += " AND c.edition = ?"
        params.append(edition)
    sql += " ORDER BY r.created_at, r.receipt, c.position"
    rows = conn.execute(sql, params).fetchall()
    return {"chapter": chapter, "policy": policy or None,
            "edition": edition, "receipts": [dict(row) for row in rows]}


# ---------------------------------------------------------------------------
# 晚到撤回记录（管理员命令）
# ---------------------------------------------------------------------------

def _record_withdrawal(conn, policy, edition, section, reason, source):
    conn.execute(
        """INSERT INTO booking_section_withdrawals
           (policy, edition, section, reason, source)
           VALUES (?,?,?,?,?)
           ON CONFLICT(policy, edition, section) DO UPDATE SET
               reason=excluded.reason, source=excluded.source,
               arrived_at=CURRENT_TIMESTAMP""",
        (policy, edition, section, reason, source),
    )
    updated = conn.execute(
        """UPDATE booking_evidence SET withdrawn=1
           WHERE policy=? AND edition=? AND (section=? OR ?='*')""",
        (policy, edition, section, section),
    ).rowcount
    return updated


def withdraw_chapter(conn, body, role):
    policy = require_text(body, "policy", limit=80)
    edition = require_int(body, "edition", 1, 100)
    section = require_text(body, "section", limit=80)
    reason = require_text(body, "reason", limit=160, default="", allow_empty=True)
    source = require_text(body, "source", limit=80, default=role)
    chapters = _record_withdrawal(conn, policy, edition, section, reason, source)
    return {"status": "withdrawn", "scope": "chapter", "policy": policy,
            "edition": edition, "section": section, "chapters_marked": chapters}


def withdraw_edition(conn, body, role):
    policy = require_text(body, "policy", limit=80)
    edition = require_int(body, "edition", 1, 100)
    reason = require_text(body, "reason", limit=160, default="", allow_empty=True)
    source = require_text(body, "source", limit=80, default=role)
    chapters = _record_withdrawal(conn, policy, edition, "*", reason, source)
    return {"status": "withdrawn", "scope": "edition", "policy": policy,
            "edition": edition, "section": "*", "chapters_marked": chapters}


def list_chapters(conn, body, role):
    policy = require_text(body, "policy", limit=80)
    edition = body.get("edition")
    if edition is not None:
        edition = require_int(body, "edition", 1, 100)
    if edition is None:
        rows = conn.execute(
            """SELECT policy, edition, section, kind, topic, boilerplate, withdrawn,
                      length(paragraph) AS paragraph_length
               FROM booking_evidence WHERE policy=? ORDER BY edition, section""",
            (policy,),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT policy, edition, section, kind, topic, boilerplate, withdrawn,
                      length(paragraph) AS paragraph_length
               FROM booking_evidence WHERE policy=? AND edition=? ORDER BY section""",
            (policy, edition),
        ).fetchall()
    return {"policy": policy, "edition": edition, "chapters": [dict(row) for row in rows]}
