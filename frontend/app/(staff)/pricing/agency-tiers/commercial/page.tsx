// app/(staff)/pricing/agency-tiers/commercial/page.tsx: one agency's Commercial panel (AA-1189 D2, bk-079): tier, rate
// cards, assortment rules with maker-checker and a preview of what the agency sees (?partner=<id>).
// Server shell for the metadata; the page itself is the client view in ../_parts.

import type { Metadata } from "next";
import { CommercialView } from "../_parts/CommercialView";

export const metadata: Metadata = { title: "Agency commercial terms" };

export default function AgencyCommercialPage() {
  return <CommercialView />;
}
