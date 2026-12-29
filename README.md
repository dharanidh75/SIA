# SIA — a learning loop that reacts to what you can actually do

SIA keeps a per-concept estimate of what a learner knows, schedules reviews from
it, and picks the next thing to teach because of it. Then it watches how you
answer and changes *how* it teaches you.

Two things are learned, and they are separate:

| | decides | evidence | stored in |
|---|---|---|---|
| **mastery** | *what* to teach next | your answer, weighted by item difficulty | `mastery_states`, `review_cards` |
| **teaching policy** | *how* to teach it | how you scored on the questions each approach wrote | `explanations`, `attempts` |

**This is the `dev` branch.** `main` still holds v1 (the LangGraph tutor in
`backend/`, and the React app as it was). Nothing in `main` was touched.

- The problem this build answers, and how success is measured: [PROBLEM_STATEMENT.md](PROBLEM_STATEMENT.md)
- Offline checks: `python -m pytest` and `cd frontend && node --test tests/*.mjs`
- [Milestones and verification](ROADMAP.md) · [Engineering rules](ENGINEERING_RULES.md)
- Python 3.10+, FastAPI, SQLAlchemy 2, Alembic, SQLite or PostgreSQL, React 19

---

## 1. What was wrong with v1

v1 (`backend/`, still on `main`) is a real LangGraph app: an orchestrator routes
a message to a researcher agent that builds a roadmap, a tutor agent that
teaches, or a developer agent that generates demo code. It looks complete and it
is not, in one specific way: **nothing it does depends on what the learner did.**

| v1 | v2 |
|---|---|
| No attempts table — answers are never stored | `attempts` row per answer, with the grade, who graded it and the feedback |
| `milestones.completed` boolean | per-concept `mastery_states` estimate, 0.00–1.00, with evidence count |
| Roadmap fixed at generation | planner reorders from evidence on every request |
| No review scheduling | `review_cards` with mastery-driven intervals |
| Session state in a module-level dict (`_session_states`), "replace with Redis" | every fact in the database; a second process sees the same state |
| `milestones.news_tags` and `current_tech_stack` as comma-separated strings (1NF break) | `concepts` + `milestone_concepts` junction table |
| `on delete cascade` declared but SQLite foreign keys never enabled | `PRAGMA foreign_keys = ON` on every connection, tested |
| No tests, no migrations, no README, committed `.db` file | Automated tests, forward migrations, this README |

## 2. How the loop works

```
        goal
         │
         ▼
   roadmap ──► milestones ──► concepts ──► a question the tutor writes
         ▲                                          │
         │                                          ▼
   next decision ◄── review cards ◄── mastery ◄── a graded answer
                                          ▲            │
                                          │            ▼
                              teaching policy ◄── which approach taught it
```

Four rules, all deterministic where they can be, all in `sia/services/`:

**1. Mastery** (`mastery.py`). An evidence-weighted moving average. Learning rate
`max(0.08, 1/(n+2))` before difficulty weighting, where `n` is the number of prior attempts. The step is multiplied by item difficulty. Clamped to `[0, 1]`, rounded to
4 decimals so the value returned is the value stored.

**2. Scheduling** (`scheduling.py`). Interval `= 1 day × 2^(4 × mastery)`, capped
at 60 days. A wrong answer collapses it to one day regardless of mastery.

**3. Selection** (`planner.py`). In order: `due_review` (lowest mastery first),
`frontier` (weakest concept whose prerequisites are met, started concepts first),
`maintenance` (weakest overall). Every decision carries a `reason` and the
mastery behind it.

**4. Teaching policy** (`teaching.py`). The new half. Six teaching approaches:
definition, worked example, analogy, code, counter-example, question chain. Each
carries a smoothed mean of the grades of answers to the questions it wrote:
`(total + 0.5 × 2) / (n + 2)`. Untried approaches sit at 0.50; one bad answer
drags an approach to 0.40, one good one lifts it to 0.67. The highest wins, ties
go to the approach with fewer attempts, which is what makes it explore. Depth
(1–5) follows the mastery band.

