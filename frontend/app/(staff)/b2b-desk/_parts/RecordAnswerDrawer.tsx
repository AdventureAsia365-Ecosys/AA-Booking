"use client";
// app/(staff)/b2b-desk/_parts/RecordAnswerDrawer.tsx — B2B desk → Supplier requests → "Record answer" (B2B desk UX,
// phase 1; approval-UX advisory of 05/12/2026).
//
// A right-side kit Drawer (was a modal that showed only the request code): the top says what was asked (supplier,
// tour / hotel, dates, nights, party, supplier price, due chip); three large choices (Confirmed as asked / Confirmed,
// new price / Declined); and, before saving, the price the agency will see ("Agency will see: 1,240.00 → 1,310.00 USD
// (+70.00, +5.6 %)"), computed by the backend's final-quote pricing as if the answer were saved (POST …/preview,
// nothing written; no new rule here). Footer: Save, and Save & next, which opens the next overdue request.

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { DESK_STATE, previewNumbers, requestState } from "@/lib/deskLabels";
import {
  SUPPLIER_DECLINE_CODES,
  supplierRequestsApi,
  type AnswerPreviewQuote,
  type SupplierAnswer,
  type SupplierDeclineCode,
  type SupplierRequestAction,
  type SupplierRequestRow,
} from "@/lib/api/supplierRequests";
import { Button, Drawer, Field, Input, Money, Pill, Radio, Select, useToast, useUnsavedClose } from "@/ui";
import { CurrencySelect } from "@/ui/core/CurrencySelect";
import { useT } from "@/ui/core/useI18n";
import { AskedLine, DueChip } from "./SupplierRequestCells";
import { MSG } from "./RecordAnswerDrawer.messages";
import { useNow } from "./useNow";

type T = ReturnType<typeof useT>;
type Outcome = SupplierAnswer["outcome"];

interface Draft {
  outcome: Outcome;
  ref: string;
  net: string;
  currency: string;
  code: SupplierDeclineCode;
}

const EMPTY: Draft = { outcome: "confirmed", ref: "", net: "", currency: "USD", code: "sold_out" };
const AMOUNT = /^\d+(\.\d{1,2})?$/;

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

/** The answer body of a draft (pure). */
export function answerBody(d: Draft): SupplierAnswer {
  if (d.outcome === "declined") return { outcome: "declined", decline_code: d.code };
  if (d.outcome === "confirmed") return { outcome: "confirmed", supplier_ref: d.ref.trim() };
  return { outcome: "confirmed_new_net", supplier_ref: d.ref.trim(), new_net_amount: d.net.trim(), new_net_currency: d.currency };
}

/** Whether the draft can be saved: a reference to confirm, and a money amount for a new price (pure). */
export function answerReady(d: Draft): boolean {
  if (d.outcome === "declined") return true;
  if (d.ref.trim() === "") return false;
  return d.outcome === "confirmed" || AMOUNT.test(d.net.trim());
}

function choices(t: T): { value: Outcome; title: string; text: string }[] {
  return [
    { value: "confirmed", title: t("Confirmed as asked"), text: t("The supplier said yes at the price we asked.") },
    { value: "confirmed_new_net", title: t("Confirmed, new price"), text: t("The supplier said yes at another total.") },
    { value: "declined", title: t("Declined"), text: t("The supplier cannot serve it.") },
  ];
}

function OutcomeChoices({ d, update }: { d: Draft; update: (p: Partial<Draft>) => void }) {
  const t = useT(MSG);
  return (
    <Field as="div" label={t("What did the supplier answer?")}>
      <div className="flex flex-col gap-2">
        {choices(t).map((c) => (
          <div
            key={c.value}
            data-testid={`answer-choice-${c.value}`}
            className={`rounded-lg border px-3 py-3 ${d.outcome === c.value ? "border-accent bg-accent-tint" : "border-line bg-card"}`}
          >
            <Radio
              name="supplier-answer"
              value={c.value}
              checked={d.outcome === c.value}
              onChange={() => update({ outcome: c.value })}
              label={
                <span className="flex flex-col">
                  <span className="text-type-body font-semibold text-ink">{c.title}</span>
                  <span className="text-xs text-muted">{c.text}</span>
                </span>
              }
            />
          </div>
        ))}
      </div>
    </Field>
  );
}

