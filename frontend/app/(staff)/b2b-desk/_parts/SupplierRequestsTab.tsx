"use client";
// app/(staff)/b2b-desk/_parts/SupplierRequestsTab.tsx — B2B desk → "Supplier requests" (AA-1357, bk-081).
//
// Before an agency quotes its client, Booking e-mails each supplier of an on-request line a booking request with a due
// time (Pricing > Policy, "Supplier request" timings) and reminds it until it answers. Staff record the supplier's
// answer here: confirmed as asked, confirmed at a new price, or declined. Each answer reaches the agency's CRM at once.
// S303 live check: due times show in the ops time zone the API sends (`time_zone`, setting b2b_ops_timezone).
//
// B2B desk UX, phase 1 (approval-UX advisory, 05/12/2026):
//   - each row says what is asked: the supplier in bold, then "tour / hotel · date · nights · travellers", the agency
//     and the request code in grey, the due chip ("in 5 h" / "2 h late"), the supplier price, and ONE primary action
//     (Record answer); remind and withdraw sit in the row menu;
//   - AA-1365: a declined request offers "Alternatives" (AlternativesDrawer.tsx: same class, other suppliers).
//   - AA-1411: the DMC answers through the link of its e-mail; such an answer reads "Answered by the DMC via link ·
//     <time>" with its note. An answered request has "Change answer" in the row menu (the same drawer; the latest
//     answer wins, the audit keeps both) until a confirmed booking holds it (the API refuses then).
//   - "Record answer" is a right-side drawer with a price preview and Save & next (RecordAnswerDrawer.tsx);
//   - select rows → "Remind selected": the server checks each again and the toast says "2 reminded, 1 skipped: …";
//   - the state chips carry their counts (the same numbers as the desk header), and test data stays hidden unless
//     "Show test data" is on (the page's switch, `test=1` in the URL).
//   - AA-1362 (S306 rehearsal: one request among ~60 test rows was not on the first page): the search box (`q` in
//     the URL) finds a request by its code, the agency's proposal ref, the supplier or the agency (server side; the
//     chip counts stay those of the whole state).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import { nextOverdue, skippedReasons } from "@/lib/deskLabels";
import {
  supplierRequestsApi,
  type RemindMany,
  type SupplierRequestFilter,
  type SupplierRequestList,
  type SupplierRequestRow,
} from "@/lib/api/supplierRequests";
import {
  Button,
  ConfirmDialog,
  DataTable,
  FilterBar,
  Money,
  Pill,
  RowMenu,
  SegmentedControl,
  useCan,
  useToast,
  useUrlFilters,
  type RowMenuItem,
} from "@/ui";
import { useFormat, useT } from "@/ui/core/useI18n";
import { AlternativesDrawer } from "./AlternativesDrawer";
import { MSG as ALT_MSG } from "./AlternativesDrawer.messages";
import { RecordAnswerDrawer } from "./RecordAnswerDrawer";
import { AskedLine, DueChip, StatePill } from "./SupplierRequestCells";
import { MSG } from "./SupplierRequestsTab.messages";
import { useNow } from "./useNow";

const useTabT = () => useT(MSG);
type T = ReturnType<typeof useTabT>; // keeps each message's arguments typed

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function mailText(t: T, r: SupplierRequestRow): string | null {
  if (r.mail_status === "sent") return r.redirected ? t("Sent to the staff inbox (test)") : null;
  if (r.mail_status === "queued") return t("Sending");
  return r.mail_status === "no_email" ? t("No supplier e-mail: phone the supplier") : t("Not sent: phone the supplier");
}

