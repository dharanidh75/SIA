# SIA — a learning loop that reacts to what you can actually do

SIA keeps a per-concept estimate of what a learner knows, schedules reviews from it, and picks the next thing to practise because of it. The estimate is the product; the tutor is a narrator.

**This is the `dev` branch.** `main` still holds v1 (the LangGraph tutor in `backend/`, and the React app as it was). Nothing in `main` was touched.

- The problem this build answers, and how success is measured: [PROBLEM_STATEMENT.md](PROBLEM_STATEMENT.md)
- 71 tests, no network and no API key required: `pytest`
- Python 3.10+, FastAPI, SQLAlchemy 2, SQLite

---

## 1. What was wrong with v1

v1 (`backend/`, still on `main`) is a real LangGraph app: an orchestrator routes a message to a researcher agent that builds a roadmap, a tutor agent that teaches, or a developer agent that generates demo code. It looks complete and it is not, in one specific way: **nothing it does depends on what the learner did.**

| v1 | v2 |
|---|---|
| No attempts table — answers are never stored | `attempts` row per answer, with outcome, response and latency |
| `milestones.completed` boolean | per-concept `mastery_states` estimate, 0.00–1.00, with evidence count |
| Roadmap fixed at generation | planner reorders from evidence on every request |
| No review scheduling | `review_cards` with mastery-driven intervals |
| Session state in a module-level dict (`_session_states`), "replace with Redis" | every fact in the database; a second process sees the same state |
| `milestones.news_tags` and `current_tech_stack` as comma-separated strings (1NF break) | `concepts` + `milestone_concepts` junction table |
| `on delete cascade` declared but SQLite foreign keys never enabled | `PRAGMA foreign_keys = ON` on every connection, tested |
| No tests, no migrations, no README, committed `.db` file | 71 tests, forward migrations, this README |

## 2. How the loop works

```
        goal
         │
         ▼
   roadmap ──► milestones ──► concepts ──► practice items
         ▲                                     │
         │                                     ▼
   next decision  ◄── review cards ◄── mastery state ◄── attempt
```

Three rules, all deterministic, all in `sia/services/`:

**1. Mastery** (`mastery.py`). An evidence-weighted moving average. Learning rate `1/(n+2)`, so the first answer moves the estimate by 0.50 and the twentieth by 0.045. The step is multiplied by item difficulty: a correct answer on a difficulty-5 item moves the estimate 1.5× as far as a difficulty-3 item, and missing an easy item costs more than missing a hard one. Clamped to `[0, 1]`, rounded to 4 decimals so the value returned is the value stored.

**2. Scheduling** (`scheduling.py`). Interval `= 1 day × 2^(4 × mastery)`, capped at 60 days:

| mastery | 0.00 | 0.25 | 0.50 | 0.75 | 1.00 |
|---|---|---|---|---|---|
| next review | 1 day | 2 days | 4 days | 8 days | 16 days |

A wrong answer collapses the interval to one day regardless of mastery. Recall failure is the strongest signal available, so it wins.

**3. Selection** (`planner.py`). In order:

1. `due_review` — a card whose due date has passed, lowest mastery first.
2. `frontier` — the weakest concept whose prerequisites are all ≥ 0.60. Concepts already begun come before untouched ones, so a learner finishes a topic instead of being spread across nine.
3. `maintenance` — the weakest concept overall, when nothing is due and nothing is on the frontier.

Every decision returns a `reason` and an `explanation` string, so the learner can see why that card was served.

Ties break on concept slug, then item id. Same inputs, same decision, every time — which is why the policy can be tested.

## 3. Quickstart

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cd frontend && npm ci && npm run build && cd ..   # builds the UI into frontend/dist

