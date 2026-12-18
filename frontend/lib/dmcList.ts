// lib/dmcList.ts — AA-1430 (tech lead 18/12): the DMC list confirmation choices and the CSV error report, without React.
//
// - Every matched supplier starts with its "fill" and "add" fields ticked and its "replace" fields unticked (a stored
//   value is replaced only when the person ticks it, the API default too); "Update all" ticks every field, "Skip"
//   leaves the row out (Replaces too).
// - A possible duplicate waits for an answer: "new" (create a supplier) or a candidate's code (link); no answer = the
//   row is skipped. The import never merges on its own.
// - The error report lists every row apply leaves out or that carries a note, one line each, safe for a spreadsheet
//   (a cell that starts with = + - @ is quoted with a leading apostrophe).

import type { ListDecision, ListDiff, ListRow, ListRowStatus } from "./api/supplierList";

export interface RowChoice {
  skip: boolean;
  fields: string[];
  match: string; // "" = no answer yet, "new", or a candidate's supplier code
}

export type Choices = Record<number, RowChoice>;

/** The rows the confirmation dialog lists: matched suppliers with changes, and possible duplicates. */
export function rowsToConfirm(rows: ListRow[]): ListRow[] {
  return rows.filter((r) => (r.status === "matched" && r.diff.length > 0) || r.status === "possible_duplicate");
}

export function defaultFields(diff: ListDiff[]): string[] {
  return diff.filter((d) => d.kind !== "replace").map((d) => d.field);
}

export function initialChoices(rows: ListRow[]): Choices {
  const out: Choices = {};
  for (const r of rowsToConfirm(rows)) out[r.row] = { skip: false, fields: defaultFields(r.diff), match: "" };
  return out;
}

function matchedDecision(r: ListRow, c: RowChoice): ListDecision {
  if (c.skip) return { row: r.row, update: "skip" };
  const all = r.diff.length > 0 && r.diff.every((d) => c.fields.includes(d.field));
  return { row: r.row, update: all ? "all" : r.diff.map((d) => d.field).filter((f) => c.fields.includes(f)) };
}

/** The `decisions` of the apply request. */
export function decisionsFrom(rows: ListRow[], choices: Choices): ListDecision[] {
  const out: ListDecision[] = [];
  for (const r of rowsToConfirm(rows)) {
    const c = choices[r.row];
    if (!c) continue;
    if (r.status === "matched") out.push(matchedDecision(r, c));
    else if (c.match) out.push({ row: r.row, match: c.match });
  }
  return out;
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
      reasons: csvSafe([...r.problems, ...r.notes, ...r.candidates.map((c) => `possible duplicate: ${c.code} ${c.company_name} (${c.similarity}%)`)].join("; ")),
    }));
}