/** "2 reminded, 1 skipped: already answered" (the bulk reminder's toast). */
export function remindSummary(t: T, out: RemindMany): string {
  const reason: Record<string, string> = {
    closed: t("already answered or withdrawn"),
    reminder_limit: t("reminder limit reached"),
    not_found: t("not found"),
    unavailable: t("could not be reminded"),
  };
  const head = t("{0} reminded, {1} skipped", out.reminded, out.skipped);
  const why = skippedReasons(out.results).map((s) => `${s.count} ${reason[s.reason] ?? s.reason}`);
  return why.length ? `${head}: ${why.join(", ")}` : head;
}

function RequestCell({ r }: { r: SupplierRequestRow }) {
  const t = useTabT();
  const mail = mailText(t, r);
  return (
    <span className="flex min-w-0 flex-col gap-0.5" data-testid="supplier-request-row">
      <span className="flex flex-wrap items-center gap-2">
        <span className="text-type-body font-semibold text-ink [overflow-wrap:anywhere]">{r.supplier_name}</span>
        {r.test_data && <Pill tone="neutral">{t("Test data")}</Pill>}
      </span>
      <AskedLine r={r} />
      <span className="text-xs text-muted [overflow-wrap:anywhere]">
        {r.agency_name ?? t("Agency")} · {r.code}
      </span>
      {mail && <span className="text-xs text-danger">{mail}</span>}
    </span>
  );
}

/** AA-1411: the answer came from the DMC's own link (backend answered_by "supplier:link"). */
export const LINK_ACTOR = "supplier:link";
const ANSWERED = new Set(["confirmed", "confirmed_new_net", "declined"]);

function StatusCell({ r }: { r: SupplierRequestRow }) {
  const t = useTabT();
  const { formatDateTime } = useFormat();
  return (
    <span className="flex flex-col items-start gap-1">
      <StatePill r={r} />
      {r.answered_by === LINK_ACTOR && r.answered_at && (
        <span className="text-xs text-muted" data-testid="answered-via-link">
          {t("Answered by the DMC via link · {0}", formatDateTime(r.answered_at))}
        </span>
      )}
      {r.answer_note && <span className="text-xs text-muted [overflow-wrap:anywhere]">{t("Note: {0}", r.answer_note)}</span>}
      {r.supplier_ref && <span className="text-xs text-muted">{t("Ref {0}", r.supplier_ref)}</span>}
      {r.new_net_amount && (
        <span className="text-xs text-muted">
          {t("New supplier price")} <Money amount={r.new_net_amount} currency={r.new_net_currency} />
        </span>
      )}
      {r.reminder_count > 0 && <span className="text-xs text-muted">{t("{0} reminder(s)", r.reminder_count)}</span>}
    </span>
  );
}

interface Actions {
  answer: (r: SupplierRequestRow) => void;
  remind: (r: SupplierRequestRow) => void;
  withdraw: (r: SupplierRequestRow) => void;
  alternatives: (r: SupplierRequestRow) => void; // AA-1365: same-class alternatives after a decline
}

function ActionsCell({ r, on }: { r: SupplierRequestRow; on: Actions }) {
  const t = useTabT();
  const tAlt = useT(ALT_MSG);
  const live = r.status === "open" || r.status === "confirmed" || r.status === "confirmed_new_net";
  const menu: RowMenuItem[] = [];
  if (r.status === "open") menu.push({ label: t("Remind now"), onSelect: () => on.remind(r) });
  if (ANSWERED.has(r.status)) menu.push({ label: t("Change answer"), onSelect: () => on.answer(r) });
  if (live) menu.push({ label: t("Withdraw"), danger: true, onSelect: () => on.withdraw(r) });
  return (
    <span className="flex items-center justify-end gap-2">
      {r.status === "open" && (
        <Button size="sm" variant="primary" onClick={() => on.answer(r)} ariaLabel={t("Record the answer of {0}", r.code)}>
          {t("Record answer")}
        </Button>
      )}
      {r.status === "declined" && (
        <Button size="sm" variant="ghost" onClick={() => on.alternatives(r)}>
          {tAlt("Alternatives")}
        </Button>
      )}
      {menu.length > 0 && <RowMenu items={menu} label={t("More actions for {0}", r.code)} />}
    </span>
  );
}

