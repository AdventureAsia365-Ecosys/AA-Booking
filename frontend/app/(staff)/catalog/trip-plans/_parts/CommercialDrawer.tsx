"use client";
// app/(staff)/catalog/trip-plans/_parts/CommercialDrawer.tsx — commercial edit of one trip plan (AA-679, bk-009;
// UI spec §3 /commercial "sellable, supplier, price matrix, trip style"; Figma CREATE / EDIT TEMPLATE, commercial
// parts only). PUT /booking/catalog/trip-plans/{source_id}/commercial with EVERY field (a cleared field is saved as
// empty), then, when the matrix was edited, PUT …/prices with the whole matrix (bk-032).
// AA-996: the Figma CREATE / EDIT TEMPLATE form shows the tour content too; here it is the read-only "From CIS" block
// (title, SKU, country, duration, days, summary, inclusions, exclusions) with "Edit in CIS ↗" for the roles that edit
// content in CIS. AA-1149 (B12): the field is shown as "Operations contact" and is never used for pricing.
// Slice 2 adds the Supplier select (Figma "Supplier" card: active suppliers) and the price matrix
// (Figma "Pricing" card: per-person prices by channel, season and pax band, PriceMatrixEditor). The price hint stays
// as a free "from" guide for plans without a matrix. The supplier select lists the first 100 active suppliers (the
// API page cap); a search box above it (debounced `q`) finds the others, and the picked supplier stays listed.
// AA-1029: the price chain panel (from price, CIS reference price, recompute from rates, history) sits above the matrix.
// AA-1091 (bk-054): hand prices are price versions with maker-checker, never an overwrite: the matrix is shown read-only
// here (the chain panel) with a link to the tour's Versions tab on Price setup, where a draft is made and approved.

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { CHANNELS, type Channel } from "@/lib/api/proposals";
import { useCurrencyLists } from "@/ui/booking/currencies";
import { CurrencySelect } from "@/ui/core/CurrencySelect";
import { suppliersApi } from "@/lib/api/suppliers";
import { tripPlansApi, type PlanSupplier, type TripPlanDetail } from "@/lib/api/tripPlans";
import Link from "next/link";
import { Checkbox, Input, Select, Textarea, FormDrawer, useCan, useStaff, useToast } from "@/ui";
import { CisField, CisFieldset } from "../../../_parts/CisFields";
import { CIS_EDITOR_ROLES } from "./shared";
import { FormField, errorFor, inputCls } from "../../../_parts/FormField";
import { PriceChainPanel } from "./PriceChainPanel";
import { countText, daysText } from "@/ui/booking/plural";
import { drawerHref } from "@/ui/booking/priceWorkbench";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./CommercialDrawer.messages";

const textareaCls = "min-h-[96px] w-full";

interface FormState {
  sellable: boolean;
  trip_style: string;
  default_channel: Channel | "";
  supplier_id: string;
  hint_amount: string;
  hint_currency: string;
  hint_basis: "per_person" | "per_group";
  notes: string;
}

function initial(plan: TripPlanDetail): FormState {
  return {
    sellable: plan.sellable,
    trip_style: plan.trip_style ?? "",
    default_channel: plan.default_channel ?? "",
    supplier_id: plan.supplier_id ?? "",
    hint_amount: plan.price_hint?.amount ?? "",
    hint_currency: plan.price_hint?.currency ?? "USD",
    hint_basis: plan.price_hint?.basis ?? "per_person",
    notes: plan.commercial_notes ?? "",
  };
}

const AMOUNT_RE = /^\d{1,10}(\.\d{1,2})?$/;

