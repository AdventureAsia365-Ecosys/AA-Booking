"use client";
// app/(staff)/b2b-desk/_parts/SupplierGateTab.tsx — B2B desk → "Waiting for suppliers" (AA-1358).
//
// AA confirms an agency booking only once every supplier of it said yes (PR-33: the supplier confirms before AA
// confirms). This tab lists the agencies' live holds that AA cannot confirm yet, line by line: why each line waits
// (the supplier has not answered, declined, or was never asked) and the supplier requests behind it. A hold whose
// quote never asked its suppliers can ask them from here; the answers are recorded on the Supplier requests tab.
//
// S303 polish: a hold reads as its tour (or first hotel / service) and travel dates, each line as its title, date and
// nights or days; the agency's own keys (a CRM id) are a short secondary reference with the full key in the tooltip
// (lib/gateLabels.ts). On a phone the status pill and the lines take the full card width (no label beside them), so
// "1 line waits for suppliers" is never clipped at the card's edge.
//
// AA-1355 (S307 finding): every time of day (hold end, price hold, answer due) shows in the ops time zone the API sends
// (`time_zone`, setting b2b_ops_timezone) with its offset label (ui/booking/ZonedTime.tsx), not the browser's zone.
//
// AA-1359: when the suppliers' confirmed nets changed the price, the status shows the final price (provisional →
// final). It applied at once, lower or higher, and the agency was told (business owner decision D4b = C); the agency
// decides what to do (S305: no free-cancel right, a cancel follows the normal policy and fees).
//
// AA-1322: `?hold=<id>` (a link from the desk Inbox) narrows the list to that hold, with "Show every hold" to clear it.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import { lineLength, shortRef, waitingLines } from "@/lib/gateLabels";
import {
  supplierGateApi,
  type GateBasis,
  type GateHold,
  type GateKeptBy,
  type GateLine,
  type GateRequest,
  type GateState,
} from "@/lib/api/supplierGate";
import { Button, DataTable, DateText, Pill, SegmentedControl, useCan, useToast, useUrlFilters, type BookingTone } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { OpsZone, ZonedTime } from "@/ui/booking/ZonedTime";
import { MSG } from "./SupplierGateTab.messages";

type T = ReturnType<typeof useT>;

const STATE_TONE: Record<GateState, BookingTone> = {
  waiting: "warning",
  confirmed: "success",
  price_changed: "info",
  declined: "danger",
  not_requested: "neutral",
};

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function stateLabels(t: T): Record<GateState, string> {
  return {
    waiting: t("Waiting for supplier"),
    confirmed: t("Supplier confirmed"),
    price_changed: t("Confirmed, new price"),
    declined: t("Supplier declined"),
    not_requested: t("Supplier not asked"),
  };
}

function basisLabels(t: T): Record<GateBasis, string> {
  return {
    contract: t("AA's contracted space"),
    supplier: t("Needs the supplier's yes"),
    departure: t("AA departure (on-request desk)"),
    unaskable: t("Nothing to ask (on-request desk)"),
  };
}

/** One line's pill: its supplier state, or what it rests on when no supplier is asked (pure). */
export function linePill(t: T, l: GateLine): { tone: BookingTone; label: string } {
  if (l.basis !== "supplier") return { tone: "neutral", label: basisLabels(t)[l.basis] };
  if (l.price_hold_lapsed) return { tone: "danger", label: t("Supplier's price hold lapsed") };
  const state = l.supplier_state ?? "not_requested";
  return { tone: STATE_TONE[state], label: stateLabels(t)[state] };
}

function DateSpan({ start, end }: { start: string | null; end: string | null }) {
  if (!start) return null;
  return (
    <span>
      <DateText value={start} />
      {end && end !== start && (
        <>
          {" – "}
          <DateText value={end} />
        </>
      )}
    </span>
  );
}

function LineFacts({ line }: { line: GateLine }) {
  const t = useT(MSG);
  const length = lineLength(line);
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted">
      {line.service_date && <DateText value={line.service_date} />}
      {length && <span>{length.unit === "nights" ? t("{0} nights", length.n) : t("{0} days", length.n)}</span>}
      {line.due_at && (
        <span>
          {t("due")} <ZonedTime value={line.due_at} />
        </span>
      )}
      {line.requests.map((r) => (
        <span key={r.code} title={r.supplier_name}>
          {r.code} · {r.supplier_name}
          <PriceHoldNote request={r} />
        </span>
      ))}
    </span>
  );
}

/** AA-1355 (pure): what staff do about a new-net request's DMC price hold, or null when it needs nothing said. */
export function priceHoldText(t: T, r: GateRequest): string | null {
  if (r.price_hold === "lapsed") return t("price hold lapsed: withdraw the request and ask again");
  if (r.price_hold === "not_stated") return t("DMC stated no price hold: ask it how long it holds this price");
  return null;
}

