CREATE TABLE policies_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    beam_key TEXT NOT NULL CHECK(length(beam_key) BETWEEN 1 AND 400),
edition INTEGER NOT NULL CHECK (edition BETWEEN 1 AND 100),
active INTEGER NOT NULL CHECK (active IN (0,1)),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
beams_ref TEXT NOT NULL,
beams_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES policies_revisions (ref, revision),
FOREIGN KEY (beams_ref,beams_revision) REFERENCES beams_revisions (ref, revision)
);
CREATE INDEX policies_unwithdrawn_reference ON policies_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX policies_by_timestamp ON policies_revisions (recorded_at, ref, revision);
CREATE VIEW policies_current AS
    SELECT r.* FROM policies_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM policies_revisions AS v WHERE v.ref=r.ref
    );
