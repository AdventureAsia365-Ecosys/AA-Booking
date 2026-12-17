// lib/supplierForm.test.mjs — AA-1324: the supplier form's checks, the contents rail and the edit's "Changed fields".
// Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { SUPPLIER_FORM_SECTIONS, changedFields, sectionsWithErrors, supplierFormErrors } from "./supplierForm.ts";

const OK = { company_name: "Lantern Bay Lodge", categories: ["hotel"], website: "", contact_email: "" };

test("only a name and one category are required; website and e-mail are checked when given", () => {
  assert.deepEqual(supplierFormErrors(OK), {});
  const bad = supplierFormErrors({ company_name: "  ", categories: [], website: "lanternbay.test", contact_email: "no-at-sign" });
  assert.deepEqual(Object.keys(bad), ["company_name", "categories", "website", "contact_email"]);
});

test("the sections with errors come back in page order (Save focuses the first)", () => {
  assert.deepEqual(sectionsWithErrors(supplierFormErrors({ ...OK, contact_email: "x", company_name: "" })), ["basic", "contact"]);
  assert.deepEqual(sectionsWithErrors({}), []);
});

test("every field sits in exactly one section", () => {
  const all = SUPPLIER_FORM_SECTIONS.flatMap((s) => s.fields);
  assert.equal(new Set(all).size, all.length);
  assert.deepEqual(SUPPLIER_FORM_SECTIONS.map((s) => s.key), ["basic", "contact", "dmc", "legal", "location"]);
});

test("changed fields: by value, empty equals empty, form order", () => {
  const before = { company_name: "Lantern Bay Lodge", categories: ["hotel"], website: null, role_contacts: [], tax_code: null };
  assert.deepEqual(changedFields(before, { ...before, website: "", role_contacts: [] }), []);
  const after = { ...before, tax_code: "0101-TEST", categories: ["hotel", "dmc"], company_name: "Lantern Bay Lodge" };
  assert.deepEqual(changedFields(before, after), ["categories", "tax_code"]);
  assert.deepEqual(changedFields(before, { ...before, role_contacts: [{ role: "accounts", name: "Mai", email: null, phone: null }] }), ["role_contacts"]);
});

test("AA-1430: the DMC list fields count as changes like the others (lists by value)", () => {
  const before = { countries_served: ["VN"], specialties: [], lead_source: null };
  assert.deepEqual(changedFields(before, { ...before, specialties: [] }), []);
  assert.deepEqual(changedFields(before, { ...before, countries_served: ["VN", "LA"], lead_source: "trade_fair" }), ["countries_served", "lead_source"]);
});