function PriceHoldNote({ request }: { request: GateRequest }) {
  const t = useT(MSG);
  const text = priceHoldText(t, request);
  if (request.price_hold === "held" && request.price_hold_until) {
    return (
      <span data-testid="supplier-gate-request-price-hold">
        {" · "}
        {t("price held until")} <ZonedTime value={request.price_hold_until} />
      </span>
    );
  }
  if (!text) return null;
  return (
    <span className={request.price_hold === "lapsed" ? "text-danger" : "text-warning"} data-testid="supplier-gate-request-price-hold">
      {" · "}
      {text}
    </span>
  );
}

function LineRow({ line }: { line: GateLine }) {
  const t = useT(MSG);
  const pill = linePill(t, line);
  return (
    <li className="flex min-w-0 flex-col gap-1 text-left text-type-small text-body" data-testid="supplier-gate-line">
      <span className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 font-medium text-ink [overflow-wrap:anywhere]" title={line.line_ref}>
          {line.title ?? t("Line {0}", shortRef(line.line_ref))}
        </span>
        <Pill tone={pill.tone}>{pill.label}</Pill>
      </span>
      <LineFacts line={line} />
    </li>
  );
}

function LinesCell({ hold }: { hold: GateHold }) {
  return (
    <ul className="flex w-full min-w-0 flex-col gap-2">
      {hold.lines.map((l) => (
        <LineRow key={l.line_ref} line={l} />
      ))}
    </ul>
  );
}

/** AA-1359: the final price line under the status, when the suppliers' confirmed nets changed the price (pure). */
export function finalPriceText(t: T, hold: GateHold): string | null {
  const f = hold.final_quote;
  if (!f) return null;
  const prices = `${f.provisional_total} → ${f.final_total} ${f.currency}`; // amounts and a code: no words to translate
  return `${t("Final price applied, agency told")}: ${prices}`;
}

/** AA-1355: why the agency's hold at the final price runs until that time (the rule that set it). */
const KEPT_BY: Record<GateKeptBy, string> = {
  agency: "hold after a price change (Pricing policy)",
  hold: "the hold already ran longer",
  dmc: "the DMC's stated price hold",
  departure: "the departure starts",
};

/** AA-1355 (pure): the reason text of a kept hold, or null when the final quote predates it. */
export function keptByText(t: T, hold: GateHold): string | null {
  const by = hold.final_quote?.hold_kept_by;
  return by ? t(KEPT_BY[by]) : null;
}

function StatusCell({ hold }: { hold: GateHold }) {
  const t = useT(MSG);
  const price = finalPriceText(t, hold);
  const kept = hold.final_quote?.hold_kept_until;
  const keptBy = keptByText(t, hold);
  const notStated = hold.final_quote?.dmc_not_stated ?? 0;
  // Desk UX: nothing is left for AA once every supplier said yes; the agency confirms in its CRM before the hold ends.
  const pill = hold.ready ? (
    <span className="flex flex-col items-start gap-0.5" data-testid="supplier-gate-agency">
      <Pill tone="info">{t("Waiting for the agency")}</Pill>
      <span className="text-xs text-muted">
        {t("The agency confirms in its CRM; the hold ends")} <ZonedTime value={hold.expires_at} />
      </span>
    </span>
  ) : (
    <Pill tone="warning">{t("{0} lines wait for suppliers", waitingLines(hold.lines))}</Pill>
  );
  return (
    <span className="flex min-w-0 flex-col gap-1">
      {pill}
      {price && (
        <span className="text-xs text-body" data-testid="supplier-gate-final-price">
          {price}
        </span>
      )}
      {kept && (
        <span className="text-xs text-muted" data-testid="supplier-gate-price-held">
          {t("Agency holds this price until")} <ZonedTime value={kept} />
          {keptBy ? ` · ${keptBy}` : ""}
        </span>
      )}
      {notStated ? (
        <span className="text-xs text-warning" data-testid="supplier-gate-dmc-not-stated">
          {t("{0} DMCs stated no price hold: ask them before the agency confirms", notStated)}
        </span>
      ) : null}
    </span>
  );
}

function HoldCell({ hold }: { hold: GateHold }) {
  const t = useT(MSG);
  const agency = hold.agency_name ?? t("Agency");
  return (
    <span className="flex min-w-0 flex-col gap-0.5" data-testid="supplier-gate-hold">
      <span className="text-type-body font-medium text-ink [overflow-wrap:anywhere]">{hold.title ?? agency}</span>
      {hold.title && <span className="text-xs text-body">{agency}</span>}
      {hold.start_date && (
        <span className="text-xs text-body">
          <DateSpan start={hold.start_date} end={hold.end_date} />
        </span>
      )}
      <span className="text-xs text-muted" title={hold.proposal_ref}>
        {t("Ref {0}", shortRef(hold.proposal_ref))}
      </span>
    </span>
  );
}

