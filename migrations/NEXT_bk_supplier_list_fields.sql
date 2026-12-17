-- Migration bk-NEXT_bk: AA-1430 — the real DMC list: supplier fields for the trade-fair list, old DMCs hidden (never
-- deleted) and mapped to the supplier that replaces them.
--
-- Owner: AA-Booking (key bk-NNN). AA-CIS-Infra Migration Sync copies it byte for byte to
-- db/migrations/booking/NEXT_bk_supplier_list_fields.sql and Migration Apply applies it on Dev as bk_owner once every
-- job table is idle (root ADR 0017a). Never run it from a laptop.
--
-- Why: the business owner loads the real DMC list (the 2026 trade-fair sheets). The supplier record has no place for
-- the countries a DMC serves, where the contact came from or how far the talks went, and the old DMCs of the test
-- years must leave the pickers without losing their tours, bookings and bills (tech lead 17/12: hidden, never deleted).
--
-- What (all additive for the running code: new columns are nullable or default to an empty list):
--   1. booking.suppliers, new columns:
--        countries_served  text[] NOT NULL DEFAULT '{}'  ISO-2 codes of the countries the DMC sells (its own country
--                          stays country_code); at most 60.
--        lead_source       text  a code of booking.supplier_profile_option kind lead_source (trade fair, referral,
--                          existing); null = not recorded.
--        lead_source_note  text  e.g. the fair and stand (1-200).
--        contact_stage     text  a code of kind contact_stage (to contact, contacted, in talks, contracted, not
--                          pursued); null = not recorded.
--        specialties       text[] NOT NULL DEFAULT '{}'  short free labels (adventure, cycling, ...); at most 20.
--        contact_channel2  text  a second way to reach the contact (WhatsApp, WeChat, LINE, ...; 1-200). pii:contact.
--        document_url      text  a link to the DMC's documents (profile, brochure); http(s) only.
--        hidden_at / hidden_by / hidden_reason  an old DMC taken out of every picker (its history stays); all or none.
--        merged_into       uuid  the supplier of the new list that replaces a hidden one (FK, never itself); only
--                          on a hidden supplier.
--   2. booking.supplier_profile_option: kinds lead_source and contact_stage (CHECK replaced) and their 8 seed rows.
--   3. Register bk-NEXT_bk.
--
-- Class: contract (root ADR 0017 d3): it alters an existing table, replaces a CHECK and inserts config rows. MIG-4:
-- shipped alone in a migration-only PR, applied on Dev by Infra Migration Apply once every job table is idle (root ADR
-- 0017a), then the AA-1430 code PR raises readiness to bk-NEXT_bk. The running code reads and writes none of it.
-- DM-6.1: contact_channel2 pii:contact; hidden_reason and lead_source_note pii:free_text; the rest conf:commercial.
-- DM-7.1: no new table (supplier rows are kept as long as the supplier, as before).
-- Locks: ACCESS EXCLUSIVE on suppliers (about 70 rows) and supplier_profile_option (15 rows) for the length of this
-- file; lock_timeout 5s.
-- Re-runnable (the Integration Tests replay every file): ADD COLUMN IF NOT EXISTS, DROP CONSTRAINT IF EXISTS + ADD,
-- CREATE INDEX IF NOT EXISTS, ON CONFLICT DO NOTHING.
-- Number: placeholder NEXT_bk, numbered at ship (tools/github/mig_number.py).
-- Rollback (DB Migrate run-script as bk_owner, after the code is reverted): DROP the new suppliers columns, CHECKs and
-- index; DELETE the seed:bk-NEXT_bk option rows; the bk-067 kind CHECK; DELETE the bk-NEXT_bk row of
-- shared.schema_versions.

BEGIN;

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '1min';

DO $$
BEGIN
    IF current_user <> 'bk_owner' THEN
        RAISE EXCEPTION 'bk-NEXT_bk: expected to run as bk_owner (live owner of schema booking), running as %',
            current_user;
    END IF;
    IF to_regclass('booking.supplier_profile_option') IS NULL THEN
        RAISE EXCEPTION 'bk-NEXT_bk: needs bk-067 (supplier profile options) first';
    END IF;
    IF EXISTS (SELECT 1 FROM shared.schema_versions
                WHERE version = 'bk-NEXT_bk' AND description NOT LIKE 'AA-1430:%') THEN
        RAISE EXCEPTION 'bk-NEXT_bk: the key bk-NEXT_bk is already held by another migration (not AA-1430): renumber one';
    END IF;
END $$;

