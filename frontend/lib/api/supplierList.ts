// lib/api/supplierList.ts
// AA-1430 — the real DMC list (backend app/suppliers/list_import.py): many suppliers in one sheet.
//
//   GET  /booking/supplier-lists/template                         the blank DMC list                 (supply.read)
//   POST /booking/supplier-lists[?dry_run=false]                  count-only by default; apply needs  (supply.write)
//                                                                 the sha256 of the count-only run
//
// Apply creates the new suppliers pending activation, fills the matched ones and hides the old suppliers a row
// replaces (never deleted). Conflicting and invalid rows are skipped and listed.

import { BFF_BASE, bkSend } from "./client";

export type ListRowStatus = "new" | "matched" | "unchanged" | "conflicting" | "invalid";

export interface ListRow {
  row: number;
  status: ListRowStatus;
  company_name: string | null;
  country_code: string | null;
  supplier_code: string | null;
  changes: string[];
  problems: string[];
  notes: string[];
  replaces: string[];
}

export interface ListResult {
  dry_run: boolean;
  sha256: string;
  filename: string | null;
  counts: Record<ListRowStatus | "rows" | "skipped" | "to_hide", number>;
  ignored_headers: string[];
  rows: ListRow[];
}

/** The blank DMC list, as a Blob to save. */
async function template(): Promise<Blob> {
  const res = await fetch(`${BFF_BASE}/supplier-lists/template`, { cache: "no-store" });
  if (!res.ok) throw new Error("The template could not be downloaded.");
  return res.blob();
}

export const supplierListApi = {
  template,
  /** The count-only run (no sha256) or the apply of the same file (the sha256 the count-only run returned). */
  run: (dataBase64: string, filename: string, sha256?: string) =>
    bkSend<ListResult>(`supplier-lists${sha256 ? "?dry_run=false" : ""}`, {
      body: { data_base64: dataBase64, filename, ...(sha256 ? { expected_sha256: sha256 } : {}) },
    }),
};
