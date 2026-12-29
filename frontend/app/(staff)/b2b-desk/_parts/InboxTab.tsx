"use client";
// app/(staff)/b2b-desk/_parts/InboxTab.tsx — the B2B desk's Inbox (the desk's first tab): one list of the cases where
// the next move is AA's while an agency waits (GET /booking/b2b-desk/inbox, app/b2b/desk_inbox.py). Each row: how long
// the agency has waited, the agency and the case (or its reference before AA confirmed), what is concerned, the next
// move with its deadline, and a link to the tab or page where AA makes that move. Chips filter by kind (with counts),
// the order is "Waited longest" (default) or "Due first"; a row opens a detail drawer. The labels and links are pure
// helpers in lib/deskInbox.ts. Review round 1: a link keeps "Show test data"; a hold opens the Waiting for suppliers
// tab narrowed to it only when that tab lists it (else the drawer says no tab lists it); a hold that ends soon and has
// another row is one row with a "Hold ends soon" pill; the counts are items (one hold can need more than one move).

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { b2bDeskApi, type DeskInbox, type InboxItem } from "@/lib/api/b2bDesk";
import {
  INBOX_ACTION_LABEL,
  INBOX_KINDS,
  INBOX_KIND_LABEL,
  INBOX_PLACE_LABEL,
  filterRows,
  inboxLink,
  isLate,
  kindParam,
  orderRows,
  waitedFor,
  type InboxKind,
  type InboxOrder,
} from "@/lib/deskInbox";
import { DataTable, DateText, Drawer, Money, Pill, SegmentedControl, useUrlFilters, type BookingTone } from "@/ui";
import type { ColumnDef } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./InboxTab.messages";
import { useNow } from "./useNow";

const KIND_TONE: Record<InboxKind, BookingTone> = {
  quote_requested: "warning",
  supplier_answered: "danger",
  price_changed: "info",
  agency_confirmed: "success",
  payment_received: "info",
  hold_ends_soon: "warning",
};
const linkCls = "text-type-small font-medium text-accent-deep hover:underline";

/** The inbox query (the desk header reads the same key for the tab badge). */
export function useInbox(includeTest: boolean, enabled = true) {
  return useQuery({
    queryKey: ["b2b-desk", "inbox", includeTest],
    queryFn: () => b2bDeskApi.inbox(includeTest),
    refetchInterval: 60_000,
    enabled,
  });
}

function useWaited() {
  const t = useT(MSG);
  const now = useNow();
  return (since: string | null) => {
    const w = waitedFor(since, now);
    if (!w) return "—";
    return w.unit === "min" ? t("{0} min", w.amount) : w.unit === "h" ? t("{0} h", w.amount) : t("{0} d", w.amount);
  };
}

/** The case code (a link to the case) or, before AA confirmed, the agency's reference; the agency under it. */
function WhoCell({ r }: { r: InboxItem }) {
  const t = useT(MSG);
  return (
    <span className="flex min-w-0 flex-col">
      {r.case_code ? (
        <Link className={linkCls} href={`/cases/${encodeURIComponent(r.case_code)}`} onClick={(e) => e.stopPropagation()}>
          {r.case_code}
        </Link>
      ) : r.proposal_ref ? (
        <span className="text-type-small text-body" title={r.proposal_ref}>
          {t("Ref {0}", shortRef(r.proposal_ref))}
        </span>
      ) : null}
      <span className="max-w-[220px] truncate text-xs text-muted" title={r.agency_name ?? undefined}>
        {r.agency_name ?? "—"}
      </span>
    </span>
  );
}

/** The agency's CRM key as staff read it: its last 8 characters (the full key in the tooltip). */
function shortRef(ref: string): string {
  return ref.length > 12 ? `…${ref.slice(-8)}` : ref;
}

function WhatCell({ r }: { r: InboxItem }) {
  const tx = useTx();
  return (
    <span className="flex min-w-0 flex-col gap-1">
      <RowPills r={r} />
      {r.title && (
        <span className="max-w-[300px] truncate text-type-body font-medium text-ink" title={r.title}>
          {r.title}
        </span>
      )}
      <span className="flex flex-wrap items-center gap-x-1 text-xs text-muted">
        {r.detail && <span>{tx(r.detail)}</span>}
        {r.detail && r.service_date && <span aria-hidden="true">·</span>}
        {r.service_date && <DateText value={r.service_date} />}
        {r.amount && <AmountText amount={r.amount} />}
      </span>
    </span>
  );
}

/** The kind pill, plus "Hold ends soon" when the row's hold ends soon too and "Service date passed". */
function RowPills({ r }: { r: InboxItem }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <span className="flex flex-wrap items-center gap-1">
      <Pill tone={KIND_TONE[r.kind]}>{tx(INBOX_KIND_LABEL[r.kind])}</Pill>
      {r.hold_ends_soon && r.kind !== "hold_ends_soon" && <Pill tone={KIND_TONE.hold_ends_soon}>{tx(INBOX_KIND_LABEL.hold_ends_soon)}</Pill>}
      {r.service_date_passed && <Pill tone="danger">{t("Service date passed")}</Pill>}
    </span>
  );
}