function columnsFor(t: T, actions: Actions | null, timeZone: string | undefined): ColumnDef<SupplierRequestRow, unknown>[] {
  const base: ColumnDef<SupplierRequestRow, unknown>[] = [
    { id: "request", header: t("What is asked"), accessorFn: (r) => r.supplier_name, cell: ({ row }) => <RequestCell r={row.original} /> },
    { id: "due", header: t("Answer due"), accessorFn: (r) => r.due_at, cell: ({ row }) => <DueChip r={row.original} timeZone={timeZone} /> },
    {
      id: "price",
      header: t("Supplier price"),
      accessorFn: (r) => Number(r.net_total ?? 0),
      cell: ({ row }) => <Money amount={row.original.net_total} currency={row.original.net_currency} />,
    },
    { id: "status", header: t("Status"), accessorFn: (r) => r.status, cell: ({ row }) => <StatusCell r={row.original} /> },
  ];
  if (!actions) return base;
  return [...base, { id: "actions", header: "", enableSorting: false, cell: ({ row }) => <ActionsCell r={row.original} on={actions} /> }];
}

function WithdrawConfirm({ request, busy, onClose, onConfirm }: {
  request: SupplierRequestRow | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (r: SupplierRequestRow) => void;
}) {
  const t = useTabT();
  return (
    <ConfirmDialog
      open={request !== null}
      onClose={onClose}
      onConfirm={() => request && onConfirm(request)}
      title={t("Withdraw {0}", request?.code ?? "")}
      message={t("Tell {0} the request is no longer needed. The agency's line stops waiting for this supplier.", request?.supplier_name ?? "")}
      confirmLabel={t("Withdraw request")}
      busy={busy}
      testId="confirm-withdraw-supplier-request"
    />
  );
}

/** The state chips with their counts (the same numbers as the desk header). */
function stateOptions(t: T, counts: SupplierRequestList["counts"] | undefined) {
  const chip = (label: string, n: number | undefined) => (n === undefined ? label : `${label} (${n})`);
  return [
    { value: "open", label: chip(t("Waiting for supplier"), counts?.open) },
    { value: "overdue", label: chip(t("Supplier overdue"), counts?.overdue) },
    { value: "answered", label: chip(t("Answered"), counts?.answered) },
    { value: "all", label: chip(t("All"), counts?.all) },
  ];
}

function useRequestActions(refresh: () => void) {
  const t = useTabT();
  const toast = useToast();
  const remind = useMutation({
    mutationFn: (r: SupplierRequestRow) => supplierRequestsApi.remind(r.code),
    onSuccess: (a) => toast.success(t("{0}: the next reminder goes out within a minute", a.code)),
    onError: (e) => toast.error(errorText(e)),
    onSettled: refresh,
  });
  const remindMany = useMutation({
    mutationFn: (rows: SupplierRequestRow[]) => supplierRequestsApi.remindMany(rows.map((r) => r.code)),
    onSuccess: (out) => (out.skipped ? toast.info(remindSummary(t, out)) : toast.success(remindSummary(t, out))),
    onError: (e) => toast.error(errorText(e)),
    onSettled: refresh,
  });
  const withdraw = useMutation({
    mutationFn: (r: SupplierRequestRow) => supplierRequestsApi.withdraw(r.code),
    onSuccess: (a) => toast.success(t("{0} withdrawn; the agency is told", a.code)),
    onError: (e) => toast.error(errorText(e)),
    onSettled: refresh,
  });
  return { remind, remindMany, withdraw };
}

