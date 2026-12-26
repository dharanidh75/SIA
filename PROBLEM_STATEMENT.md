# SIA — Problem statement

## 1. The problem

A learner can finish a course and still fail the interview question about it three weeks later. The gap is not content: there is more Python, SQL and ML material online than anyone can read. The gap is that **nothing keeps track of what the learner can still do**, so every study plan is built on memory rather than evidence.

Concretely, for the person this build is aimed at — a third-year B.Tech student in India preparing for campus placements, studying 8-12 hours a day across DSA, core CS and AI — the loop breaks in four places:

1. **The plan is written once and never revised.** A 30-day roadmap is generated on day one. If the learner is ahead on day 4 or behind on day 12, the plan does not know.
2. **Progress is measured in days, not retention.** "Day 12 of 30 done" says how much time was spent. It says nothing about whether the learner can still derive the thing they studied on day 3.
3. **Every session starts from zero context.** A chat tutor answers the question asked and forgets it. Ask about the same topic a week later and it explains it from the top, because it has no model of the learner.
4. **The learner cannot see the system's reasoning.** When a tool says "here is your next topic", there is no way to check why that topic and not another one. That makes the tool impossible to trust or to debug.

Spaced-repetition tools solve part of this: they schedule reviews from recall evidence. Curriculum tools solve another part: they order material by prerequisites. Almost nothing joins the two — recall evidence per concept, on a curriculum with prerequisites, choosing what to study next.

## 2. Who has this problem

**Primary:** a pre-final-year CS/IT student with a placement season 6-18 months away, self-studying beyond the syllabus, who can build things but cannot prove recall under interview conditions.

**The sharp version:** the same person two weeks after finishing a topic. They have no record of what they answered, no schedule telling them what is decaying, and no way to find out except by failing an interview.

## 3. What exists today, and why it fails

| Approach | What it does | Where it stops |
|---|---|---|
| LLM chat tutor | Explains anything on demand | No memory of the learner; no notion of what was mastered; re-explains from scratch |
| Roadmap generators | Produce a plan once from a goal | Static after generation; no feedback from performance |
| Note apps / checklists | Track "done" | Track activity, not recall |
| Flashcard SRS (Anki and friends) | Schedule reviews from recall | No prerequisites, no curriculum; cards are hand-made and disconnected from a goal |
| Course platforms | Sequence content, quiz at the end | Quiz scores are per-course, not per-concept; no cross-course model of the learner |

**SIA v1 (this repository, `backend/`)** has the right skeleton and none of the loop. It is a LangGraph orchestrator that routes a message to a researcher agent (builds a roadmap), a tutor agent (teaches, renders lesson cards) or a developer agent (generates demo code), over a SQLAlchemy schema of `users`, `roadmaps`, `milestones` and `user_sessions`. What it does not have, read from the code:

- **No record of what the learner did.** There is no attempts table. Nothing is stored when a learner answers something.
- **No mastery model.** `milestones.completed` is a boolean set by an endpoint. There is no estimate of how well a concept is known, so nothing can be scheduled.
- **No adaptivity.** The roadmap is generated once and never reordered by evidence. `roadmaps.status` only moves `active -> completed`.
- **Session state lives in a process-local dict** (`_session_states` in `backend/main.py`, with the comment "in production, replace with Redis"). A restart or a second worker loses it, and the dict duplicates columns that are already in the database — two sources of truth for the same fact.
- **Schema rule breaks.** `milestones.news_tags` is a comma-separated string, and `user_sessions.current_tech_stack` is another one. Multi-valued data in one column breaks first normal form and turns "which milestones mention transformers" into a `LIKE` query.
- **Referential integrity is not enforced.** The models declare `on delete cascade` relationships, but SQLite ignores foreign keys unless `PRAGMA foreign_keys = ON` is set per connection, and nothing sets it. The cascade is decorative.
- **No tests, no migrations, and no README** (the README is the five bytes `# SIA`), and a 36 KB SQLite file (`backend/sailp.db`) is committed.

So "self-improving agentic learning platform" was a claim about intent, not a mechanism. Nothing in v1 changes its behaviour as a result of what the learner does.

## 4. What SIA does differently

A closed loop, with the policy written down and testable:

