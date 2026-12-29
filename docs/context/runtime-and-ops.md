# Runtime, releases, logs, e-mail and health

> Detail page of [CONTEXT.md](../../CONTEXT.md): the request path, releases, logs and request ids, e-mail, the retired B2C part and the health contract.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## Runtime and request path

```text
client → API Gateway REST "aa-booking-dev" (ANY /booking/{proxy+})
       → existing VPC link → NLB → ALB HTTP listener, rule path /booking/*
       → target group :8000 (health check /booking/health) → this container
```

All resources (ECR `aa-booking-dev-api`, log group `/ecs/aa-booking-dev`, task/exec roles, secret
`booking/dev/database-url`, service, target group, listener rule, REST API, OIDC deploy role
`aa-booking-dev-app-deploy`) are defined in **AA-CIS-Infra** `accounts/aa365/booking.tf`. This repo
owns code only ("App owns code, Infra owns resources"). The service starts with `desired_count = 0`;
scaling to 1 is an approved, billable step.

Process environment (set by the task definition): `DATABASE_URL` (from the secret), `ENVIRONMENT`,
`GIT_SHA` and `APP_VERSION` (both baked into the image; `APP_VERSION` = the release version from
`.release-please-manifest.json`, AA-891), `DB_SSL` (only `test`/`local` may set `disable`), `WORKER_ENABLED`
(optional; default on when `ENVIRONMENT=dev` and `DATABASE_URL` is set).
`CIS_JWKS_URL` and `STAFF_JWT_ISSUER` are retired with the CIS bridge code (AA-1054); a value left there is ignored.
`B2C_INTAKE_ENABLED` is retired with the B2C half (AA-1046); a value left in the task definition is ignored.
Cognito (AA-680, all optional and **not set on Dev**, defaults are code constants in `app/auth/identity_config.py`):
`COGNITO_WORKFORCE_ISSUER`, `COGNITO_BOOKING_STAFF_CLIENT_ID`, `COGNITO_BREAKGLASS_CLIENT_ID` (same names as CIS).
E-mail (AA-811, all optional): `STAFF_NOTIFY_EMAIL` (staff inbox for the Dev copies of the agency invoice reminders;
empty = no e-mail outside prod),
`SES_FROM_ADDRESS` (must equal the Infra `ses_from_address`, the only From the task role may use; empty = no e-mail),
`SES_CONFIGURATION_SET` (Infra `aa-email-<env>-transactional`), `SES_REGION` (default `us-west-1`), `STAFF_ADMIN_URL`
(links in staff e-mail; default `https://booking.lumiguides.it.com`).
B2B API (AA-972, both set by AA-CIS-Infra `booking.tf` from the M2M pool and the AA-Partner client; empty = every
`/booking/b2b/v1` route answers 503): `COGNITO_M2M_ISSUER`, `COGNITO_M2M_CRM_CLIENT_ID`.
Supplier photos (AA-835 S4, set by AA-CIS-Infra `booking_media.tf` / `booking.tf`): `SUPPLY_MEDIA_BUCKET` (the
`aa-booking-<env>-supply-media-<account>` bucket, checked against the bk-023 naming rule at start-up; empty = uploads
answer 503 `media_storage_unavailable`) and `SUPPLY_MEDIA_REGION` (default `us-west-1`).
Operations documents (AA-682 S1, set by AA-CIS-Infra `booking_ops_docs.tf` with the ops-docs bucket (SSE-S3; every
object verb denied to any principal but the Booking task role) and the task-role grant `s3:PutObject` /
`s3:GetObject` on `ops-docs/*`): `OPS_DOCS_BUCKET` (the
`aa-booking-<env>-ops-docs-<account>` bucket, checked against the bk-026 naming rule at start-up; empty = uploads and
downloads answer 503 `ops_storage_unavailable`, everything else works) and `OPS_DOCS_REGION` (default `us-west-1`).
Signed-in travellers: `COGNITO_EXTERNAL_ISSUER`, `COGNITO_TRIPPLANNER_CLIENT_ID`, `COGNITO_BOOKING_CUSTOMER_CLIENT_ID`
are retired with the intake and the customer routes (AA-1046); old values are ignored.
Counts relay (AA-1390, both optional, **not set on Dev**): `WORKQUEUE_PEER_CIS_ORIGIN`, `WORKQUEUE_PEER_CRM_ORIGIN`, the
peer APIs `GET /booking/today/peers` sends the person's own token to. `https://<name>.lumiguides.it.com` and nothing
else, or start-up fails; Dev defaults in dev / test / local only, empty elsewhere (that peer is not asked). Never an admin
setting.
Error tracking (AA-871, optional): `SENTRY_DSN` (Sentry off when empty; never logged) and `SENTRY_REQUIRED` (`true` =
start-up fails without a DSN, the missing-DSN guard; off until Infra wires the DSN secret).

