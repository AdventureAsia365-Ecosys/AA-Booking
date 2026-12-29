// lib/policySections.ts — AA-1320: which parameters each section of Pricing > Policy shows. Pure
// (lib/policySections.test.mjs): the page opens one section at a time (URL `section`), lists the parameters no code reads
// yet ("planned") after the ones in use, and counts the open changes of a section for its rail entry.

import { SECTIONS, type PolicyParam } from "./api/policyParams";

export interface SectionGroup {
  section: string;
  /** The parameters a code path reads today. */
  used: PolicyParam[];
  /** Stored for a later step: no code reads the value today (`in_use` false). */
  planned: PolicyParam[];
  /** The whole section is planned (still true when a search shows only a part of it). */
  allPlanned: boolean;
  /** Open changes (a draft or a change waiting for approval) of the section. */
  waiting: number;
}

/** How many parameters have an open change: a draft its maker has to send, or a pending one somebody has to decide. */
export function waitingCount(params: Pick<PolicyParam, "open">[]): number {
  return params.filter((p) => p.open !== null).length;
}

/** The sections with at least one parameter, in the page's order. A section this page does not know yet comes last, so
 *  a parameter is never lost. */
export function groupSections(items: PolicyParam[]): SectionGroup[] {
  const order = new Set<string>([...SECTIONS, ...items.map((p) => p.section)]);
  return [...order].flatMap((section) => {
    const params = items.filter((p) => p.section === section);
    if (!params.length) return [];
    const used = params.filter((p) => p.in_use);
    return [{ section, used, planned: params.filter((p) => !p.in_use), allPlanned: used.length === 0, waiting: waitingCount(params) }];
  });
}

/** The section of the URL, else (missing, unknown or empty) the first one with parameters; null without any. */
export function pickSection(urlValue: string, groups: SectionGroup[]): SectionGroup | null {
  return groups.find((g) => g.section === urlValue) ?? groups[0] ?? null;
}

/** The sections with a matching parameter, each with its matching parameters only. */
export function matchingSections(groups: SectionGroup[], matches: (p: PolicyParam) => boolean): SectionGroup[] {
  return groups
    .map((g) => ({ ...g, used: g.used.filter(matches), planned: g.planned.filter(matches) }))
    .filter((g) => g.used.length + g.planned.length > 0);
}
