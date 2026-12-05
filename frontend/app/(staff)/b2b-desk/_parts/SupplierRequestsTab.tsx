"use client";
// app/(staff)/b2b-desk/_parts/SupplierRequestsTab.tsx — B2B desk → "Supplier requests" (AA-1357, bk-081).
//
// Before an agency quotes its client, Booking e-mails each supplier of an on-request line a booking request with a due
// time (Pricing > Policy, "Supplier request" timings) and reminds it until it answers. Staff record the supplier's
// answer here: confirmed with its reference, confirmed at a new net, or declined. Each answer reaches the agency's CRM
// at once (its line shows "Waiting for supplier" until then). Staff can also send the next reminder now or withdraw a
// request.
// S303 live check: the Due column shows the due time in the ops time zone the API sends (`time_zone`, setting
// b2b_ops_timezone) with its label ("5 Dec 2026, 14:00 GMT+7"), like the CRM, whatever the browser's zone.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import {
  SUPPLIER_DECLINE_CODES,
  supplierRequestsApi,
  type SupplierAnswer,
  type SupplierDeclineCode,
  type SupplierRequest,
  type SupplierRequestFilter,
  type SupplierRequestStatus,
} from "@/lib/api/supplierRequests";
import {
  Button,
  ConfirmDialog,
  DataTable,
  Input,
  Modal,
  Pill,
  SegmentedControl,
  Select,
  useCan,
  useToast,
  useUrlFilters,
  type BookingTone,
} from "@/ui";
import { CurrencySelect } from "@/ui/core/CurrencySelect";
import { useLang, useT } from "@/ui/core/useI18n";
import { zonedDateTime } from "@/ui/booking/dates";
import { MSG } from "./SupplierRequestsTab.messages";

const STATUS_TONE: Record<SupplierRequestStatus, BookingTone> = {
  open: "warning",
  confirmed: "success",
  confirmed_new_net: "info",
  declined: "danger",
  cancelled: "neutral",
};
type Outcome = SupplierAnswer["outcome"];

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function overdue(r: SupplierRequest): boolean {
  return r.status === "open" && new Date(r.due_at).getTime() <= Date.now();
}

type T = ReturnType<typeof useT>;

function statusLabels(t: T): Record<SupplierRequestStatus, string> {
  return {
    open: t("Waiting for supplier"),
    confirmed: t("Confirmed"),
    confirmed_new_net: t("Confirmed at a new net"),
    declined: t("Declined"),
    cancelled: t("Withdrawn"),
  };
}

function mailText(t: T, r: SupplierRequest): string {
  if (r.mail_status === "sent") return r.redirected ? t("Sent to the staff inbox (test)") : t("Sent");
  if (r.mail_status === "queued") return t("Sending");
  return r.mail_status === "no_email" ? t("No supplier e-mail: phone the supplier") : t("Not sent: phone the supplier");
}

function StatusCell({ r }: { r: SupplierRequest }) {
  const t = useT(MSG);
  return (
    <span className="flex flex-col gap-1">
      <Pill tone={STATUS_TONE[r.status]}>{statusLabels(t)[r.status]}</Pill>
      {r.supplier_ref && <span className="text-xs text-muted">{t("Ref {0}", r.supplier_ref)}</span>}
      {r.new_net_amount && <span className="text-xs text-muted">{t("New net {0} {1}", r.new_net_amount, r.new_net_currency ?? "")}</span>}
    </span>
  );
}

function MailCell({ r }: { r: SupplierRequest }) {
  const t = useT(MSG);
  return (
    <span className="flex flex-col text-xs text-muted">
      <span>{mailText(t, r)}</span>
      {r.reminder_count > 0 && <span>{t("{0} reminder(s)", r.reminder_count)}</span>}
    </span>
  );
}

interface Actions {
  answer: (r: SupplierRequest) => void;
  remind: (r: SupplierRequest) => void;
  withdraw: (r: SupplierRequest) => void;
  reminding: boolean;
}

function ActionsCell({ r, on }: { r: SupplierRequest; on: Actions }) {
  const t = useT(MSG);
  const live = r.status === "open" || r.status === "confirmed" || r.status === "confirmed_new_net";
  return (
    <span className="flex justify-end gap-2">
      {r.status === "open" && (
        <>
          <Button size="sm" variant="primary" onClick={() => on.answer(r)} ariaLabel={t("Record the answer of {0}", r.code)}>
            {t("Record answer")}
          </Button>
          <Button size="sm" disabled={on.reminding} onClick={() => on.remind(r)} ariaLabel={t("Remind {0} now", r.code)}>
            {t("Remind now")}
          </Button>
        </>
      )}
      {live && (
        <Button size="sm" variant="danger" onClick={() => on.withdraw(r)} ariaLabel={t("Withdraw {0}", r.code)}>
          {t("Withdraw")}
        </Button>
      )}
    </span>
  );
}

