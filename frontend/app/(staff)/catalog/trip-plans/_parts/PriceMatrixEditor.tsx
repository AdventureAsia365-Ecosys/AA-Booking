"use client";
// app/(staff)/catalog/trip-plans/_parts/PriceMatrixEditor.tsx — the price matrix of a trip plan in the commercial
// drawer (AA-996 Figma audit item 1; Figma CREATE / EDIT TEMPLATE "Pricing" card; ui-spec §3 /commercial "price
// matrix"; root ADR 0005 d3/d6; bk-032). One card per row: channel, season label and validity, pax band, selling
// currency and the price per person. A row may instead carry the net cost per person: the API prices it on save with
// the channel's rule, the approved FX rate and the rounding of quote-preview (a price typed next to a net cost is a
// sales override). Rows of one channel and currency may not overlap (checked here and in the API).
// AA-1091: used by the draft of a price version (Price setup → Versions); the season and its peak uplift come from the
// tour's season calendar, so a row has a season label only.
// AA-1029: rows the cost sheet wrote from the plan's components and the supplier rates carry a "Cost sheet" badge (a
// price typed on one makes it an override the next recompute keeps); b2b rows show their suggested retail price.

import { Plus, Trash2 } from "lucide-react";
import { CHANNELS, type Channel } from "@/lib/api/proposals";
import { useCurrencyLists } from "@/ui/booking/currencies";
import { CurrencySelect } from "@/ui/core/CurrencySelect";
import { costCurrencies } from "@/ui/booking/fxInForce";
import { useCurrenciesInForce } from "@/ui/booking/fxInForceQuery";
import type { PriceRow } from "@/lib/api/tripPlans";
import { Badge, Input, Select, DateField, IconButton, LinkButton, Money } from "@/ui";
import { marginLabel, newDraft, paxBandLabel, type DraftError, type PriceDraft, type RowWindow } from "@/ui/booking/tripPlans";
import { inputCls } from "../../../_parts/FormField";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./PriceMatrixEditor.messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";

const CHANNEL_SHORT: Record<string, string> = Object.fromEntries(CHANNELS.map((c) => [c.value, c.label]));

function Field({ label, error, children, className = "" }: { label: string; error?: string; children: React.ReactNode; className?: string }) {
  const tx = useTx();
  return (
    <label className={`flex min-w-0 flex-col gap-1 ${className}`}>
      <span className="text-type-caption font-medium text-ink">{tx(label)}</span>
      {children}
      {error && <span className="text-type-caption text-danger">{tx(error)}</span>}
    </label>
  );
}