So a learner who misses a definition gets a worked example next time, and one
who keeps missing worked examples gets the analogy or the code. That is the
whole claim, and it is visible in the sidebar.

## M1 workspace contract

Chat streams one final metadata event. A demo turn includes a validated `study-card.v1` payload with plain text example, question and answer. The client renders only registered types as React elements. The legacy demo endpoints also return escaped HTML with a native answer disclosure. The browser never evaluates generated scripts. A full component planner and interactive simulations are future milestones.

Production builds default to the same API origin. Set `VITE_API_BASE` before building for separate hosts. Hosted sessions belong to verified Supabase accounts. Local mode is an unauthenticated, single-user SQLite demo. Never expose it through a proxy or point it at a hosted database copy.

### Hosted accounts and storage

1. Configure `SUPABASE_URL` with the HTTPS project origin and `SUPABASE_PUBLISHABLE_KEY` with its public `sb_publishable_` key. Provision email/password accounts in Supabase. The browser uses only the public configuration and keeps access tokens in memory. Sign out clears the tab. Reload or expiry requires sign-in again. A saved study ID is scoped to the account and checked on every use.
2. Set server-only `DATABASE_URL` to a direct `postgresql://` connection with verified TLS. Use a dedicated database owner for `python -m sia --migrate-only`. This runs Alembic and seeds the catalog. For an import follow the steps below **before seeding**.
3. Keep schema `sia` private and outside the Data API. Use a separate runtime role with schema USAGE and only the required table SELECT, INSERT and UPDATE permissions. PostgreSQL runtime startup skips DDL and seeding. Leave `SIA_AUTH_MODE` unset and run `python -m sia`. Serve over HTTPS. Limit request sizes and unauthenticated traffic upstream. The app limits verified accounts to 120 requests per minute per worker.
4. Send a bearer token on study and health requests. For either answer endpoint send a unique `Idempotency-Key` per answer and reuse it on retry. A changed payload with the same key returns 409. Without a key each submission counts separately. Treat stored receipts as private learner data.

### Import a legacy SQLite database

Stop writes and make a consistent backup. Work on a separate snapshot. Upgrade the snapshot using `python -m sia --migrate-only` with its SQLite URL. Set `SIA_SNAPSHOT_URL` to that URL and `DATABASE_URL` to the empty PostgreSQL destination. Run `python -m sia.db.transfer`. The importer preserves IDs, copies in batches in one transaction and refuses a populated destination. Run the normal migration and seed command after import.

Before first login, a trusted operator must independently verify each previous learner and insert their Supabase user UUID and existing learner ID into `sia.accounts(subject, learner_id)` in a transaction. Never infer ownership from a handle. Unlinked records stay inaccessible. Check session, attempt and mastery counts before switching. On failure keep writes stopped and return to the backup. Reconcile any newer writes before reverting after cutover. There is no destructive downgrade.

## 3. Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cd frontend && npm ci && npm run build && cd ..   # builds the UI into frontend/dist

export SIA_AUTH_MODE=local         # loopback demo only
python -m sia                      # migrate, seed, serve app + API on http://127.0.0.1:8000
# or, without the UI:
uvicorn sia.asgi:app --reload
```

`python -m sia` serves the built React app at `/` and the API beside it, so the
whole thing is one process and one port. For frontend work, `npm run dev` in
`frontend/` runs Vite on :5173 against the same backend (CORS is open to it).

**With a model.** Set `GROQ_API_KEY` and the tutor, the grader and the roadmap
planner all switch to the model; `/health` reports `tutor: groq, grader: model`.
Nothing else changes. Without a key the scripted adapters run the same loop with
the same tables, so the whole system is testable offline:

| | with `GROQ_API_KEY` | without |
|---|---|---|
| explanation | written by the model, streamed token by token | the concept record in the shape of the chosen approach, and says so |
| check question | written by the model for that lesson | written from the concept record in the shape of the approach |
| grading | the model reads the answer and scores it | word overlap with the reference answer (first five letters count as a match) |
| roadmap | the model drafts it | keywords matched against the catalog |

`GROQ_MODEL` overrides the model (default `openai/gpt-oss-120b`; Groq retires
models, so check `GET /v1/models` if a call starts falling back). The key is
read from the environment only — never from a file in this repo.

## 4. Walking the loop

```bash
python scripts/demo_loop.py
```

```
learner 99eb438c-...
roadmap v1: 9 concepts in 3 milestones

