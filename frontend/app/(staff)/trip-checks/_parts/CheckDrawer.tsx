"use client";
// app/(staff)/trip-checks/_parts/CheckDrawer.tsx
// AA-682 S2 (bk-027, S252 design §6) — the check drawer, shared by /trip-checks and the case Checks tab: status
// (Open / Done / Not applicable), due date, owner, note; the title of a custom check; and on the Emergency contact check
// of a B2C trip the contact's name and phone (a B2B trip keeps no traveller data in Booking: the agency holds it).
// PATCH /booking/trip-checks/{id} sends only the fields that changed. Read-only without ops.write, on a cancelled or
// completed trip, and for the contact once it was cleared after the trip.
// Also exports NewCheckDrawer (POST /booking/trip-cases/{ref}/checks: a custom check).
// AA-1037 (root ADR 0019 d8): a check of a b2c trip is read-only while the B2C part is closed (the API answers 410
// b2b_only to PATCH /trip-checks/{id}), whichever page opens the drawer.

import { useState } from "react";
import Link from "next/link";
import { casePartyLabel, checkProgress } from "@/ui/booking/caseFacts";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, type FieldError } from "@/lib/api/client";
import { B2C_INTAKE_OPEN } from "@/lib/config";
import { B2C_READ_ONLY_NOTE, isFrozenCase } from "@/ui/booking/b2cFrozen";
import type { TripCaseStatus } from "@/lib/api/types";
import { TRIP_CHECK_CODE_LABEL, tripChecksApi, type CheckChanges, type TripCheck, type TripCheckStatus } from "@/lib/api/tripChecks";
import { Input, Select, Textarea, DateText, FormDrawer, Pill, TripCaseStatusBadge, TripCheckStatusBadge, useCan, useToast, DateField } from "@/ui";
import { Field, inputCls, LockedValue, textareaCls } from "../../cases/_parts/fields";
import { StaffSelect } from "../../cases/_parts/StaffSelect";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./CheckDrawer.messages";

const STATUS_OPTIONS: { value: TripCheckStatus; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "done", label: "Done" },
  { value: "not_applicable", label: "Not applicable" },
];

export function checkTitle(c: Pick<TripCheck, "code" | "title">): string {
  return c.code === "custom" ? c.title : TRIP_CHECK_CODE_LABEL[c.code];
}

export function isOverdue(c: Pick<TripCheck, "status" | "due_date">, today = new Date().toISOString().slice(0, 10)): boolean {
  return c.status === "open" && !!c.due_date && c.due_date < today;
}

function errorParts(e: unknown): { message: string | null; fields: FieldError[] } {
  if (e instanceof ApiError) return { message: e.fieldErrors.length ? null : e.message, fields: e.fieldErrors };
  return { message: e instanceof Error ? e.message : e ? "Something went wrong" : null, fields: [] };
}

type Form = {
  status: TripCheckStatus;
  title: string;
  due_date: string;
  assignee_ref: string;
  note: string;
  emergency_contact_name: string;
  emergency_contact_phone: string;
};

function formOf(c: TripCheck): Form {
  return {
    status: c.status,
    title: c.title,
    due_date: c.due_date ?? "",
    assignee_ref: c.assignee_ref ?? "",
    note: c.note ?? "",
    emergency_contact_name: c.emergency_contact_name ?? "",
    emergency_contact_phone: c.emergency_contact_phone ?? "",
  };
}

/** Only the fields that changed; an emptied field is sent as null. */
function diff(c: TripCheck, f: Form): CheckChanges {
  const before = formOf(c);
  const out: CheckChanges = {};
  (Object.keys(f) as (keyof Form)[]).forEach((k) => {
    if (f[k].trim() === before[k].trim()) return;
    const v = f[k].trim();
    if (k === "status") out.status = f.status;
    else if (k === "title") out.title = v;
    else (out as Record<string, string | null>)[k] = v || null;
  });
  return out;
}

/** AA-996 (Figma View Details-3, audit item 8): on /trip-checks the drawer says which trip this check belongs to: the
 *  customer or agency, the sales owner, the trip status and dates, and how many of the trip's checks are done, with a
 *  link to the case's Checks tab for the others. */