function AmountText({ amount }: { amount: NonNullable<InboxItem["amount"]> }) {
  return (
    <span className="flex items-center gap-1">
      {amount.before !== null && (
        <>
          <Money amount={amount.before} currency={amount.currency} />
          <span aria-hidden="true">→</span>
        </>
      )}
      <Money amount={amount.value} currency={amount.currency} strong />
    </span>
  );
}

function NextCell({ r }: { r: InboxItem }) {
  const t = useT(MSG);
  const tx = useTx();
  const now = useNow();
  const late = isLate(r.due_at, now);
  return (
    <span className="flex min-w-0 flex-col gap-1">
      <span className="text-type-small text-ink">{tx(INBOX_ACTION_LABEL[r.action])}</span>
      {r.due_at && (
        <span className={`text-xs ${late ? "font-semibold text-danger" : "text-muted"}`}>
          {late ? t("late") : t("by")} <DateText value={r.due_at} withTime />
        </span>
      )}
    </span>
  );
}

function OpenLink({ r, inDrawer = false }: { r: InboxItem; inDrawer?: boolean }) {
  const t = useT(MSG);
  const tx = useTx();
  const { get } = useUrlFilters();
  const link = inboxLink(r, get("test") === "1");
  if (!link) {
    return inDrawer ? (
      <p className="text-xs text-muted" data-testid="inbox-no-tab">
        {t("No desk tab lists this hold: none of its lines waits for a supplier. Contact the agency directly.")}
      </p>
    ) : null;
  }
  const { href, place } = link;
  const name = tx(INBOX_PLACE_LABEL[place]);
  return (
    <Link
      className={`${linkCls} whitespace-nowrap`}
      href={href}
      onClick={(e) => e.stopPropagation()}
      aria-label={t("Open {0} for {1}", name, r.case_code ?? r.request_code ?? r.agency_name ?? "")}
    >
      {t("Open {0}", name)}
    </Link>
  );
}

function useColumns(): ColumnDef<InboxItem, unknown>[] {
  const t = useT(MSG);
  const waited = useWaited();
  return [
    {
      id: "waited",
      header: t("Waited"),
      enableSorting: false,
      cell: ({ row }) => (
        <span className="flex flex-col" data-testid="inbox-waited">
          <span className="text-type-body font-semibold text-ink">{waited(row.original.waiting_since)}</span>
          {row.original.waiting_since && (
            <span className="text-xs text-muted">
              {t("since")} <DateText value={row.original.waiting_since} />
            </span>
          )}
        </span>
      ),
    },
    { id: "who", header: t("Agency"), enableSorting: false, cell: ({ row }) => <WhoCell r={row.original} /> },
    { id: "what", header: t("What"), enableSorting: false, cell: ({ row }) => <WhatCell r={row.original} /> },
    { id: "next", header: t("Next move"), enableSorting: false, cell: ({ row }) => <NextCell r={row.original} /> },
    { id: "open", header: "", enableSorting: false, cell: ({ row }) => <OpenLink r={row.original} /> },
  ];
}

function KindChips({ data, kind, onChange }: { data: DeskInbox | undefined; kind: InboxKind | "all"; onChange: (k: InboxKind | "all") => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const options = [
    { value: "all" as const, label: t("All"), count: data?.total },
    ...INBOX_KINDS.filter((k) => !data?.unavailable.includes(k)).map((k) => ({ value: k, label: tx(INBOX_KIND_LABEL[k]), count: data?.counts[k] })),
  ];
  return <SegmentedControl appearance="chips" size="sm" label={t("What the agency waits for")} options={options} value={kind} onChange={onChange} testId="inbox-kinds" />;
}

export function InboxTab() {
  const t = useT(MSG);
  const { get, set } = useUrlFilters();
  const includeTest = get("test") === "1";
  const kind = kindParam(get("kind"));
  const order: InboxOrder = get("order") === "due" ? "due" : "waited";
  const inbox = useInbox(includeTest);
  const columns = useColumns();
  const [open, setOpen] = useState<InboxItem | null>(null);
  const data = inbox.data;
  const rows = orderRows(filterRows(data?.items ?? [], kind), order);
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <KindChips data={data} kind={kind} onChange={(k) => set("kind", k === "all" ? null : k)} />
        <SegmentedControl
          size="sm"
          label={t("Order")}
          options={[
            { value: "waited", label: t("Waited longest") },
            { value: "due", label: t("Due first") },
          ]}
          value={order}
          onChange={(o) => set("order", o === "waited" ? null : o)}
          testId="inbox-order"
        />
      </div>
      <InboxNotices data={data} />
      <DataTable<InboxItem>
        searchable={false}
        tableId="b2b-desk-inbox"
        data={rows}
        columns={columns}
        getRowId={(r) => r.key}
        loading={inbox.isLoading}
        error={inbox.isError ? (inbox.error as Error).message : null}
        onRetry={() => inbox.refetch()}
        onRowClick={setOpen}
        emptyTitle={t("Nothing waits on AA")}
        emptyDescription={t("A case comes here when an agency waits for AA: a quote to confirm with a supplier, a supplier's answer to act on, a price change, a confirmed booking with a step left, a payment to approve or a hold about to end.")}
        tableMinWidth={900}
      />
      <p className="mt-3 text-xs text-muted">
        {data?.hold_ends_soon_hours != null && <>{t("A hold ends soon within {0} h (Pricing > Policy).", data.hold_ends_soon_hours)} </>}
        {t("The counts are items, not cases: one hold can need more than one move.")}{" "}
        {t("Invoices and payments show for staff who read agency billing; payments are those on one booking's settlement invoice (every payment to approve is on Agency billing > Payments).")}
      </p>
      <InboxDetail row={open} onClose={() => setOpen(null)} />
    </>
  );
}

