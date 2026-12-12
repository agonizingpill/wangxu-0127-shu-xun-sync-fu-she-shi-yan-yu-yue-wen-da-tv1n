CREATE TABLE teams_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    team TEXT NOT NULL CHECK(length(team) BETWEEN 1 AND 400),
policy_key TEXT NOT NULL CHECK(length(policy_key) BETWEEN 1 AND 400),
allowed INTEGER NOT NULL CHECK (allowed IN (0,1)),
rank INTEGER NOT NULL,
score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
policies_ref TEXT NOT NULL,
policies_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES teams_revisions (ref, revision),
FOREIGN KEY (policies_ref,policies_revision) REFERENCES policies_revisions (ref, revision)
);
CREATE INDEX teams_unwithdrawn_reference ON teams_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX teams_by_timestamp ON teams_revisions (recorded_at, ref, revision);
CREATE VIEW teams_current AS
    SELECT r.* FROM teams_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM teams_revisions AS v WHERE v.ref=r.ref
    );
