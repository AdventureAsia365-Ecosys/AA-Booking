// app/(staff)/hotels/[code]/page.tsx: one hotel's page (AA-1325; UI audit S300 §3.2 `/hotels`: table first, a hotel
// page with tabs, the drawer only a quick look). `code` is the HTL- code (or the UUID). Server shell for the metadata;
// the page is the client view in _parts.

import type { Metadata } from "next";
import { HotelDetailView } from "../_parts/HotelDetailView";

export const metadata: Metadata = { title: "Hotel" };

export default async function HotelPage({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  return <HotelDetailView refParam={code} />;
}
