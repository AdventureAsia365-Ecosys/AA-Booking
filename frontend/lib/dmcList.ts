// lib/dmcList.ts — AA-1430 (tech lead 18/12): the DMC list confirmation choices and the CSV error report, without React.
//
// - The dialog always opens before apply and lists every row apply acts on: new suppliers, matched ones with their
//   diff, the suppliers a row hides or re-points, and possible duplicates.
// - Every matched supplier starts with its "fill" and "add" fields ticked and its "replace" fields unticked (a stored
//   value is replaced only when the person ticks it); "Update all" ticks every field, "Skip" leaves the row out
//   (Replaces too). The request always names the fields shown and ticked (never "all" alone).
// - A possible duplicate waits for an answer: "new" (create a supplier) or a candidate's code (link; a hidden one is
//   shown again); no answer = the row is skipped. The import never merges on its own.
// - Every row's decision carries `expect` (bucket, diff as field:kind, ids of the suppliers to hide or re-point: a code
//   can change company): apply refuses with 409 when the row changed since the count, so nothing is written that the
//   person did not see.
// - The error report lists every row apply leaves out or that carries a note, one line each, safe for a spreadsheet
//   (a cell that starts with = + - @ is quoted with a leading apostrophe).

import type { ListDecision, ListDiff, ListRow, ListRowStatus } from "./api/supplierList";

export interface RowChoice {
  skip: boolean;
  fields: string[];
  match: string; // "" = no answer yet, "new", or a candidate's supplier code
}

export type Choices = Record<number, RowChoice>;

/** The rows the confirmation dialog lists: new suppliers, matched ones (changes, hides, re-points), possible
 *  duplicates. */
export function rowsToConfirm(rows: ListRow[]): ListRow[] {
  return rows.filter((r) => r.status === "new" || r.status === "matched" || r.status === "possible_duplicate");
}

/** What the dialog shows for a row, as the API compares it (backend Result.shown). */
export function shownOf(r: ListRow): ListDecision["expect"] {
  const diff = r.bucket === "matched" ? r.diff.map((d) => `${d.field}:${d.kind}`).sort() : [];
  return { bucket: r.bucket, diff, hides: [...r.hide_ids].sort() };
}

/** "SUP-000013 Old Saffron Co, SUP-000014 ...": a code alone does not say which company is hidden. */
export function withNames(r: ListRow, codes: string[]): string {
  return codes.map((c) => [c, r.names?.[c]].filter(Boolean).join(" ")).join(", ");
}

export function defaultFields(diff: ListDiff[]): string[] {
  return diff.filter((d) => d.kind !== "replace").map((d) => d.field);
}

export function initialChoices(rows: ListRow[]): Choices {
  const out: Choices = {};
  for (const r of rowsToConfirm(rows)) out[r.row] = { skip: false, fields: defaultFields(r.diff), match: "" };
  return out;
}

function rowDecision(r: ListRow, c: RowChoice | undefined): ListDecision {
  const expect = shownOf(r);
  if (r.status === "matched" && c?.skip) return { row: r.row, update: "skip", expect };
  if (r.status === "matched") return { row: r.row, update: r.diff.map((d) => d.field).filter((f) => c?.fields.includes(f)), expect };
  if (r.status === "possible_duplicate" && c?.match) return { row: r.row, match: c.match, update: [], expect };
  return { row: r.row, expect };
}

/** The `decisions` of the apply request: one per row, each with what the dialog showed. */
export function decisionsFrom(rows: ListRow[], choices: Choices): ListDecision[] {
  return rows.map((r) => rowDecision(r, choices[r.row]));
}

const LEFT_OUT: ReadonlySet<ListRowStatus> = new Set(["invalid", "conflicting", "possible_duplicate"]);

export interface ReportLine {
  row: number;
  status: ListRowStatus;
  company: string;
  country: string;
  supplier: string;
  reasons: string;
}

/** A spreadsheet never reads a report cell as a formula. */
export function csvSafe(text: string): string {
  return /^[=+\-@\t\r]/.test(text) ? `'${text}` : text;
}

/** The error report: the rows apply leaves out, and the rows with a note (e.g. bank details ignored). */
export function reportLines(rows: ListRow[]): ReportLine[] {
  return rows
    .filter((r) => LEFT_OUT.has(r.status) || r.notes.length > 0)
    .map((r) => ({
      row: r.row,
      status: r.status,
      company: csvSafe(r.company_name ?? ""),
      country: r.country_code ?? "",
      supplier: r.supplier_code ?? "",
      reasons: csvSafe([...r.problems, ...r.notes, ...(r.create_blocked ? [`cannot be created as new: ${r.create_blocked}`] : []), ...r.candidates.map((c) => `possible duplicate: ${c.code} ${c.company_name} (${c.similarity}%)`)].join("; ")),
    }));
}