/** The due time in the ops zone, with the zone's label ("5 Dec 2026, 14:00 GMT+7"). */
function DueTime({ value, timeZone }: { value: string; timeZone: string | undefined }) {
  const lang = useLang();
  const due = zonedDateTime(value, timeZone, lang);
  if (!due) return <span>—</span>;
  return (
    <time suppressHydrationWarning dateTime={due.iso} title={timeZone}>
      {due.text} <span className="text-muted">{due.zone}</span>
    </time>
  );
}

function columnsFor(t: T, actions: Actions | null, timeZone: string | undefined): ColumnDef<SupplierRequest, unknown>[] {
  const base: ColumnDef<SupplierRequest, unknown>[] = [
    {
      id: "request",
      header: t("Request"),
      accessorFn: (r) => r.code,
      cell: ({ row }) => (
        <span className="flex min-w-0 flex-col">
          <span className="text-[13.5px] font-medium text-ink">{row.original.code}</span>
          <span className="max-w-[220px] truncate text-xs text-muted" title={row.original.supplier_name}>
            {row.original.supplier_name}
          </span>
        </span>
      ),
    },
    {
      id: "agency",
      header: t("Agency"),
      accessorFn: (r) => r.agency_name ?? "",
      cell: ({ row }) => <span className="text-[13px] text-body">{row.original.agency_name ?? t("Agency")}</span>,
    },
    {
      id: "due",
      header: t("Due"),
      accessorFn: (r) => r.due_at,
      cell: ({ row }) => (
        <span className="flex flex-col gap-1 text-[13px] text-body">
          <DueTime value={row.original.due_at} timeZone={timeZone} />
          {overdue(row.original) && <Pill tone="danger">{t("Overdue")}</Pill>}
        </span>
      ),
    },
    { id: "status", header: t("Status"), accessorFn: (r) => r.status, cell: ({ row }) => <StatusCell r={row.original} /> },
    { id: "mail", header: t("E-mail"), accessorFn: (r) => r.mail_status, cell: ({ row }) => <MailCell r={row.original} /> },
  ];
  if (!actions) return base;
  return [...base, { id: "actions", header: "", enableSorting: false, cell: ({ row }) => <ActionsCell r={row.original} on={actions} /> }];
}

function WithdrawConfirm({ request, busy, onClose, onConfirm }: {
  request: SupplierRequest | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (r: SupplierRequest) => void;
}) {
  const t = useT(MSG);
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

export function SupplierRequestsTab() {
  const t = useT(MSG);
  const { get, set } = useUrlFilters();
  const canWrite = useCan("b2b_desk.write");
  const qc = useQueryClient();
  const toast = useToast();
  const status = (get("requests") || "open") as SupplierRequestFilter;
  const list = useQuery({ queryKey: ["b2b-desk", "supplier-requests", status], queryFn: () => supplierRequestsApi.list(status) });
  const [answering, setAnswering] = useState<SupplierRequest | null>(null);
  const [withdrawing, setWithdrawing] = useState<SupplierRequest | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["b2b-desk"] });
  const remind = useMutation({
    mutationFn: (r: SupplierRequest) => supplierRequestsApi.remind(r.code),
    onSuccess: (a) => toast.success(t("{0}: the next reminder goes out within a minute", a.code)),
    onError: (e) => toast.error(errorText(e)),
    onSettled: refresh,
  });
  const withdraw = useMutation({
    mutationFn: (r: SupplierRequest) => supplierRequestsApi.withdraw(r.code),
    onSuccess: (a) => toast.success(t("{0} withdrawn; the agency is told", a.code)),
    onError: (e) => toast.error(errorText(e)),
    onSettled: () => {
      setWithdrawing(null);
      refresh();
    },
  });
  const actions: Actions = { answer: setAnswering, remind: remind.mutate, withdraw: setWithdrawing, reminding: remind.isPending };

  return (
    <>
      <SegmentedControl
        appearance="chips"
        size="sm"
        label={t("Request state")}
        className="mb-3"
        options={[
          { value: "open", label: t("Waiting for supplier") },
          { value: "overdue", label: t("Overdue") },
          { value: "answered", label: t("Answered") },
          { value: "all", label: t("All") },
        ]}
        value={status}
        onChange={(k) => set("requests", k === "open" ? null : k)}
      />
      <DataTable<SupplierRequest>
        searchable={false}
        tableId="b2b-desk-supplier-requests"
        data={list.data?.items ?? []}
        columns={columnsFor(t, canWrite ? actions : null, list.data?.time_zone)}
        getRowId={(r) => r.id}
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
      <AnswerModal request={answering} onClose={() => setAnswering(null)} onDone={refresh} />
      <WithdrawConfirm request={withdrawing} busy={withdraw.isPending} onClose={() => setWithdrawing(null)} onConfirm={withdraw.mutate} />
    </>
  );
}