[01] HTTP fundamentals was chosen because it is the weakest concept whose prerequisites
     are met (mastery 0.00, 0 attempts so far).
     Q (difficulty 1): In one or two sentences, define HTTP fundamentals ...
     -> mastery 0.400 (developing), next review in 3.0 days
...
```

## 5. The app

`frontend/` is v1's React app, kept as it was and wired to this backend. What the
browser does now:

- **Goal → roadmap.** The first substantive message becomes the goal, drafts a
  roadmap and confirms it, and the tutor teaches the first concept straight away.
- **Teach, then check.** Every teaching turn streams the lesson and ends with the
  question the tutor wrote for it. The answer bar names the approach and depth:
  *Worked example · depth 2/5*.
- **Answer in your own words.** The box under the question posts the text to
  `POST /attempt`, the grader scores it, mastery moves off that score, and the
  feedback says what was missing. *Got it / Partly / Missed it* are still there
  as a manual override.
- **The policy panel.** The sidebar lists all six approaches with the learner's
  record for each and says why the current one was chosen.
- **Day / milestone.** "Mark Done" asks the loop whether the milestone's concepts
  are all at or above 0.80 and says which are not.
- **AI class and News.** A one-card demo of the concept in focus, and Hacker News
  headlines matching the concepts in the active milestone.

Three things the old app asked for that this backend does not have, and what they
map to now:

| v1 asked for | Now |
|---|---|
| `current_tech_stack` (a CSV column) | the goal statement |
| `current_day` / `day_completed` | the position of the active milestone, and whether every concept in it is mastered |
| `milestones.completed` boolean | derived from mastery: every concept in the milestone at or above 0.80 |

## 6. API

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | version, which tutor, grader and planner are live, seed counts |
| POST | `/api/learners` | create a learner (409 on a duplicate handle) |
| GET | `/api/learners/{id}` | learner with goal and attempt counts |
| POST | `/api/learners/{id}/goals` | create a goal and draft a roadmap for it |
| POST | `/api/roadmaps/{id}/confirm` | promote a draft roadmap; retires any older active one |
| GET | `/api/roadmaps/{id}` | roadmap with milestones, concepts and current mastery |
| GET | `/api/learners/{id}/next` | next concept, the question written for it, and why |
| POST | `/api/learners/{id}/attempts` | record an answer; `response` is graded, `outcome` overrides |
| GET | `/api/learners/{id}/progress` | mastery per concept, due count, weakest three, next item |
| GET | `/api/learners/{id}/teaching` | every approach with its record, the chosen one, and why |
| GET | `/api/concepts/{slug}/lesson` | a lesson in the chosen shape; pass `learner_id` to record it |
| POST | `/api/learners/{id}/sessions` | start a study session |
| POST/GET | `/api/sessions/{id}/turns` | persist and read conversation turns |

The browser app uses these instead. They are the v1 shapes, served from the same loop:

| Method | Path | What it does |
|---|---|---|
| POST | `/session/init` | resume a browser session, or open one for a handle |
| POST | `/chat/stream` | SSE: `data: <token>` as the tutor writes, then one `data: [META]` packet |
| GET | `/roadmap/{session}` | the sidebar: milestones, concepts, mastery, and the teaching policy |
| POST | `/attempt` | grade a written answer (or override); returns grade, feedback, mastery, next item |
| POST | `/day/complete` | is this milestone done? says which concepts are short |
| POST | `/roadmap/advance` | move on, only when the loop agrees the milestone is complete |
| GET | `/news/{session}` | headlines for the concepts in the active milestone |
| GET | `/demo/{session}` | a runnable demo page for the concept in focus |
| POST | `/demo/generate` | the same, for a named concept |

```bash
curl -s -X POST localhost:8000/session/init -H 'content-type: application/json' \
  -d '{"user_name":"dharani"}' | jq .session_id
