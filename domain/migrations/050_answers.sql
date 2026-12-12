CREATE TABLE answers_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    proposal_key TEXT NOT NULL CHECK(length(proposal_key) BETWEEN 1 AND 400),
evidence TEXT NOT NULL CHECK(length(evidence) BETWEEN 1 AND 400),
cited INTEGER NOT NULL CHECK (cited IN (0,1)),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
proposals_ref TEXT NOT NULL,
proposals_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES answers_revisions (ref, revision),
FOREIGN KEY (proposals_ref,proposals_revision) REFERENCES proposals_revisions (ref, revision)
);
CREATE INDEX answers_unwithdrawn_reference ON answers_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX answers_by_timestamp ON answers_revisions (recorded_at, ref, revision);
CREATE VIEW answers_current AS
    SELECT r.* FROM answers_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM answers_revisions AS v WHERE v.ref=r.ref
    );


CREATE TABLE team_access (
    team TEXT PRIMARY KEY,
    proof TEXT NOT NULL CHECK(length(proof)=64)
);
CREATE TABLE booking_evidence (
    policy TEXT NOT NULL,
    edition INTEGER NOT NULL CHECK(edition>0),
    section TEXT NOT NULL,
    paragraph TEXT NOT NULL,
    min_hours INTEGER NOT NULL CHECK(min_hours>0),
    answer_ref TEXT NOT NULL,
    PRIMARY KEY(policy,edition,section)
);
CREATE TABLE booking_dialogue (
    tracking TEXT PRIMARY KEY,
    proposal TEXT NOT NULL,
    team TEXT NOT NULL,
    policy_rev INTEGER NOT NULL,
    grant_rev INTEGER NOT NULL,
    proposal_rev INTEGER NOT NULL,
    previous_question TEXT NOT NULL
);