python -m sia                      # migrate, seed, serve app + API on http://127.0.0.1:8000
# or, without the UI:
uvicorn sia.asgi:app --reload
```

`python -m sia` serves the built React app at `/` and the API beside it, so the whole
thing is one process and one port. For frontend work, `npm run dev` in `frontend/`
runs Vite on :5173 against the same backend (CORS is open to it), and
`VITE_API_BASE` overrides the API host if you move it.

No API key is needed. With `GROQ_API_KEY` set, `/health` reports `tutor: groq` and lessons are written by the model; without it, the scripted tutor renders the concept record and the loop is identical either way.

## 4. Walking the loop

```bash
python scripts/demo_loop.py
```

```
learner 99eb438c-...
roadmap v1: 9 concepts in 3 milestones

[01] HTTP fundamentals was chosen because it is the weakest concept whose prerequisites
     are met (mastery 0.00, 0 attempts so far).
     Q (difficulty 1): Which status code means the request was understood but the input was invalid?
     -> mastery 0.400 (developing), next review in 3.0 days
...
[07] HTTP fundamentals ... (mastery 0.80, 6 attempts so far)
     -> mastery 0.820 (mastered), next review in 9.7 days
[08] Python core was chosen ... (mastery 0.00, 0 attempts so far).
```

By step 8 the first concept is mastered and the planner has moved on by itself. That is the whole claim of the project, visible in ten lines of output.

## 5. The app

`frontend/` is v1's React app, kept as it was and wired to this backend. The loop
is the point, so the UI shows it: every milestone lists its concepts with the
current mastery, and the chat asks how an answer went and records it.

What the browser does now:

- **Goal → roadmap.** The first substantive message becomes the goal, drafts a
  roadmap and confirms it. The sidebar fills in from `/roadmap/{session}`.
- **Practice.** Each turn serves the item the planner chose and says why it chose
  it. Three buttons under the box record the answer: *Got it*, *Partly*, *Missed
  it*. That posts an attempt, which moves mastery, reschedules the card and
  serves the next item, so the sidebar bars move as you answer.
- **Day / milestone.** "Mark Done" asks the loop whether the milestone's concepts
  are all at or above 0.80 and says which are not. "Next Milestone" only advances
  when the loop agrees, and then it moves by itself.
- **AI class.** Asking for a demo ("show me an example of this") renders a
  one-card demo of the concept you are on: the question, and the answer behind a
  button. Scripted by default; with `GROQ_API_KEY` the model writes the page.
- **News.** Headlines from Hacker News matching the concepts in the milestone you
  are on, tagged per concept and linked. `SIA_NEWS_BACKEND=none` turns it off.

Three things the old app asked for that this backend does not have, and what they
map to now:

| v1 asked for | Now |
|---|---|
| `current_tech_stack` (a CSV column) | the goal statement |
| `current_day` / `day_completed` | the position of the active milestone, and whether every concept in it is mastered |
| `milestones.completed` boolean | derived from mastery: every concept in the milestone at or above 0.80 |

The one path the UI has that v1 did not is `POST /attempt`. v1 had no way for a
learner to say how an answer went, because nothing depended on the answer.

## 6. API

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | version, which tutor and planner are live, seed counts |
| POST | `/api/learners` | create a learner (409 on a duplicate handle) |
| GET | `/api/learners/{id}` | learner with goal and attempt counts |
| POST | `/api/learners/{id}/goals` | create a goal and draft a roadmap for it |
| POST | `/api/roadmaps/{id}/confirm` | promote a draft roadmap; retires any older active one |
| GET | `/api/roadmaps/{id}` | roadmap with milestones, concepts and current mastery |
| GET | `/api/learners/{id}/next` | next practice item + reason (409 until a roadmap is confirmed) |
| POST | `/api/learners/{id}/attempts` | record an answer; returns new mastery, interval, next item |
| GET | `/api/learners/{id}/progress` | mastery per concept, due count, weakest three, next item |
| POST | `/api/learners/{id}/sessions` | start a study session |
| POST/GET | `/api/sessions/{id}/turns` | persist and read conversation turns |
| GET | `/api/concepts/{slug}/lesson` | lesson from the configured tutor, pitched at the learner's band |

The browser app uses these instead. They are the v1 shapes, served from the same loop:

| Method | Path | What it does |
|---|---|---|
| POST | `/session/init` | resume a browser session, or open one for a handle |
| POST | `/chat/stream` | SSE reply: `data: <token>` events, then one `data: [META]` packet |
| GET | `/roadmap/{session}` | the sidebar: milestones, their concepts, mastery per concept |
| POST | `/attempt` | record how an answer went; returns mastery, interval and the next item |
| POST | `/day/complete` | is this milestone done? says which concepts are short |
| POST | `/roadmap/advance` | move on, only when the loop agrees the milestone is complete |
| GET | `/news/{session}` | headlines for the concepts in the active milestone |
| GET | `/demo/{session}` | a runnable demo page for the concept in focus |
| POST | `/demo/generate` | the same, for a named concept |

```bash
curl -s -X POST localhost:8000/api/learners -H 'content-type: application/json' \
  -d '{"handle":"dharani"}'
