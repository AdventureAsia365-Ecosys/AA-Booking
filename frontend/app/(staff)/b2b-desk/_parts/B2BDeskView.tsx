"use client";
// app/(staff)/b2b-desk/_parts/B2BDeskView.tsx — Operations → B2B desk (AA-975, bk-022; design v3 §2.5 "Booking staff
// admin": on-request desk + "Flag incident on departure", Fix B3; Booking commercial-core memo seam 10).
//
// Tab "On request": lines of confirmed B2B bookings that AA ops must accept or decline within 1 business day (ops time
// zone), with the SLA badge (overdue / due soon / on time). Accept = confirmed; decline needs a reason code.
// Tab "Departures": departures from 14 days ago to 90 days ahead, seats, how many agencies are on each, and the open
// incident; "Flag incident" picks a code (no free text: an incident never carries traveller data), "Clear" ends it.
// Every answer, flag and clear reaches the agencies as an event on booking.b2b.v1 GET /events (the CRM shows it).
// AA-1075 "Agency bookings" (bookings staff enter for an agency, prices below the floor to approve) is its own page
// since AA-1322 (/agency-bookings; the old ?tab=agency-bookings URL redirects there).
// AA-1322 (UI/UX audit of 01/12/2026): tab "Inbox" (InboxTab.tsx, the default) lists in one place what agencies wait on
// from AA, longest wait first; an on-request line whose service date has passed says so, and its Accept confirm warns.
// AA-1073: the Departures tab shows the minimum to operate and an "At risk" badge (the daily watch found the departure
// short of its minimum on its decision date; decide on the trip plan's Departures tab: run anyway or cancel), and "Run
// checks now" queues the watch and the allotment release at once.
// AA-1073 rest (bk-048): an at-risk departure gets "Charge fee" (a minimum-shortfall fee to an agency, approved by a
// second person) and the departure date links to the departure board drawer.
// AA-1357 (bk-081): tab "Supplier requests" (SupplierRequestsTab.tsx): the booking requests e-mailed to suppliers before
// an agency quotes, with their due time; staff record each supplier's answer, remind now or withdraw.
// AA-1369: an on-request line whose hotel night is on half board / full board / all inclusive while a dinner or meal
// service is priced the same day shows "Possible double dinner" (check with the supplier; the price is as quoted).
// AA-1394: tabs "Quotes" and "Holds" (FunnelListsTab.tsx): the agency quotes priced and holds placed in a period, the
// lists the business owner's B2B funnel numbers open (same totals).

import { useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { RefreshCw } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { departuresApi, minimumLabel } from "@/lib/api/departures";
import {
  NEW_DECLINE_CODES,
  DECLINE_LABEL,
  INCIDENT_CODES,
  INCIDENT_LABEL,
  b2bDeskApi,
  type DeclineCode,
  type DeskDeparture,
  type IncidentCode,
  type LineState,
  type OnRequestLine,
  type Sla,
} from "@/lib/api/b2bDesk";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import {
  Select,
  Button,
  ConfirmDialog,
  DataTable,
  DateText,
  Modal,
  PageFrame,
  Pill,
  Section,
  SegmentedControl,
  Switch,
  useCan,
  Tabs,
  useToast,
  useUrlFilters,
  type BookingTone,
} from "@/ui";
import { LIST_TABS_WRAP, tabCount } from "@/ui/booking/listTabs";
import { ChargeFeeModal } from "../../departures/_parts/ChargeFeeModal";
import { InboxTab, useInbox } from "./InboxTab";
import { DepartureTiles, DueSoonTile, OnRequestTile, SupplierTiles, deskTabs } from "./DeskHeader";
import { SupplierRequestsTab } from "./SupplierRequestsTab";
import { SupplierGateTab } from "./SupplierGateTab";
import { HoldsTab, QuotesTab } from "./FunnelListsTab";
import { SupplierOverrideField, overrideText } from "./SupplierOverrideField";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./B2BDeskView.messages";
import { warningRows } from "@/ui/booking/doubleDinner";

const SLA_META: Record<Sla, { label: string; tone: BookingTone; help: string }> = {
  overdue: { label: "Overdue", tone: "danger", help: "Past the 1 business day answer deadline" },
  due_soon: { label: "Due soon", tone: "warning", help: "Answer deadline within the next hours" },
  on_time: { label: "On time", tone: "success", help: "Within the 1 business day answer deadline" },
  answered: { label: "Answered", tone: "neutral", help: "Accepted or declined" },
  closed: { label: "Closed", tone: "neutral", help: "The booking was cancelled before an answer" },
};
const LINE_STATUS: Record<OnRequestLine["status"], { label: string; tone: BookingTone }> = {
  on_request: { label: "On request", tone: "warning" },
  confirmed: { label: "Confirmed", tone: "success" },
  declined: { label: "Declined", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};
const KIND_LABEL: Record<string, string> = {
  trip_plan: "Tour",
  hotel_room: "Hotel room",
  transfer: "Transfer",
  guide: "Guide",
  activity: "Activity",
  entrance: "Entrance",
  meal: "Meal",
};
const fieldCls = "w-full";

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function pax(p: OnRequestLine["pax"]): string {
  const parts = [`${p.adult} adult${p.adult === 1 ? "" : "s"}`];
  if (p.child) parts.push(`${p.child} child${p.child === 1 ? "" : "ren"}`);
  if (p.infant) parts.push(`${p.infant} infant${p.infant === 1 ? "" : "s"}`);
  return parts.join(", ");
}

export function B2BDeskView() {
  const t = useT(MSG);
  const tx = useTx();
  const { get, set } = useUrlFilters();
  const tab = get("tab") || "inbox";
  // Desk UX: test agencies and superseded supplier requests are hidden from every list and count unless switched on.
  const includeTest = get("test") === "1";
  const inbox = useInbox(includeTest, tab === "inbox");
  const summary = useQuery({
    queryKey: ["b2b-desk", "summary", includeTest],
    queryFn: () => b2bDeskApi.summary(includeTest),
    refetchInterval: 60_000,
  });
  const s = summary.data;
  return (
    <PageFrame
      title={t("B2B desk")}
      description={t("What agencies wait on from AA, in one inbox, and the lists behind it: supplier requests, holds waiting for suppliers, on-request lines to answer within 1 business day, and departures. Agencies see every answer in their CRM.")}
      actions={
        <span className="flex items-center gap-2 text-[13px] text-body">
          <Switch checked={includeTest} onChange={(on) => set("test", on ? "1" : null)} label={t("Show test data")} />
          <span aria-hidden="true">{t("Show test data")}</span>
        </span>
      }
    >
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 xl:grid-cols-6">
        <OnRequestTile s={s} />
        <SupplierTiles s={s} />
        <DueSoonTile s={s} />
        <DepartureTiles s={s} />
      </div>
      <Section>
        <div className="mb-4">
          <Tabs
            {...LIST_TABS_WRAP}
            ariaLabel={tx("Saved filters")}
            tabs={deskTabs(t, s, inbox.data?.total).map((d) => ({ ...d, count: tabCount(d.count) }))}
            active={tab}
            onChange={(key) => set("tab", key === "inbox" ? null : key)}
          />
        </div>
        <DeskTab tab={tab} />
      </Section>
    </PageFrame>
  );
}

const DESK_TABS: Record<string, () => ReactNode> = {
  "on-request": OnRequestTab,
  departures: DeparturesTab,
  "agency-bookings": MovedToAgencyBookings,
  "supplier-requests": SupplierRequestsTab,
  "supplier-gate": SupplierGateTab,
  quotes: QuotesTab,
  holds: HoldsTab,
};

/** The open tab's body ("Inbox" by default). */
function DeskTab({ tab }: { tab: string }) {
  const Body = DESK_TABS[tab] ?? InboxTab;
  return <Body />;
}

/** AA-1322: the former tab's URL opens the Agency bookings page (the test switch kept). */
function MovedToAgencyBookings() {
  const router = useRouter();
  const { get } = useUrlFilters();
  const test = get("test") === "1";
  useEffect(() => {
    router.replace(`/agency-bookings${test ? "?test=1" : ""}`);
  }, [router, test]);
  return null;
}

// ── On request ───────────────────────────────────────────────────────────────

function OnRequestTab() {
  const t = useT(MSG);
  const tx = useTx();
  const { get, set } = useUrlFilters();
  const paging = useOffsetPage();
  const canWrite = useCan("b2b_desk.write");
  const qc = useQueryClient();
  const toast = useToast();
  const state = (get("state") || "open") as LineState;
  const query = { state, limit: paging.limit, offset: paging.offset, include_test: get("test") === "1" };
  const list = useQuery({ queryKey: ["b2b-desk", "on-request", query], queryFn: () => b2bDeskApi.onRequest(query) });
  const [declining, setDeclining] = useState<OnRequestLine | null>(null);
  // AA-1216: Accept tells the agency at once (booking.b2b.v1 event, shown in its CRM), so it stops at a confirm.
  const [accepting, setAccepting] = useState<OnRequestLine | null>(null);

  const refresh = () => qc.invalidateQueries({ queryKey: ["b2b-desk"] });
  const accept = useMutation({
    // AA-1358: without the supplier's yes the accept is refused; an administrator may give a reason instead.
    mutationFn: ({ line: l, reason }: { line: OnRequestLine; reason: string }) =>
      b2bDeskApi.accept(l.hold_id, l.line_ref, overrideText(reason)),
    onSettled: () => setAccepting(null),
    onSuccess: (l) => {
      toast.success(t("Line {0} of {1} confirmed; the agency is told", l.line_ref, l.trip_case.code));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const columns: ColumnDef<OnRequestLine, unknown>[] = [
    {
      id: "sla",
      header: "SLA",
      accessorFn: (r) => r.answer_due_at ?? "",
      cell: ({ row }) => {
        const meta = SLA_META[row.original.sla];
        return (
          <span className="flex min-w-0 flex-col gap-1">
            <Pill tone={meta.tone} title={tx(meta.help)}>
              {tx(meta.label)}
            </Pill>
            {row.original.service_date_passed && row.original.status === "on_request" && (
              <Pill tone="danger">{t("Service date passed")}</Pill>
            )}
            {row.original.answer_due_at && row.original.status === "on_request" && (
              <span className="text-xs text-muted">
                {t("by")} <DateText value={row.original.answer_due_at} withTime />
              </span>
            )}
          </span>
        );
      },
    },
    {
      id: "item",
      header: t("Item"),
      accessorFn: (r) => r.component.label ?? r.component.id,
      cell: ({ row }) => {
        const l = row.original;
        return (
          // AA-910: capped on desktop (full text in the tooltips) so the table fits 1400 px with the action buttons.
          <span className="flex min-w-0 flex-col md:max-w-[210px]">
            <span className="max-w-[300px] truncate text-[13.5px] font-medium text-ink" title={l.component.label ?? l.component.id}>
              {l.component.label ?? l.component.id}
            </span>
            <span
              className="text-xs text-muted md:truncate"
              title={t("{0}{1} · line {2}", tx(KIND_LABEL[l.component.kind]) ?? l.component.kind, l.component.supplier ? ` · ${l.component.supplier.name}` : "", l.line_ref)}
            >
              {t("{0}{1} · line {2}", tx(KIND_LABEL[l.component.kind]) ?? l.component.kind, l.component.supplier ? ` · ${l.component.supplier.name}` : "", l.line_ref)}
            </span>
            <DoubleDinnerPill l={l} />
            <PartyNotePill l={l} />
          </span>
        );
      },
    },
    {
      id: "when",
      header: t("Service date"),
      accessorFn: (r) => r.service_date,
      cell: ({ row }) => (
        <span className="flex flex-col text-[13px] text-body">
          <DateText value={row.original.service_date} />
          <span className="text-xs text-muted">
            {pax(row.original.pax)}
            {row.original.nights ? t(" · {0} night{1}", row.original.nights, row.original.nights === 1 ? "" : "s") : ""}
          </span>
        </span>
      ),
    },
    {
      id: "booking",
      header: t("Booking"),
      accessorFn: (r) => r.trip_case.code,
      cell: ({ row }) => (
        <span className="flex flex-col">
          <a className="text-[13px] font-medium text-accent-deep hover:underline" href={`/cases/${encodeURIComponent(row.original.trip_case.code)}`}>
            {row.original.trip_case.code}
          </a>
          <span className="max-w-[200px] truncate text-xs text-muted md:max-w-[160px]" title={row.original.partner.agency_name}>
            {row.original.partner.agency_name}
          </span>
        </span>
      ),
    },
    {
      id: "status",
      header: t("Status"),
      accessorFn: (r) => r.status,
      cell: ({ row }) => {
        const l = row.original;
        const meta = LINE_STATUS[l.status];
        return (
          <span className="flex flex-col gap-1">
            <Pill tone={meta.tone}>{tx(meta.label)}</Pill>
            {l.decline_code && <span className="text-xs text-muted">{tx(DECLINE_LABEL[l.decline_code])}</span>}
            {l.answered_at && (
              <span className="text-xs text-muted">
                {l.auto_accepted ? t("Accepted on the supplier's yes") : (l.answered_by?.name ?? t("Staff"))} ·{" "}
                <DateText value={l.answered_at} relative className="whitespace-nowrap" />
              </span>
            )}
          </span>
        );
      },
    },
    ...(canWrite
      ? [
          {
            id: "actions",
            header: "",
            enableSorting: false,
            cell: ({ row }: { row: { original: OnRequestLine } }) =>
              row.original.status === "on_request" && row.original.supplier_booking ? (
                // AA-682 D13: a live supplier booking answers this line; confirm or decline it on the case.
                <span className="flex justify-end">
                  <a
                    className="text-right text-xs font-medium text-accent-deep hover:underline"
                    href={`/cases/${encodeURIComponent(row.original.trip_case.code)}?tab=suppliers`}
                    title={t("Confirm or decline the supplier booking on the case's Suppliers tab; the line follows")}
                  >
                    {t("Answer on Suppliers tab ({0})", row.original.supplier_booking)}
                  </a>
                </span>
              ) : row.original.status === "on_request" ? (
                <span className="flex justify-end gap-2">
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={accept.isPending}
                    onClick={() => setAccepting(row.original)}
                    ariaLabel={t("Accept {0} for {1}", lineItem(row.original), row.original.trip_case.code)}
                  >
                    {t("Accept")}
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    onClick={() => setDeclining(row.original)}
                    ariaLabel={t("Decline {0} for {1}", lineItem(row.original), row.original.trip_case.code)}
                  >
                    {t("Decline")}
                  </Button>
                </span>
              ) : null,
          } satisfies ColumnDef<OnRequestLine, unknown>,
        ]
      : []),
  ];

  return (
    <>
      <SegmentedControl
        appearance="chips"
        size="sm"
        label={t("Request state")}
        className="mb-3"
        options={[
          { value: "open", label: t("Waiting for an answer") },
          { value: "answered", label: t("Answered") },
          { value: "all", label: t("All") },
        ]}
        value={state}
        onChange={(k) => set("state", k === "open" ? null : k)}
      />
      <DataTable<OnRequestLine>
        searchable={false}
        tableId="b2b-desk-on-request"
        data={list.data?.items ?? []}
        columns={columns}
        getRowId={(r) => `${r.hold_id}:${r.line_ref}`}
        loading={list.isLoading}
        error={list.isError ? (list.error as Error).message : null}
        onRetry={() => list.refetch()}
        pageSizeOptions={PAGE_SIZES}
        serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
        emptyTitle={state === "open" ? t("Nothing waits for an answer") : t("No lines here yet")}
        emptyDescription={t("A line comes here when an agency confirms a booking with an item AA must check with the supplier first (no fixed departure, or a departure that does not auto-confirm).")}
        tableMinWidth={canWrite ? 980 : 820}
      />
      <p className="mt-3 text-xs text-muted">
        {t("The deadline is 1 business day (Monday to Friday, Vietnam time) after the agency confirmed. Public holidays are not counted yet.")}
      </p>
      <DeclineModal line={declining} onClose={() => setDeclining(null)} onDone={refresh} />
      <AcceptConfirm line={accepting} busy={accept.isPending} onClose={() => setAccepting(null)} onConfirm={(l, reason) => accept.mutate({ line: l, reason })} />
    </>
  );
}

/** AA-1216: Accept tells the agency at once; the confirm names the item, date, case, agency and seats. */
function AcceptConfirm({ line, busy, onClose, onConfirm }: {
  line: OnRequestLine | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (l: OnRequestLine, overrideReason: string) => void;
}) {
  const t = useT(MSG);
  const [reason, setReason] = useState("");
  return (
    <ConfirmDialog
      open={line !== null}
      onClose={onClose}
      onConfirm={() => line && onConfirm(line, reason)}
      title={t("Accept on-request line of {0}", line?.trip_case.code ?? "")}
      message={
        line ? (
          <>
            <span className="block">
              {t("{0} on", lineItem(line))} <DateText value={line.service_date} />{" "}
              {t("for {0} ({1}), {2} seats.", line.trip_case.code, line.partner.agency_name, line.seats)}
            </span>
            <span className="mt-2 block">
              {t("The line becomes confirmed and the agency sees it in its CRM at once. Accept only after the supplier said yes.")}
            </span>
            {line.service_date_passed && (
              <span className="mt-2 block font-semibold text-danger" data-testid="accept-service-date-passed">
                {t("The service date has passed: check with the supplier that the service ran before you accept.")}
              </span>
            )}
            <div className="mt-3">
              <SupplierOverrideField value={reason} onChange={setReason} action="accept" />
            </div>
          </>
        ) : null
      }
      confirmLabel={t("Accept line")}
      busy={busy}
      testId="confirm-accept-line"
    />
  );
}

/** AA-1369: "Possible double dinner" on a line whose hotel night is on HB / FB / AI while a dinner or meal service is
 *  also priced that day (the dates in the tooltip); a warning only, the price is as quoted. */
function DoubleDinnerPill({ l }: { l: OnRequestLine }) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const rows = warningRows({ [l.line_ref]: l.warnings ?? [] });
  if (!rows.length) return null;
  const help = t("Hotel night on {0} and a dinner or meal service the same day: check with the supplier which dinner the travellers get. The price is as quoted.", rows.map(([, w]) => `${formatDay(w.date)} ${w.meal_plan}`).join(", "));
  return (
    <span className="mt-1" data-testid="desk-double-dinner">
      <Pill tone="warning" title={help}>{t("Possible double dinner")}</Pill>
    </span>
  );
}

/** AA-1355 (S308): the party is smaller than the supplier's own minimum. AA sells it anyway (no minimum on AA's side);
 *  the price came from the supplier's smallest group size, so staff ask the supplier to confirm it runs and its price. */
function PartyNotePill({ l }: { l: OnRequestLine }) {
  const t = useT(MSG);
  if (!l.party_note) return null;
  const help = t("The supplier usually runs this from {0} travellers. AA sells it for any party: priced from the supplier's smallest group size. Ask the supplier to confirm it runs and its price.", String(l.party_note.min_party));
  return (
    <span className="mt-1" data-testid="desk-party-note">
      <Pill tone="warning" title={help}>{t("Below the supplier's minimum")}</Pill>
    </span>
  );
}

/** The item a desk line is for, as staff know it (the component label; never the line UUID). */
function lineItem(l: OnRequestLine): string {
  return l.component.label ?? l.component.id;
}

function DeclineModal({ line, onClose, onDone }: { line: OnRequestLine | null; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const [code, setCode] = useState<DeclineCode>("supplier_unavailable");
  const decline = useMutation({
    mutationFn: () => b2bDeskApi.decline(line!.hold_id, line!.line_ref, code),
    onSuccess: (l) => {
      toast.success(t("Line {0} of {1} declined; the agency is told", l.line_ref, l.trip_case.code));
      onDone();
      onClose();
    },
  });
  return (
    <Modal
      open={!!line}
      onClose={onClose}
      title={t("Decline on-request line")}
      footer={
        <>
          <Button onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="danger" disabled={decline.isPending} onClick={() => decline.mutate()}>
            {t("Decline line")}
          </Button>
        </>
      }
    >
      {line && (
        <div className="flex flex-col gap-3 text-[13px] text-body">
          <p>
            {t("{0} on", line.component.label ?? line.component.id)} <DateText value={line.service_date} /> {t("for {0} ({1}). Its seats are released and the agency sees the line as declined.", line.trip_case.code, line.partner.agency_name)}
          </p>
          <label className="flex flex-col gap-1">
            <span className="text-xs font-semibold text-muted">{t("Reason")}</span>
            <Select size="sm" className={fieldCls} value={code} onChange={(e) => setCode(e.target.value as DeclineCode)}>
              {NEW_DECLINE_CODES.map((c) => (
                <option key={c} value={c}>
                  {tx(DECLINE_LABEL[c])}
                </option>
              ))}
            </Select>
          </label>
          {decline.isError && <p className="text-danger">{tx(errorText(decline.error))}</p>}
        </div>
      )}
    </Modal>
  );
}

// ── Departures and incidents ─────────────────────────────────────────────────

const DEP_STATUS: Record<DeskDeparture["status"], { label: string; tone: BookingTone }> = {
  scheduled: { label: "Scheduled", tone: "neutral" },
  guaranteed: { label: "Guaranteed", tone: "success" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

function DeparturesTab() {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const tx = useTx();
  const canWrite = useCan("b2b_desk.write");
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: ["b2b-desk", "departures"], queryFn: () => b2bDeskApi.departures({}) });
  const [flagging, setFlagging] = useState<DeskDeparture | null>(null);
  const [charging, setCharging] = useState<DeskDeparture | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["b2b-desk"] });
  const clear = useMutation({
    mutationFn: (incidentId: string) => b2bDeskApi.clear(incidentId),
    onSuccess: () => {
      toast.success(t("Incident cleared; the agencies are told"));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });

  const columns: ColumnDef<DeskDeparture, unknown>[] = [
    {
      id: "date",
      header: t("Departure"),
      accessorFn: (r) => r.start_date,
      cell: ({ row }) => (
        <span className="flex flex-col">
          <a
            className="text-[13.5px] font-medium text-ink hover:underline"
            href={`/departures?month=${row.original.start_date.slice(0, 7)}&departure=${encodeURIComponent(row.original.id)}`}
            title={t("Open on the departure board")}
          >
            <DateText value={row.original.start_date} />
          </a>
          <span className="max-w-[300px] truncate text-xs text-muted" title={row.original.tour_title ?? row.original.source_id}>
            {row.original.tour_title ?? t("Tour {0}", row.original.source_id.slice(0, 8))}
          </span>
          {row.original.sold > 0 && (
            // AA-1075 (bk-13): the operations manifest of the departure (counts only, printable).
            <a className="text-xs font-medium text-accent-deep hover:underline" href={`/b2b-desk/manifest/${encodeURIComponent(row.original.id)}`}>
              {t("Manifest")}
            </a>
          )}
        </span>
      ),
    },
    {
      id: "status",
      header: t("Status"),
      accessorFn: (r) => r.status,
      cell: ({ row }) => (
        <span className="flex flex-wrap gap-1">
          <Pill tone={DEP_STATUS[row.original.status].tone}>{tx(DEP_STATUS[row.original.status].label)}</Pill>
          {row.original.at_risk && <Pill tone="warning">{t("At risk")}</Pill>}
        </span>
      ),
    },
    {
      id: "seats",
      header: t("Seats"),
      accessorFn: (r) => r.sold,
      cell: ({ row }) => (
        <span className="flex flex-col">
          <span className="bk-tabular text-[13px] text-body">
            {t("{0} sold · {1} held · {2} free / {3}", row.original.sold, row.original.held, row.original.available, row.original.capacity)}
          </span>
          {(minimumLabel(row.original) || row.original.allotted > 0) && (
            <span className="text-xs text-muted">
              {[minimumLabel(row.original), row.original.allotted ? t("{0} in allotments", row.original.allotted) : null].filter(Boolean).join(" · ")}
            </span>
          )}
        </span>
      ),
    },
    {
      id: "partners",
      header: t("Agencies"),
      accessorFn: (r) => r.partners,
      cell: ({ row }) => <span className="bk-tabular text-[13px] text-body">{row.original.partners}</span>,
    },
    {
      id: "incident",
      header: t("Incident"),
      accessorFn: (r) => r.open_incident?.incident_code ?? "",
      cell: ({ row }) => {
        const inc = row.original.open_incident;
        if (!inc) return <span className="text-[13px] text-muted2">—</span>;
        return (
          <span className="flex flex-col gap-1">
            <Pill tone="danger">{tx(INCIDENT_LABEL[inc.incident_code])}</Pill>
            <span className="text-xs text-muted">
              {inc.flagged_by.name ?? t("Staff")} · <DateText value={inc.flagged_at} relative className="whitespace-nowrap" />
            </span>
          </span>
        );
      },
    },
    ...(canWrite
      ? [
          {
            id: "actions",
            header: "",
            enableSorting: false,
            cell: ({ row }: { row: { original: DeskDeparture } }) => {
              const d = row.original;
              if (d.status === "cancelled") return null;
              return (
                <span className="flex flex-wrap justify-end gap-2">
                  {d.at_risk && (
                    <Button size="sm" onClick={() => setCharging(d)} ariaLabel={t("Charge a fee on departure {0}", formatDay(d.start_date))}>
                      {t("Charge fee")}
                    </Button>
                  )}
                  {d.open_incident ? (
                    <Button size="sm" disabled={clear.isPending} onClick={() => clear.mutate(d.open_incident!.id)}>
                      {t("Clear incident")}
                    </Button>
                  ) : (
                    <Button size="sm" variant="danger" onClick={() => setFlagging(d)} ariaLabel={t("Flag incident on departure {0}", formatDay(d.start_date))}>
                      {t("Flag incident")}
                    </Button>
                  )}
                </span>
              );
            },
          } satisfies ColumnDef<DeskDeparture, unknown>,
        ]
      : []),
  ];

  return (
    <>
      {canWrite && <RunChecks onDone={refresh} />}
      <DataTable<DeskDeparture>
        searchable={false}
        tableId="b2b-desk-departures"
        data={list.data?.items ?? []}
        columns={columns}
        getRowId={(r) => r.id}
        loading={list.isLoading}
        error={list.isError ? (list.error as Error).message : null}
        onRetry={() => list.refetch()}
        pageSizeOptions={PAGE_SIZES}
        emptyTitle={t("No departures in this window")}
        emptyDescription={t("Departures are created on a trip plan (Catalog → Trip Plans). This list shows those starting from 14 days ago to 90 days ahead.")}
        tableMinWidth={canWrite ? 900 : 760}
      />
      <p className="mt-3 text-xs text-muted">
        {t("Flagging tells every agency with seats on the departure (CRM banner and draft message). AA never messages travellers, and an incident carries only its type: no names, no free text.")}
      </p>
      <FlagModal departure={flagging} onClose={() => setFlagging(null)} onDone={refresh} />
      {charging && (
        <ChargeFeeModal
          departureId={charging.id}
          title={t("Departure {0}{1} is at risk ({2} of {3} sold)", formatDay(charging.start_date), charging.tour_title ? `, ${charging.tour_title}` : "", charging.sold, charging.min_to_operate)}
          reason="min_shortfall"
          seats={Math.max(charging.min_to_operate - charging.sold, 1)}
          onClose={() => setCharging(null)}
        />
      )}
    </>
  );
}

function RunChecks({ onDone }: { onDone: () => void }) {
  const t = useT(MSG);
  const toast = useToast();
  const run = useMutation({
    mutationFn: () => departuresApi.runChecks(false),
    onSuccess: () => {
      toast.success(t("Departure checks queued; the list updates in a minute"));
      setTimeout(onDone, 15_000);
    },
    onError: (e) => toast.error(errorText(e)),
  });
  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3 text-xs text-muted">
      <span>
        {t("Every day at 08:00 Vietnam time a check guarantees departures that reached their minimum, flags those short of it on their decision date, and releases agency allotments that reached their release date.")}
      </span>
      <Button size="sm" disabled={run.isPending} onClick={() => run.mutate()}>
        <RefreshCw size={14} /> {t("Run checks now")}
      </Button>
    </div>
  );
}

function FlagModal({ departure, onClose, onDone }: { departure: DeskDeparture | null; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const [code, setCode] = useState<IncidentCode>("weather");
  const flag = useMutation({
    mutationFn: () => b2bDeskApi.flag(departure!.id, code),
    onSuccess: (inc) => {
      toast.success(t("Incident flagged; {0} agenc{1} told", inc.partners_notified ?? 0, inc.partners_notified === 1 ? "y" : "ies"));
      onDone();
      onClose();
    },
  });
  return (
    <Modal
      open={!!departure}
      onClose={onClose}
      title={t("Flag incident on departure")}
      footer={
        <>
          <Button onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="danger" disabled={flag.isPending} onClick={() => flag.mutate()}>
            {t("Flag incident")}
          </Button>
        </>
      }
    >
      {departure && (
        <div className="flex flex-col gap-3 text-[13px] text-body">
          <p>
            {t("{0}, departure", departure.tour_title ?? t("This tour"))} <DateText value={departure.start_date} />{t(". {0} agenc{1} on it and will see the incident in their CRM.", departure.partners, departure.partners === 1 ? "y is" : "ies are")}
          </p>
          <label className="flex flex-col gap-1">
            <span className="text-xs font-semibold text-muted">{t("Type")}</span>
            <Select size="sm" className={fieldCls} value={code} onChange={(e) => setCode(e.target.value as IncidentCode)}>
              {INCIDENT_CODES.map((c) => (
                <option key={c} value={c}>
                  {tx(INCIDENT_LABEL[c])}
                </option>
              ))}
            </Select>
          </label>
          {flag.isError && <p className="text-danger">{tx(errorText(flag.error))}</p>}
        </div>
      )}
    </Modal>
  );
}
