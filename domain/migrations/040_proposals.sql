CREATE TABLE proposals_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    team_key TEXT NOT NULL CHECK(length(team_key) BETWEEN 1 AND 400),
beam_key TEXT NOT NULL CHECK(length(beam_key) BETWEEN 1 AND 400),
hours INTEGER NOT NULL CHECK (hours BETWEEN 1 AND 100),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
teams_ref TEXT NOT NULL,
teams_revision INTEGER NOT NULL,
beams_ref TEXT NOT NULL,
beams_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES proposals_revisions (ref, revision),
FOREIGN KEY (teams_ref,teams_revision) REFERENCES teams_revisions (ref, revision),
FOREIGN KEY (beams_ref,beams_revision) REFERENCES beams_revisions (ref, revision)
);
CREATE INDEX proposals_unwithdrawn_reference ON proposals_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX proposals_by_timestamp ON proposals_revisions (recorded_at, ref, revision);
CREATE VIEW proposals_current AS
    SELECT r.* FROM proposals_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM proposals_revisions AS v WHERE v.ref=r.ref
    );
