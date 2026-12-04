-- Migration bk-083: AA-1359 (S304; Jira PR-33 rule R3, pipeline step 3 to 4, gap analysis §2.3 slice 3) — the final
-- quote: once every supplier of a held quote has confirmed and one confirmed at a new net, Booking prices the quote
-- again from the confirmed nets with the same margin (the final quote, a new b2b_quotes row with its own price_hash).
-- A lower (or equal) final price applies at once; a higher one waits until the agency accepts it again, and an agency
-- that declines lets the hold go at no charge (business owner question 4, default A on Jira PR-33).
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
--      (lower | higher), the pricing policy value it was judged with (final_quote_accept_increase_pct, kept), and the
--      status: applied (lower, equal, or a rise within the policy value: the hold books at the final quote at once),
--      awaiting_acceptance (a higher price: the agency accepts or declines), accepted, declined. At most one row per
--      hold waits for the agency. Guard trigger: the facts are fixed, awaiting_acceptance -> accepted | declined only,
--      and a decision needs its time and actor.
--   2. booking.outbox: event type hold.final_quote (stream b2b, the agency, hold_id, quote_id = the final quote) with
--      the new nullable column final_status (applied | awaiting_acceptance | accepted | declined); CHECKs replaced so
--      quote_id is also allowed (and required) on hold.final_quote. Ids and codes only, no amount.
--   3. booking.supplier_requests: cancel_reason agency_declined (the agency declined the final quote; AA tells the
--      supplier its confirmation is no longer needed). CHECK replaced.
--   4. Pricing policy parameter final_quote_accept_increase_pct, version 1 approved, value 0 (%): a final price more
--      than this percentage above the provisional total needs the agency's acceptance; 0 = any increase (the
--      business owner's default). Pricing > Policy, section quotes, pricing group, maker-checker.
--
-- Class: contract (root ADR 0017 d3: ADD COLUMN and replaced CHECKs on booking.outbox and booking.supplier_requests,
-- a config row into booking.pricing_policy). Migration-only PR first (MIG-4); the code PR raises readiness to bk-083.
-- The running code never names the new table, column, event type or reason, and app.pricing.policy_values ignores a
-- key the code does not know, so nothing changes until the code PR.
-- DM-6.1: no personal data (ids, codes, totals conf:commercial). DM-7.1: one new table, its row in root
-- docs/architecture/data-standards/02-data-management.md (AA-1359 root PR, merged before the Infra copy).
-- Locks: ACCESS EXCLUSIVE, briefly, on booking.outbox and booking.supplier_requests (nullable ADD COLUMN, no rewrite;
-- the replaced CHECKs validate about a hundred rows each); SHARE ROW EXCLUSIVE on b2b_holds, b2b_partners and
-- b2b_quotes for the new FKs. lock_timeout 5s.
-- Re-runnable (the Integration Tests replay every file): IF NOT EXISTS, DROP CONSTRAINT IF EXISTS + ADD, CREATE OR
-- REPLACE FUNCTION / TRIGGER, ON CONFLICT DO NOTHING, repeatable grants.
-- Number: reserved for AA-1359 by the S304 coordinator (bk-082 on main; bk-084 is AA-1361's). If it moves, renumber:
-- file name, this header, the guard, the ids (…b83…), the post-check, the registration, the tests that name it and
-- CONTEXT.md (git grep '083_' and 'bk-083').
-- Undo (a later bk- file, after the code is reverted): DELETE the outbox rows of type hold.final_quote, restore the
-- bk-081 outbox CHECKs and supplier_requests_cancel_chk, DROP COLUMN final_status; DROP TABLE booking.b2b_final_quotes
-- (the final quotes it names stay as plain quotes); DELETE the seed:bk-083 policy events and version.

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
    accept_increase_pct  NUMERIC(7, 4) NOT NULL,
    status               TEXT NOT NULL,
    decided_at           TIMESTAMPTZ,
    decided_by           TEXT,
    created_by           TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT b2b_final_quotes_quotes_chk CHECK (final_quote_id <> provisional_quote_id),
    CONSTRAINT b2b_final_quotes_money_chk CHECK (
        currency ~ '^[A-Z]{3}$' AND provisional_total >= 0 AND final_total >= 0
        AND accept_increase_pct >= 0 AND accept_increase_pct <= 100),
    CONSTRAINT b2b_final_quotes_direction_chk CHECK (
        direction IN ('lower', 'higher')
        AND (direction = 'higher') = (final_total > provisional_total)),
    CONSTRAINT b2b_final_quotes_status_chk CHECK (
        status IN ('applied', 'awaiting_acceptance', 'accepted', 'declined')
        AND (status IN ('applied', 'awaiting_acceptance') OR direction = 'higher')
        AND (status <> 'awaiting_acceptance' OR direction = 'higher')),
    CONSTRAINT b2b_final_quotes_decision_chk CHECK (
        (status IN ('accepted', 'declined')) = (decided_at IS NOT NULL AND decided_by IS NOT NULL)
        AND (decided_by IS NULL OR length(decided_by) BETWEEN 1 AND 128)),
    CONSTRAINT b2b_final_quotes_actor_chk CHECK (length(created_by) BETWEEN 1 AND 128)
);

