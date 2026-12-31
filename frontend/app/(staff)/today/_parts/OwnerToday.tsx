"use client";
// app/(staff)/today/_parts/OwnerToday.tsx
// AA-1394 (root ADR 0025 decision 5, Note S308) — the business owner's Today, drawn when GET /booking/today/owner
// names a viewer (her CIS is_business_owner marker, read server side; or the tech lead's preview, `/today?view=owner`).
// AA-1434 (tech lead S314, standard roles): she sees only decisions and money. Top to bottom: "Only you decide" (the
// CIS content row, prices, bank accounts and the other approvals only she gives), then money this month. Her other
// queues, the B2B funnel, sellable tours and pilot agencies are no longer drawn here (they live on their own pages:
// the B2B desk, the price setup, CIS Tenant 360); the ordinary KPI tiles, price setup card and sales block neither.
// AA-1390: `peers` is what waits for her in CIS; the money is drawn once CIS answered (or did not), so a late row pushes
// nothing. The preview has no such read.

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import type { MyWorkSummary, MyWorkTile } from "@/lib/api/myWork";
import type { OwnerToday as OwnerTodayData } from "@/lib/api/ownerToday";
import { tileHref, tileSpec } from "@/lib/myWork";
import type { PeersRead } from "@/lib/peerRows";
import { useT } from "@/ui/core/useI18n";
import { OwnerMoney } from "./OwnerBusiness";
import { OwnerDecisions } from "./OwnerDecisions";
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

export function OwnerToday({
  owner,
  work,
  peers,
}: {
  /** The owner read, answered with a viewer (the page draws this part only then). */
  owner: UseQueryResult<OwnerTodayData, unknown> & { data: OwnerTodayData };
  /** Her My work summary: the overdue agency invoices money tile counts its queue. */
  work: UseQueryResult<MyWorkSummary, unknown>;
  peers: PeersRead & { isPending: boolean; refetch: () => unknown };
}) {
  const d = owner.data;
  // The two reads decide on their own whose queues they answer: never the caller's own list under the preview's note.
  const notHers = d.viewer === "preview" && work.data !== undefined && work.data.viewer !== "preview";
  const invoices = notHers ? { tile: undefined, href: "/agency-billing?status=overdue" } : overdueInvoices(work);
  return (
    <>
      {d.viewer === "preview" && <PreviewNote />}
      <OwnerDecisions queues={d.decide ?? []} now={Date.parse(d.as_of) || 0} preview={d.viewer === "preview"} peers={peers} />
      {d.viewer === "preview" || !peers.isPending ? <OwnerMoney invoices={invoices.tile} invoicesHref={invoices.href} /> : null}
    </>
  );
}
