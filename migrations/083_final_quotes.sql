-- Migration bk-083: AA-1359 (S304; Jira PR-33 rule R3, pipeline step 3 to 4, gap analysis §2.3 slice 3) — the final
-- quote: once every supplier of a held quote has confirmed and one confirmed at a new net, Booking prices the quote
-- again from the confirmed nets with the same margin (the final quote, a new b2b_quotes row with its own price_hash).
-- The final price applies at once, whether it is lower or higher, and the agency is told (business owner meeting of
-- 04/12/2026, decision D4b = option C: "when the DMC changes its price, apply it at once and report it to the agency,
-- both when it rises and when it falls"). There is no agency acceptance step.
--
-- Owner: AA-Booking (key bk-NNN). AA-CIS-Infra Migration Sync copies it byte for byte to
-- db/migrations/booking/083_final_quotes.sql and Migration Apply applies it on Dev as bk_owner once every job table
-- is idle (root ADR 0017a). Never run it from a laptop.
--
-- Why: the B2B quote was the binding price from AA's stored contract rates; a supplier's new net (bk-081
-- confirmed_new_net) was stored and absorbed by AA as variance. PR-33 R3: the published price is a reference, the final
-- price follows the suppliers' confirmed nets.
--
-- What:
--   1. booking.b2b_final_quotes: one row per (hold, provisional quote) Booking priced again: the final quote it made
--      (a new booking.b2b_quotes row, append-only like every quote), the two totals and the currency, the direction
--      (lower | higher | unchanged: the total moved down, up or not at all) and the status, applied (the hold books
--      at the final quote at once; the only status today, kept as a column so the contract's FinalQuote.status and the
--      outbox final_status have one source). Append-only: role booking may SELECT and INSERT, never UPDATE or DELETE.
--   2. booking.outbox: event type hold.final_quote (stream b2b, the agency, hold_id, quote_id = the final quote) with
--      the new nullable column final_status (applied); CHECKs replaced so quote_id is also allowed (and required) on
--      hold.final_quote. Ids and codes only, no amount: the agency reads the prices from GET /holds/{id}.
--
-- Class: contract (root ADR 0017 d3: ADD COLUMN and replaced CHECKs on booking.outbox). Migration-only PR first
-- (MIG-4); the code PR raises readiness to bk-083. The running code never names the new table, column or event type,
-- so nothing changes until the code PR.
-- DM-6.1: no personal data (ids, codes, totals conf:commercial). DM-7.1: one new table, its row in root
-- docs/architecture/data-standards/02-data-management.md (AA-1359 root PR, merged before the Infra copy).
-- Locks: ACCESS EXCLUSIVE, briefly, on booking.outbox (nullable ADD COLUMN, no rewrite; the replaced CHECKs validate
-- about a hundred rows); SHARE ROW EXCLUSIVE on b2b_holds, b2b_partners and b2b_quotes for the new FKs. lock_timeout 5s.
-- Re-runnable (the Integration Tests replay every file): IF NOT EXISTS, DROP CONSTRAINT IF EXISTS + ADD, repeatable
-- grants.
-- Number: reserved for AA-1359 by the S304 coordinator (bk-082 on main; bk-084 is AA-1361's). If it moves, renumber:
-- file name, this header, the guard, the post-check, the registration, the tests that name it and CONTEXT.md
-- (git grep '083_' and 'bk-083').
-- Undo (a later bk- file, after the code is reverted): DELETE the outbox rows of type hold.final_quote, restore the
-- bk-081 outbox CHECKs, DROP COLUMN final_status; DROP TABLE booking.b2b_final_quotes (the final quotes it names stay
-- as plain quotes).

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '1min';

DO $$
BEGIN
    IF current_user <> 'bk_owner' THEN
        RAISE EXCEPTION 'bk-083: expected to run as bk_owner (live owner of schema booking), running as %', current_user;
    END IF;
    IF to_regclass('booking.supplier_requests') IS NULL OR to_regclass('booking.b2b_holds') IS NULL THEN
        RAISE EXCEPTION 'bk-083: needs bk-020 (holds) and bk-081 (supplier requests) first';
    END IF;
    IF EXISTS (SELECT 1 FROM shared.schema_versions
                WHERE version = 'bk-083' AND description NOT LIKE 'AA-1359:%') THEN
        RAISE EXCEPTION 'bk-083: the key bk-083 is already held by another migration (not AA-1359): renumber one';
    END IF;
END $$;

-- ── 1. Final quotes ──────────────────────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS booking.b2b_final_quotes (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hold_id              UUID NOT NULL REFERENCES booking.b2b_holds (id),
    partner_id           UUID NOT NULL REFERENCES booking.b2b_partners (id),
    provisional_quote_id UUID NOT NULL REFERENCES booking.b2b_quotes (id),
    final_quote_id       UUID NOT NULL REFERENCES booking.b2b_quotes (id),
    currency             CHAR(3) NOT NULL,
    provisional_total    NUMERIC(14, 2) NOT NULL,
    final_total          NUMERIC(14, 2) NOT NULL,
    direction            TEXT NOT NULL,
    status               TEXT NOT NULL DEFAULT 'applied',
    created_by           TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT b2b_final_quotes_quotes_chk CHECK (final_quote_id <> provisional_quote_id),
    CONSTRAINT b2b_final_quotes_money_chk CHECK (
        currency ~ '^[A-Z]{3}$' AND provisional_total >= 0 AND final_total >= 0),
    CONSTRAINT b2b_final_quotes_direction_chk CHECK (
        direction = CASE WHEN final_total > provisional_total THEN 'higher'
                         WHEN final_total < provisional_total THEN 'lower'
                         ELSE 'unchanged' END),
    CONSTRAINT b2b_final_quotes_status_chk CHECK (status = 'applied'),
    CONSTRAINT b2b_final_quotes_actor_chk CHECK (length(created_by) BETWEEN 1 AND 128)
);

CREATE UNIQUE INDEX IF NOT EXISTS b2b_final_quotes_final_uq ON booking.b2b_final_quotes (final_quote_id);
CREATE UNIQUE INDEX IF NOT EXISTS b2b_final_quotes_hold_quote_uq
    ON booking.b2b_final_quotes (hold_id, provisional_quote_id);
CREATE INDEX IF NOT EXISTS b2b_final_quotes_partner_idx ON booking.b2b_final_quotes (partner_id, created_at DESC);

COMMENT ON TABLE booking.b2b_final_quotes IS
    'bk-083 (AA-1359, PR-33 R3, business owner decision D4b = C): Booking priced a held quote again once every supplier confirmed and one confirmed at a new net: the final quote (a new b2b_quotes row, same margin, its own price_hash). It applies at once, lower or higher (the hold is re-pointed at it); the agency is told (event hold.final_quote). Append-only. Ids, totals and codes only.';
COMMENT ON COLUMN booking.b2b_final_quotes.provisional_total IS 'conf:commercial; the total_b2b_price of the provisional quote.';
COMMENT ON COLUMN booking.b2b_final_quotes.final_total IS 'conf:commercial; the total_b2b_price of the final quote.';
COMMENT ON COLUMN booking.b2b_final_quotes.direction IS
    'lower | higher | unchanged: the final total against the provisional one (CHECKed against the two totals).';
COMMENT ON COLUMN booking.b2b_final_quotes.status IS
    'applied: the hold books at the final quote (D4b = C, no agency acceptance step); the only value today.';

-- ── 2. Outbox: hold.final_quote ──────────────────────────────────────────────────────────────────────────────────

ALTER TABLE booking.outbox ADD COLUMN IF NOT EXISTS final_status TEXT;

COMMENT ON COLUMN booking.outbox.final_status IS
    'bk-083 (AA-1359): hold.final_quote, the status of the hold''s final quote (applied); quote_id names the final quote.';

ALTER TABLE booking.outbox DROP CONSTRAINT IF EXISTS outbox_event_type_chk;
ALTER TABLE booking.outbox ADD CONSTRAINT outbox_event_type_chk CHECK (event_type IN (
    'hold.expired', 'hold.extended', 'line.confirmed', 'line.declined', 'booking.cancelled',
    'booking.created_by_aa', 'booking.line_reduced', 'booking.fee_changed',
    'departure.guaranteed', 'departure.cancelled', 'departure.incident', 'departure.incident_cleared',
    'departure.at_risk', 'allotment.released', 'departure.updated', 'departure.fee_charged',
    'line.supplier_status', 'hold.final_quote',
    'supply.upsert', 'supply.deactivate'));

ALTER TABLE booking.outbox DROP CONSTRAINT IF EXISTS outbox_hold_chk;
ALTER TABLE booking.outbox ADD CONSTRAINT outbox_hold_chk CHECK (
    (event_type IN ('hold.expired', 'hold.extended', 'line.confirmed', 'line.declined', 'booking.cancelled',
                    'booking.created_by_aa', 'booking.line_reduced', 'booking.fee_changed', 'hold.final_quote'))
    = (hold_id IS NOT NULL));

ALTER TABLE booking.outbox DROP CONSTRAINT IF EXISTS outbox_supplier_chk;
ALTER TABLE booking.outbox ADD CONSTRAINT outbox_supplier_chk CHECK (
    ((event_type = 'line.supplier_status') = (supplier_state IS NOT NULL))
    AND (supplier_state IS NULL
         OR supplier_state IN ('waiting', 'confirmed', 'price_changed', 'declined', 'not_requested'))
    AND (supplier_due_at IS NULL OR supplier_state IS NOT DISTINCT FROM 'waiting')
    AND ((event_type IN ('line.supplier_status', 'hold.final_quote')) = (quote_id IS NOT NULL)));

ALTER TABLE booking.outbox DROP CONSTRAINT IF EXISTS outbox_final_chk;
ALTER TABLE booking.outbox ADD CONSTRAINT outbox_final_chk CHECK (
    ((event_type = 'hold.final_quote') = (final_status IS NOT NULL))
    AND (final_status IS NULL OR final_status = 'applied'));

-- ── 3. Grants ────────────────────────────────────────────────────────────────────────────────────────────────────

GRANT SELECT, INSERT ON booking.b2b_final_quotes TO booking;
REVOKE UPDATE, DELETE, TRUNCATE ON booking.b2b_final_quotes FROM booking;
-- outbox: column-level INSERT (bk-022) for the column hold.final_quote writes.
GRANT INSERT (final_status) ON booking.outbox TO booking;

-- ── 4. Post-check ────────────────────────────────────────────────────────────────────────────────────────────────

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint
                    WHERE conname = 'outbox_event_type_chk' AND conrelid = 'booking.outbox'::regclass
                      AND pg_get_constraintdef(oid) LIKE '%hold.final_quote%') THEN
        RAISE EXCEPTION 'bk-083: outbox_event_type_chk does not allow hold.final_quote';
    END IF;
END
$$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('bk-083', now(), 'AA-1359: b2b_final_quotes (final quote from confirmed supplier nets, applied at once), outbox hold.final_quote (final_status)')
ON CONFLICT (version) DO NOTHING;

COMMIT;
