"use client";
// app/(staff)/today/_parts/OwnerToday.tsx
// AA-1394 (root ADR 0025 decision 5, Note S308) — the business owner's Today, drawn when GET /booking/today/owner
// names a viewer (her CIS is_business_owner marker, read server side; or the tech lead's preview, `/today?view=owner`).
// Top to bottom: "Only you decide" with the CIS content row, her other queues (the ordinary Needs you now without the
// queues the band shows), money this month, the B2B funnel, sellable tours by country, the pilot agencies. The
// ordinary KPI tiles, price setup card and sales block are not shown to her: the money tiles take their place.

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import type { MyWorkSummary, MyWorkTile } from "@/lib/api/myWork";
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
        <strong>{tr("Preview of the business owner's Today")}</strong> · {tr("These are the business owner's queues, your own changes included. Read only: you approve on the item's own page, with your own rights, so a list you open can show a different number.")}
      </span>
      <Link href="/today" className="font-semibold text-accent-deep hover:underline">
        {tr("Back to my Today")}
      </Link>
    </div>
  );
}

/** The overdue agency invoices tile of My work and the list it opens (the money tile counts the same queue). */
function overdueInvoices(work: UseQueryResult<MyWorkSummary, unknown>): { tile: MyWorkTile | undefined; href: string } {
  const tile = work.data?.tiles.find((t) => t.key === INVOICES_KEY);
  const spec = tileSpec(INVOICES_KEY);
  return { tile, href: spec && tile ? tileHref(spec.path, tile.filter) : "/agency-billing?status=overdue" };
}

/** Funnel, sellable tours and pilot agencies: each only when the read answered it (her capabilities). */
function BusinessParts({ d }: { d: OwnerTodayData }) {
  return (
    <>
      {d.funnel ? <OwnerFunnelCard funnel={d.funnel} /> : null}
      {d.sellable ? <OwnerSellableCard sellable={d.sellable} /> : null}
      {d.pilots ? <OwnerPilots pilots={d.pilots} /> : null}
    </>
  );
}

export function OwnerToday({
  owner,
  work,
  inbox,
}: {
  /** The owner read, answered with a viewer (the page draws this part only then). */
  owner: UseQueryResult<OwnerTodayData, unknown> & { data: OwnerTodayData };
  work: UseQueryResult<MyWorkSummary, unknown>;
  /** The caller has My work queues (the ordinary list is shown under the band). */
  inbox: boolean;
}) {
  const d = owner.data;
  const tr = useT(MSG);
  // The two reads decide on their own whose queues they answer: never the caller's own list under the preview's note.
  const notHers = d.viewer === "preview" && work.data !== undefined && work.data.viewer !== "preview";
  const invoices = notHers ? { tile: undefined, href: "/agency-billing?status=overdue" } : overdueInvoices(work);
  return (
    <>
      {d.viewer === "preview" && <PreviewNote />}
      <OwnerDecisions queues={d.decide ?? []} now={Date.parse(d.as_of) || 0} preview={d.viewer === "preview"} />
      {notHers && (
        <p role="alert" className="text-type-small text-danger">
          {tr("The business owner's other queues could not be read. Reload the page.")}
        </p>
      )}
      {inbox && !notHers ? <TodayInbox q={work} exclude={decisionKeys(d)} /> : null}
      <OwnerMoney invoices={invoices.tile} invoicesHref={invoices.href} />
      <BusinessParts d={d} />
    </>
  );
}