## Releases (AA-891)

One version for the whole repo (API image and staff admin), kept by release-please in manifest mode
(`release-please-config.json`, `.release-please-manifest.json`; `CHANGELOG.md`; tags `vX.Y.Z`; pre-1.0 a `feat` or a
breaking change bumps the minor, a `fix` the patch). `.github/workflows/release-please.yml` keeps one release PR open on
`main`, opened with a token of the GitHub App `aa-ecosys-ci-bot` (environment `ci-bot`) so the required checks run on
it; merging it tags the release. The version also lives in `backend/pyproject.toml` (an `extra-files` entry, bumped by the
same PR). A release commit deploys nothing (Deploy Dev ignores those files, Deploy Admin Dev watches `frontend/**` only);
the next backend deploy, or a Deploy Dev dispatch on `main`, bakes the new version, which `GET /booking/health` returns
as `version` next to `git_sha`. Details: `docs/implementation-notes/AA-891.md`.

**API reference (AA-899).** `docs/api/openapi.json` is the OpenAPI document of the code, exported by
`backend/scripts/export_openapi.py` (no database, no secret; deterministic, no `servers`, `info.version` =
`unreleased`). The required Unit Tests check fails when it is stale; the "API contract" workflow diffs it against the
base branch with oasdiff and fails a PR that breaks a **public** path (`/booking/b2b/v1/*`, `/booking/health*`,
`/booking/ops/*`) unless the PR carries the label `api-breaking` or a `type!:` title. Staff routes (only this repo's
staff admin calls them) are reported as warnings. Each release gets the document as an asset
(`aa-booking-openapi-vX.Y.Z.json`, stamped with the version). How-to: [`docs/api/README.md`](../../docs/api/README.md).

## Logs, request ids and errors (AA-871)

- Every stdout line is **one JSON object** (structlog; the existing stdlib `logging` calls render the same way):
  `timestamp`, `level`, `logger`, `event`, `service`, `environment`, `git_sha`, and the bound context: `request_id` on
  every line written while serving a request, `job_id` + `job_kind` on every line written while a job runs. One
  `request_completed` line per request (method, path, route template, status, `duration_ms`; no query string) replaces
  uvicorn's access log. Values are redacted before rendering (`app/observability/scrub.py`: e-mails, `+` phone numbers,
  Bearer tokens, JWTs, key-like query values, Postgres `Key (email)=(…)` details, and whole values under keys such as
  `email`, `phone`, `name`, `token`, `authorization`). Log ids, never personal data (DM-6.4).
- **Slow statements** (AA-996): every pool connection carries a query logger; a statement at or over 1 s
  (`app.db.SLOW_QUERY_MS`, the pool `command_timeout` is 5 s) logs `slow_query duration_ms=… budget_ms=… catalog=…
  error=… sql=…` (compacted SQL text, never the arguments). A read cut by the timeout logs `error=TimeoutError`.
- **Stable savepoint names** (S291, AA-838, C4.3 review): every pool (`app.db.Database`, the Dev E2E fixtures) uses
  `app.pg_connection.StableSavepointConnection`, which names a nested `conn.transaction()` savepoint by its depth
  (`bk_sp_1`, `bk_sp_2`) instead of asyncpg's process-wide counter, so `pg_stat_statements` keeps a handful of
  SAVEPOINT texts on the shared RDS. Same class as AA-Partner (`crm_sp_<n>`) and CIS (`cis_sp_<n>`).
- **Request id:** a well-formed `X-Request-ID` (`[A-Za-z0-9._:-]{1,128}`) is kept, anything else is replaced by a new
  `uuid4().hex`; it is echoed as `X-Request-ID` on every response (the unhandled 500 too) and set as the Sentry tag
  `request_id`. API Gateway passes its `context.requestId` in that header once Infra maps it on the proxy integrations.
