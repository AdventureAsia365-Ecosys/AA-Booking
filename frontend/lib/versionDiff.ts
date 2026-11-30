// lib/versionDiff.ts — AA-1189 (S299 live check): the frozen diff and impact of a price list version as the Versions
// drawer reads them. A version bk-054 migrated from the price history froze `{"rows": [], "migrated": true}` and
// `{"migrated": true}` (no summary, no removed rows, no highlight threshold, no impact counts), and a diff frozen before
// a later field was added lacks that field: every field is optional here, so the drawer never reads one that is
// missing. No imports, so lib/versionDiff.test.mjs runs it under node.

export interface DiffShape<Row, Removed> {
  rows?: Row[] | null;
  removed?: Removed[] | null;
  summary?: { up: number; down: number; added: number; removed: number } | null;
  highlight_pct?: string | null;
  component_basis?: boolean;
  migrated?: boolean;
}

export interface ImpactShape {
  open_quotes?: number;
  departures?: number;
  b2b_rows_changed?: number;
  migrated?: boolean;
}

export interface SafeDiff<Row, Removed> {
  /** bk-054 migrated the version from the price history: there is no line-by-line diff to show. */
  migrated: boolean;
  rows: Row[];
  removed: Removed[];
  summary: { up: number; down: number; added: number; removed: number } | null;
  highlightPct: string | null;
  componentBasis: boolean | undefined;
}

/** The diff with every list present (empty when missing); null when the version has no diff (a draft). */
export function safeDiff<Row, Removed>(diff: DiffShape<Row, Removed> | null | undefined): SafeDiff<Row, Removed> | null {
  if (!diff) return null;
  const summary = diff.summary;
  const complete = summary && [summary.up, summary.down, summary.added, summary.removed].every((n) => typeof n === "number");
  return {
    migrated: diff.migrated === true,
    rows: diff.rows ?? [],
    removed: diff.removed ?? [],
    summary: complete ? summary : null,
    highlightPct: diff.highlight_pct ?? null,
    componentBasis: diff.component_basis,
  };
}

/** The impact counts, or null when there are none to show (a migrated version, or counts missing). */
export function safeImpact(impact: ImpactShape | null | undefined): { quotes: number; departures: number; b2b: number } | null {
  if (!impact || impact.migrated === true) return null;
  const { open_quotes: quotes, departures, b2b_rows_changed: b2b } = impact;
  if (typeof quotes !== "number" || typeof departures !== "number" || typeof b2b !== "number") return null;
  return { quotes, departures, b2b };
}
