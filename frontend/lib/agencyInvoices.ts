// lib/agencyInvoices.ts
// AA-1321 — plain rules of the Agency billing pages (no React, no fetch; agencyInvoices.test.mjs): how a staff member
// is named on an invoice or payment, and the bulk "Issue selected" run over draft invoices.

/** Who did something, by name: the staff directory name, "A staff member" for a sign-in ref ("cog:…") without a name
 * (never the raw sign-in subject), any other stored ref as it is, "—" for nobody. */
export function staffLabel(ref: string | null | undefined, name: string | null | undefined): string {
  if (name?.trim()) return name.trim();
  return ref?.startsWith("cog:") ? "A staff member" : ref || "—";
}

/** The number series of an invoice kind (backend app/agency_billing/invoices.py SERIES). */
export const SERIES = { saas: "AAS", settlement: "AAT" } as const;

export interface IssuableDraft {
  id: string;
  status: string;
  invoice_kind: keyof typeof SERIES;
  currency: string;
  total: string;
}

export interface IssuePlan<T extends IssuableDraft> {
  /** Issued one after the other, in this order. */
  issue: T[];
  /** Drafts in a currency that is not enabled: never sent (the API refuses them too). */
  leftOut: T[];
  /** Drafts per number series, only the series with a draft. */
  bySeries: { series: string; count: number }[];
  /** The sum of the totals per currency, as a decimal string. */
  byCurrency: { currency: string; total: string }[];
}

/** What a bulk issue of the selected rows will do; anything that is not a draft is dropped. */
export function issuePlan<T extends IssuableDraft>(selected: readonly T[], currencyOk: (code: string) => boolean): IssuePlan<T> {
  const drafts = selected.filter((r) => r.status === "draft");
  const issue = drafts.filter((r) => currencyOk(r.currency));
  const series = new Map<string, number>();
  const cents = new Map<string, number>();
  for (const r of issue) {
    const s = SERIES[r.invoice_kind];
    series.set(s, (series.get(s) ?? 0) + 1);
    // Whole cents, so a sum never shows a binary rounding tail (0.1 + 0.2).
    cents.set(r.currency, (cents.get(r.currency) ?? 0) + Math.round(Number(r.total) * 100));
  }
  return {
    issue,
    leftOut: drafts.filter((r) => !currencyOk(r.currency)),
    bySeries: [...series].sort().map(([s, count]) => ({ series: s, count })),
    byCurrency: [...cents].sort().map(([currency, c]) => ({ currency, total: (c / 100).toFixed(2) })),
  };
}

export type IssueOutcome<T> =
  | { row: T; result: "issued"; number: string | null }
  /** The API refused it: nothing was issued. */
  | { row: T; result: "refused"; reason: string }
  /** No clear answer (5xx, network): the number may have been taken, so the person checks the invoice. */
  | { row: T; result: "unknown"; reason: string }
  | { row: T; result: "not_tried" };

/** Refusals about one draft (gone, no lines, below zero, currency): the next draft can still be issued. */
const ONE_DRAFT = new Set([404, 409, 422]);

function statusOf(e: unknown): number | null {
  const status = (e as { status?: unknown } | null)?.status;
  return typeof status === "number" ? status : null;
}

/** Issues the drafts one at a time, in order (each takes the next gap-free number). A refusal of one draft does not
 * stop the others; any other error (not allowed, 5xx, network) stops the run and the rest is "not_tried". */
export async function issueInOrder<T>(
  rows: readonly T[],
  issue: (row: T) => Promise<{ number: string | null }>,
  onProgress: (done: number) => void = () => {},
): Promise<IssueOutcome<T>[]> {
  const out: IssueOutcome<T>[] = [];
  for (const row of rows) {
    try {
      const got = await issue(row);
      out.push({ row, result: "issued", number: got.number });
    } catch (e) {
      const status = statusOf(e);
      const reason = e instanceof Error ? e.message : "Something went wrong";
      const answered = status !== null && status >= 400 && status < 500;
      out.push({ row, result: answered ? "refused" : "unknown", reason });
      if (status === null || !ONE_DRAFT.has(status)) {
        return [...out, ...rows.slice(out.length).map((r) => ({ row: r, result: "not_tried" as const }))];
      }
    }
    onProgress(out.length);
  }
  return out;
}