- **Sentry** (only with `SENTRY_DSN`): CIS AA-870 settings (`send_default_pii=False`, no bodies or cookies, header
  allowlist, 10 % traces / profiles) plus no frame locals, no `user`, and the scrubber over every text field;
  `release` = `GIT_SHA`. A job that ends `failed` is captured with tags `job_kind` / `job_id`.

## E-mail (AA-811)

Booking sends transactional e-mail through **Amazon SES** on acc2 (identity `lumiguides.it.com`, Infra
`accounts/aa365/ses.tf`; the task role may send only as `ses_from_address`, IAM `ses:FromAddress`). The staff "new
inquiry" e-mail (`bk_notify_email`) is retired with the B2C intake (AA-1046). **Agency invoice reminders** (AA-1037 G4,
`bk_agency_invoice_reminders`, daily, `app/agency_billing/reminders.py`): an overdue issued agency invoice gets one
e-mail per step it reaches (pricing policy parameter `agency_reminder_steps_days`, seed 1 / 7 / 14 days overdue, plus the credit-stop
step at the agency's `suspend_after_days`; only the highest step reached), to the bill-to billing e-mail of the
invoice, recorded once per (invoice, step) in `booking.agency_invoice_reminder` (bk-044). Outside `prod` every
reminder goes to `STAFF_NOTIFY_EMAIL` instead (the agency address named in the body). The per-booking deposit and
balance invoices (AA-1361, `bk_booking_invoices`) are reminded the same way; an unpaid invoice never cancels a booking
(PR-33 decision D4c): the credit stop only pauses new holds. **Contract expiry e-mail**
(AA-1177, Jira PR-31, `app/supply/contract_expiry_mail.py`): the job `bk_contract_expiry_watch` e-mails each supplier
contract it announced to the active staff of the roles in the pricing policy value `contract_expiry_mail_roles` (bk-074,
seeded admin + contracting; a custom role counts as its `based_on` built-in role while not archived and holding
`supply.read`), one message per person, on every environment (staff are internal; outside `prod` the
subject starts with the environment); see "Add-on offers" below. Bounce/complaint suppression in Booking
tables is not built yet (the SES configuration set's account suppression list applies).

## The B2C part is retired (AA-1046; AA-1034 R0 and AA-1037 before it; root ADR 0019 d8)

Adventure Asia sells to partner agencies only. The B2C code is gone (AA-1046 part 1): the customers (`/booking/customers`,
traveller sign-in), the customer invoices and payments (`/booking/invoices`, `/booking/payments`,
`/booking/billing/summary`, `/booking/trip-cases/{ref}/billing`), My Payments (`/booking/customer/v1`, contract
`booking.customer.v1`, retired with the TripPlanner My Payments section), Send to the customer
(`…/versions/{n}/send`), the TripPlanner inquiry intake (`bk_inquiry_pull` / `bk_inquiry_process`) and its staff
e-mail (`bk_notify_email`), the customer payment reminders, customer payment evidence files, and the settings
`B2C_INTAKE_ENABLED`, `COGNITO_EXTERNAL_ISSUER`, `COGNITO_TRIPPLANNER_CLIENT_ID`, `COGNITO_BOOKING_CUSTOMER_CLIENT_ID`
(an old value in the task definition is ignored). B2B cases come only from the B2B confirm path
(`POST /booking/b2b/v1/holds/{id}/confirm`).

- **The tables are gone**: the B2C drop file `bk-076` (`migrations/076_aa1037_retire_b2c.sql`; planned as bk-045, which
  went to the finance file first, AA-1061) (`-- migrate: destructive`, DRY RUN + tech-lead approval, root
  `docs/audits/2026-11-05-S270-aa1037-b2c-drop-dryrun/`) was applied on Dev on 2026-11-29 (DB Migrate run
  46219265876). It dropped the customer and customer money tables, archived the money rows whole into the owner-only
  `booking.retired_b2c_record` (10 years, DM-7.1 accounting exception), dropped `trip_cases.customer_id`, and lets a
  new trip case in only as b2b. The customer master, its identities, OTPs, sessions and `media_files` were dropped
  without an archive (DM-7.1 rows "retired").
- **b2c trip cases are kept history, read-only**: every staff write on a `channel = 'b2c'` case answers 410
  `{"detail": "b2b_only", ...}` before any write (`app.b2c.refuse_b2c_case_write` and its siblings read only the
  case's channel; each route lists the 410 in `docs/api/openapi.json`): `PATCH /trip-cases/{ref}`, `POST .../status`,
  `.../assign`, the proposal versions (`POST .../versions`, `PATCH` / `DELETE .../versions/{n}`, `PUT .../items`,
  `POST .../price`, `.../approve`), a new version from a trip plan, supplier bookings (`generate`, create, `PATCH`,
  `request`, `confirm`, `decline`, `cancel`, `rerequest`), trip checks and operations files (customer payment
  evidence, or a b2c case's supplier booking). A staff-made case (`POST /booking/trip-cases`, a new case from a trip
  plan) was always a B2C case: 410 too (`app.b2c.refuse_new_case`).
- **Reads stay**: the trip case list, detail, versions, checks and supplier bills of the kept b2c cases (no customer
  columns any more: a b2c case names no traveller; the staff admin labels it "Traveller (B2C history)").
- **Stays open**: supplier bills and payouts (AA's own payables, even for a past B2C trip); the B2B API and desk;
  catalog, supply, pricing, agency billing.
- **Jobs**: the retired kinds (`app.b2c.RETIRED_KINDS`) have no handler; the worker cancels a leftover queued row.
  `bk_case_lifecycle` moves only B2B cases and `bk_ops_reminders` names only B2B cases (each result says
  `"b2c": "frozen"`). Retention keeps running on every row: the DM-7 clearing of trip-check emergency contacts,
  `bk_retention_inbox_redact` on the kept inquiry inbox rows (DM-6.6), and the DM-6.7 traveller erasure, a reviewed DB
  Migrate `run-script` (root `docs/legal/dsar-erasure-runbook.md`).
- **DB backstop**: the drop file swaps `trip_cases_channel_chk` for "b2b, or b2c created before the drop" (the kept rows stay
  valid and redactable). A strict `CHECK (channel = 'b2b')` would refuse every UPDATE of a kept b2c row, the erasure
  redaction included (even `NOT VALID`), so it is not added while b2c rows exist.
- **Staff admin**: `lib/config.ts` `B2C_INTAKE_OPEN` is `false` for good; `ui/booking/b2cFrozen.ts` takes the
  B2C-only permissions out of the staff profile and, inside a b2c case, the case, version and operations writes; a b2c
  case shows a "Read-only" pill. The Customers pages, the customer invoice and payment pages, the case Billing tab and
  money badge, Send to customer and `/cases/new` are gone; `/billing` is the supplier bills. Source guards:
  `ui/booking/b2cOff.test.mjs`, `ui/booking/b2cFrozen.test.mjs`.

## Health contract (ADR 0004 decision 9)

- `GET /booking/health` → 200 `{"status":"ok","service":"aa-booking-api","git_sha":"<sha>"}`.
  No DB call. Used by the ALB target group, so a DB outage never trips the ECS circuit breaker.
- `GET /booking/health/ready` → 200 `{"status":"ok","db":"ok","schema_version":"bk-005"}` when the
  DB answers and **every** `bk-NNN` in `REQUIRED_SCHEMA_VERSIONS` is registered (a gap, e.g. bk-005 in but
  bk-004 missing, is not ready); otherwise 503 with `db` = `ok` | `error` | `not_configured` (plus
  `missing_schema_versions` when the DB answers). Bodies never contain the DSN or error messages. Whenever the
  schema read succeeds (200 or 503) the body also carries `registered_keys`: every registered `bk-NNN`, sorted
  (AA-993 M4a, root ADR 0017 d7; read by the Deploy Dev `schema-gate` job). Every body also carries `storage`
  (AA-682): `{"supply_media": …, "ops_docs": …}`, each `configured` or `not_configured` (the bucket env is set on the
  task or not; the bucket name is never shown). Informational only: it never makes the API not ready, since the
  routes without a bucket still work and the upload routes answer 503 themselves.
- **Post-deploy verify (AA-993 V2, ADR 0016 D3)**: after every Deploy Dev, `post-deploy-verify.yml` checks ECS rollout
  COMPLETED with desired >= 1 and the running image = `<registry>/<repo>:<sha>`, `/booking/health` `git_sha` + `version`
  of the deployed commit, and `/booking/health/ready` 200 with `schema_version` >= the newest `REQUIRED_SCHEMA_VERSIONS`
  key of that commit. Red, never a warning: desired count 0 is red (no automatic scale-up), and so is an unset
  `AWS_ROLE_ARN` (the `config` job fails). The **Deploy Dev result** job is red when any job did not succeed.
