"use client";
// app/(staff)/catalog/trip-plans/_parts/DeparturesPanel.tsx — the "Departures" tab of a trip plan (AA-973 / AA-1073,
// bk-020 / bk-046). The list: start date, status (and At risk when the watch found it short of its minimum on its
// decision date), seats (sold, held, free, kept for agency allotments), the minimum to operate, when sales close and
// the decision date. "Add departure" makes one; "Generate departures" makes a weekly or monthly series with a preview
// (dry run) before it saves. A row opens the departure drawer (?departure=<id>): its rules (capacity, minimum, cutoff,
// decision days, auto-confirm, status) and its agency allotments (propose, approve by another person, reject or
// withdraw). Writes: trip_plan.write (admin, contracting) for departures, b2b_desk.write to propose an allotment (and
// withdraw one's own while pending) and b2b_desk.approve to approve, reject or withdraw any (AA-1155: a decision,
// admin and contracting).
// AA-1073 rest (bk-048): an allotment in force or released offers "Charge fee" (allotted seats not released, approved
// by a second person); the drawer links to the departure board.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { CalendarPlus, Plus, Repeat } from "lucide-react";
import { ApiError, type FieldError } from "@/lib/api/client";
import { endAction } from "@/lib/approveSplit";
import {
  ALLOTMENT_STATE_LABEL,
  WEEKDAYS,
  departuresApi,
  minimumLabel,
  type Allotment,
  type Departure,
  type DepartureDefaults,
  type DepartureRules,
  type DepartureStatus,
  type GenerateRequest,
  type GenerateResult,
} from "@/lib/api/departures";
import {
  Button,
  Checkbox,
  DataTable,
  DateField,
  DateText,
  Drawer,
  FormDrawer,
  Input,
  Pill,
  Section,
  Select,
  useCan,
  useStaff,
  useToast,
  useUrlFilters,
  useChanged,
  useUnsavedClose,
} from "@/ui";
import { isPastDay, localToday } from "@/ui/booking/dates";
import { FormField, errorFor, inputCls } from "../../../_parts/FormField";
import { ChargeFeeModal } from "../../../departures/_parts/ChargeFeeModal";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./DeparturesPanel.messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";

