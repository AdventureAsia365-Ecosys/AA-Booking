"use client";
// app/(staff)/cases/[code]/AgencyBookingPanel.tsx — after-sale changes of an agency (B2B) booking (AA-1075 bk-12, bk-14).
//
// - "Vouchers": the service vouchers the agency gets (one per confirmed supplier booking; no names, no prices).
// - "Fewer travellers": a partial cancellation of one per-person line (dry run first, the fee by the booking's policy).
// - "Cancel for the agency": the agency asked by e-mail; the same cancel as its API (dry run first), optionally asking
//   for a lower fee or a waiver with a reason.
// - The cancellation card: the policy fee, the fee charged, a lower fee waiting for approval (a second person with
//   b2b_desk.approve approves or rejects it, never the one who asked).
// - AA-1365: the cancel preview shows AA's side (supplier fees from the contract tiers, AA's net; AaViewCard), and
//   "Dates and party" asks the suppliers again for new dates or a new party (AmendmentsCard).
// - AA-1416: once cancelled, each supplier asked to cancel and its confirmation (SupplierCancelsCard).
// Every change reaches the agency's CRM as an event. Travellers are counts by age band only.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, UserMinus, XCircle } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import {
  CANCEL_REASONS,
  CANCEL_REASON_LABEL,
  REDUCE_REASONS,
  actionKey,
  agencyOpsApi,
  openBlob,
  paxText,
  type CancelReason,
  type CancelResult,
  type Cancellation,
  type ReduceReason,
  type Reduction,
} from "@/lib/api/agencyOps";
import { bkGet } from "@/lib/api/client";
import type { TripCaseDetail } from "@/lib/api/types";
import { Button, DateText, Field, FormDrawer, Input, Pill, Section, Select, Textarea, useCan, useToast, useChanged } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useTx } from "@/ui/local/useTx";
import { AaViewCard } from "./AaViewCard";
import { MSG } from "./AgencyBookingPanel.messages";
import { AmendmentsCard } from "./AmendmentsCard";
import { BookingTermsNote } from "./BookingTermsNote";
import { DoubleDinnerNote } from "./DoubleDinnerNote";
import { SupplierCancelsCard } from "./SupplierCancelsCard";

interface ConfirmationLine {
  line_ref: string;
  title: string;
  kind: string;
  status: string;
  pax: { adult: number; child: number; infant: number };
}
const REDUCIBLE = new Set(["trip_plan", "activity", "entrance", "meal"]);
const CANCELLED = new Set(["cancelled"]);

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

/** An amount and its code in the UI language's format ("1,234.00 USD" / "1.234,00 USD"). */
function useMoneyText(): (m: { amount: string; currency: string }) => string {
  const { formatMoney } = useBookingFormat();
  return (m) => formatMoney(m.amount, m.currency);
}

// AA-1363 scope 1: the release reasons that refuse the staff download (409 voucher_unpaid / voucher_lines_open).
const HARD_WAIT: Record<string, string> = {
  payment: "the agency has not paid in full",
  suppliers: "a line or a supplier booking is not confirmed",
};

/** Header button: the vouchers file of a confirmed agency booking (opens in a new tab to print). AA-1363: while the
 *  agency has not paid in full or a line is open, it says why instead, with a preview for staff to check them. */
