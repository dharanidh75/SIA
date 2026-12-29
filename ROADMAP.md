# SIA milestone checklist

The goal is a tutor that adapts its learning workspace to a specific doubt, then uses demonstrated understanding to choose what comes next.

- [x] M0 · Audit the learning loop, repository and baseline checks.
- [x] M1 · Split repositories, application services, provider adapters and React views. Establish the study card contract and test the offline loop.
- [ ] M2 · Add authentication, account ownership and a PostgreSQL/Supabase migration path with Alembic. Test isolation, concurrent writes, deduplication, rollback and legacy migration.
- [ ] M3 · Build learner profiles, baseline assessment, misconception history and scoped contextual memory.
- [ ] M4 · Extend prerequisite planning with deadlines, daily capacity, backlogs and replanning.
- [ ] M5 · Plan validated component layouts from doubts. Support incremental patches, fallback rendering and state continuity.
- [ ] M6 · Add deterministic algorithm, graph and math visualizations. Require isolated execution before enabling programming playgrounds.
- [ ] M7 · Adapt teaching through interaction evidence, grading rubrics and delayed recall. Evaluate calibration separately from self-ratings.
- [ ] M8 · Refine the responsive workspace, revision calendar, keyboard navigation and accessibility.
- [ ] M9 · Benchmark correctness, reliability, security, latency, memory and provider costs against the baseline.
- [ ] M10 · Prepare reproducible builds, CI, observability, release checks and rollback instructions. Deployment belongs to the owner.

## M1 decisions and evidence

- Preserve the existing HTTP contracts and SQLite migration history. Package both SQL files in the wheel. Domain policy interfaces live below their implementations.
- Use a single demo render per chat request. Return a typed study card and preserve escaped HTML for legacy consumers. Receive model content as data only.
- Scope generated practice queries through the explanation owner. Legacy items without explanations remain shared. New default sessions no longer share the generic learner handle. Existing records remain unchanged.
- On the same nine-concept SQLite fixture, GET /health went from 12 SQL statements to 4. Practice counts use one aggregate. The 116 original backend tests are retained.
- Backend checks include transaction rollback, data isolation, typed outputs and dependency direction. Frontend checks include arbitrary byte splits in the event stream and unknown card types. The scripted browser flow covers a lesson, grading, demo interaction, tab switching, offline news and reload.

## Open verification

Live Groq streaming, quota behavior and grading quality still need independent verification. Scripted tests do not measure learning outcomes. No production rollout has been performed.

## M2 decisions and verification

- [x] Hosted identity uses Supabase Auth. The API verifies the token before opening a study transaction. Handles cannot claim prior accounts. Local demo access is restricted to loopback.
- [x] Account and retry records use unique keys. PostgreSQL serializes updates per subject with transaction advisory locks. SQLite reserves its writer before reading progress. A failed receipt write rolls back the answer and related state.
- [x] Keep SQLite revisions 001 and 002 immutable. Alembic owns the new schema changes and PostgreSQL bootstrap. See README for import, role separation and recovery.
- [x] Exercise repeat submissions, distinct concurrent answers, isolation, provider rejection, migration and rollback. Set `SIA_TEST_PG_URL` only to a disposable empty PostgreSQL database for the full pytest suite. The integration test writes synthetic records.
- [x] Chromium smoke checks cover an offline lesson and simulated sign-in, bearer forwarding and sign-out.
- [ ] Verify two real test accounts against the target Supabase project, including expired credentials, cross-account denial, runtime permissions and reconnecting after sign-in. No live project was used. Keep M2 open until verified.