const STATUS: Record<DepartureStatus, { label: string; tone: "neutral" | "success" | "danger" }> = {
  scheduled: { label: "Scheduled", tone: "neutral" },
  guaranteed: { label: "Guaranteed", tone: "success" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

// The form's starting values. The decision day comes from the pricing policy (Pricing > Policy,
// departure_decision_days_default), read with the departure list, never a copy here.
const BASE_RULES: Omit<DepartureRules, "decision_days_before"> = {
  capacity: 16,
  min_to_operate: 0,
  sales_cutoff_days: 0,
  auto_confirm: true,
};

function newRules(defaults: DepartureDefaults): DepartureRules {
  return { ...BASE_RULES, decision_days_before: defaults.decision_days_before };
}

function errorText(e: unknown, fallback = "Something went wrong"): string {
  return e instanceof ApiError ? e.message : fallback;
}

function fieldErrors(e: unknown): FieldError[] {
  return e instanceof ApiError ? e.fieldErrors : [];
}

function toInt(value: string): number {
  const n = Number.parseInt(value, 10);
  return Number.isFinite(n) ? n : 0;
}

/** "YYYY-MM-DD" of today + days (local calendar; the API checks against UTC). */
function dayFromToday(days: number): string {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function DepartureStatusPills({ d }: { d: Pick<Departure, "status" | "at_risk"> & { start_date?: string } }) {
  const t = useT(MSG);
  const tx = useTx();
  // AA-1128: a departure that has left is marked, never shown as still open for sale.
  const gone = d.status !== "cancelled" && isPastDay(d.start_date, localToday());
  return (
    <span className="flex flex-wrap gap-1">
      {gone ? <Pill tone="neutral">{t("Departed")}</Pill> : <Pill tone={STATUS[d.status].tone}>{tx(STATUS[d.status].label)}</Pill>}
      {d.at_risk && !gone && <Pill tone="warning">{t("At risk")}</Pill>}
    </span>
  );
}

const COLUMNS: ColumnDef<Departure, unknown>[] = [
  {
    id: "start",
    header: "Departure",
    accessorFn: (r) => r.start_date,
    cell: ({ row }) => <DateText value={row.original.start_date} className="font-medium text-ink" />,
  },
  { id: "status", header: "Status", accessorFn: (r) => r.status, cell: ({ row }) => <DepartureStatusPills d={row.original} /> },
  {
    id: "seats",
    header: "Seats",
    accessorFn: (r) => r.sold,
    cell: ({ row }) => {
      const d = row.original;
      return (
        <span className="flex flex-col">
          <span className="bk-tabular text-type-small text-body">
            <Phrase text={`${d.sold} sold · ${d.held} held · ${d.available} free / ${d.capacity}`} />
          </span>
          {d.allotted > 0 && (
            <span className="text-xs text-muted">
              <Phrase text={`${d.allotted} in agency allotments (${d.allotment_unused} unused)`} />
            </span>
          )}
        </span>
      );
    },
  },
  {
    id: "minimum",
    header: "Minimum",
    accessorFn: (r) => r.min_to_operate,
    cell: ({ row }) => <span className="text-type-small text-body">{minimumLabel(row.original) ?? <span className="text-muted2"><Phrase text="None" /></span>}</span>,
  },
  {
    id: "sales",
    header: "Sales close",
    accessorFn: (r) => r.sales_close_date,
    cell: ({ row }) => <DateText value={row.original.sales_close_date} className="text-type-small" />,
  },
  {
    id: "decision",
    header: "Decision",
    accessorFn: (r) => r.decision_date,
    cell: ({ row }) =>
      row.original.min_to_operate ? <DateText value={row.original.decision_date} className="text-type-small" /> : <span className="text-muted2">—</span>,
  },
  {
    id: "auto",
    header: "Confirm",
    accessorFn: (r) => r.auto_confirm,
    cell: ({ row }) => <span className="text-type-small text-body">{row.original.auto_confirm ? "Instant" : "On request"}</span>,
  },
];

export function DeparturesPanel({ sourceId }: { sourceId: string }) {
  const t = useT(MSG);
  const canWrite = useCan("trip_plan.write");
  const { get, setMany } = useUrlFilters();
  const [adding, setAdding] = useState(false);
  const [generating, setGenerating] = useState(false);
  const list = useQuery({ queryKey: ["departures", sourceId], queryFn: () => departuresApi.list(sourceId) });
  const open = get("departure");
  const current = list.data?.items.find((d) => d.id === open) ?? null;
  return (
    <Section
      title={t("Departures")}
      description={t("Fixed departures agencies can quote and hold. Sales close on the start date minus the cutoff; on the decision date a departure short of its minimum is flagged at risk on the B2B desk.")}
      actions={
        canWrite && (
          <span className="flex flex-wrap gap-2">
            <Button size="sm" onClick={() => setGenerating(true)}>
              <Repeat size={14} /> {t("Generate departures")}
            </Button>
            <Button size="sm" variant="primary" onClick={() => setAdding(true)}>
              <Plus size={14} /> {t("Add departure")}
            </Button>
          </span>
        )
      }
    >
      <DataTable<Departure>
        searchable={false}
        tableId="trip-plan-departures"
        data={list.data?.items ?? []}
        columns={COLUMNS}
        getRowId={(r) => r.id}
        onRowClick={(r) => setMany({ departure: r.id })}
        loading={list.isLoading}
        error={list.isError ? errorText(list.error, t("Could not load the departures")) : null}
        onRetry={() => list.refetch()}
        emptyTitle={t("No departures yet")}
        emptyDescription={canWrite ? t("Add one, or generate a weekly or monthly series.") : t("Contracting adds the departures of a plan.")}
        tableMinWidth={820}
      />
      {adding && list.data && (
        <NewDepartureDrawer sourceId={sourceId} defaults={list.data.defaults} onClose={() => setAdding(false)} />
      )}
      {generating && list.data && (
        <GenerateDrawer sourceId={sourceId} defaults={list.data.defaults} onClose={() => setGenerating(false)} />
      )}
      {current && <DepartureDrawer departure={current} sourceId={sourceId} onClose={() => setMany({ departure: null })} />}
    </Section>
  );
}

function RulesFields({
  rules,
  onChange,
  errors,
}: {
  rules: DepartureRules;
  onChange: (rules: DepartureRules) => void;
  errors: FieldError[];
}) {
  const t = useT(MSG);
  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <FormField label={t("Seats")} required error={errorFor(errors, "capacity")}>
          <Input
            className={inputCls}
            type="number"
            min={0}
            max={1000}
            value={rules.capacity}
            onChange={(e) => onChange({ ...rules, capacity: toInt(e.target.value) })}
          />
        </FormField>
        <FormField label={t("Minimum to operate")} hint={t("Sold seats it needs to run; 0 = no minimum.")} error={errorFor(errors, "min_to_operate")}>
          <Input
            className={inputCls}
            type="number"
            min={0}
            max={rules.capacity}
            value={rules.min_to_operate}
            onChange={(e) => onChange({ ...rules, min_to_operate: toInt(e.target.value) })}
          />
        </FormField>
        <FormField label={t("Sales cutoff (days)")} hint={t("Sales close this many days before the start.")} error={errorFor(errors, "sales_cutoff_days")}>
          <Input
            className={inputCls}
            type="number"
            min={0}
            max={90}
            value={rules.sales_cutoff_days}
            onChange={(e) => onChange({ ...rules, sales_cutoff_days: toInt(e.target.value) })}
          />
        </FormField>
        <FormField label={t("Decision (days before)")} hint={t("Go or cancel on this day if the minimum is not met.")} error={errorFor(errors, "decision_days_before")}>
          <Input
            className={inputCls}
            type="number"
            min={0}
            max={365}
            value={rules.decision_days_before}
            onChange={(e) => onChange({ ...rules, decision_days_before: toInt(e.target.value) })}
          />
        </FormField>
      </div>
      <Checkbox
        label={t("Confirm agency bookings at once (otherwise AA ops confirm each line on the B2B desk)")}
        checked={rules.auto_confirm}
        onChange={(e) => onChange({ ...rules, auto_confirm: e.target.checked })}
      />
    </>
  );
}

function NewDepartureDrawer({
  sourceId,
  defaults,
  onClose,
}: {
  sourceId: string;
  defaults: DepartureDefaults;
  onClose: () => void;
}) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const qc = useQueryClient();
  const toast = useToast();
  const [start, setStart] = useState(dayFromToday(30));
  const [rules, setRules] = useState<DepartureRules>(() => newRules(defaults));
  const changed = useChanged({ start, rules });
  const save = useMutation({
    mutationFn: () => departuresApi.create(sourceId, { start_date: start, ...rules }),
    onSuccess: (d) => {
      toast.success(t("Departure {0} added", formatDay(d.start_date)));
      qc.invalidateQueries({ queryKey: ["departures", sourceId] });
      onClose();
    },
  });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Add departure")}
      onSubmit={() => save.mutate()}
      busy={save.isPending}
      dirty={changed}
      error={save.isError ? errorText(save.error) : null}
      fieldErrors={fieldErrors(save.error)}
    >
      <FormField label={t("Start date")} required error={errorFor(fieldErrors(save.error), "start_date")}>
        <DateField value={start} onChange={setStart} />
      </FormField>
      <RulesFields rules={rules} onChange={setRules} errors={fieldErrors(save.error)} />
    </FormDrawer>
  );
}

