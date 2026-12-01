"use client";
// app/(staff)/suppliers/_parts/RateSheetReviewView.tsx — Rate sheet review (wave 2, UI spec §3; not drawn (ADR 0005)):
// the layout frame and "Coming in wave 2" until built. A client component because useT reads the UI language from the
// client provider; the route's page.tsx stays a server shell for the metadata (S300 Sentry: useT called from the
// server answered 500 for every id).

import { WaveFrame } from "@/ui/booking/WaveFrame";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./RateSheetReviewView.messages";

export function RateSheetReviewView() {
  const t = useT(MSG);
  return (
    <WaveFrame
      wave={2}
      title={t("Rate sheet review")}
      layout="detail"
      description={t("Check an uploaded rate sheet, then publish it. Publishing needs a second person (maker-checker).")}
      purpose={t("Validation errors per sheet and row, a preview of the parsed rates, and Publish for someone other than the uploader (ADR 0005 §7–8).")}
      tabs={[t("Validation"), t("Preview rows"), t("History")]}
      sections={[t("Rows"), t("Publish"), t("Upload")]}
      breadcrumbs={[{ label: t("Suppliers"), href: "/suppliers" }, { label: t("Rate sheet") }]}
    />
  );
}