CREATE UNIQUE INDEX IF NOT EXISTS b2b_final_quotes_final_uq ON booking.b2b_final_quotes (final_quote_id);
CREATE UNIQUE INDEX IF NOT EXISTS b2b_final_quotes_hold_quote_uq
    ON booking.b2b_final_quotes (hold_id, provisional_quote_id);
-- At most one final quote of a hold waits for the agency.
CREATE UNIQUE INDEX IF NOT EXISTS b2b_final_quotes_awaiting_uq ON booking.b2b_final_quotes (hold_id)
    WHERE status = 'awaiting_acceptance';
CREATE INDEX IF NOT EXISTS b2b_final_quotes_partner_idx ON booking.b2b_final_quotes (partner_id, created_at DESC);

COMMENT ON TABLE booking.b2b_final_quotes IS
    'bk-083 (AA-1359, PR-33 R3): Booking priced a held quote again once every supplier confirmed and one confirmed at a new net: the final quote (a new b2b_quotes row, same margin, its own price_hash). applied = lower, equal or within final_quote_accept_increase_pct (the hold books at the final quote at once); awaiting_acceptance -> accepted (the hold books at it) | declined (the hold is released at no charge). Ids, totals and codes only.';
COMMENT ON COLUMN booking.b2b_final_quotes.provisional_total IS 'conf:commercial; the total_b2b_price of the provisional quote.';
COMMENT ON COLUMN booking.b2b_final_quotes.final_total IS 'conf:commercial; the total_b2b_price of the final quote.';
COMMENT ON COLUMN booking.b2b_final_quotes.accept_increase_pct IS
    'the pricing policy value final_quote_accept_increase_pct the final quote was judged with (kept: a later edit does not move a decision already made).';

CREATE OR REPLACE TRIGGER b2b_final_quotes_set_updated_at
    BEFORE UPDATE ON booking.b2b_final_quotes
    FOR EACH ROW EXECUTE FUNCTION booking.set_updated_at();

CREATE OR REPLACE FUNCTION booking.b2b_final_quotes_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status NOT IN ('applied', 'awaiting_acceptance') THEN
            RAISE EXCEPTION 'a final quote starts applied or awaiting_acceptance' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.hold_id IS DISTINCT FROM OLD.hold_id OR NEW.partner_id IS DISTINCT FROM OLD.partner_id
       OR NEW.provisional_quote_id IS DISTINCT FROM OLD.provisional_quote_id
       OR NEW.final_quote_id IS DISTINCT FROM OLD.final_quote_id OR NEW.currency IS DISTINCT FROM OLD.currency
       OR NEW.provisional_total IS DISTINCT FROM OLD.provisional_total
       OR NEW.final_total IS DISTINCT FROM OLD.final_total OR NEW.direction IS DISTINCT FROM OLD.direction
       OR NEW.accept_increase_pct IS DISTINCT FROM OLD.accept_increase_pct
       OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'what a final quote priced is fixed' USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status <> NEW.status
       AND NOT (OLD.status = 'awaiting_acceptance' AND NEW.status IN ('accepted', 'declined')) THEN
        RAISE EXCEPTION 'a final quote cannot move from % to %', OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status IN ('accepted', 'declined') AND (NEW.decided_at IS DISTINCT FROM OLD.decided_at
                                                   OR NEW.decided_by IS DISTINCT FROM OLD.decided_by) THEN
        RAISE EXCEPTION 'the decision on a final quote is fixed' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;
COMMENT ON FUNCTION booking.b2b_final_quotes_guard() IS
    'bk-083 (AA-1359): a final quote starts applied or awaiting_acceptance; only awaiting_acceptance moves (to accepted or declined, once); what it priced and the decision are fixed.';