-- ── 1. Supplier fields of the real DMC list ──────────────────────────────────────────────────────────────────────

ALTER TABLE booking.suppliers
    ADD COLUMN IF NOT EXISTS countries_served text[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS lead_source text,
    ADD COLUMN IF NOT EXISTS lead_source_note text,
    ADD COLUMN IF NOT EXISTS contact_stage text,
    ADD COLUMN IF NOT EXISTS specialties text[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS contact_channel2 text,
    ADD COLUMN IF NOT EXISTS document_url text,
    ADD COLUMN IF NOT EXISTS hidden_at timestamptz,
    ADD COLUMN IF NOT EXISTS hidden_by text,
    ADD COLUMN IF NOT EXISTS hidden_reason text,
    ADD COLUMN IF NOT EXISTS merged_into uuid;

ALTER TABLE booking.suppliers DROP CONSTRAINT IF EXISTS suppliers_merged_into_fk;
ALTER TABLE booking.suppliers ADD CONSTRAINT suppliers_merged_into_fk
    FOREIGN KEY (merged_into) REFERENCES booking.suppliers (id) ON DELETE RESTRICT;

-- Shapes only; the API checks the codes against booking.supplier_profile_option and the countries against
-- booking.countries.
ALTER TABLE booking.suppliers DROP CONSTRAINT IF EXISTS suppliers_list_fields_chk;
ALTER TABLE booking.suppliers ADD CONSTRAINT suppliers_list_fields_chk CHECK (
    cardinality(countries_served) <= 60
    AND array_position(countries_served, NULL) IS NULL
    AND array_to_string(countries_served, ',') ~ '^([A-Z]{2}(,[A-Z]{2})*)?$'
    AND (lead_source IS NULL OR lead_source ~ '^[a-z][a-z0-9_]{1,39}$')
    AND (contact_stage IS NULL OR contact_stage ~ '^[a-z][a-z0-9_]{1,39}$')
    AND (lead_source_note IS NULL OR char_length(btrim(lead_source_note)) BETWEEN 1 AND 200)
    AND cardinality(specialties) <= 20
    AND array_position(specialties, NULL) IS NULL
    AND (contact_channel2 IS NULL OR char_length(btrim(contact_channel2)) BETWEEN 1 AND 200)
    AND (document_url IS NULL OR (document_url ~* '^https?://[^\s]+$' AND char_length(document_url) <= 2000)));

ALTER TABLE booking.suppliers DROP CONSTRAINT IF EXISTS suppliers_hidden_chk;
ALTER TABLE booking.suppliers ADD CONSTRAINT suppliers_hidden_chk CHECK (
    (hidden_at IS NULL) = (hidden_by IS NULL)
    AND (hidden_at IS NULL) = (hidden_reason IS NULL)
    AND (hidden_by IS NULL OR char_length(hidden_by) BETWEEN 1 AND 128)
    AND (hidden_reason IS NULL OR char_length(btrim(hidden_reason)) BETWEEN 1 AND 300)
    AND (merged_into IS NULL OR (hidden_at IS NOT NULL AND merged_into <> id)));

-- Step 11 picks the DMCs serving a country.
CREATE INDEX IF NOT EXISTS suppliers_countries_served_idx ON booking.suppliers USING gin (countries_served);

COMMENT ON COLUMN booking.suppliers.countries_served IS
    'bk-NEXT_bk (AA-1430): ISO-2 codes of the countries the supplier sells (a DMC often serves several); its own country is country_code. conf:commercial.';
COMMENT ON COLUMN booking.suppliers.lead_source IS
    'bk-NEXT_bk (AA-1430): where the contact came from, a code of booking.supplier_profile_option kind lead_source; null = not recorded. conf:commercial.';
COMMENT ON COLUMN booking.suppliers.lead_source_note IS
    'bk-NEXT_bk (AA-1430): a note on the source (the fair, the stand, who referred). pii:free_text.';
COMMENT ON COLUMN booking.suppliers.contact_stage IS
    'bk-NEXT_bk (AA-1430): how far the talks went, a code of booking.supplier_profile_option kind contact_stage; null = not recorded. conf:commercial.';
COMMENT ON COLUMN booking.suppliers.specialties IS
    'bk-NEXT_bk (AA-1430): short labels of what the supplier is good at (at most 20). conf:commercial.';
COMMENT ON COLUMN booking.suppliers.contact_channel2 IS
    'bk-NEXT_bk (AA-1430): a second way to reach the main contact (messaging app and handle). pii:contact.';
COMMENT ON COLUMN booking.suppliers.document_url IS
    'bk-NEXT_bk (AA-1430): a link to the supplier''s documents (company profile, brochure). conf:commercial.';
COMMENT ON COLUMN booking.suppliers.hidden_at IS
    'bk-NEXT_bk (AA-1430): set when an old supplier is hidden: it leaves every picker, its tours, bookings, bills and audit history stay. Never deleted (tech lead 17/12).';
COMMENT ON COLUMN booking.suppliers.hidden_reason IS
    'bk-NEXT_bk (AA-1430): why the supplier was hidden. pii:free_text.';
COMMENT ON COLUMN booking.suppliers.merged_into IS
    'bk-NEXT_bk (AA-1430): the supplier of the new list that replaces this hidden one (old name -> new); only on a hidden supplier, never itself.';

-- ── 2. The new choices, as data an administrator edits ───────────────────────────────────────────────────────────

ALTER TABLE booking.supplier_profile_option DROP CONSTRAINT IF EXISTS supplier_profile_option_kind_chk;
ALTER TABLE booking.supplier_profile_option ADD CONSTRAINT supplier_profile_option_kind_chk CHECK (
    kind IN ('contact_role', 'terms_basis', 'terms_method', 'lead_source', 'contact_stage'));

INSERT INTO booking.supplier_profile_option (id, kind, code, label_en, label_vi, position, created_by, updated_by)
VALUES
    ('00000000-0000-4000-8000-0000b1430101', 'lead_source', 'trade_fair', 'Trade fair', 'Hội chợ', 10,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430102', 'lead_source', 'referral', 'Referral', 'Giới thiệu', 20,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430103', 'lead_source', 'existing', 'Existing partner', 'Đối tác cũ', 30,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430111', 'contact_stage', 'to_contact', 'To contact', 'Cần liên hệ', 10,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430112', 'contact_stage', 'contacted', 'Contacted', 'Đã liên hệ', 20,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430113', 'contact_stage', 'in_talks', 'In talks', 'Đang trao đổi', 30,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430114', 'contact_stage', 'contracted', 'Contract signed', 'Đã ký hợp đồng', 40,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk'),
    ('00000000-0000-4000-8000-0000b1430115', 'contact_stage', 'not_pursued', 'Not pursued', 'Không theo đuổi', 50,
     'seed:bk-NEXT_bk', 'seed:bk-NEXT_bk')
ON CONFLICT DO NOTHING;

-- ── Grants ───────────────────────────────────────────────────────────────────────────────────────────────────────

-- The table grants of bk-008 (suppliers: SELECT, INSERT, UPDATE) cover the new columns; supplier_profile_option keeps
-- its bk-067 grants (no DELETE, code and kind never updated).

-- ── Self-check ───────────────────────────────────────────────────────────────────────────────────────────────────

DO $$
DECLARE
    n integer;
BEGIN
    SELECT count(*) INTO n FROM pg_constraint c
     WHERE c.conrelid = 'booking.suppliers'::regclass AND c.convalidated
       AND c.conname IN ('suppliers_list_fields_chk', 'suppliers_hidden_chk', 'suppliers_merged_into_fk');
    IF n <> 3 THEN
        RAISE EXCEPTION 'bk-NEXT_bk: % of the 3 new supplier constraints exist and are validated', n;
    END IF;
    SELECT count(*) INTO n FROM booking.supplier_profile_option WHERE created_by = 'seed:bk-NEXT_bk';
    IF n <> 8 THEN
        RAISE EXCEPTION 'bk-NEXT_bk: % of the 8 seeded supplier profile options exist', n;
    END IF;
    IF NOT has_column_privilege('booking', 'booking.suppliers', 'hidden_at', 'UPDATE')
       OR NOT has_column_privilege('booking', 'booking.suppliers', 'countries_served', 'INSERT')
       OR has_table_privilege('booking', 'booking.suppliers', 'DELETE')
       OR has_table_privilege('booking', 'booking.supplier_profile_option', 'DELETE') THEN
        RAISE EXCEPTION 'bk-NEXT_bk: role booking writes the new supplier columns and never deletes a supplier or a choice';
    END IF;
END
$$;

INSERT INTO shared.schema_versions (version, applied_at, description)
VALUES ('bk-NEXT_bk', now(), 'AA-1430: supplier countries_served, lead_source (+ note), contact_stage, specialties, contact_channel2, document_url, hidden_at/by/reason, merged_into; profile option kinds lead_source and contact_stage')
ON CONFLICT (version) DO NOTHING;

COMMIT;
