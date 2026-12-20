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
// In the preview both reads (the band and the list under it) are the business owner's queues, his own work included.
// AA-1392: "Your job here" in the header opens the role guide (root docs/guides/roles-who-does-what.md, or its .vi.md
// copy in a Vietnamese UI) in the CIS docs reader at the signed-in person's section (lib/roleGuide.ts: the business
// owner from the owner read, else staff.admin, else trip_case.write, else the roles nobody holds today). It appears
// once the owner read has answered, so the link never changes under the pointer.
// AA-1434 (standard roles, tech lead S314): every queue and KPI tile opens a page the person can open (capabilities AND
// the role's tabs, lib/rbac.ts canSeePage), so a role sees only its own tiles and an administrator all of them. The case
// writer (the B2B desk) sees her own open cases first, as their own list "Your cases" above Needs you now (and not in
// it); the sales block no longer repeats them. The business owner sees only her decisions and the money (OwnerToday).

import { useQuery } from "@tanstack/react-query";
import { BookOpen } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { myWorkApi } from "@/lib/api/myWork";
import { ownerTodayApi } from "@/lib/api/ownerToday";
import { CIS_ADMIN_URL } from "@/lib/config";
import { wantsOwnerPreview } from "@/lib/ownerDecisions";
import { hasMyWork, hasPriceSetup, tileSpec } from "@/lib/myWork";
import { ROLE_GUIDE, roleGuideHref, roleGuideSection } from "@/lib/roleGuide";
import { ROLE_GUIDE_VI } from "@/lib/roleGuide.vi";
import { canSeePage } from "@/lib/rbac";
import { OWN_CASES_TILE, TODAY_ITEMS, hasOwnCases } from "@/lib/todayRows";
import { PageFrame, SkeletonBar, staffDisplay, useStaff } from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useLocalized, useT } from "@/ui/core/useI18n";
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
    refetchOnMount: "always", // back from a price version just approved on its page: never the count of before
    retry: retryUnlessClientError,
  });
  const work = useQuery({
    queryKey: ["my-work", "today", preview],
    queryFn: () => myWorkApi.today(TODAY_ITEMS, preview),
    refetchOnMount: "always",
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

const OWN = new Set([OWN_CASES_TILE]);

/** The Today of everyone but the business owner (AA-1318); AA-1434: the case writer's own cases first. */
function OrdinaryToday({ inbox, pricing, work, setup }: Reads) {
  const tr = useT(MSG);
  const { permissions, tabs } = useStaff();
  const own = inbox && hasOwnCases(permissions, tileSpec, (path) => canSeePage(permissions, path, tabs));
  const settled = (!inbox || !work.isPending) && (!pricing || !setup.isPending);
  return (
    <>
      {own ? <TodayInbox q={work} only={OWN} title={tr("Your cases")} testId="today-own-cases" /> : null}
      {inbox ? <TodayInbox q={work} exclude={own ? OWN : undefined} /> : null}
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

/** "Your job here": the role guide at the signed-in person's section, in the UI language (AA-1392). */
function RoleGuideLink({ owner, permissions }: { owner: Reads["owner"]; permissions: readonly string[] }) {
  const tr = useT(MSG);
  const doc = useLocalized({ en: ROLE_GUIDE, vi: ROLE_GUIDE_VI });
  if (owner.isPending) return null;
  const section = roleGuideSection(owner.data?.viewer === "business_owner", permissions);
  return (
    <a
      href={roleGuideHref(CIS_ADMIN_URL, doc, section)}
      target="_blank"
      rel="noopener noreferrer"
      title={tr("Open the role guide at your role: what you do, where to start and what only you approve (CIS docs)")}
      data-testid="today-role-guide-link"
      data-section={section}
      className="inline-flex items-center gap-1 whitespace-nowrap text-type-small font-semibold text-accent-deep hover:underline"
    >
      <BookOpen size={12} aria-hidden="true" /> {tr("Your job here")}
    </a>
  );
}

function TodayBody(reads: Reads) {
  if (reads.owner.isPending) return <Waiting />;
  const owner = reads.owner;
  if (owner.isSuccess && owner.data.viewer) return <OwnerToday owner={owner} work={reads.work} />;
  return <OrdinaryToday {...reads} />;
}

export default function TodayPage() {
  const tr = useT(MSG);
  const staff = useStaff();
  const { name } = staffDisplay(staff);
  const reads = useTodayReads(staff.permissions, wantsOwnerPreview(useSearchParams()));
  return (
    <PageFrame
      title={tr("Today")}
      description={tr("Welcome back, {0}. What waits on you, the most urgent first.", name)}
      actions={<RoleGuideLink owner={reads.owner} permissions={staff.permissions} />}
    >
      <TodayBody {...reads} />
    </PageFrame>
  );
}
