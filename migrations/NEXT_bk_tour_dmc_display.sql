-- Migration bk-NEXT_bk: AA-1447 — several DMCs per tour: AA chooses, per tour and per agency, whether an agency sees
-- the price of one DMC (the tour's chosen DMC) or of every DMC of the tour, and whether agencies see the DMC's name.
--
-- Owner: AA-Booking (key bk-NNN). AA-CIS-Infra Migration Sync copies it byte for byte to db/migrations/booking/ and
-- Migration Apply applies it on Dev as bk_owner once every job table is idle (root ADR 0017a). Never run it from a
-- laptop.
--
-- Why: the business owner asked (18/12/2026) that one tour can be run by several DMCs, each with its own prices (a
-- DMC package per DMC and tour, AA-1360), and that AA decides which DMC price an agency sees: one chosen DMC (the
-- default, AA names which), or all of them so the agency picks. Price policies stay per agency, so an agency may get
-- its own choice. The DMC name reaches agencies only when AA turns that on.
--
-- What:
--   1. booking.trip_plans.dmc_display ('one' | 'all', NOT NULL DEFAULT 'one'): the tour's choice. 'one' = agencies see
--      the tour's chosen DMC only (the DMC whose package prices the tour today: nothing changes for any tour).
--   2. booking.partner_dmc_display: one agency's override, for one tour (trip_plan_id) or for every tour (NULL): its
--      own dmc_display and, on a one-tour 'one' row, optionally the DMC it is shown (NULL = the tour's chosen DMC).
--      Current state, one row per agency and tour (NULLS NOT DISTINCT); every change is audited in booking.audit_logs
--      by the code (who, when, before / after). A tour row beats the every-tour row, which beats the tour's choice.
--   3. booking.pricing_policy version 1 of b2b_show_dmc_name = false (section prices, approved by the pricing group),
--      made by the migration ('seed:bk-NEXT_bk'), submitted and approved by another actor (the bk-050 pattern).
--   4. Register bk-NEXT_bk.
--
-- Class: contract (root ADR 0017 d3: a column on an existing table, a new table, config rows). MIG-4: shipped alone
-- in a migration-only PR, applied on Dev, then the AA-1447 code PR raises readiness to it. The running code selects
-- no new column (every trip plan query names its columns), reads no new table and ignores a policy key it does not
-- list (app.pricing.policy_values), so nothing changes until the code PR.
-- DM-6.1: no personal data (codes, ids, a staff note of at most 500 characters, the staff id of the writer).
-- DM-7.1: one new table, booking.partner_dmc_display: its retention row is in the root data-management standard
-- (02-data-management.md, same wave).
-- Locks: ACCESS EXCLUSIVE, briefly, on booking.trip_plans (ADD COLUMN with a constant default is catalog only in
-- PostgreSQL 15; the CHECK validates about a thousand rows); lock_timeout 5s.
-- Re-runnable (the Integration Tests replay every file): IF NOT EXISTS, DROP CONSTRAINT IF EXISTS + ADD,
-- ON CONFLICT DO NOTHING.
-- Number: bk-NEXT_bk is the placeholder tools/github/mig_number.py numbers at ship (owner main max + 1).
-- Undo (a later bk- file, after the code is reverted): DROP TABLE booking.partner_dmc_display, ALTER TABLE
-- booking.trip_plans DROP COLUMN dmc_display, DELETE the seed:bk-NEXT_bk policy events and version, DELETE the
-- bk-NEXT_bk row of shared.schema_versions.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '1min';

DO $$
BEGIN
    IF current_user <> 'bk_owner' THEN
        RAISE EXCEPTION 'bk-NEXT_bk: expected to run as bk_owner (live owner of schema booking), running as %',
            current_user;
    END IF;
    IF to_regclass('booking.trip_plans') IS NULL OR to_regclass('booking.b2b_partners') IS NULL
       OR to_regclass('booking.suppliers') IS NULL OR to_regclass('booking.pricing_policy') IS NULL THEN
        RAISE EXCEPTION 'bk-NEXT_bk: needs bk-003, bk-008, bk-019 and bk-050 first';
    END IF;
END $$;

-- ── 1. The tour's choice ─────────────────────────────────────────────────────────────────────────────────────────

ALTER TABLE booking.trip_plans ADD COLUMN IF NOT EXISTS dmc_display TEXT NOT NULL DEFAULT 'one';
ALTER TABLE booking.trip_plans DROP CONSTRAINT IF EXISTS trip_plans_dmc_display_chk;
ALTER TABLE booking.trip_plans
    ADD CONSTRAINT trip_plans_dmc_display_chk CHECK (dmc_display IN ('one', 'all'));
COMMENT ON COLUMN booking.trip_plans.dmc_display IS
    'conf:commercial; bk-NEXT_bk (AA-1447): one = agencies see the tour''s chosen DMC only (the DMC whose package '
    'prices the tour), all = every DMC with a ready package for the tour. An agency override '
    '(booking.partner_dmc_display) beats it.';

-- ── 2. One agency's override ─────────────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS booking.partner_dmc_display (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    partner_id    UUID NOT NULL REFERENCES booking.b2b_partners (id),
    trip_plan_id  UUID REFERENCES booking.trip_plans (id),
    dmc_display   TEXT NOT NULL,
    supplier_id   UUID REFERENCES booking.suppliers (id),
    note          TEXT,
    updated_by    TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT partner_dmc_display_mode_chk CHECK (dmc_display IN ('one', 'all')),
    CONSTRAINT partner_dmc_display_supplier_chk CHECK (
        supplier_id IS NULL OR (dmc_display = 'one' AND trip_plan_id IS NOT NULL)),
    CONSTRAINT partner_dmc_display_note_chk CHECK (note IS NULL OR length(note) <= 500),
    CONSTRAINT partner_dmc_display_by_chk CHECK (length(btrim(updated_by)) BETWEEN 1 AND 128)
);
CREATE UNIQUE INDEX IF NOT EXISTS partner_dmc_display_uq
    ON booking.partner_dmc_display (partner_id, trip_plan_id) NULLS NOT DISTINCT;
CREATE INDEX IF NOT EXISTS partner_dmc_display_plan_idx
    ON booking.partner_dmc_display (trip_plan_id) WHERE trip_plan_id IS NOT NULL;
COMMENT ON TABLE booking.partner_dmc_display IS
    'bk-NEXT_bk (AA-1447): one B2B partner''s override of which DMC prices it sees, for one tour (trip_plan_id) or '
    'for every tour (NULL). A tour row beats the every-tour row, which beats booking.trip_plans.dmc_display. Current '
    'state (one row per partner and tour); every change is audited (partner_dmc_display.set / .removed). Read by '
    'app.b2b.dmc_choice.';
COMMENT ON COLUMN booking.partner_dmc_display.dmc_display IS
    'conf:commercial; bk-NEXT_bk: one = one DMC, all = every DMC with a ready package for the tour.';
COMMENT ON COLUMN booking.partner_dmc_display.supplier_id IS
    'conf:commercial; bk-NEXT_bk: on a one-tour row in mode one, the DMC this agency is shown; NULL = the tour''s '
    'chosen DMC.';
COMMENT ON COLUMN booking.partner_dmc_display.note IS 'conf:commercial; bk-NEXT_bk: why the change (staff note).';
COMMENT ON COLUMN booking.partner_dmc_display.updated_by IS 'bk-NEXT_bk: staff cis_user_id of the last writer.';

GRANT SELECT, INSERT, UPDATE, DELETE ON booking.partner_dmc_display TO booking;

-- ── 3. The setting: is the DMC's name shown to agencies (off) ────────────────────────────────────────────────────

INSERT INTO booking.pricing_policy (id, param_key, version_no, value, unit, effective_from, reason, created_by)
VALUES
    ('00000000-0000-4000-8000-000014470000', 'b2b_show_dmc_name', 1, 'false'::jsonb, NULL, DATE '2026-01-01',
     'Business owner 18/12/2026: the DMC name is shown to agencies only if AA turns that on.',
     'seed:bk-NEXT_bk')
ON CONFLICT DO NOTHING;

INSERT INTO booking.pricing_policy_events (id, policy_id, maker, event, actor)
SELECT (substr(p.id::text, 1, 35) || '1')::uuid, p.id, p.created_by, 'submitted', p.created_by
FROM booking.pricing_policy p
WHERE p.created_by = 'seed:bk-NEXT_bk' AND p.version_no = 1
ON CONFLICT DO NOTHING;

INSERT INTO booking.pricing_policy_events (id, policy_id, maker, event, actor)
SELECT (substr(p.id::text, 1, 35) || '2')::uuid, p.id, p.created_by, 'approved',
       'tech lead S316 (AA-1447: the DMC name is hidden from agencies until AA turns it on)'
FROM booking.pricing_policy p
WHERE p.created_by = 'seed:bk-NEXT_bk' AND p.version_no = 1
ON CONFLICT DO NOTHING;

-- ── 4. Post-check ────────────────────────────────────────────────────────────────────────────────────────────────

DO $$
DECLARE
    n integer;
BEGIN
    SELECT count(*) INTO n
    FROM booking.pricing_policy p
    JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'
    WHERE p.version_no = 1 AND p.param_key IN ('b2b_show_dmc_name');
    IF n <> 1 THEN
        RAISE EXCEPTION 'bk-NEXT_bk: % approved version 1 of b2b_show_dmc_name (1 expected)', n
            USING HINT = 'The key already had a version 1 made by someone else; the seed must not overwrite it.';
    END IF;
    IF EXISTS (SELECT 1 FROM booking.trip_plans WHERE dmc_display IS DISTINCT FROM 'one'
               AND dmc_display IS DISTINCT FROM 'all') THEN
        RAISE EXCEPTION 'bk-NEXT_bk: a trip plan has no valid dmc_display';
    END IF;
END
$$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('bk-NEXT_bk', now(), 'AA-1447: several DMCs per tour (trip_plans.dmc_display, partner_dmc_display, b2b_show_dmc_name)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