function InboxNotices({ data }: { data: DeskInbox | undefined }) {
  const t = useT(MSG);
  if (!data) return null;
  return (
    <>
      {data.unavailable.includes("hold_ends_soon") && (
        <p className="mb-3 rounded-md border border-line bg-surface2 px-3 py-2 text-xs text-body" data-testid="inbox-unavailable">
          {t("Holds that end soon are not listed: no value is in force for \"Desk inbox: hold ends soon (hours)\" on Pricing > Policy.")}{" "}
          <Link className={linkCls} href="/pricing/policy?q=b2b_desk_hold_ends_soon_hours">
            {t("Open Pricing > Policy")}
          </Link>
        </p>
      )}
      {data.truncated && <p className="mb-3 text-xs text-muted">{t("Each list shows its first 100 rows here; open its tab for the rest.")}</p>}
    </>
  );
}

type Fact = [string, ReactNode];
const DASH = "—";

/** A fact's value, or a dash when the row has none. */
function shown<V>(value: V | null | undefined, render: (v: V) => ReactNode): ReactNode {
  return value === null || value === undefined || value === "" ? DASH : render(value);
}

/** The money facts: a price change shows both totals, an invoice or a payment its amount. */
function amountFacts(amount: InboxItem["amount"], t: Translator<(typeof MSG)["en"]>): Fact[] {
  if (!amount) return [];
  if (amount.before === null) return [[t("Amount"), <Money key="v" amount={amount.value} currency={amount.currency} strong />]];
  return [
    [t("Provisional price"), <Money key="b" amount={amount.before} currency={amount.currency} />],
    [t("Final price"), <Money key="v" amount={amount.value} currency={amount.currency} strong />],
  ];
}

function useFacts(row: InboxItem): Fact[] {
  const t = useT(MSG);
  const tx = useTx();
  const waited = useWaited();
  return [
    [t("Waited"), waited(row.waiting_since)],
    [t("Agency"), shown(row.agency_name, (v) => v)],
    [t("Case"), shown(row.case_code, (v) => v)],
    [t("Agency reference"), shown(row.proposal_ref, (v) => <span title={v}>{shortRef(v)}</span>)],
    [t("Supplier or part"), shown(row.detail, (v) => tx(v))],
    [t("Service date"), shown(row.service_date, (v) => <DateText value={v} />)],
    [t("Deadline"), shown(row.due_at, (v) => <DateText value={v} withTime />)],
    ...amountFacts(row.amount, t),
  ];
}

/** The detail drawer of one row: every fact the inbox has and the link to where AA makes the move. */
function InboxDetail({ row, onClose }: { row: InboxItem | null; onClose: () => void }) {
  return row ? <DetailDrawer row={row} onClose={onClose} /> : null;
}

function DetailDrawer({ row, onClose }: { row: InboxItem; onClose: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const facts = useFacts(row);
  const name = row.title ?? row.case_code ?? row.request_code ?? tx(INBOX_KIND_LABEL[row.kind]);
  return (
    <Drawer open onClose={onClose} title={t("Details of {0}", name)} testId="inbox-detail">
      <div className="flex flex-col gap-4 text-type-small text-body">
        <RowPills r={row} />
        <p className="text-type-body font-medium text-ink">{tx(INBOX_ACTION_LABEL[row.action])}</p>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-2">
          {facts.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-xs font-semibold text-muted">{label}</dt>
              <dd className="min-w-0 [overflow-wrap:anywhere]">{value}</dd>
            </div>
          ))}
        </dl>
        <OpenLink r={row} inDrawer />
      </div>
    </Drawer>
  );
}
