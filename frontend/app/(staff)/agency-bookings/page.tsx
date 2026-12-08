// app/(staff)/agency-bookings/page.tsx: B2B → Agency bookings (AA-1075 bookings staff enter for an agency, and
// prices below the floor to approve). Its own page since the B2B desk became an inbox of what agencies wait on (UI/UX
// audit of 01/12/2026: data entry, not a queue); /b2b-desk?tab=agency-bookings redirects here.

import type { Metadata } from "next";
import { AgencyBookingsView } from "./_parts/AgencyBookingsView";

export const metadata: Metadata = { title: "Agency bookings" };

export default function AgencyBookingsPage() {
  return <AgencyBookingsView />;
}