/** Whether some line was never asked (the hold's quote did not ask its suppliers; pure). */
export function needsAsking(hold: GateHold): boolean {
  return hold.lines.some((l) => l.blocking && l.requests.length === 0);
}

function columnsFor(t: T, ask: ((h: GateHold) => void) | null, busy: boolean): ColumnDef<GateHold, unknown>[] {
  const base: ColumnDef<GateHold, unknown>[] = [
    {
      id: "agency",
      header: t("Booking"),
      accessorFn: (h) => h.title ?? h.agency_name ?? "",
      cell: ({ row }) => <HoldCell hold={row.original} />,
    },
    {
      id: "expires",
      header: t("Hold ends"),
      accessorFn: (h) => h.expires_at,
      cell: ({ row }) => <ZonedTime value={row.original.expires_at} />,
    },
    // On a phone card these two take the full width without their label (meta.hideLabelOnCard): a label beside the
    // pill pushed "1 line waits for suppliers" past the card's right edge at 390 px.
    {
      id: "status",
      header: t("AA confirmation"),
      meta: { hideLabelOnCard: true },
      cell: ({ row }) => <StatusCell hold={row.original} />,
    },
    {
      id: "lines",
      header: t("Lines"),
      enableSorting: false,
      meta: { hideLabelOnCard: true },
      cell: ({ row }) => <LinesCell hold={row.original} />,
    },
  ];
  if (!ask) return base;
  const action: ColumnDef<GateHold, unknown> = {
    id: "actions",
    header: "",
    enableSorting: false,
    cell: ({ row }) =>
      needsAsking(row.original) ? (
        <Button size="sm" disabled={busy} onClick={() => ask(row.original)}>
          {t("Ask suppliers")}
        </Button>
      ) : null,
  };
  return [...base, action];
}

export function SupplierGateTab() {
  const t = useT(MSG);
  const { get, set } = useUrlFilters();
  const canWrite = useCan("b2b_desk.write");
  const qc = useQueryClient();
  const toast = useToast();
  const blocked = get("gate") !== "all";
  const holdId = get("hold") || null; // AA-1322: one hold, from the desk Inbox
  const includeTest = get("test") === "1"; // desk UX: test agencies hidden unless "Show test data"
  const list = useQuery({
    queryKey: ["b2b-desk", "supplier-gate", blocked, includeTest],
    queryFn: () => supplierGateApi.list(blocked, includeTest),
  });
  const ask = useMutation({
    mutationFn: (h: GateHold) => supplierGateApi.ask(h.hold_id),
    onSuccess: (h) => toast.success(t("Suppliers asked for {0}; record their answers on the Supplier requests tab", h.title ?? shortRef(h.proposal_ref))),
    onError: (e) => toast.error(errorText(e)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["b2b-desk"] }),
  });
  return (
    <>
      <SegmentedControl
        appearance="chips"
        size="sm"
        label={t("Holds")}
        className="mb-3"
        options={[
          { value: "blocked", label: t("Waiting for suppliers") },
          { value: "all", label: t("All live holds") },
        ]}
        value={blocked ? "blocked" : "all"}
        onChange={(k) => set("gate", k === "all" ? "all" : null)}
      />
      {holdId && (
        <p className="mb-3 flex flex-wrap items-center gap-2 text-xs text-body" data-testid="gate-one-hold">
          {t("Showing one hold, opened from the Inbox.")}
          <Button size="sm" variant="ghost" onClick={() => set("hold", null)}>
            {t("Show every hold")}
          </Button>
        </p>
      )}
      <OpsZone zone={list.data?.time_zone}>
      <DataTable<GateHold>
        searchable={false}
        tableId="b2b-desk-supplier-gate"
        data={(list.data?.items ?? []).filter((h) => !holdId || h.hold_id === holdId)}
        columns={columnsFor(t, canWrite ? ask.mutate : null, ask.isPending)}
        getRowId={(h) => h.hold_id}
        loading={list.isLoading}
        error={list.isError ? (list.error as Error).message : null}
        onRetry={() => list.refetch()}
        emptyTitle={t("No hold waits for a supplier")}
        emptyDescription={t("An agency hold comes here while a supplier of it has not confirmed. AA confirms the booking once every supplier said yes.")}
        tableMinWidth={980}
      />
      </OpsZone>
      <p className="mt-3 text-xs text-muted">
        {t("The agency's confirm is refused until every supplier line is confirmed; it sees which lines still wait.")}
      </p>
    </>
  );
}
