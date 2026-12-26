-- SIA v2.1 — the teaching policy.
--
-- The loop learned what the learner knows. This migration adds the second thing
-- it learns: how to teach them. The rules from 001 still apply.
--
--   1NF  the approach is a row in teaching_approaches, referenced by id. No
--        column anywhere holds a list of approaches or a CSV of scores.
--   2NF  explanations is keyed by its own id; every other column depends on it.
--   3NF  the approach is not repeated on the attempt. An answer reaches the
--        approach that taught it by attempt -> practice_item -> explanation ->
--        approach, so "which approach works for this learner" is a join.
--
-- Scores are derived, not stored: an approach's mean comes from the attempts
-- whose items it produced. A stored running mean would be a second source of
-- truth for a fact the attempts already determine.

CREATE TABLE teaching_approaches (
    id          TEXT PRIMARY KEY,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT ''
);

-- One row per time a concept was taught. This is the record the policy reads.
CREATE TABLE explanations (
    id          TEXT PRIMARY KEY,
    learner_id  TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    concept_id  TEXT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    approach_id TEXT NOT NULL REFERENCES teaching_approaches(id) ON DELETE RESTRICT,
    depth       INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 5),
    rationale   TEXT NOT NULL DEFAULT '',
    body        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX idx_explanations_learner ON explanations(learner_id, concept_id);
CREATE INDEX idx_explanations_concept ON explanations(concept_id);
CREATE INDEX idx_explanations_approach ON explanations(approach_id);

-- The check question belongs to the explanation that produced it.
ALTER TABLE practice_items
    ADD COLUMN explanation_id TEXT REFERENCES explanations(id) ON DELETE SET NULL;
CREATE INDEX idx_practice_items_explanation ON practice_items(explanation_id);

-- Attempts gain the judgement: the grade, who produced it, and what the learner
-- was told. Rebuilt rather than altered so the CHECK constraints stay real.
CREATE TABLE attempts_new (
    id               TEXT PRIMARY KEY,
    learner_id       TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
    practice_item_id TEXT NOT NULL REFERENCES practice_items(id) ON DELETE RESTRICT,
    outcome          TEXT NOT NULL CHECK (outcome IN ('correct', 'partial', 'incorrect')),
    response_text    TEXT NOT NULL DEFAULT '',
    latency_ms       INTEGER NOT NULL DEFAULT 0 CHECK (latency_ms >= 0),
    attempted_at     TEXT NOT NULL,
    grade            REAL CHECK (grade IS NULL OR (grade >= 0.0 AND grade <= 1.0)),
    graded_by        TEXT NOT NULL DEFAULT 'self'
                     CHECK (graded_by IN ('model', 'scripted', 'self')),
    feedback         TEXT NOT NULL DEFAULT ''
);
INSERT INTO attempts_new (
    id, learner_id, practice_item_id, outcome, response_text, latency_ms,
    attempted_at, grade, graded_by, feedback
)
SELECT id, learner_id, practice_item_id, outcome, response_text, latency_ms,
       attempted_at, NULL, 'self', ''
FROM attempts;
DROP TABLE attempts;
ALTER TABLE attempts_new RENAME TO attempts;
CREATE INDEX idx_attempts_learner ON attempts(learner_id, attempted_at);
CREATE INDEX idx_attempts_item ON attempts(practice_item_id);
