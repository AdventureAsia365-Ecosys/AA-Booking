// app/(staff)/suppliers/rate-sheets/[id]/page.tsx: Rate sheet review (wave 2, UI spec §3; not drawn (ADR 0005)).
// Registered now (Nghiệp S236 decision 3); renders its layout frame and "Coming in wave 2" until built. Server shell for
// the metadata; the translated frame is the client view in ../../_parts (a Server Component must not call useT:
// lib/serverClientHooks.test.mjs). The placeholder reads no rate sheet, so any id renders the same frame.

import type { Metadata } from "next";
import { RateSheetReviewView } from "../../_parts/RateSheetReviewView";

export const metadata: Metadata = { title: "Rate sheet review" };

export default function SuppliersRateSheetsIdPage() {
  return <RateSheetReviewView />;
}
