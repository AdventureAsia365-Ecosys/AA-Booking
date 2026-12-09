// ui/booking/audit.test.mjs — AA-996 slice 5: audit badge colours follow UI spec §1.3
// (CREATE → success · UPDATE → info · STATUS → warning · DELETE / BLOCK / VOID → danger).
// Run: node --test ui/booking/*.test.mjs (Node 22 strips the TypeScript types of audit.ts itself).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  AUDIT_ENTITY_LABEL, AUDIT_FIELD_LABEL, auditActionLabel, auditActionTone, auditEntityLabel, auditRecordName,
} from "./audit.ts";

test("create class is success", () => {
  for (const a of ["trip_case.created", "staff.provisioned", "payment.recorded", "supplier_media.uploaded", "b2b_hold.placed"]) {
    assert.equal(auditActionTone(a), "success", a);
  }
});

test("status class is warning", () => {
  for (const a of ["trip_case.status_changed", "invoice.sent", "payment.verified", "supplier_contract.published", "invoice.amended", "invoice.reminded"]) {
    assert.equal(auditActionTone(a), "warning", a);
  }
});

test("delete / block / void class is danger", () => {
  for (const a of ["customer.archived", "customer.blocked", "payment.voided", "invoice.cancelled", "invoice.case_cancelled", "supplier.deactivated", "trip_case_version.deleted"]) {
    assert.equal(auditActionTone(a), "danger", a);
  }
});

test("updates and their opposites stay info", () => {
  for (const a of ["supplier.updated", "customer.unblocked", "trip_case.unassigned", "retention.dry_run", "staff.role_synced"]) {
    assert.equal(auditActionTone(a), "info", a);
  }
});

test("a staff.updated row that switched access reads as what it did", () => {
  const off = { action: "staff.updated", before: { active: true, role: "sales" }, after: { active: false, role: "sales", reason: "left" } };
  assert.equal(auditActionTone(off), "danger");
  assert.equal(auditActionLabel(off), "deactivated");
  const on = { action: "staff.updated", before: { active: false }, after: { active: true } };
  assert.equal(auditActionTone(on), "warning");
  assert.equal(auditActionLabel(on), "activated");
  const role = { action: "staff.updated", before: { active: true, role: "sales" }, after: { active: true, role: "admin" } };
  assert.equal(auditActionTone(role), "info");
  assert.equal(auditActionLabel("trip_case_version.items_replaced"), "items replaced");
});

test("every entity type the backend audits has a label (AA-1128)", () => {
  for (const t of ["price_list_version", "tenant", "agency_payment", "pricing_policy", "trip_case_check"]) {
    assert.ok(AUDIT_ENTITY_LABEL[t], t);
    assert.notEqual(auditEntityLabel(t), t.replace(/_/g, " "));
  }
});

// AA-1226: a record never reads as an id. The id rule is the kit looksLikeId (passed in; a stand-in here).
const idLike = (t) => /^(?:[a-z ]+ )?[0-9a-f-]{8,}$/i.test(t) && /\d/.test(t);
const HOLD = "40000000-0000-4000-8000-0000000000a1";

test("a record reads by its resolved name, else a stored label that is not an id, else nothing", () => {
  const hold = { entity_id: HOLD, entity_label: "hold 40000000", after: null };
  assert.equal(auditRecordName(hold, { [HOLD]: "Lotus Travel · Ha Long Bay Cruise" }, idLike), "Lotus Travel · Ha Long Bay Cruise");
  assert.equal(auditRecordName({ ...hold, entity_id: HOLD.toUpperCase() }, { [HOLD]: "Lotus Travel" }, idLike), "Lotus Travel");
  assert.equal(auditRecordName(hold, {}, idLike), null);
  assert.equal(auditRecordName(hold, undefined, idLike), null);
  assert.equal(auditRecordName({ entity_id: HOLD, entity_label: "TC-000042 V2", after: null }, {}, idLike), "TC-000042 V2");
  assert.equal(auditRecordName({ entity_id: null, entity_label: null, after: { code: "TC-000043" } }, {}, idLike), "TC-000043");
  assert.equal(auditRecordName({ entity_id: null, entity_label: HOLD, after: null }, {}, idLike), null);
});

test("Booking field labels cover the keys the kit cannot guess", () => {
  for (const k of ["pax", "party_tenant_id", "partner_id", "source_id", "m2m_client_id"]) assert.ok(AUDIT_FIELD_LABEL[k], k);
  assert.equal(AUDIT_FIELD_LABEL.party_tenant_id, "Agency");
});

// AA-1328 (S300 UI audit J-15): a supplier's audit diff read "pending → inactive"; the status words of the record types
// whose badges live in their page folders are kept in ui/booking/auditStatusLabels.ts, equal to those pages' labels.
test("audit status labels equal the badges of their record pages", async () => {
  const { readFileSync } = await import("node:fs");
  const { AUDIT_STATUS_LABELS } = await import("./auditStatusLabels.ts");
  const read = (rel) => readFileSync(new URL(`../../${rel}`, import.meta.url), "utf8");
  const sources = {
    supplier: [read("app/(staff)/suppliers/_parts/shared.tsx"), "STATUS_META"],
    departure: [read("app/(staff)/departures/_parts/shared.tsx"), "STATUS_META"],
    agency_invoice: [read("app/(staff)/agency-billing/_parts/shared.tsx"), "INVOICE_STATUS"],
    agency_payment: [read("app/(staff)/agency-billing/_parts/shared.tsx"), "PAYMENT_STATUS"],
  };
  assert.deepEqual(Object.keys(AUDIT_STATUS_LABELS).sort(), Object.keys(sources).sort());
  for (const [entity, [src, name]] of Object.entries(sources)) {
    const block = src.slice(src.indexOf(`${name}:`) >= 0 ? src.indexOf(`${name}:`) : src.indexOf(`${name} `));
    const body = block.slice(0, block.indexOf("};"));
    for (const [value, { label }] of Object.entries(AUDIT_STATUS_LABELS[entity])) {
      assert.match(body, new RegExp(`\\b${value}: \\{ label: "${label}"`), `${entity}.${value}`);
    }
  }
  assert.equal(AUDIT_STATUS_LABELS.supplier.inactive.label, "Inactive");
});