function TripContext({ check }: { check: TripCheck }) {
  const tr = useT(MSG);
  const tx = useTx();
  const t = check.trip_case;
  const p = checkProgress(t.checks);
  const fact = (label: string, value: React.ReactNode) => (
    <div className="min-w-0">
      <dt className="text-xs text-muted">{tx(label)}</dt>
      <dd className="mt-0.5 truncate text-type-small text-ink">{value}</dd>
    </div>
  );
  return (
    <div className="rounded-md border border-line bg-panel px-3 py-3" data-testid="check-trip-context">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5">
        {fact(t.channel === "b2b" ? "Agency" : "Traveller", casePartyLabel(t))}
        {fact("Sales", t.sales_name ?? "Unassigned")}
        {fact(tr("Trip status"), <TripCaseStatusBadge status={t.status as TripCaseStatus} />)}
        {fact(
          tr("Travel dates"),
          t.start_date ? (
            <>
              <DateText value={t.start_date} />
              {t.end_date ? (
                <>
                  {" – "}
                  <DateText value={t.end_date} />
                </>
              ) : null}
            </>
          ) : (
            tr("Not set")
          ),
        )}
      </dl>
      {p && (
        <div className="mt-3 border-t border-line2 pt-2.5">
          <div className="flex items-center justify-between gap-2 text-type-caption">
            <span className="text-body">{tx(p.label)}</span>
            <Link href={`/cases/${encodeURIComponent(t.code)}?tab=checks`} className="shrink-0 font-semibold text-accent-deep hover:underline">
              {tr("Open Checks tab")}
            </Link>
          </div>
          <span className="mt-1.5 block h-1.5 overflow-hidden rounded-full bg-line2" aria-hidden="true">
            <span className={`block h-full rounded-full ${p.pct === 100 ? "bg-success" : "bg-accent"}`} style={{ width: `${p.pct}%` }} />
          </span>
        </div>
      )}
    </div>
  );
}

export function CheckDrawer({
  check,
  open,
  onClose,
  writable = true,
  showCase = false,
}: {
  check: TripCheck | null;
  open: boolean;
  onClose: () => void;
  /** False on a cancelled / completed trip (the API answers 409 case_closed). */
  writable?: boolean;
  /** /trip-checks shows a link to the trip case. */
  showCase?: boolean;
}) {
  if (!check) return null;
  return <CheckDrawerBody key={`${check.id}:${check.updated_at}`} check={check} open={open} onClose={onClose} writable={writable} showCase={showCase} />;
}

