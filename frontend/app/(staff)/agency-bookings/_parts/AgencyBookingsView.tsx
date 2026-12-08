"use client";
// app/(staff)/agency-bookings/_parts/AgencyBookingsView.tsx — the Agency bookings page: the list and the "New agency
// booking" form of the B2B desk's former tab (../../b2b-desk/_parts/AgencyBookingsTab.tsx), with the desk's "Show test
// data" switch (URL `test`), a link back to the B2B desk and the count of prices waiting for a second person.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { b2bDeskApi } from "@/lib/api/b2bDesk";
import { PageFrame, Section, Switch, useUrlFilters } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { AgencyBookingsTab } from "../../b2b-desk/_parts/AgencyBookingsTab";
import { MSG } from "./AgencyBookingsView.messages";

export function AgencyBookingsView() {
  const t = useT(MSG);
  const { get, set } = useUrlFilters();
  const includeTest = get("test") === "1";
  const summary = useQuery({
    queryKey: ["b2b-desk", "summary", includeTest],
    queryFn: () => b2bDeskApi.summary(includeTest),
  });
  const waiting = summary.data?.agency_bookings?.awaiting_approval ?? 0;
  return (
    <PageFrame
      title={t("Agency bookings")}
      description={t("Bookings AA staff enter for an agency that wrote by e-mail or chat. A price below the floor waits for a second person.")}
      actions={
        <span className="flex items-center gap-3 text-type-small text-body">
          <Link className="font-medium text-accent-deep hover:underline" href="/b2b-desk">
            {t("B2B desk")}
          </Link>
          <Switch checked={includeTest} onChange={(on) => set("test", on ? "1" : null)} label={t("Show test data")} />
          <span aria-hidden="true">{t("Show test data")}</span>
        </span>
      }
    >
      {waiting > 0 && (
        <p className="text-type-small text-body" data-testid="agency-bookings-waiting">
          {t("{0} price(s) below the floor wait for approval", waiting)}
        </p>
      )}
      <Section>
        <AgencyBookingsTab />
      </Section>
    </PageFrame>
  );
}