function AnswerFields({ d, update }: { d: Draft; update: (p: Partial<Draft>) => void }) {
  const t = useT(MSG);
  const reasons: Record<SupplierDeclineCode, string> = {
    sold_out: t("Sold out"),
    supplier_unavailable: t("Supplier unavailable"),
    other: t("Other"),
  };
  if (d.outcome === "declined") {
    return (
      <Field label={t("Reason")}>
        <Select value={d.code} onChange={(e) => update({ code: e.target.value as SupplierDeclineCode })}>
          {SUPPLIER_DECLINE_CODES.map((c) => (
            <option key={c} value={c}>
              {reasons[c]}
            </option>
          ))}
        </Select>
      </Field>
    );
  }
  return (
    <>
      <Field label={t("Supplier reference")} required>
        <Input value={d.ref} maxLength={100} onChange={(e) => update({ ref: e.target.value })} />
      </Field>
      {d.outcome === "confirmed_new_net" && (
        <div className="flex gap-2">
          <Field label={t("New supplier price")} required hint={t("The supplier's total for every item of this request")} className="flex-1">
            <Input value={d.net} inputMode="decimal" onChange={(e) => update({ net: e.target.value })} />
          </Field>
          <Field label={t("Currency")}>
            <CurrencySelect value={d.currency} onChange={(e) => update({ currency: e.target.value })} />
          </Field>
        </div>
      )}
    </>
  );
}

function PreviewLine({ q }: { q: AnswerPreviewQuote }) {
  const t = useT(MSG);
  const moved = q.direction !== "unchanged";
  return (
    <li className="flex flex-col gap-0.5" data-testid="answer-preview-quote">
      {moved ? (
        <span className="text-type-body text-ink">
          {t("Agency will see:")} <span className="font-semibold">{previewNumbers(q)}</span>
        </span>
      ) : (
        <span className="text-type-body text-ink">
          {t("Agency price stays")} <Money amount={q.current_total} currency={q.currency} strong />
        </span>
      )}
      {!q.hold_id && <span className="text-xs text-muted">{t("The agency has not held yet: its hold takes this price.")}</span>}
      {q.waits_for_others && <span className="text-xs text-muted">{t("Applies once the other suppliers of this booking confirm.")}</span>}
      {q.kept === "unpriced_tour" && (
        <span className="text-xs text-muted">{t("A tour priced by hand already covers this supplier: the agency price does not change.")}</span>
      )}
    </li>
  );
}

function PreviewBody({ quotes }: { quotes: AnswerPreviewQuote[] }) {
  const t = useT(MSG);
  if (quotes.length === 0) return <p className="text-xs text-muted">{t("No quote holds this request now: no agency price changes.")}</p>;
  return (
    <ul className="flex flex-col gap-2">
      {quotes.map((q) => (
        <PreviewLine key={q.quote_id} q={q} />
      ))}
    </ul>
  );
}

/** The preview's query: none for a decline or a new price not typed yet (pure inputs, one query key per answer). */
function usePreview(request: SupplierRequestRow, d: Draft) {
  const newPrice = d.outcome === "confirmed_new_net";
  const valid = !newPrice || AMOUNT.test(d.net.trim());
  const query = newPrice ? { new_net_amount: d.net.trim(), new_net_currency: d.currency } : {};
  const preview = useQuery({
    queryKey: ["b2b-desk", "answer-preview", request.code, d.outcome, query],
    queryFn: () => supplierRequestsApi.preview(request.code, query),
    // AA-1411: a changed answer (the request already answered) shows no preview: the API prices only an open request.
    enabled: request.status === "open" && d.outcome !== "declined" && valid,
    retry: false,
  });
  return { valid, preview };
}