```

## 7. Architecture: MVC, and where the logic lives

```
sia/
├── models/         # M — the domain and its persistence
│   ├── entities.py      behaviour on the object that owns the data
│   ├── value_objects.py enums, bands, grade thresholds, ids, the clock
│   ├── orm.py           one class per table, no logic
│   └── repositories.py  request-scoped unit of work across the domain repositories
├── views/          # V — what a client sees
│   ├── schemas.py       inbound request contracts
│   └── presenters.py    outbound contracts and the functions that build them
├── controllers/    # C — HTTP edges, thin
│   ├── app.py           app factory and wiring
│   ├── deps.py          one transaction per request, commit or roll back
│   ├── *_controller.py  learners, roadmaps, practice, progress, tutor
│   └── ui_controller.py the paths the React app calls, including the token stream
├── services/       # application policies and external service adapters
│   ├── mastery.py       the mastery model
│   ├── scheduling.py    review intervals
│   ├── planner.py       next-concept selection
│   ├── teaching.py      the teaching policy: which approach, how deep, why
│   ├── tutoring.py      choose → stream → question → grade, in that order
│   ├── application.py   record_attempt, draft roadmap
│   ├── ports.py         TutorPort, GraderPort, RoadmapPlannerPort, DemoPort
│   ├── llm.py           adapter factories and compatible imports
│   ├── prompts.py       versioned instructions for all four model tasks
│   ├── provider_outputs.py  strict question, grade, plan and study card schemas
│   ├── news.py          Hacker News, or an offline adapter that says so
│   ├── companion.py     the browser app's use cases, composed from the above
│   └── orchestrator.py  intent routing; LangGraph optional
└── db/
    ├── migrations/001_init.sql, 002_teaching_policy.sql
    ├── migrate.py                forward-only runner, records applied versions
    └── seed.py                   the 9-concept curriculum and the 6 approaches
