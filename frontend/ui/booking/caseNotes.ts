// ui/booking/caseNotes.ts — AA-1319: the notes of a case's status changes as staff read them. The backend writes some for
// itself ("B2B confirm by <actor> of hold <id>", "B2B cancel by <actor> (<reason>); fee …"): the actor ids and the hold id
// are dropped, the reason and the fee are kept. Pure and import-free (caseNotes.test.mjs); useCaseNote.ts puts it in words.

export interface CaseFee {
  amount: string;
  currency: string;
  /** The percentage of the cancellation schedule. */
  pct: string;
  /** With supplier fees passed on: the schedule's own amount and the supplier fees. */
  passed: { policy: string; suppliers: string } | null;
}

export interface CaseNote {
  /** The reason code of an agency cancel ("agency_cancelled"). */
  cancelReason: string | null;
  fee: CaseFee | null;
  /** The rest of the note, without staff ids. */
  text: string;
}

export type StaffNames = Readonly<Record<string, string>>;

const CONFIRM = /^B2B confirm by [\s\S]*$/;
const CANCEL = /^B2B cancel by [\s\S]*? \(([a-z_]+)\)(?:; )?([\s\S]*)$/;
const FEE = /^fee ([\d.]+)% = ([\d.]+) ([A-Z]{3})$/;
const FEE_PASSED = /^fee ([\d.]+) ([A-Z]{3}) \(schedule ([\d.]+)% = ([\d.]+), supplier fees passed on ([\d.]+)\)$/;
const STAFF_ID = /\b(?:staff:)?cog:([\w-]*)/gi;

/** Id -> name of everyone assigned to the case, by the bare id (lower case, no "cog:"). */
export function staffNames(rows: readonly { id: string; name: string | null }[]): StaffNames {
  return Object.fromEntries(rows.filter((r) => r.name).map((r) => [r.id.replace(/^cog:/i, "").toLowerCase(), r.name as string]));
}

/** A text without "cog:<id>": the person's name when known, else `unknown`. */
export function nameStaff(text: string, names: StaffNames, unknown: string): string {
  return text.replace(STAFF_ID, (_, id: string) => names[id.toLowerCase()] ?? unknown);
}

function parseFee(text: string): CaseFee | null {
  const plain = FEE.exec(text);
  if (plain) return { pct: plain[1]!, amount: plain[2]!, currency: plain[3]!, passed: null };
  const m = FEE_PASSED.exec(text);
  return m ? { amount: m[1]!, currency: m[2]!, pct: m[3]!, passed: { policy: m[4]!, suppliers: m[5]! } } : null;
}

export function parseCaseNote(note: string | null | undefined): CaseNote | null {
  const raw = (note ?? "").trim();
  if (!raw || CONFIRM.test(raw)) return null;
  const cancel = CANCEL.exec(raw);
  if (!cancel) return { cancelReason: null, fee: null, text: raw };
  const fee = parseFee(cancel[2]!);
  return { cancelReason: cancel[1]!, fee, text: fee ? "" : cancel[2]! };
}

function statusOf(side: unknown): string | null {
  const s = typeof side === "object" && side !== null ? (side as { status?: unknown }).status : null;
  return typeof s === "string" ? s : null;
}

/** A status row of the activity feed: its two statuses and the note behind the server's "a -> b: " prefix. */
export function statusMove(row: { before: unknown; after: unknown; summary: string | null }): { from: string | null; to: string; note: string } | null {
  const to = statusOf(row.after);
  if (!to) return null;
  const from = statusOf(row.before);
  const prefix = `${from ?? "opened"} -> ${to}`;
  const summary = row.summary ?? "";
  return { from, to, note: summary.startsWith(prefix) ? summary.slice(prefix.length).replace(/^: /, "") : summary };
}
