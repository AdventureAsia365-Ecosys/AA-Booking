"use client";
// ui/booking/PricePanel.tsx
// AA-683 — the price panel of the proposal builder and the stand-alone pricing calculator (UI spec §4.8,
// §4.10, §5 PricePanel). Three parts that pages compose:
//   - CostLinesEditor  net cost lines (amount + supplier currency + note);
//   - PriceSettings    channel, selling currency, peak toggle, optional override total (+ reason);
//   - QuoteResult      the answer of POST /booking/pricing/quote-preview: per-line sell amounts, subtotal,
//                      rounding, total, effective margin vs floor, the below-floor warning, rule and FX used.
// useQuotePreview() calls the API live, debounced 500 ms. Nothing here computes a price: every number on
// screen comes from the Booking pricing engine (bk-004), so the panel never disagrees with the API.

import { useEffect, useState } from "react";
import Link from "next/link";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Calculator, ChevronDown, Plus, Trash2 } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { CHANNELS, proposalsApi, type Channel, type QuotePreview, type QuotePreviewInput } from "@/lib/api/proposals";
import { costLineError, pct, type CostLine } from "@/lib/proposalDraft";
import { EmptyState, Spinner } from "../core/primitives";
import { Checkbox, Input, Select, Textarea } from "../core/FormControls";
import { TYPE } from "../core/tokens";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { Money } from "../core/Money";
import { DateText } from "../core/DateText";
import { useCan } from "../local/StaffContext";
import { costCurrencies, usableToday } from "./fxInForce";
import { useCurrenciesInForce } from "./fxInForceQuery";
import { CurrencySelect } from "../core/CurrencySelect";
import { useCurrencyLists } from "./currencies";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./PricePanel.messages";

const inputCls = "w-full min-w-0";

// ── Live quote ───────────────────────────────────────────────────────────────
export function useQuotePreview(request: QuotePreviewInput | null, delayMs = 500) {
  const key = request ? JSON.stringify(request) : null;
  const [debounced, setDebounced] = useState<string | null>(key);
  useEffect(() => {
    const t = window.setTimeout(() => setDebounced(key), delayMs);
    return () => window.clearTimeout(t);
  }, [key, delayMs]);
  const query = useQuery({
    queryKey: ["quote-preview", debounced],
    queryFn: () => proposalsApi.quotePreview(JSON.parse(debounced as string) as QuotePreviewInput),
    enabled: debounced !== null,
    retry: false,
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  });
  return { ...query, settling: key !== debounced, hasRequest: key !== null };
}