DROP TRIGGER IF EXISTS b2b_final_quotes_guard ON booking.b2b_final_quotes;
CREATE TRIGGER b2b_final_quotes_guard
    BEFORE INSERT OR UPDATE ON booking.b2b_final_quotes
    FOR EACH ROW EXECUTE FUNCTION booking.b2b_final_quotes_guard();

-- ── 2. Outbox: hold.final_quote ──────────────────────────────────────────────────────────────────────────────────

ALTER TABLE booking.outbox ADD COLUMN IF NOT EXISTS final_status TEXT;

COMMENT ON COLUMN booking.outbox.final_status IS
    'bk-083 (AA-1359): hold.final_quote, the status of the hold''s final quote (applied, awaiting_acceptance, accepted, declined); quote_id names the final quote.';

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
    AND (final_status IS NULL
         OR final_status IN ('applied', 'awaiting_acceptance', 'accepted', 'declined')));

-- ── 3. Supplier requests: the agency declined the final quote ────────────────────────────────────────────────────

ALTER TABLE booking.supplier_requests DROP CONSTRAINT IF EXISTS supplier_requests_cancel_chk;
ALTER TABLE booking.supplier_requests ADD CONSTRAINT supplier_requests_cancel_chk CHECK (
    (status = 'cancelled') = (cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL)
    AND (cancel_reason IS NULL
         OR cancel_reason IN ('superseded', 'quote_expired', 'staff_withdrawn', 'agency_declined'))
    AND (cancelled_by IS NULL OR length(cancelled_by) BETWEEN 1 AND 128));

-- ── 4. The policy parameter, version 1 ───────────────────────────────────────────────────────────────────────────

INSERT INTO booking.pricing_policy (id, param_key, version_no, value, unit, effective_from, reason, created_by)
VALUES
    ('00000000-0000-4000-8000-0000b8300010', 'final_quote_accept_increase_pct', 1, '"0"'::jsonb, '%',
     DATE '2026-01-01',
     'PR-33 R3: a final price above the provisional one needs the agency''s acceptance (business owner question 4, default A: any increase).',
     'seed:bk-083')
ON CONFLICT DO NOTHING;

INSERT INTO booking.pricing_policy_events (id, policy_id, maker, event, actor)
SELECT (substr(p.id::text, 1, 35) || '1')::uuid, p.id, p.created_by, 'submitted', p.created_by
FROM booking.pricing_policy p
WHERE p.created_by = 'seed:bk-083' AND p.version_no = 1
ON CONFLICT DO NOTHING;

INSERT INTO booking.pricing_policy_events (id, policy_id, maker, event, actor)
SELECT (substr(p.id::text, 1, 35) || '2')::uuid, p.id, p.created_by, 'approved',
       'tech lead S304 (PR-33 question 4, default A)'
FROM booking.pricing_policy p
WHERE p.created_by = 'seed:bk-083' AND p.version_no = 1
ON CONFLICT DO NOTHING;

-- ── 5. Grants ────────────────────────────────────────────────────────────────────────────────────────────────────

GRANT SELECT, INSERT, UPDATE ON booking.b2b_final_quotes TO booking;
REVOKE DELETE, TRUNCATE ON booking.b2b_final_quotes FROM booking;
GRANT EXECUTE ON FUNCTION booking.b2b_final_quotes_guard() TO booking;
-- outbox: column-level INSERT (bk-022) for the column hold.final_quote writes.
GRANT INSERT (final_status) ON booking.outbox TO booking;

-- ── 6. Post-check ────────────────────────────────────────────────────────────────────────────────────────────────

DO $$
DECLARE
    n integer;
BEGIN
    SELECT count(*) INTO n
    FROM booking.pricing_policy p
    JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'
    WHERE p.version_no = 1 AND p.param_key = 'final_quote_accept_increase_pct';
    IF n <> 1 THEN
        RAISE EXCEPTION 'bk-083: % approved version 1 rows of final_quote_accept_increase_pct (1 expected)', n
            USING HINT = 'The key already had a version 1 made by someone else; the seed must not overwrite it.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_constraint
                    WHERE conname = 'outbox_event_type_chk' AND conrelid = 'booking.outbox'::regclass
                      AND pg_get_constraintdef(oid) LIKE '%hold.final_quote%') THEN
        RAISE EXCEPTION 'bk-083: outbox_event_type_chk does not allow hold.final_quote';
    END IF;
END
$$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('bk-083', now(), 'AA-1359: b2b_final_quotes (final quote from confirmed supplier nets), outbox hold.final_quote (final_status), supplier request cancel reason agency_declined, policy final_quote_accept_increase_pct')
ON CONFLICT (version) DO NOTHING;

COMMIT;