```

The controllers do not contain business rules. `record_attempt` — write the
attempt, fold it into mastery, reschedule the card, choose what is next — is one
method in `services/application.py`, callable without HTTP.

**Streaming is a real stream.** `/chat/stream` forwards the tutor's tokens as
they arrive, then calls `finish()` to store the explanation, write the check
question for it, and emit `[META]`. Nothing is written if the client disconnects
mid-sentence, so a half-taught concept is never recorded.

## 8. Data model and normalisation

The rules are in the header of each migration; the short version:

- **1NF** — no column holds a list. A milestone's concepts live in
  `milestone_concepts`, a concept's prerequisites in `concept_prerequisites`.
- **2NF** — every non-key column depends on the whole key. The junction tables
  carry `position` only because order within a milestone is a fact about the pair.
- **3NF** — no transitive dependencies. `attempts` deliberately has **no**
  `concept_id` (it is determined by `practice_item_id`) and **no** approach: an
  answer reaches the approach that taught it by
  `attempt → practice_item → explanation → approach`, so "which approach works
  for this learner" is a join, not a duplicated column.
- **Derived, not stored** — an approach's mean score comes from the attempts its
  questions produced. A stored running mean would be a second source of truth.
- **Integrity** — `PRAGMA foreign_keys = ON` per connection; an index on every
  foreign key; `CHECK` on every enum-like column (`outcome`, `graded_by`,
  `difficulty 1..5`, `depth 1..5`, `grade 0..1`); `UNIQUE` on
  `learners.handle`, `concepts.slug`, `teaching_approaches.code`.
- **History is append-only where it matters** — attempts are never updated,
  roadmaps are versioned, and every explanation keeps the text that was shown.

The two tables the teaching policy adds:

- `teaching_approaches` — the taxonomy: code, name, and the instruction the tutor
  is given when that approach is chosen.
- `explanations` — one row per time a concept was taught: learner, concept,
  approach, depth, the rationale for the choice, and the text that was shown.
  `practice_items.explanation_id` points at it, which is how an answer scores the
  choice rather than only the concept.

## 9. Tests

```bash
pytest        # offline tests with synthetic data
```

| File | What it pins down |
|---|---|
| `test_mastery.py` | bounds, learning-rate decay, difficulty weighting, guard rails |
| `test_scheduling.py` | interval growth, collapse on failure, the cap, streak/lapse bookkeeping |
| `test_planner.py` | prerequisite gating, due-before-frontier, determinism, a concept with no question yet |
| `test_teaching_policy.py` | exploration, abandoning an approach that fails, depth from band, the smoothing arithmetic, phase scoping |
| `test_grading.py` | grade thresholds, the scripted grader, graded answers moving mastery, the override, 422 when there is neither |
| `test_teaching_loop.py` | the approach is recorded, the question belongs to the explanation, the grade scores the approach, bad feedback switches it, good feedback keeps it, the stream arrives in pieces and is stored whole |
| `test_schema.py` | every table has a PK, every FK indexed, no multi-value columns, FKs enforced, cascade cascades, CHECKs reject bad enums, ORM and DDL agree |
| `test_repositories.py` | round trips, uniqueness, the prerequisite graph, roadmap hydration |
| `test_api.py` | the whole HTTP surface, including 404/409/422 paths |
| `test_loop.py` | mastery rises, the interval lengthens, the planner moves on, a wrong answer pulls the card back |
| `test_persistence.py` | a second app on the same file, with no shared memory, makes the same decision |
| `test_orchestrator.py` | intent routing is deterministic and LangGraph is optional |
| `test_ui_api.py` | the browser's paths: session, SSE reply, an answer moving mastery, a milestone completing, demo and offline news |

## 10. Decisions worth arguing with

- **No question bank.** Seeding questions puts the content in the database and
  takes it away from the tutor. Every question is written for one learner at one
  moment, and stored against the explanation that produced it. The cost is that
  the first question for a concept costs a model call.
- **Grading is the default; the buttons are the override.** An answer typed into
  the box is graded, and the outcome the mastery model consumes is derived from
  the grade (≥0.75 correct, ≥0.40 partial, else incorrect). Pressing *Got it*
  records `graded_by: self`, which is honest about who decided.
- **The scripted grader is lexical and says so.** It matches content words by
  their first five letters and reports which reference ideas are missing. It
  cannot tell a right answer in unexpected words from a wrong one; that is the
  gap a model adapter closes, and the README says so rather than pretending the
  offline path is equivalent.
- **The policy is a pure function.** `TeachingPolicy.choose(totals, band)` has no
  I/O, so the adaptation is unit-tested rather than demonstrated. What the tests
  cannot prove is that these six approaches are the right taxonomy.
- **Adaptivity that needs a model to demonstrate is adaptivity you cannot test.**
  Explaining, questioning and grading are the model-shaped jobs; everything that
  decides is deterministic Python.
## 11. Not built

No per-concept teaching
policy: the record is scoped by curriculum phase, then by the learner's whole
history, not by concept. No spaced-repetition tuning against real learners: the
constants are stated choices, not fitted parameters. No guarantee that a model's
question is a good question: it is graded for relevance only by the learner's
answer to it.