function CheckDrawerBody({
  check,
  open,
  onClose,
  writable,
  showCase,
}: {
  check: TripCheck;
  open: boolean;
  onClose: () => void;
  writable: boolean;
  showCase: boolean;
}) {
  const tr = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const frozen = isFrozenCase(check.trip_case.channel, B2C_INTAKE_OPEN);
  const canWrite = useCan("ops.write") && writable && !frozen;
  const [form, setForm] = useState<Form>(() => formOf(check));
  const changes = diff(check, form);
  const dirty = Object.keys(changes).length > 0;
  const contactFields = check.contact_allowed && !check.cleared_at;
  const save = useMutation({
    mutationFn: () => tripChecksApi.update(check.id, changes),
    onSuccess: (r) => {
      toast.success(r.changed.length ? tr("{0} saved", checkTitle(r)) : tr("Nothing changed"));
      qc.invalidateQueries({ queryKey: ["trip-checks"] });
      qc.invalidateQueries({ queryKey: ["trip-case", check.trip_case.code] });
      onClose();
    },
  });
  const err = errorParts(save.error);
  const set = (k: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  return (
    <FormDrawer
      open={open}
      onClose={onClose}
      title={tx(checkTitle(check))}
      onSubmit={() => (canWrite && dirty ? save.mutate() : onClose())}
      submitLabel={canWrite ? tr("Save check") : tr("Close")}
      busy={save.isPending}
      dirty={canWrite && dirty}
      error={tx(err.message)}
      fieldErrors={err.fields}
    >
      <div className="flex flex-wrap items-center gap-2 text-type-small text-muted">
        <TripCheckStatusBadge status={check.status} overdue={isOverdue(check)} />
        {showCase ? (
          <Link href={`/cases/${encodeURIComponent(check.trip_case.code)}?tab=checks`} className="font-medium text-accent-deep hover:underline">
            {check.trip_case.code}
          </Link>
        ) : (
          <span>{check.trip_case.code}</span>
        )}
        {check.trip_case.channel === "b2b" && <Pill tone="accent" dot={false}>B2B</Pill>}
        {check.trip_case.start_date && (
          <span>
            {tr("· starts")} <DateText value={check.trip_case.start_date} />
          </span>
        )}
      </div>
      {showCase && <TripContext check={check} />}
      {!canWrite && (
        <p className="rounded-md border border-line bg-panel px-3 py-2 text-type-small text-muted">
          {frozen
            ? B2C_READ_ONLY_NOTE
            : writable
              ? tr("Read only: changing checks needs the operations role.")
              : tr("This trip is closed: its checks are read only.")}
        </p>
      )}
      {check.code === "custom" ? (
        <Field label={tr("What to check")} required>
          <Input className={inputCls} value={form.title} onChange={set("title")} maxLength={200} disabled={!canWrite} />
        </Field>
      ) : (
        <Field label={tr("Check")}>
          <LockedValue value={check.title} hint={tr("A standard check of every sold trip.")} />
        </Field>
      )}
      <Field
        label={tr("Status")}
        hint={check.done_by && check.status === "done" ? <>{tr("Done by")} {check.done_by.name ?? check.done_by.id}{check.done_at ? <> · <DateText value={check.done_at} withTime /></> : null}</> : undefined}
      >
        <Select className={inputCls} value={form.status} onChange={set("status")} disabled={!canWrite || (check.code === "emergency_contact" && !check.contact_allowed)}>
          {STATUS_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {tx(o.label)}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={tr("Due date")} hint={check.standard ? tr("Moves with the start date while open.") : undefined}>
          <DateField className={inputCls} value={form.due_date} onChange={(v) => setForm((f) => ({ ...f, due_date: v }))} disabled={!canWrite} />
        </Field>
        <Field label={tr("Owner")}>
          {canWrite ? (
            <StaffSelect value={form.assignee_ref} onChange={(v) => setForm((f) => ({ ...f, assignee_ref: v }))} emptyLabel={tr("Anyone on the case")} ariaLabel={tr("Owner")} />
          ) : (
            <LockedValue value={check.assignee?.name ?? check.assignee?.id ?? "Anyone on the case"} />
          )}
        </Field>
      </div>
      {check.code === "emergency_contact" &&
        (contactFields ? (
          <fieldset className="flex flex-col gap-3 rounded-md border border-line p-3">
            <legend className="px-1 text-type-small font-medium text-ink">{tr("Emergency contact")}</legend>
            <p className="text-xs text-muted">
              {tr("Someone at home to call if something happens on the trip. Needed to mark this check done. Removed automatically 90 days after the trip ends.")}
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={tr("Name")}>
                <Input className={inputCls} value={form.emergency_contact_name} onChange={set("emergency_contact_name")} maxLength={200} disabled={!canWrite} autoComplete="off" />
              </Field>
              <Field label={tr("Phone")} hint={tr("With the country code, e.g. +84 90 123 4567.")}>
                <Input
                  className={inputCls}
                  type="tel"
                  value={form.emergency_contact_phone}
                  onChange={set("emergency_contact_phone")}
                  maxLength={40}
                  disabled={!canWrite}
                  autoComplete="off"
                />
              </Field>
            </div>
          </fieldset>
        ) : (
          <p className="rounded-md border border-line bg-panel px-3 py-2 text-type-small text-muted">
            {check.cleared_at
              ? tr("The emergency contact was removed after the trip (kept 90 days after the end).")
              : tr("B2B trip: the agency keeps its travellers' emergency contacts. Nothing is stored in Booking.")}
          </p>
        ))}
      <Field label={tr("Note")} hint={check.cleared_at ? tr("Notes were removed after the trip.") : undefined}>
        <Textarea className={textareaCls} value={form.note} onChange={set("note")} maxLength={2000} disabled={!canWrite || !!check.cleared_at} />
      </Field>
    </FormDrawer>
  );
}

export function NewCheckDrawer({ caseCode, open, onClose }: { caseCode: string; open: boolean; onClose: () => void }) {
  // Mounted per opening, so a check left without saving opens empty the next time.
  return open ? <NewCheckForm caseCode={caseCode} onClose={onClose} /> : null;
}

function NewCheckForm({ caseCode, onClose }: { caseCode: string; onClose: () => void }) {
  const tr = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [owner, setOwner] = useState("");
  const [note, setNote] = useState("");
  const add = useMutation({
    mutationFn: () =>
      tripChecksApi.create(caseCode, { title: title.trim(), due_date: due || null, assignee_ref: owner || null, note: note.trim() || null }),
    onSuccess: (r) => {
      toast.success(tr("Check \"{0}\" added to {1}", r.title, caseCode));
      qc.invalidateQueries({ queryKey: ["trip-checks"] });
      qc.invalidateQueries({ queryKey: ["trip-case", caseCode] });
      onClose();
    },
  });
  const err = errorParts(add.error);
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={tr("Add a check")}
      onSubmit={() => (title.trim() ? add.mutate() : undefined)}
      submitLabel={tr("Add check")}
      busy={add.isPending}
      dirty={!!(title || due || owner || note)}
      error={tx(err.message)}
      fieldErrors={err.fields}
    >
      <Field label={tr("What to check")} required>
        <Input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder={tr("e.g. Visa approval letters received")} />
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={tr("Due date")}>
          <DateField className={inputCls} value={due} onChange={(v) => setDue(v)} />
        </Field>
        <Field label={tr("Owner")}>
          <StaffSelect value={owner} onChange={setOwner} emptyLabel={tr("Anyone on the case")} ariaLabel={tr("Owner")} />
        </Field>
      </div>
      <Field label={tr("Note")}>
        <Textarea className={textareaCls} value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000} />
      </Field>
    </FormDrawer>
  );
}
