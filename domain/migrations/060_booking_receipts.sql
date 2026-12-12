-- 060: 预约问答的规程章节主题、章节级晚到撤回记录与咨询回执。
-- booking_evidence 保留既有 (policy, edition, section) 主键与全部旧列，
-- 仅追加主题分类、套话标记与章节撤回标记，旧的直接插入语句仍可工作。
ALTER TABLE booking_evidence ADD COLUMN kind TEXT NOT NULL DEFAULT 'clause';
ALTER TABLE booking_evidence ADD COLUMN topic TEXT NOT NULL DEFAULT '';
ALTER TABLE booking_evidence ADD COLUMN boilerplate INTEGER NOT NULL DEFAULT 0;
ALTER TABLE booking_evidence ADD COLUMN withdrawn INTEGER NOT NULL DEFAULT 0;

-- 晚到的旧版撤回记录：精确到 (规程, 版次, 章号)；section='*' 表示整个版次撤回。
CREATE TABLE booking_section_withdrawals (
    policy TEXT NOT NULL CHECK(length(policy) BETWEEN 1 AND 80),
    edition INTEGER NOT NULL CHECK(edition BETWEEN 1 AND 100),
    section TEXT NOT NULL CHECK(length(section) BETWEEN 1 AND 80),
    reason TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    arrived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (policy, edition, section)
);
CREATE INDEX booking_section_withdrawals_lookup
    ON booking_section_withdrawals(policy, edition);

-- 咨询回执：同一咨询号只产生一条；payload 保存首次答复的完整原样 JSON。
CREATE TABLE booking_receipts (
    receipt TEXT PRIMARY KEY CHECK(length(receipt) BETWEEN 1 AND 120),
    consult_id TEXT NOT NULL UNIQUE CHECK(length(consult_id) BETWEEN 1 AND 120),
    request_digest TEXT NOT NULL CHECK(length(request_digest) = 64),
    operation TEXT NOT NULL DEFAULT 'ask-beam-booking',
    proposal TEXT NOT NULL,
    team TEXT NOT NULL,
    conversation TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('answered', 'needs_review')),
    reason TEXT,
    beam TEXT,
    policy_ref TEXT,
    policy_edition INTEGER,
    answer TEXT NOT NULL DEFAULT '',
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX booking_receipts_proposal ON booking_receipts(proposal);
CREATE INDEX booking_receipts_created ON booking_receipts(created_at, receipt);

-- 回执引文快照：position 仅 0/1，从存储层保证“答复最多保留两段”。
CREATE TABLE booking_receipt_citations (
    receipt TEXT NOT NULL REFERENCES booking_receipts(receipt) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK(position BETWEEN 0 AND 1),
    policy TEXT NOT NULL,
    edition INTEGER NOT NULL,
    section TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'clause',
    paragraph TEXT NOT NULL,
    PRIMARY KEY (receipt, position)
);
CREATE INDEX booking_rc_citation_section ON booking_receipt_citations(section);
CREATE INDEX booking_rc_citation_chapter ON booking_receipt_citations(policy, section);