function GenerateDrawer({
  sourceId,
  defaults,
  onClose,
}: {
  sourceId: string;
  defaults: DepartureDefaults;
  onClose: () => void;
}) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const [from, setFrom] = useState(dayFromToday(30));
  const [to, setTo] = useState(dayFromToday(120));
  const [kind, setKind] = useState<"weekly" | "monthly">("weekly");
  const [weekdays, setWeekdays] = useState<number[]>([6]);
  const [monthDay, setMonthDay] = useState(1);
  const [rules, setRules] = useState<DepartureRules>(() => newRules(defaults));
  const [preview, setPreview] = useState<GenerateResult | null>(null);
  const body = (dryRun: boolean): GenerateRequest => ({
    date_from: from,
    date_to: to,
    pattern: kind === "weekly" ? { kind, weekdays } : { kind, day: monthDay },
    ...rules,
    dry_run: dryRun,
  });
  const run = useMutation({
    mutationFn: (dryRun: boolean) => departuresApi.generate(sourceId, body(dryRun)),
    onSuccess: (out) => {
      if (out.dry_run) {
        setPreview(out);
        return;
      }
      toast.success(t("{0} departures created{1}", out.created_count, out.skipped_count ? t(", {0} dates already had one", out.skipped_count) : ""));
      qc.invalidateQueries({ queryKey: ["departures", sourceId] });
      onClose();
    },
  });
  const changed = () => setPreview(null);
  const dirty = useChanged({ from, to, kind, weekdays, monthDay, rules });
  const errors = fieldErrors(run.error);
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Generate departures")}
      width={560}
      onSubmit={() => run.mutate(preview === null)}
      submitLabel={preview === null ? t("Preview dates") : t("Create {0} departures", preview.created_count)}
      busy={run.isPending}
      dirty={dirty}
      error={run.isError ? errorText(run.error) : null}
      fieldErrors={errors}
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <FormField label={t("From")} required error={errorFor(errors, "date_from")}>
          <DateField
            value={from}
            onChange={(v) => {
              setFrom(v);
              changed();
            }}
          />
        </FormField>
        <FormField label={t("To")} required hint={t("At most 400 days after From.")} error={errorFor(errors, "date_to")}>
          <DateField
            value={to}
            onChange={(v) => {
              setTo(v);
              changed();
            }}
          />
        </FormField>
      </div>
      <FormField label={t("Repeat")}>
        <Select
          className={inputCls}
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as "weekly" | "monthly");
            changed();
          }}
        >
          <option value="weekly">{t("Every week on")}</option>
          <option value="monthly">{t("Every month on day")}</option>
        </Select>
      </FormField>
      {kind === "weekly" ? (
        <fieldset className="flex flex-wrap gap-3" aria-label={t("Weekdays")}>
          {WEEKDAYS.map((w) => (
            <Checkbox
              key={w.value}
              label={tx(w.label)}
              checked={weekdays.includes(w.value)}
              onChange={(e) => {
                setWeekdays(e.target.checked ? [...weekdays, w.value].sort() : weekdays.filter((x) => x !== w.value));
                changed();
              }}
            />
          ))}
        </fieldset>
      ) : (
        <FormField label={t("Day of the month")} hint={t("A month without this day is skipped.")}>
          <Input
            className={inputCls}
            type="number"
            min={1}
            max={31}
            value={monthDay}
            onChange={(e) => {
              setMonthDay(toInt(e.target.value));
              changed();
            }}
          />
        </FormField>
      )}
      <RulesFields
        rules={rules}
        onChange={(r) => {
          setRules(r);
          changed();
        }}
        errors={errors}
      />
      {preview && (
        <div className="rounded-md border border-line2 px-3 py-2 text-type-small" data-testid="generate-preview">
          <p className="font-medium text-ink">
            {t("{0} new departure{1}", preview.created_count, preview.created_count === 1 ? "" : "s")}
            {preview.skipped_count > 0 && <span className="font-normal text-muted"> {t("· {0} dates already have one", preview.skipped_count)}</span>}
          </p>
          <p className="mt-1 text-xs text-muted">{preview.created.map((d) => formatDay(d)).join(", ") || t("Nothing new to create.")}</p>
        </div>
      )}
    </FormDrawer>
  );
}