export function PriceMatrixEditor({
  rows,
  onChange,
  errors,
  saved,
  today,
  window,
}: {
  rows: PriceDraft[];
  onChange: (rows: PriceDraft[]) => void;
  errors: DraftError[];
  /** The rows as last saved (a draft from a saved row has the key `row-<position>`), for the "Saved:" line. */
  saved: PriceRow[];
  today: string;
  /** The travel dates of the price version: a row's dates lie inside them (shown, and used for a new row). */
  window?: RowWindow;
}) {
  const t = useT(MSG);
  const { selling } = useCurrencyLists();
  const inForce = useCurrenciesInForce();
  const { formatDay } = useBookingFormat();
  const tx = useTx();
  const firstDay = window?.from || undefined;
  const lastDay = window?.to || undefined;
  const set = (i: number, patch: Partial<PriceDraft>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const errorOf = (i: number, field: DraftError["field"]) => errors.find((e) => e.row === i && e.field === field)?.message;

  return (
    <fieldset className="flex flex-col gap-3" aria-label={t("Price matrix")}>
      <legend className="mb-1 flex w-full items-baseline justify-between gap-3">
        <span className="text-type-small font-medium text-ink">{t("Price matrix")}</span>
        <span className="text-xs text-muted">{t("Per person")}</span>
      </legend>
      <p className="-mt-1 text-xs text-muted">
        {t("One row per channel, season and pax band. Enter the price per person, or the net cost per person to price it with the channel's pricing rule and today's approved FX rate (a price next to a net cost overrides it).")}
      </p>
      {firstDay && lastDay && (
        <p className="-mt-1 text-xs text-muted">{t("The dates of a row stay between {0} and {1}, the travel dates of this version.", formatDay(firstDay), formatDay(lastDay))}</p>
      )}
      {rows.length === 0 && (
        <p className="rounded-md border border-dashed border-line px-3 py-4 text-center text-type-small text-muted">{t("No prices yet. Add the first row.")}</p>
      )}
      {rows.map((r, i) => {
        const last = saved.find((x) => `row-${x.position}` === r.key);
        const rowError = errorOf(i, "row");
        const band = Number(r.pax_min) >= 1 ? paxBandLabel(Number(r.pax_min), r.pax_max.trim() === "" ? null : Number(r.pax_max)) : "";
        return (
          <div key={r.key} className={`rounded-md border bg-card p-3 ${rowError ? "border-danger-border" : "border-line"}`} data-testid="price-row">
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="min-w-0 truncate text-type-small font-semibold text-ink">
                {t("Row {0}", i + 1)}
                <span className="font-normal text-muted">
                  {" "}
                  · {tx(CHANNEL_SHORT[r.channel])}
                  {band && ` · ${band}`}
                </span>
                {r.computed && (
                  <Badge tone={r.amount.trim() ? "warning" : "info"} style={{ marginLeft: 8 }}>
                    {r.amount.trim() ? t("Cost sheet · override") : t("Cost sheet")}
                  </Badge>
                )}
              </span>
              <IconButton
                variant="plain"
                size="sm"
                tone="danger"
                label={t("Remove price row {0}", i + 1)}
                onClick={() => onChange(rows.filter((_, j) => j !== i))}
              >
                <Trash2 size={14} />
              </IconButton>
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-2.5 sm:grid-cols-4">
              <Field label={t("Channel")} className="col-span-2">
                <Select className={inputCls} value={r.channel} onChange={(e) => set(i, { channel: e.target.value as Channel })}>
                  {CHANNELS.map((c) => (
                    <option key={c.value} value={c.value}>
                      {tx(c.label)}
                    </option>
                  ))}
                </Select>
              </Field>
              {/* AA-1091 (bk-055): the label is for people; the season and the peak uplift come from the tour's season
                  calendar on the row's dates. */}
              <Field label={t("Season label")} error={errorOf(i, "season")} className="col-span-2">
                <Input className={inputCls} maxLength={80} placeholder={t("Green season, Dry season…")} value={r.season} onChange={(e) => set(i, { season: e.target.value })} />
              </Field>
              <Field label={t("Valid from")} error={errorOf(i, "valid_from")} className="col-span-2 sm:col-span-2">
                <DateField className={inputCls} value={r.valid_from} min={firstDay} max={lastDay} onChange={(v) => set(i, { valid_from: v })} aria-label={t("Row {0} valid from", i + 1)} />
              </Field>
              <Field label={t("Valid to")} error={errorOf(i, "valid_to")} className="col-span-2 sm:col-span-2">
                <DateField className={inputCls} value={r.valid_to} min={r.valid_from || undefined} max={lastDay} onChange={(v) => set(i, { valid_to: v })} aria-label={t("Row {0} valid to", i + 1)} />
              </Field>
              <Field label={t("Pax from")} error={errorOf(i, "pax_min")}>
                <Input className={inputCls} inputMode="numeric" value={r.pax_min} onChange={(e) => set(i, { pax_min: e.target.value })} />
              </Field>
              <Field label={t("Pax to")} error={errorOf(i, "pax_max")}>
                <Input className={inputCls} inputMode="numeric" placeholder={t("and more")} value={r.pax_max} onChange={(e) => set(i, { pax_max: e.target.value })} />
              </Field>
              <Field label={t("Currency")}>
                {/* AA-1219: the enabled selling currencies only (USD today) */}
                <CurrencySelect className={inputCls} value={r.currency} allowed={selling} onChange={(e) => set(i, { currency: e.target.value })} />
              </Field>
              <Field label={t("Price / person")} error={errorOf(i, "amount")}>
                <Input
                  className={inputCls}
                  inputMode="decimal"
                  placeholder={r.net_amount.trim() ? "computed" : "amount"}
                  value={r.amount}
                  onChange={(e) => set(i, { amount: e.target.value })}
                />
              </Field>
              <Field label={t("Net cost / person (optional)")} error={errorOf(i, "net_amount")} className="col-span-2 sm:col-span-4">
                <span className="grid grid-cols-[minmax(0,1fr)_96px] gap-3">
                  <Input className={inputCls} inputMode="decimal" placeholder={t("net cost to price from")} value={r.net_amount} onChange={(e) => set(i, { net_amount: e.target.value })} />
                  {/* AA-1219: a supplier net cost is outside the enabled-currencies rule (costCurrencies) */}
                  <CurrencySelect aria-label={t("Row {0} net cost currency", i + 1)} className={inputCls} value={r.net_currency} enabled={costCurrencies(inForce, r.net_currency)} onChange={(e) => set(i, { net_currency: e.target.value })} />
                </span>
              </Field>
            </div>
            {last?.priced && (
              <p className="mt-2 text-xs text-muted">
                {t("Saved:")} <Money amount={last.amount} currency={last.currency} /> {last.overridden ? t("(override)") : t("from the net cost")}
                {marginLabel(last.effective_margin) && t(" · margin {0}", marginLabel(last.effective_margin))}
                {last.priced_on && t(" · priced {0}", formatDay(last.priced_on))}
              </p>
            )}
            {last?.rrp_amount && (
              <p className="mt-1 text-xs text-muted">
                {t("Suggested retail price:")} <Money amount={last.rrp_amount} currency={last.currency} /> {t("per person")}
              </p>
            )}
            {rowError && <p className="mt-2 text-xs text-danger">{tx(rowError)}</p>}
          </div>
        );
      })}
      <LinkButton className="self-start" onClick={() => onChange([...rows, newDraft(rows[rows.length - 1], today, window)])}>
        <Plus size={14} /> {t("Add price row")}
      </LinkButton>
    </fieldset>
  );
}
