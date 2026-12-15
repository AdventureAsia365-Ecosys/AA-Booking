# Database rules

> Detail page of [CONTEXT.md](../../CONTEXT.md): how migrations ship, the owner and runtime roles, the migration guard, isolation from CIS and the column tags.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## Database rules

- Migrations live in `migrations/`, are reviewed here, then **byte-copied** to
  `AA-CIS-Infra/db/migrations/booking/` (Migration Sync opens the copy PR) and applied on Dev. Never applied from a
  laptop. Root ADR 0017 sorts each file into one of two classes: **expand** (first line `-- migrate: expand`; new
  tables, nullable columns, plain indexes and the like) ships in the code PR and is applied by Infra's Migration Apply
  with no hand step (bk-034 was the first); **contract** (anything else: constraints on existing tables, cross-owner
  grants, data rows) merges as a migration-only PR first and waits for a manual DB Migrate apply before the code that
  needs it merges (MIG-4). Add a key to `REQUIRED_SCHEMA_VERSIONS` only when the code reads its shape; Deploy Dev's
  Schema gate then waits until Dev has it.
- **Owner of `booking.*` = NOLOGIN role `bk_owner` from bk-014** (X1, ADR 0008 decision 6; created by
  AA-CIS-Infra `db/migrations/roles/001`, granted to the RDS master). Until bk-014 DB Migrate ran every
  file as the RDS master `aa_cis_admin`, which owned everything (default privileges `FOR ROLE
  aa_cis_admin`, ADR 0004 decision 6). bk-014 moves the schema and all 34 relations, 5 standalone
  sequences and 12 functions to `bk_owner`, restates the default privileges `FOR ROLE bk_owner` and
  revokes the old rows; role `booking`'s privileges are unchanged. From bk-015 on DB Migrate runs
  each file as `bk_owner` (`SET ROLE`, it follows the live owner of schema `booking`; since X1 S22 its login is
  `db_migrator`, a member of `bk_owner`, no longer the RDS master), so new objects
  are owned by `bk_owner` and new default privileges say `FOR ROLE bk_owner`. `bk_owner` needs USAGE on
  `shared` + SELECT, INSERT on `shared.schema_versions` (CIS 243): registration, and
  `booking.v_schema_versions` (a view reads with its owner's rights) for readiness. Rollback of bk-014
  is an Infra `roles/` undo file (the master), never a `booking/` file.
- **Isolation from CIS (X1 done, 19/10/2026).** The CIS runtime logs in as `cis_app` since X1 S18 and its
  task role is denied the master and `booking/*` secrets since S19, so it cannot read `booking.*` (42501;
  isolation probe cell "CIS runtime → `booking.customers` 42501" passes, 58/58 after S22). `cis_app` reads only the
  contract views granted in bk-017 and bk-023. The RDS master `aa_cis_admin` still inherits `bk_owner` (rl-001; on
  PostgreSQL 15 the grant follows the member's INHERIT, per-grant `INHERIT FALSE` needs 16), so it can read and
  alter `booking.*`, but it is break-glass only (data standards DM-8.9): no app, workflow or ECS-exec script logs
  in as the master, and the nightly probe cell `sessions.master_break_glass_only` flags any session of it.
- The app connects as role `booking`: `USAGE` on schema `booking` only (no `CREATE`), DML on its
  tables, `audit_logs` append-only, views read-only. Its LOGIN password is set out-of-band by
  Nghiep and stored only in Secrets Manager `booking/dev/database-url`. **No password in Git.**
- The migration guard (unit test, required check) rejects any file that is not wrapped in
  `BEGIN/COMMIT`, does not register its own `bk-NNN`, touches anything outside schema `booking`
  (the `shared.schema_versions` row is the one exception), creates logins/passwords/extensions/
  `SECURITY DEFINER` functions, grants to anyone but `booking`, or leaves a view writable. One exception (bk-017,
  AA-858): a contract read of another app's runtime role (`CONSUMER_ROLES` = `cis_app`) may get `USAGE ON SCHEMA
  booking` and `SELECT` on `booking.v_*` views only (rule `consumer-grant`); every such grant is listed in AA-CIS-Infra
  `db/owners.yaml` `booking.consumer_grants`, which the isolation probe checks.
- X1 (per-app owner roles, AA-Ecosys `docs/audits/2026-10-17-S241-x1/x1-plan.md`): DB Migrate runs a
  file as the **live owner of schema `booking`** (`SET ROLE` when that is not its login). The guard's
  migration role is therefore per file (`tests/migration_guard.py` `migration_role`): `aa_cis_admin`
  for bk-001 … bk-014, `bk_owner` from bk-015 on (default privileges `FOR ROLE bk_owner`; `FOR ROLE
  aa_cis_admin` only as bk-014's REVOKE). Only bk-014 may `ALTER … OWNER TO bk_owner`; no file may
  switch roles (`SET`/`RESET ROLE`, `SESSION AUTHORIZATION`, `set_config('role', …)`).
- Integration Tests replay the migrations as a **non-superuser** `aa_cis_admin` (CREATEROLE, member
  of `bk_owner`, and of `cis_app` as on Dev, the bk-017 grantee), the RDS shape:
  `tests/integration/bootstrap_roles.py` sets the roles up with the container superuser, which the tests never use.
- Grants on other apps' objects are written by **their** owners, in their migrations, unguarded,
  after role `booking` exists (ADR 0004 decision 6).
- **Column tags (data standards DM-6.1, bk-018, AA-877).** A column holding personal data carries
  `COMMENT 'pii:<class>; <free text>'` (`contact`, `name`, `address`, `profile`, `online_id`, `free_text`, `travel`,
  `payment`; further classes named later as `also pii:<class>`), commercial secrets `conf:commercial; …`, credentials
  and their hashes `conf:credential; …`. bk-008/009/010/012 tagged their own columns; bk-018 tagged the rest. A new
  column holding such data ships its tag **in the same migration file** that creates it (COMMENT replaces the whole
  comment, so keep any earlier text after the tag; a view rebuilt with DROP + CREATE must restate its tags).
  `tests/integration/test_bk018_pii_tags.py` fails on an untagged column named like personal data that is not on its
  allowlist; the schema reference section *Personal and confidential data tags (DM-6.1)* (AA-CIS-Infra
  `db/gen_schema_reference.py`, the authority) lists every tag and is the column inventory of the RoPA
  (AA-Ecosys `docs/legal/register.md`). bk-018 is COMMENT only: `REQUIRED_SCHEMA_VERSIONS` is unchanged.