/** The allotment row of the departure record as it opens. */
const NEW_ALLOTMENT = { partner: "", seats: 4, release: 14 };

function DepartureDrawer({ departure, sourceId, onClose }: { departure: Departure; sourceId: string; onClose: () => void }) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const tx = useTx();
  const canWrite = useCan("trip_plan.write");
  const canDesk = useCan("b2b_desk.read");
  const qc = useQueryClient();
  const toast = useToast();
  const [rules, setRules] = useState<DepartureRules>({
    capacity: departure.capacity,
    min_to_operate: departure.min_to_operate,
    sales_cutoff_days: departure.sales_cutoff_days,
    decision_days_before: departure.decision_days_before,
    auto_confirm: departure.auto_confirm,
  });
  const [status, setStatus] = useState<DepartureStatus>(departure.status);
  const cancelled = departure.status === "cancelled";
  const values = { ...rules, status };
  // AA-1238: what was opened, then what was last saved (the drawer stays open after a save).
  const [saved, setSaved] = useState(values);
  const [allotment, setAllotment] = useState(NEW_ALLOTMENT);
  const [proposed, setProposed] = useState(NEW_ALLOTMENT);
  const save = useMutation({
    mutationFn: (body: typeof values) => departuresApi.update(departure.id, body),
    onSuccess: (_, body) => {
      setSaved(body);
      toast.success(t("Departure saved"));
      qc.invalidateQueries({ queryKey: ["departures", sourceId] });
      qc.invalidateQueries({ queryKey: ["allotments", departure.id] });
    },
  });
  const { ifClean, unsavedDialog } = useUnsavedClose(JSON.stringify([values, allotment]) !== JSON.stringify([saved, proposed]), { saving: save.isPending });
  const close = () => {
    if (!save.isPending) ifClean(onClose);
  };
  return (
    <>
    <Drawer
      open
      onClose={close}
      width={600}
      title={t("Departure {0}", formatDay(departure.start_date))}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={save.isPending}>
            {t("Close")}
          </Button>
          {canWrite && !cancelled && (
            <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate(values)}>
              {save.isPending ? t("Saving…") : t("Save departure")}
            </Button>
          )}
        </div>
      }
    >
      <div className="flex flex-col gap-5 font-sans">
        <div className="flex flex-wrap items-center gap-3 text-type-small text-body">
          <DepartureStatusPills d={departure} />
          <span className="bk-tabular">
            {t("{0} sold · {1} held · {2} free / {3}", departure.sold, departure.held, departure.available, departure.capacity)}
          </span>
          {departure.min_to_operate > 0 && (
            <span className="text-muted">
              {t("Decision")} <DateText value={departure.decision_date} /> {t("· sales close")} <DateText value={departure.sales_close_date} />
            </span>
          )}
        </div>
        {departure.at_risk && (
          <p role="status" className="rounded-md border border-line2 bg-warning-soft px-3 py-2 text-type-small text-body">
            {t("Short of its minimum on the decision date ({0} of {1} sold). Run it anyway (status Guaranteed) or cancel it; the agencies on it were told it is at risk.", departure.sold, departure.min_to_operate)}
          </p>
        )}
        {canWrite && !cancelled ? (
          <div className="flex flex-col gap-4">
            <RulesFields rules={rules} onChange={setRules} errors={fieldErrors(save.error)} />
            <FormField label={t("Status")} hint={t("Cancelling is final: agencies are told and their allotments end.")}>
              <Select className={inputCls} value={status} onChange={(e) => setStatus(e.target.value as DepartureStatus)}>
                <option value="scheduled">{t("Scheduled")}</option>
                <option value="guaranteed">{t("Guaranteed")}</option>
                <option value="cancelled">{t("Cancelled")}</option>
              </Select>
            </FormField>
            {save.isError && (
              <p role="alert" className="text-type-small text-danger">
                {tx(errorText(save.error))}
              </p>
            )}
          </div>
        ) : (
          <p className="text-type-small text-muted">
            {t("Minimum {0} · cutoff {1} days · decision {2} days before · {3}", departure.min_to_operate || "none", departure.sales_cutoff_days, departure.decision_days_before, departure.auto_confirm ? t("instant confirm") : t("on request"))}
          </p>
        )}
        {canDesk && <AllotmentsSection departure={departure} sourceId={sourceId} draft={allotment} setDraft={setAllotment} onProposed={(next) => {
          setAllotment(next);
          setProposed(next);
        }} />}
      </div>
    </Drawer>
    {unsavedDialog}
    </>
  );
}

