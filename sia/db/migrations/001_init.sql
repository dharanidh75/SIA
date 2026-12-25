-- SIA v2 — initial schema.
--
-- Design rules applied throughout:
--   1NF  every column holds one value; there are no comma-joined lists anywhere.
--        Multi-valued facts (a milestone's concepts, a concept's prerequisites)
--        live in junction tables.
--   2NF  every non-key column depends on the whole primary key. Junction tables
--        carry no attribute that depends on only one side of their composite key.
--   3NF  no transitive dependencies. Example: an attempt does not store the
--        concept id, because it is determined by the practice item it points at;
--        the concept is reached by a join instead.
--
-- Timestamps are ISO-8601 UTC text, so lexical order equals chronological order
-- and SQLite's TEXT affinity keeps them sortable and comparable.

-- schema_migrations is created by sia.db.migrate before any migration runs.

CREATE TABLE learners (
    id         TEXT PRIMARY KEY,
    handle     TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE goals (
    id         TEXT PRIMARY KEY,
    learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    statement  TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('draft', 'active', 'completed', 'abandoned')),
    created_at TEXT NOT NULL
);
CREATE INDEX idx_goals_learner ON goals(learner_id);

CREATE TABLE roadmaps (
    id         TEXT PRIMARY KEY,
    goal_id    TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
    version    INTEGER NOT NULL CHECK (version >= 1),
    status     TEXT NOT NULL CHECK (status IN ('draft', 'active', 'completed')),
    created_at TEXT NOT NULL,
    UNIQUE (goal_id, version)
);
CREATE INDEX idx_roadmaps_goal ON roadmaps(goal_id);

CREATE TABLE concepts (
    id          TEXT PRIMARY KEY,
    slug        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE milestones (
    id          TEXT PRIMARY KEY,
    roadmap_id  TEXT NOT NULL REFERENCES roadmaps(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    phase       TEXT NOT NULL CHECK (phase IN ('foundational', 'intermediate', 'advanced')),
    position    INTEGER NOT NULL CHECK (position >= 1),
    UNIQUE (roadmap_id, position)
);
CREATE INDEX idx_milestones_roadmap ON milestones(roadmap_id);

-- Which concepts a milestone teaches, and in what order.
CREATE TABLE milestone_concepts (
    milestone_id TEXT NOT NULL REFERENCES milestones(id) ON DELETE CASCADE,
    concept_id   TEXT NOT NULL REFERENCES concepts(id) ON DELETE RESTRICT,
    position     INTEGER NOT NULL CHECK (position >= 1),
    PRIMARY KEY (milestone_id, concept_id),
    UNIQUE (milestone_id, position)
);
CREATE INDEX idx_milestone_concepts_concept ON milestone_concepts(concept_id);

-- Directed prerequisite graph. A cycle is rejected by the planner, which
-- refuses to serve a concept whose prerequisites can never be met.
CREATE TABLE concept_prerequisites (
    concept_id      TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    prerequisite_id TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    PRIMARY KEY (concept_id, prerequisite_id),
    CHECK (concept_id <> prerequisite_id)
);
CREATE INDEX idx_prerequisites_prereq ON concept_prerequisites(prerequisite_id);

CREATE TABLE practice_items (
    id          TEXT PRIMARY KEY,
    concept_id  TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    prompt      TEXT NOT NULL,
    answer      TEXT NOT NULL,
    difficulty  INTEGER NOT NULL CHECK (difficulty BETWEEN 1 AND 5),
    created_at  TEXT NOT NULL
);
CREATE INDEX idx_practice_items_concept ON practice_items(concept_id, difficulty);

CREATE TABLE study_sessions (
    id         TEXT PRIMARY KEY,
    learner_id TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    ended_at   TEXT
);
CREATE INDEX idx_study_sessions_learner ON study_sessions(learner_id, started_at);

CREATE TABLE turns (
    id         TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES study_sessions(id) ON DELETE CASCADE,
    role       TEXT NOT NULL CHECK (role IN ('learner', 'tutor')),
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_turns_session ON turns(session_id, created_at);

-- One row per answer. The concept is reached through practice_item_id, so it is
-- deliberately not duplicated here.
CREATE TABLE attempts (
    id               TEXT PRIMARY KEY,
    learner_id       TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    practice_item_id TEXT NOT NULL REFERENCES practice_items(id) ON DELETE RESTRICT,
    outcome          TEXT NOT NULL CHECK (outcome IN ('correct', 'partial', 'incorrect')),
    response_text    TEXT NOT NULL DEFAULT '',
    latency_ms       INTEGER NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    attempted_at     TEXT NOT NULL
);
CREATE INDEX idx_attempts_learner ON attempts(learner_id, attempted_at);
CREATE INDEX idx_attempts_item ON attempts(practice_item_id);

-- Current estimate per (learner, concept). Keyed by the pair because a learner
-- has exactly one estimate for a concept, whatever roadmap produced it.
CREATE TABLE mastery_states (
    learner_id     TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    concept_id     TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    score          REAL NOT NULL CHECK (score >= 0.0 AND score <= 1.0),
    evidence_count INTEGER NOT NULL DEFAULT 0 CHECK (evidence_count >= 0),
    last_attempt_at TEXT,
    updated_at     TEXT NOT NULL,
    PRIMARY KEY (learner_id, concept_id)
);
CREATE INDEX idx_mastery_concept ON mastery_states(concept_id);

CREATE TABLE review_cards (
    learner_id    TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    concept_id    TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    due_at        TEXT NOT NULL,
    interval_days REAL NOT NULL CHECK (interval_days >= 0),
    streak        INTEGER NOT NULL DEFAULT 0 CHECK (streak >= 0),
    lapses        INTEGER NOT NULL DEFAULT 0 CHECK (lapses >= 0),
    PRIMARY KEY (learner_id, concept_id)
);
CREATE INDEX idx_review_cards_due ON review_cards(learner_id, due_at);
CREATE INDEX idx_review_cards_concept ON review_cards(concept_id);
