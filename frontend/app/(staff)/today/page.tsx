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
// AA-1394 (root ADR 0025 decision 5): GET /booking/today/owner says whether the caller is the business owner (her CIS
// marker, read server side) or the tech lead's preview (`?view=owner`). For her the page is OwnerToday ("Only you
// decide" first, then her other queues, money this month, funnel, sellable tours, pilot agencies). Nothing is drawn
// under the header until that answer is in (one small read), so the band never pushes the list down.

import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { myWorkApi } from "@/lib/api/myWork";
import { ownerTodayApi } from "@/lib/api/ownerToday";
import { wantsOwnerPreview } from "@/lib/ownerDecisions";
import { hasMyWork, hasPriceSetup } from "@/lib/myWork";
import { TODAY_ITEMS } from "@/lib/todayRows";
import { PageFrame, SkeletonBar, staffDisplay, useStaff } from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useT } from "@/ui/core/useI18n";
import { OwnerToday } from "./_parts/OwnerToday";
import { PriceSetupCard } from "./_parts/PriceSetupCard";
import { SalesBlock } from "./_parts/SalesBlock";
import { TodayInbox } from "./_parts/TodayInbox";
import { TodayKpis } from "./_parts/TodayKpis";
import { MSG } from "./_parts/TodayInbox.messages";

/** Holds the room of the list while the page learns whose Today it is. */
function Waiting() {
  return (
    <div aria-busy="true" data-testid="today-waiting" className="flex min-h-[320px] flex-col gap-3">
      <SkeletonBar h={20} w="40%" />
      <SkeletonBar h={56} />
      <SkeletonBar h={56} />
      <SkeletonBar h={56} />
    </div>
  );
}

/** The reads of the page: whose Today it is (owner read), the My work summary and the price setup progress. The price
 *  setup waits for the owner read and is not asked for her (her page has no price setup card). */
function useTodayReads(permissions: readonly string[], preview: boolean) {
  const inbox = hasMyWork(permissions);
  const pricing = hasPriceSetup(permissions);
  const owner = useQuery({
    queryKey: ["owner-today", preview],
    queryFn: () => ownerTodayApi.get(preview),
    retry: retryUnlessClientError,
  });
  const work = useQuery({
    queryKey: ["my-work", "today"],
    queryFn: () => myWorkApi.today(TODAY_ITEMS),
    enabled: inbox,
    retry: retryUnlessClientError,
  });
  const setup = useQuery({
    queryKey: ["my-work", "price-setup"],
    queryFn: myWorkApi.priceSetup,
    enabled: pricing && !owner.isPending && !owner.data?.viewer,
    retry: retryUnlessClientError,
  });
  return { inbox, pricing, owner, work, setup };
}

type Reads = ReturnType<typeof useTodayReads>;

/** The Today of everyone but the business owner (AA-1318). */
function OrdinaryToday({ inbox, pricing, work, setup }: Reads) {
  const settled = (!inbox || !work.isPending) && (!pricing || !setup.isPending);
  return (
    <>
      {inbox ? <TodayInbox q={work} /> : null}
      {settled ? (
        <>
          <TodayKpis />
          {pricing ? <PriceSetupCard q={setup} /> : null}
          <SalesBlock />
        </>
      ) : null}
    </>
  );
}

function TodayBody(reads: Reads) {
  if (reads.owner.isPending) return <Waiting />;
  const owner = reads.owner;
  if (owner.isSuccess && owner.data.viewer) return <OwnerToday owner={owner} work={reads.work} inbox={reads.inbox} />;
  return <OrdinaryToday {...reads} />;
}

export default function TodayPage() {
  const tr = useT(MSG);
  const staff = useStaff();
  const { name } = staffDisplay(staff);
  const reads = useTodayReads(staff.permissions, wantsOwnerPreview(useSearchParams()));
  return (
    <PageFrame title={tr("Today")} description={tr("Welcome back, {0}. What waits on you, the most urgent first.", name)}>
      <TodayBody {...reads} />
    </PageFrame>
  );
}