function Preview({ request, d }: { request: SupplierRequestRow; d: Draft }) {
  const t = useT(MSG);
  const { valid, preview } = usePreview(request, d);
  if (d.outcome === "declined" || request.status !== "open") return null;
  return (
    <section aria-label={t("Price preview")} className="rounded-lg border border-line bg-bg px-3 py-3" data-testid="answer-preview">
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">{t("Price preview")}</h3>
      {!valid && <p className="text-xs text-muted">{t("Type the new supplier price to see what the agency will pay.")}</p>}
      {valid && preview.isLoading && <p className="text-xs text-muted">{t("Working out the price…")}</p>}
      {preview.isError && <p className="text-xs text-danger">{errorText(preview.error)}</p>}
      {preview.data && <PreviewBody quotes={preview.data.quotes} />}
    </section>
  );
}

function Asked({ request, timeZone }: { request: SupplierRequestRow; timeZone: string | undefined }) {
  const t = useT(MSG);
  const now = useNow();
  const state = requestState(request.status, request.due_at, now);
  return (
    <div className="flex flex-col gap-1 border-b border-line pb-3">
      <span className="text-type-body font-semibold text-ink">{request.supplier_name}</span>
      <AskedLine r={request} />
      <span className="text-xs text-muted">
        {request.agency_name ?? t("Agency")} · {request.code}
      </span>
      <span className="mt-1 flex flex-wrap items-center gap-2">
        <Pill tone={state === "overdue" ? "danger" : "warning"}>{t(DESK_STATE[state])}</Pill>
        <DueChip r={request} timeZone={timeZone} />
        {request.net_total && (
          <span className="text-xs text-body">
            {t("Supplier price")} <Money amount={request.net_total} currency={request.net_currency} />
          </span>
        )}
      </span>
    </div>
  );
}

export function RecordAnswerDrawer({
  request,
  next,
  timeZone,
  onClose,
  onSaved,
}: {
  request: SupplierRequestRow | null;
  /** The next overdue request ("Save & next" opens it); null hides nothing but disables the button. */
  next: SupplierRequestRow | null;
  timeZone: string | undefined;
  onClose: () => void;
  onSaved: (openNext: SupplierRequestRow | null) => void;
}) {
  const t = useT(MSG);
  const toast = useToast();
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [shownFor, setShownFor] = useState<string | null>(null);
  if (request && shownFor !== request.code) {
    setShownFor(request.code); // a new request opens with an empty draft
    setDraft(EMPTY);
  }
  if (!request && shownFor !== null) setShownFor(null); // closed: the same request opens empty again
  const update = (p: Partial<Draft>) => setDraft((d) => ({ ...d, ...p }));
  const save = useMutation<SupplierRequestAction, Error, boolean>({
    mutationFn: () => supplierRequestsApi.answer(request!.code, answerBody(draft)),
    onSuccess: (a, openNext) => {
      const accepted = a.auto_accepted ? ` ${t("{0} booking line(s) accepted.", a.auto_accepted)}` : "";
      toast.success(`${t("{0} answered; the agency is told.", a.code)}${accepted}`);
      onSaved(openNext ? next : null);
    },
  });
  const ready = answerReady(draft) && !save.isPending;
  const changed = JSON.stringify(draft) !== JSON.stringify(EMPTY);
  const { ifClean, unsavedDialog } = useUnsavedClose(changed, { saving: save.isPending, open: !!request });
  const close = () => {
    if (!save.isPending) ifClean(onClose);
  };
  return (
    <>
    <Drawer
      open={!!request}
      onClose={close}
      width={520}
      title={t("Record answer")}
      testId="record-answer-drawer"
      footer={
        <div className="flex w-full flex-wrap justify-end gap-2">
          <Button onClick={close} disabled={save.isPending}>{t("Cancel")}</Button>
          <Button disabled={!ready || !next} onClick={() => save.mutate(true)} title={next ? undefined : t("No other overdue request")}>
            {t("Save & next")}
          </Button>
          <Button variant="primary" disabled={!ready} onClick={() => save.mutate(false)}>
            {t("Save")}
          </Button>
        </div>
      }
    >
      {request && (
        <div className="flex flex-col gap-4 text-type-small text-body">
          <Asked request={request} timeZone={timeZone} />
          <OutcomeChoices d={draft} update={update} />
          <AnswerFields d={draft} update={update} />
          <Preview request={request} d={draft} />
          {save.isError && <p className="text-danger">{errorText(save.error)}</p>}
        </div>
      )}
    </Drawer>
    {unsavedDialog}
    </>
  );
}