function TabDialogs({ rows, timeZone, answering, setAnswering, withdrawing, setWithdrawing, withdraw, refresh }: {
  rows: SupplierRequestRow[];
  timeZone: string | undefined;
  answering: SupplierRequestRow | null;
  setAnswering: (r: SupplierRequestRow | null) => void;
  withdrawing: SupplierRequestRow | null;
  setWithdrawing: (r: SupplierRequestRow | null) => void;
  withdraw: ReturnType<typeof useRequestActions>["withdraw"];
  refresh: () => void;
}) {
  const now = useNow();
  return (
    <>
      <RecordAnswerDrawer
        request={answering}
        next={answering && now ? nextOverdue(rows, answering.code, now) : null}
        timeZone={timeZone}
        onClose={() => setAnswering(null)}
        onSaved={(openNext) => {
          refresh();
          setAnswering(openNext);
        }}
      />
      <WithdrawConfirm
        request={withdrawing}
        busy={withdraw.isPending}
        onClose={() => setWithdrawing(null)}
        onConfirm={(r) => withdraw.mutate(r, { onSettled: () => setWithdrawing(null) })}
      />
    </>
  );
}

export function SupplierRequestsTab() {
  const t = useTabT();
  const { get, set } = useUrlFilters();
  const canWrite = useCan("b2b_desk.write");
  const qc = useQueryClient();
  const status = (get("requests") || "open") as SupplierRequestFilter;
  const includeTest = get("test") === "1";
  const q = get("q") || undefined;
  const list = useQuery({
    queryKey: ["b2b-desk", "supplier-requests", status, includeTest, q],
    queryFn: () => supplierRequestsApi.list(status, includeTest, q),
  });
  const [answering, setAnswering] = useState<SupplierRequestRow | null>(null);
  const [withdrawing, setWithdrawing] = useState<SupplierRequestRow | null>(null);
  const [alternativesOf, setAlternativesOf] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["b2b-desk"] });
  const { remind, remindMany, withdraw } = useRequestActions(refresh);
  const rows = list.data?.items ?? [];
  const actions: Actions = {
    answer: setAnswering,
    remind: remind.mutate,
    withdraw: setWithdrawing,
    alternatives: (r) => setAlternativesOf(r.code),
  };

  return (
    <>
      <SegmentedControl
        appearance="chips"
        size="sm"
        label={t("Request state")}
        className="mb-3"
        options={stateOptions(t, list.data?.counts)}
        value={status}
        onChange={(k) => set("requests", k === "open" ? null : k)}
      />
      <DataTable<SupplierRequestRow>
        searchable={false}
        filters={<FilterBar search={{ placeholder: t("Search request code, proposal, supplier or agency") }} />}
        tableId="b2b-desk-supplier-requests"
        data={rows}
        columns={columnsFor(t, canWrite ? actions : null, list.data?.time_zone)}
        getRowId={(r) => r.id}
        enableSelection={canWrite}
        bulkActions={({ selectedRows, clearSelection }) => (
          <Button
            size="sm"
            variant="primary"
            disabled={remindMany.isPending}
            onClick={() => remindMany.mutate(selectedRows, { onSuccess: clearSelection })}
          >
            {t("Remind selected")}
          </Button>
        )}
        loading={list.isLoading}
        error={list.isError ? (list.error as Error).message : null}
        onRetry={() => list.refetch()}
        emptyTitle={t("No requests here yet")}
        emptyDescription={t("A request comes here when an agency asks AA for a line that needs the supplier's yes before the agency quotes its client.")}
        tableMinWidth={980}
      />
      <p className="mt-3 text-xs text-muted">
        {t("The time to answer and the reminders follow Pricing > Policy (Supplier request timings).")}
      </p>
      <TabDialogs
        rows={rows}
        timeZone={list.data?.time_zone}
        answering={answering}
        setAnswering={setAnswering}
        withdrawing={withdrawing}
        setWithdrawing={setWithdrawing}
        withdraw={withdraw}
        refresh={refresh}
      />
      <AlternativesDrawer code={alternativesOf} onClose={() => setAlternativesOf(null)} />
    </>
  );
}
