// lib/api/supplierList.ts
// AA-1430 — the real DMC list (backend app/suppliers/list_import.py, list_batches.py): many suppliers in one sheet.
//
//   GET  /booking/supplier-lists/template                         the blank DMC list                 (supply.read)
//   POST /booking/supplier-lists[?dry_run=false]                  count-only by default (supply.read); apply needs the
//                                                                 sha256 of the count-only run         (supply.write)
//   GET  /booking/supplier-lists/batches                          the latest imports                  (supply.read)
//   POST /booking/supplier-lists/batches/{id}/undo                undo one import                     (supply.write)
//
// Apply creates the new suppliers pending activation, writes the chosen fields of the matched ones and hides the old
// suppliers a row replaces (never deleted). Possible duplicates wait for the person (link or create new); conflicting
// and invalid rows are skipped and listed. Every apply is one batch that "Undo this batch" reverts.

import { BFF_BASE, bkGet, bkSend } from "./client";

export type ListRowStatus = "new" | "matched" | "unchanged" | "possible_duplicate" | "conflicting" | "invalid";
export type DiffKind = "fill" | "add" | "replace";
export type DiffValue = string | string[] | null;

export interface ListDiff {
  field: string;
  old: DiffValue;
  new: DiffValue;
  kind: DiffKind;
}

export interface ListCandidate {
  code: string;
  company_name: string;
  country_code: string | null;
  similarity: number;
  by: string;
  /** A hidden supplier without a replacement: linking the row shows it again. */
  hidden: boolean;
}

export interface ListRow {
  row: number;
  status: ListRowStatus;
  company_name: string | null;
  country_code: string | null;
  supplier_code: string | null;
  matched_by: string | null;
  changes: string[];
  diff: ListDiff[];
  candidates: ListCandidate[];
  resolution: string | null;
  problems: string[];
  notes: string[];
  /** What the row states that has no field of its own (place, payment terms, website remark): kept in the notes. */
  note_lines: string[];
  /** A possible duplicate: why it cannot be created as a new supplier (null: it can). */
  create_blocked: string | null;
  replaces: string[];
  /** Suppliers hidden earlier that point to a replaced one: apply points them to the row's supplier. */
  repoints: string[];
  /** The ids of the suppliers in `replaces` and `repoints` (a code can name another company after a renumbering). */
  hide_ids: string[];
  /** The company name of each code in `replaces` and `repoints`. */
  names: Record<string, string>;
  /** The status as counted, before any decision (what the confirmation shows). */
  bucket: ListRowStatus;
  unhide: boolean;
  action: string;
  written: string[];
}

export interface ListApplied {
  created: number;
  updated: number;
  hidden: number;
  shown_again: number;
  repointed: number;
  skipped_by_choice: number;
}

export interface ListResult {
  dry_run: boolean;
  sha256: string;
  filename: string | null;
  counts: Record<ListRowStatus | "rows" | "skipped" | "to_hide" | "bank_ignored", number> & { applied?: ListApplied };
  batch: { id: string; changes: number } | null;
  ignored_headers: string[];
  bank_headers: string[];
  template_version: number;
  rows: ListRow[];
}

/** One row's answer: `match` for a possible duplicate ("new" or a candidate code), `update` for a matched supplier. */
export interface ListDecision {
  row: number;
  match?: string;
  update?: "all" | "skip" | string[];
  /** What the confirmation showed (`hides`: supplier ids); apply refuses (409, count again) when the row changed. */
  expect: { bucket: ListRowStatus; diff: string[]; hides: string[] };
}

export interface ListBatch {
  id: string;
  file_sha256: string;
  filename: string | null;
  counts: ListResult["counts"];
  created_by: string;
  created_at: string;
  undone_by: string | null;
  undone_at: string | null;
  changes: number;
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
  run: (dataBase64: string, filename: string, sha256?: string, decisions?: ListDecision[]) =>
    bkSend<ListResult>(`supplier-lists${sha256 ? "?dry_run=false" : ""}`, {
      body: {
        data_base64: dataBase64,
        filename,
        ...(sha256 ? { expected_sha256: sha256 } : {}),
        ...(decisions?.length ? { decisions } : {}),
      },
    }),
  batches: () => bkGet<{ items: ListBatch[] }>("supplier-lists/batches"),
  undo: (batchId: string) => bkSend<ListBatch>(`supplier-lists/batches/${encodeURIComponent(batchId)}/undo`, { body: {} }),
};