// ── Cost lines ───────────────────────────────────────────────────────────────
export function CostLinesEditor({
  lines,
  onChange,
  newLine,
  disabled = false,
  sellAmounts,
  sellCurrency,
}: {
  lines: CostLine[];
  onChange: (next: CostLine[]) => void;
  newLine: () => CostLine;
  disabled?: boolean;
  /** Sell amount per line (same order), from the last quote. */
  sellAmounts?: (string | null)[];
  sellCurrency?: string;
}) {
  const tr = useT(MSG);
  const tx = useTx();
  const inForce = useCurrenciesInForce();
  const update = (i: number, patch: Partial<CostLine>) => onChange(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  return (
    <div className="flex flex-col gap-2">
      {lines.length === 0 && <p className="text-xs text-muted">{tr("No net cost yet.")}</p>}
      {lines.map((l, i) => {
        const err = l.net_amount || l.net_currency !== "USD" ? costLineError(l) : null;
        const sell = sellAmounts?.[i];
        return (
          <div key={l.key} className="rounded-md border border-line2 bg-panel p-2">
            <div className="grid grid-cols-[minmax(0,1fr)_84px_auto] items-center gap-2">
              <label className="sr-only" htmlFor={`${l.key}-amt`}>{tr("Net amount")}</label>
              <Input size="sm"
                id={`${l.key}-amt`}
                inputMode="decimal"
                placeholder={tr("Net amount")}
                value={l.net_amount}
                disabled={disabled}
                onChange={(e) => update(i, { net_amount: e.target.value.replace(/,/g, "") })}
                className={`${inputCls} bk-tabular`}
              />
              <label className="sr-only" htmlFor={`${l.key}-cur`}>{tr("Currency")}</label>
              {/* AA-1219: a supplier net cost is outside the enabled-currencies rule: USD, the currencies with an FX
                  rate in force, and the line's own currency (costCurrencies) */}
              <CurrencySelect size="sm"
                id={`${l.key}-cur`}
                enabled={costCurrencies(inForce, l.net_currency)}
                value={l.net_currency}
                disabled={disabled}
                onChange={(e) => update(i, { net_currency: e.target.value })}
                className={`${inputCls} font-mono`}
              />
              <button
                type="button"
                aria-label={tr("Remove cost line")}
                disabled={disabled}
                onClick={() => onChange(lines.filter((_, j) => j !== i))}
                className="grid h-9 w-9 cursor-pointer place-items-center rounded-md text-muted hover:bg-danger-soft hover:text-danger disabled:cursor-not-allowed disabled:opacity-40"
              >
                <Trash2 size={15} />
              </button>
            </div>
            <div className="mt-2 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2">
              <label className="sr-only" htmlFor={`${l.key}-note`}>{tr("Supplier note")}</label>
              <Input size="sm"
                id={`${l.key}-note`}
                placeholder={tr("Supplier / what this covers (optional)")}
                maxLength={200}
                value={l.supplier_note}
                disabled={disabled}
                onChange={(e) => update(i, { supplier_note: e.target.value })}
                className={inputCls} style={{ fontSize: TYPE.caption, height: 32 }}
              />
              {sell != null && sellCurrency && (
                <span className="text-right text-xs text-muted">
                  {tr("sells")} <Money amount={sell} currency={sellCurrency} className="font-semibold text-ink" />
                </span>
              )}
            </div>
            {err && <p className="mt-1 text-xs text-danger">{tx(err)}</p>}
          </div>
        );
      })}
      {!disabled && (
        <button
          type="button"
          onClick={() => onChange([...lines, newLine()])}
          className="inline-flex cursor-pointer items-center gap-1.5 self-start rounded-md px-2 py-1 text-type-caption font-semibold text-accent-deep hover:bg-accent-tint"
        >
          <Plus size={14} /> {tr("Add net cost")}
        </button>
      )}
    </div>
  );
}

// ── Settings ─────────────────────────────────────────────────────────────────
export interface PriceSettingsValue {
  channel: Channel;
  currency: string;
  peak: boolean;
  override: string;
  overrideReason: string;
}

export function PriceSettings({
  value,
  onChange,
  belowFloor = false,
  disabled = false,
  showReason = true,
}: {
  value: PriceSettingsValue;
  onChange: (next: PriceSettingsValue) => void;
  belowFloor?: boolean;
  disabled?: boolean;
  /** The calculator has no reason field: nothing is applied there. */
  showReason?: boolean;
}) {
  const tr = useT(MSG);
  const tx = useTx();
  const set = <K extends keyof PriceSettingsValue>(k: K, v: PriceSettingsValue[K]) => onChange({ ...value, [k]: v });
  // AA-1128: a selling currency without an approved FX rate today cannot price (the API answers 422).
  // AA-1219: and only the enabled currencies (CIS setting, USD only today), through the kit CurrencySelect.
  const selling = usableToday(useCurrencyLists().selling, useCurrenciesInForce());
  const overrideBad = value.override.trim() !== "" && !/^\d{1,14}(\.\d{1,2})?$/.test(value.override.trim());
  return (
    <div className="grid grid-cols-2 gap-3">
      <label className="flex flex-col gap-1">
        <span className="text-type-caption font-medium text-ink">{tr("Channel")}</span>
        <Select size="sm" value={value.channel} disabled={disabled} onChange={(e) => set("channel", e.target.value as Channel)} className={inputCls}>
          {CHANNELS.map((c) => (
            <option key={c.value} value={c.value}>
              {tx(c.label)}
            </option>
          ))}
        </Select>
      </label>
      <label className="flex flex-col gap-1">
        <span className="text-type-caption font-medium text-ink">{tr("Selling currency")}</span>
        <CurrencySelect size="sm" value={value.currency} allowed={selling} notOfferedLabel={(c) => tr("{0} (no FX rate today)", c)} disabled={disabled} onChange={(e) => set("currency", e.target.value)} className={inputCls} />
      </label>
      <label className="col-span-2 flex cursor-pointer items-center gap-2 text-type-small text-ink">
        <Checkbox checked={value.peak} disabled={disabled} onChange={(e) => set("peak", e.target.checked)} />
        {tr("Peak season dates (adds the rule's peak uplift)")}
      </label>
      <label className="col-span-2 flex flex-col gap-1">
        <span className="text-type-caption font-medium text-ink">
          {tr("Override total")} <span className="font-normal text-muted">{tr("(optional, in {0})", value.currency)}</span>
        </span>
        <Input size="sm"
          inputMode="decimal"
          placeholder={tr("Leave empty to use the computed total")}
          value={value.override}
          disabled={disabled}
          onChange={(e) => set("override", e.target.value.replace(/,/g, ""))}
          className={`${inputCls} bk-tabular`}
        />
        {overrideBad && <span className="text-xs text-danger">{tr("A positive amount, at most 2 decimals.")}</span>}
      </label>
      {showReason && belowFloor && value.override.trim() && (
        <label className="col-span-2 flex flex-col gap-1">
          <span className="text-type-caption font-medium text-danger">{tr("Reason for pricing below the floor *")}</span>
          <Textarea
            rows={2}
            maxLength={500}
            value={value.overrideReason}
            disabled={disabled}
            onChange={(e) => set("overrideReason", e.target.value)}
            placeholder={tr("e.g. repeat client, matched a competitor quote")}
            className="border-danger-border"
          />
        </label>
      )}
    </div>
  );
}

// ── FX notice (S236 review finding 5; AA-810 S237: rates are entered on /pricing/rules) ──────────────
/** Non-USD needs an approved, dated FX rate; admin / contracting get a link to the page that adds one. */
export function FxNotice() {
  const tr = useT(MSG);
  const canManage = useCan("pricing.write");
  return (
    <p className="rounded-md bg-panel px-3 py-2 text-xs text-muted">
      {tr("Non-USD costs and selling currencies need a dated FX rate that a second person has approved.")}{" "}
      {canManage ? (
        <>
          {tr("Add or approve rates in")}{" "}
          <Link href="/pricing/rules?tab=fx" className="font-semibold text-accent-deep hover:underline">
            {tr("Pricing rules & FX")}
          </Link>
          .
        </>
      ) : (
        tr("Ask an admin or contracting user to add one if a currency is missing.")
      )}
    </p>
  );
}

// ── Result ───────────────────────────────────────────────────────────────────
type QuoteErrorView = { title: string; body: string; link: string | null; tone?: "info" };

/** AA-996 (Figma audit item 11): a live quote is a POST, and a read-only session (the E2E staff user, AA-910; a
 *  Preview-host sign-in, AA-911) refuses every POST with 403 before any role check. That is not a role problem, so it
 *  is explained in a neutral box instead of "No access to pricing" (which blamed the role). */
function quoteErrorView(error: unknown, canManageRules: boolean): QuoteErrorView {
  const e = error instanceof ApiError ? error : null;
  if (e?.status === 403 && (e.code === "e2e_read_only" || e.code === "preview_read_only")) {
    return {
      title: "Live quote not available in this session",
      body:
        e.code === "preview_read_only"
          ? "This is a read-only Preview sign-in: it cannot run the pricing engine. Sign in on the Booking admin to quote."
          : "This test sign-in is read-only: it cannot run the pricing engine. Admin, sales and contracting users see the live quote here.",
      link: null,
      tone: "info",
    };
  }
  if (e?.status === 404) {
    // The quote-preview route ships with the pricing engine (bk-004, AA-810).
    return {
      title: "The pricing engine is not on this Booking API yet",
      body: "Live quotes come from POST /booking/pricing/quote-preview, which ships with the pricing engine.",
      link: null,
    };
  }
  if (e?.status === 503) return { title: "Pricing data unavailable", body: "The Booking API could not read the pricing rules or FX rates. Try again in a moment.", link: null };
  if (e?.status === 403) {
    return { title: "No access to pricing", body: "Your Booking role cannot see margins and net costs: quotes need admin, sales or contracting.", link: null };
  }
  if (e?.status === 422 && (e.code.startsWith("no FX rate") || e.code.startsWith("no pricing rule"))) {
    // AA-810: rows are entered and approved (maker-checker) on /pricing/rules; only approved rows price.
    const fx = e.code.startsWith("no FX rate");
    return {
      title: fx ? `Missing FX rate: ${e.code.replace("no FX rate for ", "")}` : "No pricing rule in force",
      body: canManageRules
        ? "No approved row is in force for today. Add it in Pricing rules & FX and have a second person approve it, or price in USD."
        : "Price in USD for now, or ask an admin or contracting user to add and approve the missing row.",
      link: canManageRules ? (fx ? "/pricing/rules?tab=fx" : "/pricing/rules") : null,
    };
  }
  return { title: "Could not price this quote", body: (error as Error | null)?.message ?? "Unknown error.", link: null };
}

export function QuoteResult({
  query,
  canManageRules = false,
  emptyHint = "Add at least one net cost line to see the selling price.",
  readOnlyNote,
}: {
  query: ReturnType<typeof useQuotePreview>;
  canManageRules?: boolean;
  emptyHint?: string;
  /** Added after the read-only explanation (the builder: its saved version total is still right; the calculator
   *  has no saved total, so it passes nothing). */
  readOnlyNote?: string;
}) {
  const tr = useT(MSG);
  const { formatMoney } = useBookingFormat();
  const tx = useTx();
  const [details, setDetails] = useState(false);
  if (!query.hasRequest) {
    return <EmptyState icon={<Calculator size={26} />} title={tr("No quote yet")} description={tx(emptyHint)} />;
  }
  if (query.isError && !query.isFetching) {
    const v = quoteErrorView(query.error, canManageRules);
    if (v.tone === "info") {
      return (
        <div role="status" className="rounded-md border border-line bg-panel px-3 py-3 text-type-small" data-testid="quote-read-only">
          <p className="font-semibold text-ink">{tx(v.title)}</p>
          <p className="mt-0.5 text-body">
            {tx(v.body)}
            {readOnlyNote ? ` ${readOnlyNote}` : ""}
          </p>
        </div>
      );
    }
    return (
      <div role="alert" className="rounded-md border border-danger-border bg-danger-soft px-3 py-3 text-type-small text-danger">
        <p className="font-semibold">{tx(v.title)}</p>
        <p className="mt-0.5 text-body">{tx(v.body)}</p>
        {v.link && (
          <Link href={v.link} className="mt-1 inline-block font-semibold text-accent-deep hover:underline">
            {tr("Open Pricing rules & FX")}
          </Link>
        )}
      </div>
    );
  }
  const q: QuotePreview | undefined = query.data;
  if (!q) {
    return (
      <div className="flex items-center gap-2 py-6 text-type-small text-muted" aria-live="polite">
        <Spinner /> {tr("Pricing…")}
      </div>
    );
  }
  const busy = query.settling || query.isFetching;
  return (
    <div className={`flex flex-col gap-3 transition-opacity ${busy ? "opacity-60" : ""}`} aria-live="polite" aria-busy={busy}>
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-type-caption font-medium uppercase tracking-[0.06em] text-muted">{tr("Total")}</span>
        <span className="font-display text-2xl font-semibold text-ink bk-tabular">{formatMoney(q.final_total, q.currency)}</span>
      </div>
      {q.below_floor && (
        <div role="alert" className="flex gap-2 rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-danger">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span>
            {tr("Below floor ({0} margin, floor {1}): a reason is required.", pct(q.effective_margin), pct(q.floor_margin))}
          </span>
        </div>
      )}
      <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1.5 text-type-small">
        <dt className="text-muted">{tr("Net cost (USD)")}</dt>
        <dd className="text-right"><Money amount={q.net_total_usd} currency="USD" /></dd>
        <dt className="text-muted">{tr("Subtotal")}</dt>
        <dd className="text-right"><Money amount={q.subtotal} currency={q.currency} /></dd>
        <dt className="text-muted">{tr("Computed total (rounded up to {0})", q.rounding_increment)}</dt>
        <dd className="text-right"><Money amount={q.total} currency={q.currency} /></dd>
        {q.override_total && (
          <>
            <dt className="text-muted">{tr("Override")}</dt>
            <dd className="text-right"><Money amount={q.override_total} currency={q.currency} strong /></dd>
          </>
        )}
        <dt className="text-muted">{tr("Margin applied")}</dt>
        <dd className="text-right text-ink">{pct(q.margin_applied)}</dd>
        {/* ADR 0005: the card fee is built into the price (never a surcharge); the rate comes from the rule. */}
        <dt className="text-muted">{tr("Card fee (included in the price)")}</dt>
        <dd className="text-right text-ink">{pct(q.rule.card_fee_pct)}</dd>
        <dt className="text-muted">{tr("Effective margin")}</dt>
        <dd className={`text-right font-semibold ${q.below_floor ? "text-danger" : "text-success"}`}>
          {pct(q.effective_margin)} <span className="font-normal text-muted">{tr("(floor {0})", pct(q.floor_margin))}</span>
        </dd>
      </dl>
      <button
        type="button"
        onClick={() => setDetails((d) => !d)}
        aria-expanded={details}
        className="inline-flex cursor-pointer items-center gap-1 self-start text-type-caption font-semibold text-accent-deep"
      >
        <ChevronDown size={14} className={`transition-transform ${details ? "rotate-180" : ""}`} /> {tr("Rule, FX and lines")}
      </button>
      {details && (
        <div className="flex flex-col gap-3 rounded-md bg-panel p-3 text-xs text-body">
          <div>
            <p className="font-semibold text-ink">{tr("Rule in force ({0})", tx(CHANNELS.find((c) => c.value === q.rule.channel)?.label ?? q.rule.channel))}</p>
            <p className="mt-0.5">
              {tr("Target {0} · floor {1} · peak +{2} · card fee {3} · valid from", pct(q.rule.target_margin), pct(q.rule.floor_margin), pct(q.rule.peak_uplift_pts), pct(q.rule.card_fee_pct))} <DateText value={q.rule.valid_from} />
            </p>
          </div>
          <div>
            <p className="font-semibold text-ink">{tr("FX rates used")}</p>
            {q.fx_rates.length === 0 ? (
              <p className="mt-0.5">{tr("None: every amount is in USD.")}</p>
            ) : (
              <ul className="mt-0.5 flex flex-col gap-0.5">
                {q.fx_rates.map((r) => (
                  <li key={r.currency} className="bk-tabular">
                    {tr("1 USD = {0} {1} · buffer {2} · as of", r.rate_per_usd, r.currency, pct(r.buffer_pct))} <DateText value={r.as_of} /> · {r.source}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <p className="font-semibold text-ink">{tr("Lines")}</p>
            <ul className="mt-0.5 flex flex-col gap-0.5">
              {q.lines.map((l, i) => (
                <li key={i} className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 bk-tabular">
                  <span>
                    {tr("{0} → {1} net", formatMoney(l.net_amount, l.net_currency), formatMoney(l.net_usd, "USD"))}
                  </span>
                  <span className="text-ink">{formatMoney(l.sell_amount, q.currency)}</span>
                </li>
              ))}
            </ul>
          </div>
          <p className="text-muted">
            {tr("Priced on")} <DateText value={q.priced_on} />{tr(". Nothing is saved by this preview.")}
          </p>
        </div>
      )}
    </div>
  );
}