1. **Goal -> roadmap -> milestones -> concepts**, with concepts carrying **prerequisites**. Roadmaps are versioned, so regenerating one never destroys the history of what the learner was working through.
2. **Every answer is an `Attempt`**, persisted with the item, the outcome, the response and the latency.
3. **Attempts update a per-concept `MasteryState`** through a stated model: an evidence-weighted moving average whose learning rate decays as `1/(n+2)`, weighted by item difficulty, bounded to `[0, 1]`. Early answers move the estimate a lot, later ones refine it, and a hard item answered correctly moves it more than an easy one.
4. **Mastery drives a review schedule.** The interval grows as `base_days * 2^(4 * mastery)` and collapses to one day on a wrong answer. Failure is the strongest scheduling signal, which is the opposite of how a completion counter behaves.
5. **A planner chooses the next item** in a fixed priority order: due reviews first (lowest mastery first), then the weakest concept whose prerequisites are all met (concepts already begun first, so a learner finishes a topic before opening the next), then the weakest concept overall. Every decision carries a `reason` (`due_review` / `frontier` / `maintenance`) and the mastery number behind it, so the learner can see why that card was served.
6. **The LLM is a narrator behind a port.** Explaining a concept, writing the check question and grading an answer are `TutorPort` / `GraderPort` implementations, and drafting a roadmap is a `RoadmapPlannerPort`. The adaptive policies are plain deterministic Python, so they are unit-tested and run with no API key. With `GROQ_API_KEY` set the Groq adapters are used; without it scripted adapters answer, and `/health` says which one is live.

7. **How it teaches is learned too.** Every explanation records the approach it
   used (definition, worked example, analogy, code, counter-example, question
   chain) and how deep it went. The answer to the question written for that
   explanation scores the choice, so the next pass picks the approach with the
   best record on this learner and drops one that keeps failing. Mastery decides
   what to teach; this decides how.

The self-improvement is therefore narrow and real: **the sequence of what gets
served, and the shape it is taught in, change as a function of recorded
evidence**, and both functions are small enough to read, test and argue with.

## 5. Scope of this build

**In scope**

- Normalised relational schema (3NF) with migrations, foreign keys enforced, an index on every foreign key, and `CHECK` constraints on every enum-like column.
- Domain model in Python: entities that own their behaviour (`MasteryState.apply`, `ReviewCard.reschedule`), not an anaemic bag of getters.
- Domain services: mastery model, review scheduler, adaptive planner.
- Repositories: the only layer that talks SQL.
- REST API with MVC separation (models / views / controllers); request and response contracts kept separate from entities.
- Tests covering the model, the scheduler, the planner, the schema rules, the repositories and the API end to end.
- A seed curriculum (9 concepts and their prerequisite graph) so the loop runs
  without an LLM. There is no question bank: the tutor writes every question.

**Out of scope, stated so nobody assumes it**

- Authentication and multi-tenant accounts. A learner id is a bearer identity; there is no auth layer.
- Grading of free text by a model sits behind a port with a deterministic
  fallback that matches words, not meaning. The fallback is honest about being
  lexical.
- Anything that needs a live LLM key to demonstrate. With a key the tutor, the
  grader and the roadmap planner call the model; without one the same loop runs
  on the scripted adapters and the tests pass offline.

## 6. How success is measured

Each of these is checkable by running the test suite in this repository; none of them are benchmark claims.

1. **The policy is deterministic and covered.** The suite passes with no network access and no API key. The test count is reported in the README after the suite runs.
2. **The planner respects prerequisites.** No concept is served as `frontier` while one of its prerequisites is below the threshold. Asserted directly in `tests/test_planner.py`.
3. **The loop converges.** A replay test drives a scripted learner through the API: correct answers on a concept raise its mastery above the mastery threshold, its review interval lengthens, and the planner stops serving it as a frontier item. Asserted with exact numbers in `tests/test_loop.py`.
4. **State lives in the database, not in the process.** A second application instance pointed at the same database file, with no shared memory, produces the same next-item decision. Asserted in `tests/test_persistence.py`.
5. **Schema rules hold.** Every table has a primary key, every foreign key has an index, no column stores multiple values, foreign keys are enforced at connection level, and cascade deletes actually cascade. Asserted in `tests/test_schema.py`.
6. **Boundaries are honest.** With no `GROQ_API_KEY`, `/health` reports `tutor: scripted`, and the README says which parts depend on an LLM.

**Not claimed:** that SIA teaches better than a good human tutor, or that mastery estimates are calibrated against real interview outcomes. Both would need a study, not a build.