export function VouchersButton({ code }: { code: string }) {
  const t = useT(MSG);
  const tx = useTx();
  const canRead = useCan("b2b_desk.read");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const release = useQuery({
    queryKey: ["voucher-release", code],
    queryFn: () => agencyOpsApi.voucherRelease(code),
    enabled: canRead,
    retry: false,
  });
  if (!canRead) return null;
  const why = (release.data?.release.waiting_for ?? []).filter((w) => w in HARD_WAIT);
  async function open(preview: boolean) {
    setBusy(true);
    setFailed(null);
    try {
      openBlob(await agencyOpsApi.vouchers(code, preview));
    } catch (e) {
      setFailed(e instanceof ApiError && e.status === 404 ? t("No confirmed agency booking yet") : errorText(e) || t("The vouchers could not be opened"));
    } finally {
      setBusy(false);
    }
  }
  if (why.length > 0) {
    return (
      <span className="inline-flex min-w-0 max-w-full flex-wrap items-center gap-2" data-testid="vouchers-waiting">
        {/* A sentence, so it wraps: a Pill is one line and pushed the header wider than a phone. */}
        <span className="min-w-0 break-words rounded-md border border-warning-border bg-warning-soft px-2 py-1 text-type-small font-semibold text-warning">
          {t("Vouchers wait: {0}", why.map((w) => tx(HARD_WAIT[w])).join("; "))}
        </span>
        <Button variant="ghost" size="sm" disabled={busy} onClick={() => open(true)}>
          <FileText size={14} /> {busy ? t("Preparing…") : t("Preview vouchers")}
        </Button>
        {failed && <span className="text-type-caption text-danger">{failed}</span>}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2">
      <Button variant="ghost" disabled={busy} onClick={() => open(false)}>
        <FileText size={14} /> {busy ? t("Preparing…") : t("Vouchers")}
      </Button>
      {failed && <span className="text-type-caption text-danger">{failed}</span>}
    </span>
  );
}

export function AgencyBookingPanel({ c }: { c: TripCaseDetail }) {
  const t = useT(MSG);
  const money = useMoneyText();
  const tx = useTx();
  const canRead = useCan("b2b_desk.read");
  const canBook = useCan("b2b_desk.book");
  const qc = useQueryClient();
  const toast = useToast();
  const cancellation = useQuery({
    queryKey: ["agency-booking", c.code, "cancellation"],
    queryFn: () => agencyOpsApi.cancellation(c.code),
    enabled: canRead,
    retry: false,
  });
  const reductions = useQuery({
    queryKey: ["agency-booking", c.code, "reductions"],
    queryFn: () => agencyOpsApi.reductions(c.code),
    enabled: canRead,
    retry: false,
  });
  const [drawer, setDrawer] = useState<"cancel" | "reduce" | "override" | null>(null);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["agency-booking", c.code] });
    qc.invalidateQueries({ queryKey: ["trip-case"] });
  };
  const decide = useMutation({
    // Approve sends the % shown on screen: a value asked again in between is refused, never approved unseen.
    mutationFn: ({ approve, pct }: { approve: boolean; pct: string }) =>
      approve ? agencyOpsApi.approveOverride(c.code, pct) : agencyOpsApi.rejectOverride(c.code),
    onSuccess: (x) => {
      toast.success(x.override?.status === "approved" ? t("Fee lowered to {0}; the agency is told", money(x.fee)) : t("The policy fee stays"));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  if (!canRead || cancellation.isError) return null; // not a confirmed agency booking (404): nothing to change
  const x = cancellation.data?.cancellation ?? null;
  const live = !x && !CANCELLED.has(c.status);

  return (
    <Section
      title={t("Agency booking")}
      description={t("Changes after the sale. The agency's CRM gets each one as an event; travellers are counts only.")}
      actions={
        canBook && live ? (
          <span className="flex flex-wrap gap-2">
            <Button size="sm" variant="ghost" onClick={() => setDrawer("reduce")}>
              <UserMinus size={14} /> {t("Fewer travellers")}
            </Button>
            <Button size="sm" variant="danger" onClick={() => setDrawer("cancel")}>
              <XCircle size={14} /> {t("Cancel for the agency")}
            </Button>
          </span>
        ) : null
      }
    >
      <DoubleDinnerNote code={c.code} />
      <BookingTermsNote code={c.code} />
      {x ? (
        <CancellationCard x={x} canAsk={canBook} onAsk={() => setDrawer("override")} decide={decide} />
      ) : (
        <p className="text-type-small text-muted">{t("Confirmed. No cancellation.")}</p>
      )}
      <SupplierCancelsCard code={c.code} data={cancellation.data} onChange={refresh} />
      <AmendmentsCard code={c.code} canBook={canBook} live={live} />
      {(reductions.data?.items.length ?? 0) > 0 && (
        <div className="mt-4">
          <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Fewer travellers")}</p>
          <ul className="flex flex-col gap-2">
            {reductions.data!.items.map((r, i) => (
              <li key={`${r.line_ref}-${i}`} className="text-type-small text-body">
                {t("Line {0}: {1} removed, fee {2}, refundable {3}", r.line_ref, tx(paxText(r.removed)), money(r.fee), money(r.refundable_b2b_amount))}
                {r.reduced_at && (
                  <span className="text-xs text-muted">
                    {" "}
                    · <DateText value={r.reduced_at} withTime />
                    {r.entered_via === "staff" ? t(" · by AA") : t(" · by the agency")}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {drawer === "cancel" && <CancelDrawer code={c.code} onClose={() => setDrawer(null)} onDone={() => { setDrawer(null); refresh(); }} />}
      {drawer === "reduce" && <ReduceDrawer code={c.code} onClose={() => setDrawer(null)} onDone={() => { setDrawer(null); refresh(); }} />}
      {drawer === "override" && x && (
        <OverrideDrawer code={c.code} x={x} onClose={() => setDrawer(null)} onDone={() => { setDrawer(null); refresh(); }} />
      )}
    </Section>
  );
}

/** AA-1426: the fee moved once a supplier confirmed its own (billed or credited on the agency's settlement). */
function AdjustedRows({ x }: { x: Cancellation }) {
  const t = useT(MSG);
  const money = useMoneyText();
  if (!x.adjusted) return null;
  return (
    <>
      <dt className="text-muted">{t("Adjusted after the cancel")}</dt>
      <dd>{money(x.adjusted)}</dd>
      <dt className="text-muted">{t("Charged in all")}</dt>
      <dd className="font-medium text-ink">{money(x.charged ?? x.fee)}</dd>
    </>
  );
}

function CancellationCard({
  x,
  canAsk,
  onAsk,
  decide,
}: {
  x: Cancellation;
  canAsk: boolean;
  onAsk: () => void;
  decide: { mutate: (v: { approve: boolean; pct: string }) => void; isPending: boolean };
}) {
  const t = useT(MSG);
  const money = useMoneyText();
  const tx = useTx();
  const pending = x.override?.status === "pending";
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Pill tone="neutral">{t("Cancelled")}</Pill>
        <span className="text-type-small text-body">
          {tx(CANCEL_REASON_LABEL[x.reason_code])} · <DateText value={x.cancelled_at} /> · {x.entered_via === "staff" ? t("entered by AA") : t("by the agency")}
        </span>
      </div>
      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-type-small sm:grid-cols-[180px_1fr]">
        <dt className="text-muted">{t("Booking total")}</dt>
        <dd>{money(x.total)}</dd>
        <dt className="text-muted">{t("Policy fee ({0} %)", x.fee_pct)}</dt>
        <dd>{money(x.policy_fee)}</dd>
        <dt className="text-muted">{t("Fee charged")}</dt>
        <dd className="font-medium text-ink">{money(x.fee)}</dd>
        <AdjustedRows x={x} />
        <dt className="text-muted">{t("Refundable")}</dt>
        <dd>{money(x.refundable)}</dd>
      </dl>
      {x.override && (
        <div className="rounded-lg border border-line2 p-3 text-type-small">
          <p className="flex flex-wrap items-center gap-2">
            <Pill tone={pending ? "warning" : "success"}>{pending ? t("Lower fee waiting for approval") : t("Lower fee approved")}</Pill>
            <span>{x.override.fee_pct} %</span>
          </p>
          <p className="mt-1 text-muted">
            {t("{0} · asked by {1}{2}", x.override.reason, x.override.requested_by.name ?? t("staff"), x.override.approved_by ? t(" · approved by {0}", x.override.approved_by.name ?? t("staff")) : "")}
          </p>
          {x.can_approve_override && (
            <span className="mt-2 flex gap-2">
              <Button size="sm" variant="primary" disabled={decide.isPending} onClick={() => x.override && decide.mutate({ approve: true, pct: x.override.fee_pct })}>
                {t("Approve lower fee")}
              </Button>
              <Button size="sm" variant="danger" disabled={decide.isPending} onClick={() => x.override && decide.mutate({ approve: false, pct: x.override.fee_pct })}>
                {t("Keep policy fee")}
              </Button>
            </span>
          )}
        </div>
      )}
      {canAsk && !x.override && Number(x.fee_pct) > 0 && (
        <span>
          <Button size="sm" variant="ghost" onClick={onAsk}>
            {t("Ask for a lower fee or a waiver")}
          </Button>
        </span>
      )}
    </div>
  );
}

function CancelDrawer({ code, onClose, onDone }: { code: string; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const money = useMoneyText();
  const tx = useTx();
  const toast = useToast();
  const [key] = useState(() => actionKey("cancel"));
  const [reason, setReason] = useState<CancelReason>("agency_cancelled");
  const [lower, setLower] = useState("");
  const [why, setWhy] = useState("");
  const [preview, setPreview] = useState<CancelResult | null>(null);
  const body = () => ({
    reason_code: reason,
    fee_override_pct: lower.trim() || null,
    waive_reason: lower.trim() ? why.trim() || null : null,
  });
  const dry = useMutation({ mutationFn: () => agencyOpsApi.cancel(code, body(), `${key}-preview`, true), onSuccess: setPreview });
  const run = useMutation({
    mutationFn: () => agencyOpsApi.cancel(code, body(), key, false),
    onSuccess: (r) => {
      toast.success(t("{0} cancelled, fee {1}{2}", r.trip_case_code, money(r.fee), lower.trim() ? t("; the lower fee waits for approval") : ""));
      onDone();
    },
  });
  const err = dry.error ?? run.error;
  const changed = useChanged({ reason, lower, why });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Cancel for the agency")}
      submitLabel={preview ? t("Cancel the booking") : t("Preview the fee")}
      onSubmit={() => (preview ? run.mutate() : dry.mutate())}
      busy={dry.isPending || run.isPending}
      dirty={changed}
      error={err ? errorText(err) : null}
    >
      <div className="flex flex-col gap-4">
        <p className="text-type-small text-muted">
          {t("The fee follows the cancellation policy locked on the booking. The seats go back on sale and the agency is told.")}
        </p>
        <Field label={t("Reason")} required>
          <Select
            value={reason}
            onChange={(e) => { setReason(e.target.value as CancelReason); setPreview(null); }}
            options={CANCEL_REASONS.map((r) => ({ value: r, label: tx(CANCEL_REASON_LABEL[r]) }))}
          />
        </Field>
        <Field label={t("Lower fee % (optional)")} hint={t("0 waives the fee. A second person approves it.")}>
          <Input inputMode="decimal" value={lower} onChange={(e) => setLower(e.target.value)} placeholder="e.g. 10" />
        </Field>
        {lower.trim() && (
          <Field label={t("Why the lower fee")} required>
            <Textarea value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} />
          </Field>
        )}
        {preview && (
          <div className="rounded-lg border border-line2 p-3 text-type-small">
            <p>
              {t("Fee {0} ({1} %, {2} days before departure); refundable {3}.", money(preview.fee), preview.fee_basis.fee_pct, preview.fee_basis.days_before_departure, money(preview.refundable_b2b_amount))}
            </p>
          </div>
        )}
        {preview?.aa_view && <AaViewCard view={preview.aa_view} />}
      </div>
    </FormDrawer>
  );
}

function OverrideDrawer({ code, x, onClose, onDone }: { code: string; x: Cancellation; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const money = useMoneyText();
  const [pct, setPct] = useState("0");
  const [why, setWhy] = useState("");
  const changed = useChanged({ pct, why });
  const save = useMutation({ mutationFn: () => agencyOpsApi.requestOverride(code, { fee_override_pct: pct, waive_reason: why.trim() }), onSuccess: onDone });
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Ask for a lower fee")}
      submitLabel={t("Ask for approval")}
      onSubmit={() => save.mutate()}
      busy={save.isPending}
      dirty={changed}
      error={save.isError ? errorText(save.error) : null}
    >
      <div className="flex flex-col gap-4">
        <p className="text-type-small text-muted">
          {t("The policy fee is {0} % ({1}). A second person approves the lower fee; the agency is told then.", x.fee_pct, money(x.policy_fee))}
        </p>
        <Field label={t("New fee %")} required hint={t("Below the policy fee; 0 waives it")}>
          <Input inputMode="decimal" value={pct} onChange={(e) => setPct(e.target.value)} />
        </Field>
        <Field label={t("Why")} required>
          <Textarea value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} />
        </Field>
      </div>
    </FormDrawer>
  );
}

function ReduceDrawer({ code, onClose, onDone }: { code: string; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const money = useMoneyText();
  const tx = useTx();
  const toast = useToast();
  const [key] = useState(() => actionKey("reduce"));
  const lines = useQuery({
    queryKey: ["agency-booking", code, "lines"],
    queryFn: () => bkGet<{ lines: ConfirmationLine[] }>(`b2b-desk/bookings/${encodeURIComponent(code)}/confirmation`, { format: "json" }),
  });
  const options = (lines.data?.lines ?? []).filter((l) => REDUCIBLE.has(l.kind) && !["declined", "cancelled"].includes(l.status));
  const [lineRef, setLineRef] = useState("");
  const [adult, setAdult] = useState("0");
  const [child, setChild] = useState("0");
  const [infant, setInfant] = useState("0");
  const [reason, setReason] = useState<ReduceReason>("client_cancelled");
  const [preview, setPreview] = useState<Reduction | null>(null);
  const body = () => ({ adult: Number(adult) || 0, child: Number(child) || 0, infant: Number(infant) || 0, reason_code: reason });
  const ref = lineRef || options[0]?.line_ref || "";
  const dry = useMutation({ mutationFn: () => agencyOpsApi.reduce(code, ref, body(), `${key}-preview`, true), onSuccess: setPreview });
  const run = useMutation({
    mutationFn: () => agencyOpsApi.reduce(code, ref, body(), key, false),
    onSuccess: (r) => {
      toast.success(t("Line {0}: {1} removed, fee {2}", r.line_ref, tx(paxText(r.removed)), money(r.fee)));
      onDone();
    },
  });
  const err = dry.error ?? run.error;
  const changed = useChanged({ lineRef, adult, child, infant, reason });
  const current = options.find((l) => l.line_ref === ref);
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Fewer travellers")}
      submitLabel={preview ? t("Remove the travellers") : t("Preview the fee")}
      onSubmit={() => (preview ? run.mutate() : dry.mutate())}
      busy={dry.isPending || run.isPending}
      dirty={changed}
      error={err ? errorText(err) : null}
    >
      <div className="flex flex-col gap-4">
        <p className="text-type-small text-muted">
          {t("Tours, activities, entrances and meals only (rooms and transfers are re-quoted). At least one adult stays.")}
        </p>
        <Field label={t("Line")} required>
          <Select
            value={ref}
            onChange={(e) => { setLineRef(e.target.value); setPreview(null); }}
            placeholder={lines.isLoading ? t("Loading…") : options.length ? undefined : t("No line can be reduced")}
            options={options.map((l) => ({ value: l.line_ref, label: `${l.title} (${tx(paxText(l.pax))})` }))}
          />
        </Field>
        {current && <p className="text-xs text-muted">{t("Now on the line:")} {tx(paxText(current.pax))}</p>}
        <div className="grid grid-cols-3 gap-3">
          <Field label={t("Adults")}>
            <Input type="number" min={0} value={adult} onChange={(e) => { setAdult(e.target.value); setPreview(null); }} />
          </Field>
          <Field label={t("Children")}>
            <Input type="number" min={0} value={child} onChange={(e) => { setChild(e.target.value); setPreview(null); }} />
          </Field>
          <Field label={t("Infants")}>
            <Input type="number" min={0} value={infant} onChange={(e) => { setInfant(e.target.value); setPreview(null); }} />
          </Field>
        </div>
        <Field label={t("Reason")} required>
          <Select
            value={reason}
            onChange={(e) => setReason(e.target.value as ReduceReason)}
            options={REDUCE_REASONS.map((r) => ({ value: r, label: tx(CANCEL_REASON_LABEL[r]) }))}
          />
        </Field>
        {preview && (
          <div className="rounded-lg border border-line2 p-3 text-type-small">
            {t("Their share {0}; fee {1} ({2} %); refundable {3}. {4} seat(s) stay on the line.", money(preview.removed_b2b_amount), money(preview.fee), preview.fee_basis.fee_pct, money(preview.refundable_b2b_amount), preview.seats_after)}
          </div>
        )}
      </div>
    </FormDrawer>
  );
}
