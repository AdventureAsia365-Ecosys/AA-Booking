// lib/supplierForm.ts — AA-1324 (UI audit S300 §3.2 `/suppliers/new`, `/suppliers/[id]/edit`): the supplier form's
// checks, its sections (the contents rail ticks a section with nothing to fix) and the "Changed fields" list of an edit.
// Pure, so lib/supplierForm.test.mjs pins it; app/(staff)/suppliers/_parts/SupplierForm.tsx draws it. The API checks
// every field again on save (422 / 409 show in the error band).

export type SupplierFormField =
  | "company_name"
  | "categories"
  | "website"
  | "internal_notes"
  | "contact_name"
  | "contact_title"
  | "contact_email"
  | "contact_phone"
  | "legal_entity"
  | "tax_code"
  | "role_contacts"
  | "address"
  | "destination_id"
  | "country_code"
  | "region"
  | "postal_code"
  | "countries_served"
  | "lead_source"
  | "lead_source_note"
  | "contact_stage"
  | "specialties"
  | "contact_channel2"
  | "document_url";

export type SupplierFormSection = "basic" | "contact" | "dmc" | "legal" | "location";

/** The form's sections in page order, with the fields each holds. */
export const SUPPLIER_FORM_SECTIONS: readonly { key: SupplierFormSection; fields: readonly SupplierFormField[] }[] = [
  { key: "basic", fields: ["company_name", "categories", "website", "internal_notes"] },
  { key: "contact", fields: ["contact_name", "contact_title", "contact_email", "contact_phone"] },
  // AA-1430 (bk-100): the real DMC list fields.
  { key: "dmc", fields: ["countries_served", "lead_source", "lead_source_note", "contact_stage", "specialties", "contact_channel2", "document_url"] },
  { key: "legal", fields: ["legal_entity", "tax_code", "role_contacts"] },
  { key: "location", fields: ["address", "destination_id", "country_code", "region", "postal_code"] },
];

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const WEBSITE = /^https?:\/\/\S+$/i;

export interface SupplierFormChecked {
  company_name: string;
  categories: readonly string[];
  website: string;
  contact_email: string;
}

/** The field errors the browser can tell before a save (English; the page shows them in the UI language). */
export function supplierFormErrors(v: SupplierFormChecked): Partial<Record<SupplierFormField, string>> {
  const e: Partial<Record<SupplierFormField, string>> = {};
  if (!v.company_name.trim()) e.company_name = "Enter the company name.";
  if (v.categories.length === 0) e.categories = "Pick at least one category.";
  if (v.website.trim() && !WEBSITE.test(v.website.trim())) e.website = "Start with https:// (or http://).";
  if (v.contact_email.trim() && !EMAIL.test(v.contact_email.trim())) e.contact_email = "Enter a valid e-mail address.";
  return e;
}

/** Sections with an error, in page order (the rail shows no tick on them; Save focuses the first). */
export function sectionsWithErrors(errors: Partial<Record<SupplierFormField, string>>): SupplierFormSection[] {
  return SUPPLIER_FORM_SECTIONS.filter((s) => s.fields.some((f) => errors[f])).map((s) => s.key);
}

/** The fields whose value differs between two save bodies (an edit's "Changed fields"), in form order. Lists and
 * objects compare by value; `null`, `undefined` and "" are the same empty value. */
export function changedFields(before: Record<string, unknown>, after: Record<string, unknown>): SupplierFormField[] {
  const norm = (v: unknown) => (v === undefined || v === null || v === "" ? null : JSON.stringify(v));
  return SUPPLIER_FORM_SECTIONS.flatMap((s) => s.fields).filter((f) => norm(before[f]) !== norm(after[f]));
}
