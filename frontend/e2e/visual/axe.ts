// e2e/visual/axe.ts
// AA-1201 scope 4 (accessibility in CI) — axe on every page the visual run opens on the mocked `next start` (staff
// pages, public pages, the kit gallery), at both viewports and in both themes. The spec records; it never fails on a
// finding: the visual workflow's step "Accessibility gate (axe)" compares the records with e2e/visual/axe-baseline.json
// through the kit core ratchet (ui/core/axe-gate.mjs, the same file as CIS), and a new serious / critical finding turns
// the merge-queue run red. Records hold rule, impact, a normalised selector and its hash only (no page HTML, no text).
// VISUAL_AXE=0 skips the recording (a local run that only wants the layout checks).
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { axeRunOptions, pageKey, writeAxeRecord } from "../../ui/core/axe-gate.mjs";

/** The records folder the gate step reads (uploaded with the visual artifact). */
export const A11Y_DIR = path.join(__dirname, "results", "a11y");

/** Run axe (WCAG 2.x A + AA rules with the ancestry paths the baseline keys hash: `axeRunOptions()`) on the open page
 *  and record it under the page key of `pagePath` (the path the run asked for, so a redirect does not move the key)
 *  and `variant` (`1440 light`). An axe error is logged, never thrown: the page is then not checked this run. */
export async function recordAxe(page: Page, pagePath: string, variant: string): Promise<void> {
  if (process.env.VISUAL_AXE === "0") return;
  try {
    const results = await new AxeBuilder({ page }).options(axeRunOptions()).analyze();
    writeAxeRecord(A11Y_DIR, pageKey(pagePath, variant), results);
  } catch (err) {
    console.warn(`axe: ${pagePath} [${variant}] not checked: ${(err as Error).message}`);
  }
}
