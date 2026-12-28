# SIA contributor instructions

Read ROADMAP.md and ENGINEERING_RULES.md before editing. Keep the current milestone scoped to the agreed work. Generative UI is the main product direction. Preserve the adaptive learning loop, public contracts and existing learner data.

- Read the latest remote dev commit first. Work only on dev. Never create a branch, edit main, force push, overwrite concurrent work or deploy.
- Verify actual source and tests. Never fabricate APIs, learning outcomes, repository state or test results. Label unverified behavior.
- Keep generated files, credentials, databases and learner content out of commits. Use synthetic data.
- From the root run `python -m pytest`. From frontend run `npm ci` for a clean installation, then `node --test tests/*.mjs`, `npm run lint` and `npm run build`. Check relevant browser flows and any new integrations.
- Review architecture, permissions, rollback and evidence before committing. Record decisions, open issues and milestone progress. Verify the remote commit and changed files. Report short, accurate results.