function AllotmentsSection({
  departure,
  sourceId,
  draft,
  setDraft,
  onProposed,
}: {
  departure: Departure;
  sourceId: string;
  draft: typeof NEW_ALLOTMENT;
  setDraft: (v: typeof NEW_ALLOTMENT) => void;
  /** The row after a proposal: the agency is cleared, seats and release days stay for the next one. */
  onProposed: (next: typeof NEW_ALLOTMENT) => void;
}) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const tx = useTx();
  const canWrite = useCan("b2b_desk.write");
  const canDecide = useCan("b2b_desk.approve"); // AA-1155: approve, reject another person's, withdraw one in force
  const me = useStaff();
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: ["allotments", departure.id], queryFn: () => departuresApi.allotments(departure.id) });
  const { partner, seats, release } = draft;
  const [charging, setCharging] = useState<Allotment | null>(null);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["allotments", departure.id] });
    qc.invalidateQueries({ queryKey: ["departures", sourceId] });
  };
  const propose = useMutation({
    mutationFn: () => departuresApi.proposeAllotment(departure.id, { partner_id: partner, seats, release_days_before: release }),
    onSuccess: () => {
      toast.success(t("Allotment proposed; another person approves it"));
      onProposed({ ...draft, partner: "" });
      refresh();
    },
  });
  const act = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "approve" | "end" }) =>
      action === "approve" ? departuresApi.approveAllotment(id) : departuresApi.endAllotment(id),
    onSuccess: (a) => {
      toast.success(a.state === "in_force" ? t("Allotment approved") : t("Allotment {0}", t(`end_${a.end_reason ?? "ended"}`)));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const items = list.data?.items ?? [];
  const cancelled = departure.status === "cancelled";
  return (
    <section className="flex flex-col gap-3 border-t border-line2 pt-4" aria-label={t("Agency allotments")}>
      <div>
        <h3 className="text-type-body font-semibold text-ink">{t("Agency allotments")}</h3>
        <p className="text-xs text-muted">
          {t("Seats kept for one agency until the release date; unused seats then go back on sale. A second person approves each one.")}
        </p>
      </div>
      {list.isLoading ? (
        <p className="text-type-small text-muted">{t("Loading…")}</p>
      ) : list.isError ? (
        <p className="text-type-small text-danger">{tx(errorText(list.error, t("Could not load the allotments")))}</p>
      ) : items.length === 0 ? (
        <p className="text-type-small text-muted2">{t("No allotment on this departure.")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line2" data-testid="allotments">
          {items.map((a) => (
            <AllotmentRow
              key={a.id}
              a={a}
              canDecide={canDecide && !cancelled}
              canWithdrawOwn={canWrite && !cancelled}
              isMaker={a.created_by?.id === me.cis_user_id}
              busy={act.isPending}
              onAct={(action) => act.mutate({ id: a.id, action })}
              onCharge={canWrite ? () => setCharging(a) : undefined}
            />
          ))}
        </ul>
      )}
      {canWrite && !cancelled && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)]">
          <FormField label={t("Agency")} error={errorFor(fieldErrors(propose.error), "partner_id")}>
            <Select className={inputCls} value={partner} onChange={(e) => setDraft({ ...draft, partner: e.target.value })}>
              <option value="">{t("Choose an agency")}</option>
              {(list.data?.partner_options ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.agency_name}
                </option>
              ))}
            </Select>
          </FormField>
          <FormField label={t("Seats")} error={errorFor(fieldErrors(propose.error), "seats")}>
            <Input className={inputCls} type="number" min={1} max={departure.capacity} value={seats} onChange={(e) => setDraft({ ...draft, seats: toInt(e.target.value) })} />
          </FormField>
          <FormField label={t("Release (days before)")} error={errorFor(fieldErrors(propose.error), "release_days_before")}>
            <Input className={inputCls} type="number" min={0} max={365} value={release} onChange={(e) => setDraft({ ...draft, release: toInt(e.target.value) })} />
          </FormField>
          <div className="sm:col-span-3 flex flex-wrap items-center gap-3">
            <Button size="sm" disabled={!partner || propose.isPending} onClick={() => propose.mutate()}>
              <CalendarPlus size={14} /> {t("Propose allotment")}
            </Button>
            {propose.isError && <span className="text-type-small text-danger">{tx(errorText(propose.error))}</span>}
          </div>
        </div>
      )}
      {charging && (
        <ChargeFeeModal
          departureId={departure.id}
          title={t("Departure {0}: allotment of {1} seats for {2}", formatDay(departure.start_date), charging.seats, charging.partner.agency_name)}
          reason="allotment_unreleased"
          partnerId={charging.partner.id}
          seats={charging.unused ?? undefined}
          onClose={() => setCharging(null)}
        />
      )}
    </section>
  );
}