```

## 7. Architecture: MVC, and where the logic lives

```
sia/
├── models/         # M — the domain and its persistence
│   ├── entities.py      entities that own their behaviour (MasteryState.apply, ReviewCard.reschedule)
│   ├── value_objects.py enums, bands, ids, the clock
│   ├── orm.py           one class per table, no logic
│   └── repositories.py  the only place that runs SQL
├── views/          # V — what a client sees
│   ├── schemas.py       inbound request contracts (pydantic, validated at the edge)
│   └── presenters.py    outbound contracts and the functions that build them
├── controllers/    # C — HTTP edges, thin
│   ├── app.py           app factory and wiring
│   ├── deps.py          one transaction per request, commit or roll back
│   ├── *_controller.py  learners, roadmaps, practice, progress, tutor
│   └── ui_controller.py the paths the React app calls (session, chat, roadmap, attempt)
├── services/       # the policy, free of HTTP and SQL
│   ├── mastery.py       the mastery model
│   ├── scheduling.py    review intervals
│   ├── planner.py       next-item selection
│   ├── application.py   use cases: record_attempt, draft roadmap
│   ├── ports.py         TutorPort, RoadmapPlannerPort
│   ├── llm.py           scripted and Groq adapters for lessons, roadmaps and demos
│   ├── news.py          Hacker News headlines, or an offline adapter that says so
│   ├── companion.py     the browser app's use cases, composed from the services above
│   └── orchestrator.py  intent routing; LangGraph optional
└── db/
    ├── migrations/001_init.sql   the schema, commented with the normalisation rules
    ├── migrate.py                forward-only runner, records applied versions
    └── seed.py                   9 concepts, 26 practice items
