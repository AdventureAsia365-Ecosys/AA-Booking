"use client";
// app/(staff)/today/_parts/OwnerToday.tsx
// AA-1394 (root ADR 0025 decision 5, Note S308) — the business owner's Today, drawn when GET /booking/today/owner
// names a viewer (her CIS is_business_owner marker, read server side; or the tech lead's preview, `/today?view=owner`).
// Top to bottom: "Only you decide" with the CIS content row, her other queues (the ordinary Needs you now without the
// queues the band shows), money this month, the B2B funnel, sellable tours by country, the pilot agencies. The
// ordinary KPI tiles, price setup card and sales block are not shown to her: the money tiles take their place.

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import type { MyWorkSummary } from "@/lib/api/myWork";
import { decisionKeys, type OwnerToday as OwnerTodayData } from "@/lib/api/ownerToday";
import { tileHref, tileSpec } from "@/lib/myWork";
import { useT } from "@/ui/core/useI18n";
import { OwnerFunnelCard, OwnerMoney, OwnerPilots, OwnerSellableCard } from "./OwnerBusiness";
import { OwnerDecisions } from "./OwnerDecisions";
import { TodayInbox } from "./TodayInbox";
import { MSG } from "./OwnerToday.messages";

const INVOICES_KEY = "agency_invoices_overdue";

function PreviewNote() {
  const tr = useT(MSG);
  return (
    <div role="note" data-testid="owner-preview-note" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning-border bg-warning-soft px-4 py-2.5 text-type-small">
      <span>
        <strong>{tr("Preview of the business owner's Today")}</strong> · {tr("You see what she sees. Your own approvals still follow your own rights.")}
      </span>
      <Link href="/today" className="font-semibold text-accent-deep hover:underline">
        {tr("Back to my Today")}
      </Link>
    </div>
  );
}

export function OwnerToday({
  owner,
  work,
  inbox,
}: {
  owner: UseQueryResult<OwnerTodayData, unknown>;
  work: UseQueryResult<MyWorkSummary, unknown>;
  /** The caller has My work queues (the ordinary list is shown under the band). */
  inbox: boolean;
}) {
  const d = owner.data;
  const now = Date.parse(d?.as_of ?? "") || 0;
  const invoices = work.data?.tiles.find((t) => t.key === INVOICES_KEY);
  const spec = tileSpec(INVOICES_KEY);
  const invoicesHref = spec && invoices ? tileHref(spec.path, invoices.filter) : "/agency-billing?status=overdue";
  return (
    <>
      {d?.viewer === "preview" && <PreviewNote />}
      <OwnerDecisions queues={d?.decide ?? []} now={now} />
      {inbox ? <TodayInbox q={work} exclude={decisionKeys(d)} /> : null}
      <OwnerMoney invoices={invoices} invoicesHref={invoicesHref} />
      {d?.funnel ? <OwnerFunnelCard funnel={d.funnel} /> : null}
      {d?.sellable ? <OwnerSellableCard sellable={d.sellable} /> : null}
      {d?.pilots ? <OwnerPilots pilots={d.pilots} /> : null}
    </>
  );
}