function AllotmentRow({
  a,
  canDecide,
  canWithdrawOwn,
  isMaker,
  busy,
  onAct,
  onCharge,
}: {
  a: Allotment;
  /** b2b_desk.approve (AA-1155): approve, reject or withdraw. */
  canDecide: boolean;
  /** b2b_desk.write (AA-1155): the maker withdraws its own allotment while it is pending. */
  canWithdrawOwn: boolean;
  isMaker: boolean;
  busy: boolean;
  onAct: (action: "approve" | "end") => void;
  /** AA-1073 rest: propose a fee for allotted seats not released (in force or released allotments). */
  onCharge?: () => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const tone = a.state === "in_force" ? "success" : a.state === "pending" ? "warning" : "neutral";
  const end = endAction(a.state, { canDecide, canWrite: canWithdrawOwn, isMaker });
  return (
    <li className="flex flex-wrap items-start justify-between gap-3 py-2 first:pt-0 last:pb-0">
      <span className="flex min-w-0 flex-col text-type-small">
        <span className="font-medium text-ink">
          {t("{0} · {1} seats", a.partner.agency_name, a.seats)}
        </span>
        <span className="text-xs text-muted">
          {t("Release")} <DateText value={a.release_date} />
          {a.state === "in_force" && a.unused !== null && t(" · {0} used, {1} kept", a.used ?? 0, a.unused)}
          {a.created_by?.name && t(" · proposed by {0}", a.created_by.name)}
          {a.end_reason && ` · ${t(`end_${a.end_reason}`)}`}
        </span>
      </span>
      <span className="flex flex-wrap items-center gap-2">
        <Pill tone={tone}>{tx(ALLOTMENT_STATE_LABEL[a.state])}</Pill>
        {canDecide && a.state === "pending" && (
          <Button size="sm" variant="primary" disabled={busy || isMaker} title={isMaker ? t("You proposed it: another person approves it") : undefined} onClick={() => onAct("approve")}>
            {t("Approve")}
          </Button>
        )}
        {end && (
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAct("end")}>
            {end === "reject" ? t("Reject") : t("Withdraw")}
          </Button>
        )}
        {onCharge && (a.state === "in_force" || a.state === "released") && (
          <Button size="sm" variant="ghost" onClick={onCharge}>
            {t("Charge fee")}
          </Button>
        )}
      </span>
    </li>
  );
}
