# AA-Booking — agent instructions

- Read `CONTEXT.md` first (the short core page; its "Detail pages" table names the `docs/context/` page of the area
  you change: read that page too), then root ADR 0004 (`AA-Ecosys/docs/adr/0004-aa-booking-stack-and-bootstrap.md`).
  Code that disagrees with CONTEXT.md is a question to raise, not to ignore.
- Commits: `feat|fix|chore|refactor|test|docs: <english>`, body `Refs AA-xxx`. Never `[AA-xx]` in the
  subject, never `Fixes`/`Closes` (Linear auto-closes on those).
- Subagents never merge, push to `main`, create repos, apply Terraform, run DB Migrate or write secrets. In the dev
  phase the orchestrating agent merges after the required checks are green (root steering `session-workflow.md`).
- Migrations: `migrations/NNN_*.sql` (key `bk-NNN`); the migration guard must pass; never put a
  password, LOGIN or a grant outside schema `booking` in a migration. Applied only by AA-CIS-Infra (the bot
  copy, then Migration Apply; DB Migrate only for a destructive file), never from a laptop.
- DB access: asyncpg, plain SQL, `ssl="require"`. Do not guess table/column names — read the
  migration files or `AA-Ecosys/docs/architecture/db-schema-reference.md`.
- Underscore environment variable names are set by Terraform (AA-CIS-Infra) or the orchestrator, not by
  hand-written scripts here.
- Everything in Git is English. Keep per-issue decisions in `docs/implementation-notes/<ISSUE>.md`
  while working.
- Lean repo (AA-1161): commit code, tests, config, text docs and only a few compressed key screenshots (at most
  500 KiB each, 10 MiB per PR; compress with AA-Ecosys `tools/docs/compress_images.py`). Build artifacts (`dist/`, zips),
  binaries and files over 5 MiB stay out of git (CI / S3 / Drive); `tools/repo/lean_guard.py` refuses them at push and in CI.