```

`frontend/` sits beside the package: React 19 and Vite, v1's components and CSS,
with the answer buttons, the mastery bars and the news links added. It is a
client of the API, not a second source of truth: it holds no state the database
does not.

The controllers do not contain business rules. `record_attempt` — write the attempt, fold it into mastery, reschedule the card, choose the next item — is one method in `services/application.py`, callable without HTTP.

**OOP, concretely:** `MasteryState.apply()` and `ReviewCard.reschedule()` are behaviour on the object that owns the data, not free functions reaching into a dict. The mastery model and the scheduler are protocols, so a different model can be swapped in without touching the entities. The LLM sits behind two ports with a deterministic adapter, which is what lets the whole system be tested offline.

## 8. Data model and normalisation

13 tables. The rules are in the header of `sia/db/migrations/001_init.sql`; the short version:

- **1NF** — no column holds a list. A milestone's concepts live in `milestone_concepts`, a concept's prerequisites in `concept_prerequisites`. v1's `news_tags` CSV column is gone; "which milestones mention X" is a join, not a `LIKE`.
- **2NF** — every non-key column depends on the whole key. The junction tables carry `position` only because order within a milestone is a fact about the pair.
- **3NF** — no transitive dependencies. `attempts` deliberately has **no** `concept_id`: it is determined by `practice_item_id`, and a test asserts the column stays out. Mastery is keyed by `(learner_id, concept_id)`, not by milestone, so a concept known from one roadmap counts everywhere.
- **Integrity** — `PRAGMA foreign_keys = ON` per connection; an index on every foreign key; `CHECK` constraints on every enum-like column (`status`, `phase`, `outcome`, `difficulty 1..5`, `score 0..1`); `UNIQUE` on `learners.handle`, `concepts.slug`, `(roadmap_id, position)`, `(goal_id, version)`.
- **History is append-only where it matters** — attempts are never updated, roadmaps are versioned (`version` + `UNIQUE(goal_id, version)`), so regenerating a plan does not erase what the learner was working through.

## 9. Tests

```bash
pytest        # 83 passed in ~5s, no network, no API key
```

| File | What it pins down |
|---|---|
| `test_mastery.py` | bounds, learning-rate decay, difficulty weighting, guard rails |
| `test_scheduling.py` | interval growth, collapse on failure, the cap, streak/lapse bookkeeping |
| `test_planner.py` | prerequisite gating, due-before-frontier, determinism, item choice |
| `test_schema.py` | every table has a PK, every FK indexed, no multi-value columns, FKs enforced, cascade actually cascades, CHECKs reject bad enums, ORM and DDL agree |
| `test_repositories.py` | round trips, uniqueness, the prerequisite graph, roadmap hydration |
| `test_api.py` | the whole HTTP surface, including 404/409/422 paths |
| `test_loop.py` | the loop closes: mastery rises, interval lengthens, the planner moves on, a wrong answer pulls the card back |
| `test_persistence.py` | a second app on the same file, with no shared memory, makes the same decision |
| `test_orchestrator.py` | intent routing is deterministic and LangGraph is optional |
| `test_ui_api.py` | the browser's paths: session, SSE reply, an answer moving mastery, a milestone completing, demo and offline news |

## 10. Decisions worth arguing with

- **No LLM in the loop.** Adaptivity that needs a model to demonstrate is adaptivity you cannot test. Explaining and roadmap drafting are the only model-shaped jobs, and both degrade to a deterministic adapter.
- **A scripted planner drafts the first roadmap.** `ScriptedRoadmapPlanner` groups the catalog by phase and, if a goal statement matches fewer than three concepts, uses the whole catalog rather than returning a one-concept plan. With a key, `GroqRoadmapPlanner` asks the model and falls back to the scripted result if the answer is unusable.
- **LangGraph is optional.** v1 routed with LangGraph tool calling; v2 keeps the seam (`sia/services/orchestrator.py`) but the default route is a rule set, because a routing decision that changes between runs cannot be asserted in a test.
- **Outcomes are supplied, not inferred.** The caller says `correct` / `partial` / `incorrect`. Grading free text is not implemented, and pretending otherwise would be the kind of stub this rewrite exists to remove. That is why the UI asks with three buttons instead of guessing from what was typed.
- **The browser layer is a layer, not a second app.** `services/companion.py` composes the same services the REST API uses. The session is a row in `study_sessions`, turns are rows in `turns`, and nothing is cached in a module-level dict. v1's `_session_states` is gone for good.
- **News is the only part that needs the network**, so it sits behind a port with an offline adapter that returns no headlines and says why, rather than inventing them.
- **SQLite, and only SQLite.** Migrations are a small forward-only runner over `.sql` files, honest about not supporting other engines. A Postgres move would replace `migrate.py`, not the schema.

## 11. Not built

No authentication (a learner id is a bearer identity). No token-level streaming: the SSE stream carries a reply that was computed whole, word by word, for the typing effect. No automatic grading of free text. No spaced-repetition tuning against real learners: the constants above are stated choices, not fitted parameters, and the problem statement says so.