export function CommercialDrawer({ plan, onClose }: { plan: TripPlanDetail; onClose: () => void }) {
  const t = useT(MSG);
  const { selling } = useCurrencyLists();
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const me = useStaff();
  const canPrice = useCan("pricing.read");
  const canPickSupplier = useCan("supply.read");
  const [start] = useState(() => initial(plan));
  const [form, setForm] = useState<FormState>(start);
  const [localError, setLocalError] = useState<string | null>(null);
  const [supplierSearch, setSupplierSearch] = useState("");
  const [supplierQ, setSupplierQ] = useState("");
  // The supplier shown as picked, kept as an option even when a search no longer lists it.
  const [pickedSupplier, setPickedSupplier] = useState<PlanSupplier | null>(plan.supplier);

  useEffect(() => {
    const id = window.setTimeout(() => setSupplierQ(supplierSearch.trim()), 300);
    return () => window.clearTimeout(id);
  }, [supplierSearch]);

  const prices = useQuery({
    queryKey: ["trip-plans", "prices", plan.source_id],
    queryFn: () => tripPlansApi.prices(plan.source_id),
    enabled: canPrice,
  });
  const suppliers = useQuery({
    queryKey: ["suppliers", "active-options", supplierQ],
    queryFn: () => suppliersApi.list({ status: "active", sort: "company_name", limit: 100, q: supplierQ || undefined }),
    enabled: canPickSupplier,
    staleTime: 60_000,
  });
  const dirty = JSON.stringify(form) !== JSON.stringify(start);

  const save = useMutation({
    mutationFn: async () => {
      const amount = form.hint_amount.trim();
      const out = await tripPlansApi.saveCommercial(plan.source_id, {
        sellable: form.sellable,
        trip_style: form.trip_style.trim() || null,
        default_channel: form.default_channel || null,
        price_hint: amount ? { amount, currency: form.hint_currency, basis: form.hint_basis } : null,
        commercial_notes: form.notes.trim() || null,
        ...(canPickSupplier ? { supplier_id: form.supplier_id || null } : {}),
      });
      qc.setQueryData(["trip-plans", "detail", plan.source_id], out);
      return { out };
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["trip-plans"] });
    },
    onSuccess: ({ out }) => {
      toast.success(out.changed?.length ? t("Commercial details saved") : t("Nothing changed"));
      onClose();
    },
  });

  function submit() {
    const amount = form.hint_amount.trim();
    if (amount && (!AMOUNT_RE.test(amount) || Number(amount) <= 0)) {
      setLocalError(t("Enter the price hint as an amount above 0 with up to 2 decimals, for example 2450 or 2450.50."));
      return;
    }
    setLocalError(null);
    save.mutate();
  }

  const fe = save.error instanceof ApiError ? save.error.fieldErrors : [];
  const apiMessage =
    save.error instanceof ApiError ? (fe.length ? null : save.error.message) : save.error instanceof Error ? save.error.message : null;
  const supplierOptions = suppliers.data?.items ?? [];
  const currentSupplier = form.supplier_id && pickedSupplier?.id === form.supplier_id ? pickedSupplier : null;
  const showCurrent = currentSupplier && !supplierOptions.some((s) => s.id === currentSupplier.id);
  const supplierTotal = suppliers.data?.total ?? 0;
  const supplierHint = suppliers.isError
    ? t("The supplier list could not be loaded.")
    : supplierTotal > supplierOptions.length
      ? t("Showing the first {0} of {1} active suppliers; search to find the others.", supplierOptions.length, supplierTotal)
      : supplierQ && !supplierOptions.length
        ? t("No active supplier matches the search.")
        : t("The main local operator of this tour, shown to operations. Never used for pricing: each hotel and service has its own supplier.");
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Commercial details")}
      onSubmit={submit}
      busy={save.isPending}
      dirty={dirty}
      error={localError ?? apiMessage}
      fieldErrors={fe}
      width={640}
    >
      <p className="text-type-small text-muted">
        {t("Booking-owned fields of")} <span className="font-medium text-ink">{tx(plan.title)}</span>{t(". The tour itself (title, days, photos, inclusions) is edited in CIS.")}
      </p>
      <CisFieldset
        title={t("Tour content")}
        editPath={CIS_EDITOR_ROLES.has(me.role) ? `/admin/master-content?tour=${encodeURIComponent(plan.tour_id)}` : null}
        description={CIS_EDITOR_ROLES.has(me.role) ? undefined : t("Ask the content team to change it in CIS.")}
      >
        <CisField label={t("Title")} wide>
          {tx(plan.title)}
        </CisField>
        <CisField label="SKU">{plan.sku}</CisField>
        <CisField label={t("Country")}>{plan.country}</CisField>
        <CisField label={t("Duration")}>{plan.duration_raw || (plan.duration_days ? daysText(plan.duration_days) : null)}</CisField>
        <CisField label={t("Days in CIS")}>{plan.days.length ? `${daysText(plan.days.length)}, ${countText(plan.photos.length, "photo")}` : null}</CisField>
        <CisField label={t("Summary")} multiline wide>
          {plan.summary || plan.description}
        </CisField>
        <CisField label={t("Included")} multiline wide>
          {plan.inclusions}
        </CisField>
        <CisField label={t("Not included")} multiline wide>
          {plan.exclusions}
        </CisField>
      </CisFieldset>
      <label className="flex items-start gap-3 rounded-md border border-line bg-panel px-3 py-3">
        <Checkbox
          style={{ marginTop: 2 }}
          checked={form.sellable}
          onChange={(e) => setForm({ ...form, sellable: e.target.checked })}
        />
        <span>
          <span className="block text-type-small font-medium text-ink">{t("Sellable")}</span>
          <span className="block text-xs text-muted">{t("Sales can start trip cases from this plan. Untick to mark it not for sale.")}</span>
        </span>
      </label>
      {canPickSupplier && (
        <FormField label={t("Operations contact")} hint={tx(supplierHint)} error={errorFor(fe, "supplier_id")}>
          <Input
            aria-label={t("Search active suppliers")}
            className={inputCls}
            placeholder={t("Search by name, code or contact")}
            maxLength={200}
            value={supplierSearch}
            onChange={(e) => setSupplierSearch(e.target.value)}
            autoComplete="off"
          />
          <Select
            aria-label={t("Operations contact")}
            className={inputCls}
            value={form.supplier_id}
            onChange={(e) => {
              const id = e.target.value;
              const hit = supplierOptions.find((o) => o.id === id);
              if (hit) setPickedSupplier({ id: hit.id, code: hit.code, company_name: hit.company_name, status: "active" });
              setForm({ ...form, supplier_id: id });
            }}
            disabled={suppliers.isLoading}
          >
            <option value="">{suppliers.isLoading ? t("Loading suppliers…") : t("No supplier")}</option>
            {showCurrent && (
              <option value={currentSupplier.id}>
                {currentSupplier.company_name ?? currentSupplier.code} {currentSupplier.status === "inactive" ? t("(inactive)") : ""}
              </option>
            )}
            {supplierOptions.map((s) => (
              <option key={s.id} value={s.id}>
                {s.company_name} · {s.code}
              </option>
            ))}
          </Select>
        </FormField>
      )}
      <FormField label={t("Trip style")} hint={t("Free text for now, for example Private or Small group.")} error={errorFor(fe, "trip_style")}>
        <Input className={inputCls} maxLength={60} value={form.trip_style} onChange={(e) => setForm({ ...form, trip_style: e.target.value })} />
      </FormField>
      <FormField label={t("Default channel")} hint={t("Suggested for proposals started from this plan.")} error={errorFor(fe, "default_channel")}>
        <Select
          className={inputCls}
          value={form.default_channel}
          onChange={(e) => setForm({ ...form, default_channel: e.target.value as Channel | "" })}
        >
          <option value="">{t("No default")}</option>
          {CHANNELS.map((c) => (
            <option key={c.value} value={c.value}>
              {tx(c.label)}
            </option>
          ))}
        </Select>
      </FormField>
      {canPrice &&
        (prices.isLoading ? (
          <p className="text-type-small text-muted">{t("Loading the price matrix…")}</p>
        ) : prices.isError ? (
          <p className="text-type-small text-danger">{t("The price matrix could not be loaded. Save the other fields, then reopen.")}</p>
        ) : (
          <>
          {prices.data && <PriceChainPanel sourceId={plan.source_id} matrix={prices.data} dirty={false} />}
          <p className="text-type-small text-body" data-testid="price-versions-link">
            {t("Prices change through price versions: a draft, a reason, and a second person approves it.")}{" "}
            <Link
              href={drawerHref(plan.source_id, "versions")}
              className="font-semibold text-accent-deep hover:underline"
            >
              {t("Open the price versions")}
            </Link>
          </p>
          </>
        ))}
      <fieldset className="flex flex-col gap-1.5">
        <legend className="mb-1.5 text-type-small font-medium text-ink">{t("Price hint")}</legend>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[minmax(0,1fr)_96px_132px]">
          <Input
            aria-label={t("Price hint amount")}
            inputMode="decimal"
            className={inputCls}
            placeholder={t("from amount")}
            value={form.hint_amount}
            onChange={(e) => setForm({ ...form, hint_amount: e.target.value })}
          />
          {/* AA-1219: the enabled selling currencies only (USD today) */}
          <CurrencySelect aria-label={t("Price hint currency")} className={inputCls} value={form.hint_currency} allowed={selling} onChange={(e) => setForm({ ...form, hint_currency: e.target.value })} />
          <Select
            aria-label={t("Price hint basis")}
            className={inputCls}
            value={form.hint_basis}
            onChange={(e) => setForm({ ...form, hint_basis: e.target.value as FormState["hint_basis"] })}
          >
            <option value="per_person">{t("per person")}</option>
            <option value="per_group">{t("per group")}</option>
          </Select>
        </div>
        <span className="text-xs text-muted">
          {t("A free guide for sales when the plan has no price matrix; the matrix wins where it has a price. Leave the amount empty for no hint.")}
        </span>
      </fieldset>
      <FormField label={t("Commercial notes")} hint={t("Staff only, never shown to customers.")} error={errorFor(fe, "commercial_notes")}>
        <Textarea className={textareaCls} maxLength={5000} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
      </FormField>
    </FormDrawer>
  );
}
