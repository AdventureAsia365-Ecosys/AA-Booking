"use client";
// app/(staff)/cases/[code]/AmendmentsCard.tsx — AA-1365 scope 3: new dates or a new party for a confirmed agency
// booking. "Change dates or party" previews the new price, then asks the suppliers again (the booking keeps its dates
// and price meanwhile). The card lists the amendments: while one waits, each line's supplier state; once every supplier
// said yes, "Apply" moves the booking to the new dates and the new final quote (the agency is told); "Withdraw" ends it.
// Travellers are counts only.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import {
  AMEND_REASONS,
  AMEND_REASON_LABEL,
  bookingChangesApi,
  type AmendBody,
  type AmendPreview,
  type AmendReason,
  type Amendment,
} from "@/lib/api/bookingChanges";
import { Button, DateField, DateText, Field, FormDrawer, Input, Pill, Select, Textarea, useToast, useChanged } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./AmendmentsCard.messages";

const STATUS_TONE = { waiting_suppliers: "warning", applied: "success", withdrawn: "neutral" } as const;
const STATUS_KEY = {
  waiting_suppliers: "Waiting for suppliers",
  applied: "Applied",
  withdrawn: "Withdrawn",
} as const;

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

function partyText(p: { adults: number; children: number; infants: number }): string {
  return `${p.adults}+${p.children}+${p.infants}`;
}

