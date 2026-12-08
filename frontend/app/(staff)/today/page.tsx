"use client";
// app/(staff)/today/page.tsx — Today, the Booking staff landing page (AA-1318, root ADR 0025 decisions 1, 2 and 5;
// UI spec §4.2, Figma OVERVIEW). Was the Dashboard at `/`, which now redirects here (307, query kept, in
// proxy.ts so the redirect keeps the nonce CSP).
//
// Top to bottom:
// 1. "Needs you now" (TodayInbox): the person's queues by urgency band, the kit NeedsYouNow over the My work v2
//    summary (GET /booking/my-work/summary?items=5). Hidden for a role with no queue capability (a content creator).
// 2. At most four KPI tiles (TodayKpis), each a link to the list it counts; the profit tile carries the costed-only flag.
// 3. The price setup progress card (PriceSetupCard) for the price setup makers.
// 4. The sales block (SalesBlock): recent cases, pipeline, my queue; or the CIS catalog card.
// CLS < 0.1 (S300 audit: 0.169): the list keeps the room of its rows while loading, and everything under it is drawn
// only once the list and the price card have their answer (or failed), so the list growing never pushes content that
// is already on screen; the KPI tiles keep their hint line while loading.

import { useQuery } from "@tanstack/react-query";
import { myWorkApi } from "@/lib/api/myWork";
import { hasMyWork, hasPriceSetup } from "@/lib/myWork";
import { TODAY_ITEMS } from "@/lib/todayRows";
import { PageFrame, staffDisplay, useStaff } from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useT } from "@/ui/core/useI18n";
import { PriceSetupCard } from "./_parts/PriceSetupCard";
import { SalesBlock } from "./_parts/SalesBlock";
import { TodayInbox } from "./_parts/TodayInbox";
import { TodayKpis } from "./_parts/TodayKpis";
import { MSG } from "./_parts/TodayInbox.messages";

export default function TodayPage() {
  const tr = useT(MSG);
  const staff = useStaff();
  const { name } = staffDisplay(staff);
  const inbox = hasMyWork(staff.permissions);
  const pricing = hasPriceSetup(staff.permissions);
  const work = useQuery({
    queryKey: ["my-work", "today"],
    queryFn: () => myWorkApi.today(TODAY_ITEMS),
    enabled: inbox,
    retry: retryUnlessClientError,
  });
  const setup = useQuery({
    queryKey: ["my-work", "price-setup"],
    queryFn: myWorkApi.priceSetup,
    enabled: pricing,
    retry: retryUnlessClientError,
  });
  const settled = (!inbox || !work.isPending) && (!pricing || !setup.isPending);
  return (
    <PageFrame title={tr("Today")} description={tr("Welcome back, {0}. What waits on you, the most urgent first.", name)}>
      {inbox ? <TodayInbox q={work} /> : null}
      {settled ? (
        <>
          <TodayKpis />
          {pricing ? <PriceSetupCard q={setup} /> : null}
          <SalesBlock />
        </>
      ) : null}
    </PageFrame>
  );
}
