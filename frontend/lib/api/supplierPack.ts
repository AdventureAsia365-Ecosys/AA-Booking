// lib/api/supplierPack.ts
// AA-1187 step 2 — the supplier pack (backend app/suppliers/pack_import.py): one workbook per supplier.
//
//   GET  /booking/supplier-packs/template            the blank pack with the live codes      (supply.read)
//   POST /booking/supplier-packs[?dry_run=true]      Check, then Import (.xlsx as base64)     (supply.write)
//
// The import creates the supplier pending activation, its hotels, room types and services, a draft contract with its
// rates and terms. A second person activates the supplier (its pack hotels and services go live with it) and
// publishes the contract.

import { BFF_BASE, bkSend } from "./client";
import type { RateCheck, RateSheetProblem } from "./suppliers";
import type { IsoDate } from "./types";

export type PackProblem = RateSheetProblem;
export type PackAction = "created" | "updated" | "unchanged" | "linked" | "matched" | "added" | "replaced";
export type PackKind = "supplier" | "hotel" | "room_type" | "service";

export interface PackResultRow {
  sheet: string;
  row: number | null;
  kind: PackKind;
  item: string;
  action: PackAction;
  /** null on a Check for a record it would create (the import takes the next code). */
  code: string | null;
}

export interface PackResult {
  dry_run: boolean;
  supplier: { id: string | null; code: string | null; company_name: string; status: string; action: PackAction };
  results: PackResultRow[];
  counts: Record<string, number>;
  contract: {
    id: string | null;
    action: PackAction;
    terms: boolean;
    title: string;
    reference: string | null;
    valid_from: IsoDate;
    valid_to: IsoDate | null;
    currency: string;
    status: string;
  } | null;
  rates: number;
  checks: RateCheck[];
  notes: string[];
  skipped_example_rows: { sheet: string; row: number }[];
  ignored_sheets: string[];
}

/** The blank supplier pack, as a Blob to save. */
async function template(): Promise<Blob> {
  const res = await fetch(`${BFF_BASE}/supplier-packs/template`, { cache: "no-store" });
  if (!res.ok) throw new Error("The template could not be downloaded.");
  return res.blob();
}

export const supplierPackApi = {
  template,
  /** Check (dryRun: nothing is written) or import a filled supplier pack. */
  importPack: (dataBase64: string, filename: string, dryRun: boolean) =>
    bkSend<PackResult>(`supplier-packs${dryRun ? "?dry_run=true" : ""}`, { body: { data_base64: dataBase64, filename } }),
};
