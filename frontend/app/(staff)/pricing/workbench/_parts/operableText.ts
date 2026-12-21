// app/(staff)/pricing/workbench/_parts/operableText.ts — one can-operate finding in the UI language (AA-1149).
// The server sends English details ("night 2 has no hotel"); the known keys are rebuilt here from the key so the
// Vietnamese UI reads them in Vietnamese; any other finding keeps the server text.
import type { OperableFinding, OperableStatus } from "@/lib/api/operability";

export type FindingKey =
  | "Night {0} has no hotel"
  | "Supplier {0} is not active"
  | "The operating DMC {0} is not active"
  | "Day {0}: the hotel moves with no transfer";

export type AllowKey =
  | "Agencies can buy this tour until the exception ends"
  | "Exception saved, but agencies still cannot buy this tour: a missing rate or an inactive item remains";

/** The toast after "Allow sale", from the status the server returns: an exception covers N1 / N3 only, so a tour
 * with a missing rate or an inactive room type, hotel or service stays blocked (AA-1149 review). */
export function allowOutcome(status: OperableStatus): { tone: "success" | "info"; key: AllowKey } {
  return status === "blocked"
    ? { tone: "info", key: "Exception saved, but agencies still cannot buy this tour: a missing rate or an inactive item remains" }
    : { tone: "success", key: "Agencies can buy this tour until the exception ends" };
}

export function findingText(f: OperableFinding, t: (key: FindingKey, value: string) => string): string {
  const [rule, kind, value] = f.key.split(":");
  if (rule === "N1" && kind === "night") return t("Night {0} has no hotel", value);
  if (rule === "N3" && kind === "supplier") return t("Supplier {0} is not active", value);
  // AA-1455: the tour's operating DMC (the trip plan's supplier) is pending, inactive or suspended: never overridable.
  if (rule === "N3" && kind === "operator") return t("The operating DMC {0} is not active", value);
  if (rule === "N4" && kind === "day") return t("Day {0}: the hotel moves with no transfer", value);
  return f.detail.charAt(0).toUpperCase() + f.detail.slice(1);
}

/** AA-1258 (S300 audit J-04): one line of the can-operate check in the Price setup drawer. Nights without a hotel (N1)
 *  that follow each other become one range ("Nights 3 to 14 have no hotel") instead of a line per night; every other
 *  finding stays its own line. */
export type FindingLine =
  | { kind: "nights"; key: string; level: OperableFinding["level"]; covered: boolean; from: number; to: number }
  | { kind: "finding"; key: string; finding: OperableFinding };

function nightOf(f: OperableFinding): number | null {
  const [rule, kind, value] = f.key.split(":");
  const n = Number(value);
  return rule === "N1" && kind === "night" && Number.isInteger(n) ? n : null;
}

/** Night numbers as ranges of consecutive nights: [5, 1, 2, 3] -> [[1, 3], [5, 5]] (sorted, duplicates dropped). */
export function nightRanges(nights: readonly number[]): [number, number][] {
  const sorted = [...new Set(nights)].sort((a, b) => a - b);
  const out: [number, number][] = [];
  for (const n of sorted) {
    const last = out[out.length - 1];
    if (last && n === last[1] + 1) last[1] = n;
    else out.push([n, n]);
  }
  return out;
}

/** The findings as lines, in the server's order: the nights of one level and covered state become their ranges, at the
 *  place of the first of those nights. A covered night never joins an open one. */
export function groupFindings(findings: readonly OperableFinding[]): FindingLine[] {
  const nights = new Map<string, { level: OperableFinding["level"]; covered: boolean; list: number[] }>();
  for (const f of findings) {
    const n = nightOf(f);
    if (n === null) continue;
    const group = `${f.level}|${f.covered}`;
    const entry = nights.get(group) ?? { level: f.level, covered: f.covered, list: [] };
    entry.list.push(n);
    nights.set(group, entry);
  }
  const out: FindingLine[] = [];
  const placed = new Set<string>();
  for (const f of findings) {
    if (nightOf(f) === null) {
      out.push({ kind: "finding", key: f.key, finding: f });
      continue;
    }
    const group = `${f.level}|${f.covered}`;
    const entry = nights.get(group);
    if (!entry || placed.has(group)) continue;
    placed.add(group);
    for (const [from, to] of nightRanges(entry.list)) {
      out.push({ kind: "nights", key: `N1:nights:${group}:${from}-${to}`, level: entry.level, covered: entry.covered, from, to });
    }
  }
  return out;
}