export function AmendmentsCard({ code, canBook, live }: { code: string; canBook: boolean; live: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const { formatMoney } = useBookingFormat();
  const [open, setOpen] = useState(false);
  const list = useQuery({
    queryKey: ["agency-booking", code, "amendments"],
    queryFn: () => bookingChangesApi.amendments(code),
    retry: false,
  });
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["agency-booking", code] });
    qc.invalidateQueries({ queryKey: ["trip-case"] });
  };
  const act = useMutation({
    mutationFn: ({ amendment, apply }: { amendment: string; apply: boolean }) =>
      apply ? bookingChangesApi.applyAmendment(code, amendment) : bookingChangesApi.withdrawAmendment(code, amendment),
    onSuccess: (a) => {
      toast.success(a.status === "applied" ? t("{0} applied; the agency is told the new price", a.code) : t("{0} withdrawn", a.code));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const items = list.data?.items ?? [];
  const waiting = items.some((a) => a.status === "waiting_suppliers");
  return (
    <div className="mt-4 flex flex-col gap-2" data-testid="amendments">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-muted">{t("Dates and party")}</p>
        {canBook && live && !waiting && (
          <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
            {t("Change dates or party")}
          </Button>
        )}
      </div>
      {items.length === 0 && <p className="text-type-small text-muted">{t("No change asked.")}</p>}
      <ul className="flex flex-col gap-2">
        {items.map((a) => (
          <AmendmentRow key={a.code} a={a} canBook={canBook} busy={act.isPending} money={formatMoney}
                        onAct={(apply) => act.mutate({ amendment: a.code, apply })} />
        ))}
      </ul>
      {open && <AmendDrawer code={code} onClose={() => setOpen(false)} onDone={() => { setOpen(false); refresh(); }} />}
    </div>
  );
}

function AmendmentRow({
  a, canBook, busy, money, onAct,
}: {
  a: Amendment;
  canBook: boolean;
  busy: boolean;
  money: (amount: string, currency: string) => string;
  onAct: (apply: boolean) => void;
}) {
  const t = useT(MSG);
  const total = a.final_total ?? a.quoted_total;
  return (
    <li className="rounded-lg border border-line2 p-3 text-type-small">
      <p className="flex flex-wrap items-center gap-2">
        <Pill tone={STATUS_TONE[a.status]}>{t(STATUS_KEY[a.status])}</Pill>
        <span className="font-medium text-ink">{a.code}</span>
        <span className="text-body">
          {t("Start {0} → {1}, party {2} → {3}", a.old_start_date, a.new_start_date, partyText(a.old_party), partyText(a.new_party))}
        </span>
      </p>
      {a.old_total && total && (
        <p className="mt-1 text-muted">{t("Price {0} → {1}", money(a.old_total.amount, a.old_total.currency), money(total.amount, total.currency))}</p>
      )}
      {a.lines && (
        <ul className="mt-1 text-muted">
          {a.lines.filter((l) => l.basis === "supplier").map((l) => (
            <li key={l.line_ref}>
              {t("Line {0}: {1}", l.line_ref, l.supplier_state)}
              {l.due_at && <> · <DateText value={l.due_at} withTime /></>}
            </li>
          ))}
        </ul>
      )}
      {canBook && a.status === "waiting_suppliers" && (
        <span className="mt-2 flex flex-wrap gap-2">
          <Button size="sm" variant="primary" disabled={busy || !a.ready} onClick={() => onAct(true)}>
            {a.ready ? t("Apply") : t("Apply (waiting for suppliers)")}
          </Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => onAct(false)}>
            {t("Withdraw")}
          </Button>
        </span>
      )}
    </li>
  );
}

/** "4, 9" -> [4, 9]; empty -> null (the server says when the ages are needed). */
function childAges(text: string): number[] | null {
  const parts = text.split(/[\s,;]+/).filter(Boolean);
  return parts.length ? parts.map(Number) : null;
}

function AmendDrawer({ code, onClose, onDone }: { code: string; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const { formatMoney } = useBookingFormat();
  const [start, setStart] = useState("");
  const [adults, setAdults] = useState("");
  const [children, setChildren] = useState("0");
  const [infants, setInfants] = useState("0");
  const [ages, setAges] = useState("");
  const [reason, setReason] = useState<AmendReason>("client_request");
  const [note, setNote] = useState("");
  const [preview, setPreview] = useState<AmendPreview | null>(null);
  const body = (): AmendBody => ({
    start_date: start || null,
    party: adults.trim() ? { adult: Number(adults), child: Number(children || 0), infant: Number(infants || 0) } : null,
    reason_code: reason,
    note: note.trim() || null,
    child_ages: childAges(ages),
  });
  const dry = useMutation({ mutationFn: () => bookingChangesApi.previewAmendment(code, body()), onSuccess: setPreview });
  const run = useMutation({
    mutationFn: () => bookingChangesApi.requestAmendment(code, body()),
    onSuccess: (a) => {
      toast.success(t("{0} asked of the suppliers", a.code));
      onDone();
    },
  });
  const err = dry.error ?? run.error;
  const reset = () => setPreview(null);
  const changed = useChanged({ start, adults, children, infants, ages, reason, note });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Change dates or party")}
      submitLabel={preview ? t("Ask the suppliers") : t("Preview the new price")}
      onSubmit={() => (preview ? run.mutate() : dry.mutate())}
      busy={dry.isPending || run.isPending}
      dirty={changed}
      error={err ? errorText(err) : null}
    >
      <div className="flex flex-col gap-4">
        <p className="text-type-small text-muted">
          {t("The booking is priced again and its suppliers asked again. It keeps its dates and price until every supplier said yes and you apply the change.")}
        </p>
        <Field label={t("New start date")} hint={t("Empty keeps the dates")}>
          <DateField value={start} onChange={(v) => { setStart(v); reset(); }} />
        </Field>
        <div className="grid grid-cols-3 gap-3">
          <Field label={t("Adults")} hint={t("Empty keeps the party")}>
            <Input inputMode="numeric" value={adults} onChange={(e) => { setAdults(e.target.value); reset(); }} />
          </Field>
          <Field label={t("Children")}>
            <Input inputMode="numeric" value={children} onChange={(e) => { setChildren(e.target.value); reset(); }} />
          </Field>
          <Field label={t("Infants")}>
            <Input inputMode="numeric" value={infants} onChange={(e) => { setInfants(e.target.value); reset(); }} />
          </Field>
        </div>
        <Field label={t("Children's ages")} hint={t("One age per child, for example 4, 9. Needed when a hotel prices children by age.")}>
          <Input value={ages} onChange={(e) => { setAges(e.target.value); reset(); }} />
        </Field>
        <Field label={t("Reason")} required>
          <Select value={reason} onChange={(e) => setReason(e.target.value as AmendReason)}
                  options={AMEND_REASONS.map((r) => ({ value: r, label: tx(AMEND_REASON_LABEL[r]) }))} />
        </Field>
        <Field label={t("Note (optional)")} hint={t("Kept in the booking's history")}>
          <Textarea value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {preview && (
          <div className="rounded-lg border border-line2 p-3 text-type-small">
            {t("New price {0} (now {1}) from {2}, at AA's contract rates; a supplier may confirm another price.",
              formatMoney(preview.quoted_total.amount, preview.quoted_total.currency),
              formatMoney(preview.old_total.amount, preview.old_total.currency), preview.new_start_date)}
          </div>
        )}
      </div>
    </FormDrawer>
  );
}