interface Draft {
  outcome: Outcome;
  ref: string;
  net: string;
  currency: string;
  code: SupplierDeclineCode;
}

const EMPTY: Draft = { outcome: "confirmed", ref: "", net: "", currency: "USD", code: "sold_out" };

/** The answer body of a draft (pure). */
function answerBody(d: Draft): SupplierAnswer {
  if (d.outcome === "declined") return { outcome: "declined", decline_code: d.code };
  if (d.outcome === "confirmed") return { outcome: "confirmed", supplier_ref: d.ref.trim() };
  return { outcome: "confirmed_new_net", supplier_ref: d.ref.trim(), new_net_amount: d.net.trim(), new_net_currency: d.currency };
}

/** Whether the draft can be saved: a reference to confirm, and a money amount for a new net (pure). */
function answerReady(d: Draft): boolean {
  if (d.outcome === "declined") return true;
  if (d.ref.trim() === "") return false;
  return d.outcome === "confirmed" || /^\d+(\.\d{1,2})?$/.test(d.net.trim());
}

function NetFields({ d, update }: { d: Draft; update: (p: Partial<Draft>) => void }) {
  const t = useT(MSG);
  return (
    <div className="flex flex-col gap-1">
      <div className="flex gap-2">
        <label className="flex flex-1 flex-col gap-1">
          <span className="text-xs font-semibold text-muted">{t("New net amount")}</span>
          <Input value={d.net} inputMode="decimal" onChange={(e) => update({ net: e.target.value })} />
        </label>
        <label className="flex flex-col gap-1">
          <span className="text-xs font-semibold text-muted">{t("Currency")}</span>
          <CurrencySelect size="sm" value={d.currency} onChange={(e) => update({ currency: e.target.value })} />
        </label>
      </div>
      {/* AA-1359: the final quote reprices from this total with the same margin. */}
      <span className="text-xs text-muted">{t("The supplier's total for every item of this request")}</span>
    </div>
  );
}

function DeclineField({ d, update }: { d: Draft; update: (p: Partial<Draft>) => void }) {
  const t = useT(MSG);
  const label: Record<SupplierDeclineCode, string> = {
    sold_out: t("Sold out"),
    supplier_unavailable: t("Supplier unavailable"),
    other: t("Other"),
  };
  return (
    <label className="flex flex-col gap-1">
      <span className="text-xs font-semibold text-muted">{t("Reason")}</span>
      <Select size="sm" value={d.code} onChange={(e) => update({ code: e.target.value as SupplierDeclineCode })}>
        {SUPPLIER_DECLINE_CODES.map((c) => (
          <option key={c} value={c}>
            {label[c]}
          </option>
        ))}
      </Select>
    </label>
  );
}

function AnswerFields({ d, update }: { d: Draft; update: (p: Partial<Draft>) => void }) {
  const t = useT(MSG);
  return (
    <>
      <SegmentedControl
        appearance="chips"
        size="sm"
        label={t("Answer")}
        options={[
          { value: "confirmed", label: t("Confirmed") },
          { value: "confirmed_new_net", label: t("Confirmed at a new net") },
          { value: "declined", label: t("Declined") },
        ]}
        value={d.outcome}
        onChange={(k) => update({ outcome: k as Outcome })}
      />
      {d.outcome !== "declined" && (
        <label className="flex flex-col gap-1">
          <span className="text-xs font-semibold text-muted">{t("Supplier reference")}</span>
          <Input value={d.ref} maxLength={100} onChange={(e) => update({ ref: e.target.value })} />
        </label>
      )}
      {d.outcome === "confirmed_new_net" && <NetFields d={d} update={update} />}
      {d.outcome === "declined" && <DeclineField d={d} update={update} />}
    </>
  );
}

function AnswerModal({ request, onClose, onDone }: { request: SupplierRequest | null; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const update = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }));
  const answer = useMutation({
    mutationFn: () => supplierRequestsApi.answer(request!.code, answerBody(draft)),
    onSuccess: (a) => {
      toast.success(t("{0} answered; the agency is told", a.code));
      setDraft(EMPTY);
      onDone();
      onClose();
    },
  });
  return (
    <Modal
      open={!!request}
      onClose={onClose}
      title={t("Supplier answer for {0}", request?.code ?? "")}
      footer={
        <>
          <Button onClick={onClose}>{t("Cancel")}</Button>
          <Button variant="primary" disabled={!answerReady(draft) || answer.isPending} onClick={() => answer.mutate()}>
            {t("Save answer")}
          </Button>
        </>
      }
    >
      {request && (
        <div className="flex flex-col gap-3 text-[13px] text-body">
          <p>{t("What {0} answered. The agency sees it in its CRM at once.", request.supplier_name)}</p>
          <AnswerFields d={draft} update={update} />
          {answer.isError && <p className="text-danger">{errorText(answer.error)}</p>}
        </div>
      )}
    </Modal>
  );
}
