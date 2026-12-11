// app/supplier-answer/[token]/page.tsx — AA-1411: the DMC's answer page, public (proxy.ts PUBLIC_PATHS: no staff
// session). The server reads the page state from the Booking API (lib/supplierLinkServer.ts); the client view sends the
// answer (SupplierAnswerView.tsx). Never indexed, never cached, no referrer leaves the page (the token is in its path).

import type { Metadata } from "next";
import { loadLinkPage } from "@/lib/supplierLinkServer";
import { StandaloneFrame } from "@/ui/local/StandaloneFrame";
import { SupplierAnswerView } from "./SupplierAnswerView";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Answer a booking request",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function SupplierAnswerPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const page = await loadLinkPage(token);
  return (
    <StandaloneFrame theme="light" className="bg-bg px-3 py-6 sm:px-4 sm:py-10">
      <SupplierAnswerView token={token} initial={page} />
    </StandaloneFrame>
  );
}
