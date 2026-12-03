// app/(staff)/suppliers/_parts/packagePreview.ts — AA-1360 (S303 live check): the rate-sheet Check lists the DMC
// packages of the Package sheet (one per tour) the API's dry run returns in `packages`. Pure (no React), so
// lib/rateSheetPackages.test.mjs runs it with node --test.
import type { RateSheetPackage } from "@/lib/api/suppliers";

export type PackageKind = "new" | "replaces" | "existing";

export interface PackageRow {
  key: string;
  /** the tour title, else its key */
  label: string;
  /** the key, shown beside a title (null when the label already is the key) */
  keyNote: string | null;
  kind: PackageKind;
  /** the package waits for an approver before it can price the tour */
  waitsForApproval: boolean;
  rates: number;
}

/** What the import does to each tour's package: a new package, one that replaces another DMC's, or new rates for the
 * DMC's existing package. Replacing wins over new (a new package of this DMC can still replace another DMC's). */
export function packageKind(p: RateSheetPackage): PackageKind {
  if (p.replaces_supplier_id) return "replaces";
  return p.package_new ? "new" : "existing";
}

export function packageRows(packages: RateSheetPackage[] | null | undefined): PackageRow[] {
  return (packages ?? []).map((p) => {
    const title = (p.title ?? "").trim();
    return {
      key: p.tour_key,
      label: title || p.tour_key,
      keyNote: title ? p.tour_key : null,
      kind: packageKind(p),
      waitsForApproval: p.package_status !== "active",
      rates: p.rates,
    };
  });
}
