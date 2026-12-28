# Engineering rules

## Architecture

Keep a modular monolith. Controllers translate requests and errors, services coordinate use cases, domain objects own rules, repositories own persistence and views own presentation. Inject dependencies through narrow protocols. Prefer composition, encapsulation and single responsibilities. Apply SOLID, DRY, KISS and YAGNI. Keep UI state close to its owner.

## Storage and reliability

Use normalized tables through 3NF and BCNF where appropriate. Use parameterized queries, primary and foreign keys, constraints and indexes matched to measured queries. Avoid N+1 queries. One unit of work must atomically record an answer, mastery change and review schedule. Test rollback, retries, duplicates and concurrent writers. Preserve historical data. Keep existing SQL migrations immutable. Introduce Alembic with the M2 migration baseline, including a tested upgrade and recovery path.

Bound provider work, timeouts, retries and tool loops. Use idempotency for retried writes. Measure latency, memory, token usage and query count before optimizing. Paginate or batch large reads and scope caches by owner and revision. Keep configuration, errors and logging centralized.

## Security

Use authenticated principals and verify ownership on every private read and write. Session IDs alone provide no proof of identity. Until M2 keep the application private and local. Validate inputs, enforce least privilege and protect state changes against CSRF, injection and replay. Apply request and resource limits. Keep secrets, learner text and provider errors out of logs. Retain privacy-safe audit records. Never commit runtime data.

## AI and Generative UI

Version prompts, treat retrieved and learner text as untrusted and validate structured responses before use. Ground claims in evidence, state uncertainty and never invent citations. Make fallbacks and incomplete results visible. Keep deterministic calculations separate from generated explanations. Verify tool permissions server-side.

Map a versioned schema to an allowlisted renderer. Preserve valid state across follow-ups, provide accessible controls and a safe fallback for unsupported output. Never run arbitrary generated code in the application origin. Any future execution environment must isolate storage and network access and bound CPU, time, output and memory.

## Learning and verification

Keep independently graded answers distinct from self-assessment. Track prerequisites, misconceptions and delayed recall. Viewing content alone earns no mastery. Measure changes on reproducible fixtures and independently reviewed examples. Preserve regression tests. Never weaken validation to make a build pass.
