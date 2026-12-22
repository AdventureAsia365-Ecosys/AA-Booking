"use client";
// app/(staff)/catalog/trip-plans/_parts/DmcPanel.tsx — AA-1455: the tour's DMCs (staff only; root ADR 0024 d13: an
// agency never sees a DMC's name, only opaque price options).
//
// - The operating DMC (trip_plans.supplier_id) and its status: not active blocks selling (can-operate rule N3, never
//   covered by an exception), said here and on the Price setup workbench.
// - The CIS suggestion (AA-1438) for a tour with no operating DMC, with Confirm (pricing.write).
// - The DMCs with a ready package (AA-1447): the default (chosen) DMC, "Make default", and the tour's choice of what
//   agencies see (the default DMC only, or every DMC: the others are hidden under "one").
// - Per-agency overrides for this tour: add (the agency, its choice, under "one" the DMC it sees) and remove.
// Reads pricing.read; every edit button needs pricing.write.

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { agencyPricingApi } from "@/lib/api/agencyPricing";
import { tourChoicesApi, type DmcDisplay, type TourDmcs } from "@/lib/api/tourChoices";
import type { TripPlanDetail } from "@/lib/api/tripPlans";
import { Button, Field, Section, SegmentedControl, Select, useCan, useToast } from "@/ui";
import { Callout } from "@/ui/core/Callout";
import { SimulatedPill } from "@/ui/booking/SimulatedPill";
import { Pill } from "@/ui/booking/StatusBadge";
import { dmcShown, operatorBlock } from "@/ui/booking/tourChoices";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./DmcPanel.messages";

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

export function DmcPanel({ plan }: { plan: TripPlanDetail }) {
  const t = useT(MSG);
  const canWrite = useCan("pricing.write");
  const sourceId = plan.source_id;
  const q = useQuery({ queryKey: ["tour-dmcs", sourceId], queryFn: () => tourChoicesApi.dmcs(sourceId) });
  return (
    <Section title={t("DMCs")} description={t("Who runs this tour and which DMC prices agencies see. Agencies never see a DMC's name.")}>
      <div className="flex flex-col gap-6" data-testid="dmc-panel">
        <SimulatedPill label={plan.simulated_label} />
        <Operator plan={plan} canWrite={canWrite} />
        {q.isLoading ? (
          <p className="text-type-small text-muted">{t("Loading…")}</p>
        ) : q.isError || !q.data ? (
          <p className="text-type-small text-danger">{t("The DMCs could not be loaded.")}</p>
        ) : !q.data.priced_by_package ? (
          <p className="text-type-small text-muted">
            {t("This tour is priced by its own hotels and services or by a hand price version, so it has no DMC choice.")}
          </p>
        ) : (
          <>
            <DmcList view={q.data} canWrite={canWrite} />
            <DmcOverrides view={q.data} canWrite={canWrite} />
          </>
        )}
      </div>
    </Section>
  );
}

function Operator({ plan, canWrite }: { plan: TripPlanDetail; canWrite: boolean }) {
  const t = useT(MSG);
  const op = plan.supplier;
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Operating DMC")}</p>
      {op ? <OperatorLine op={op} /> : <p className="text-type-small text-muted">{t("No operating DMC set.")}</p>}
      {!op && <Suggestion sourceId={plan.source_id} canWrite={canWrite} />}
    </div>
  );
}

type Operating = NonNullable<TripPlanDetail["supplier"]>;

/** The operating DMC and its status; not active = N3 blocks selling (never covered by a sale exception). */
function OperatorLine({ op }: { op: Operating }) {
  const t = useT(MSG);
  const blocked = operatorBlock(op);
  const label = op.company_name ?? op.code ?? "";
  return (
    <>
      <p className="flex flex-wrap items-center gap-2 text-type-small">
        <Link href={`/suppliers/${encodeURIComponent(op.id)}`} className="font-medium text-ink underline-offset-2 hover:underline">
          {label}
        </Link>
        {op.company_name && <span className="text-muted">{op.code}</span>}
        <Pill tone={blocked ? "danger" : "success"}>{blocked ? t("Not active ({0})", blocked) : t("Active")}</Pill>
      </p>
      {blocked && (
        <div className="mt-3">
          <Callout tone="danger" role="alert" title={t("Selling is blocked")} testId="dmc-operator-blocked">
            {t("The operating DMC {0} is not active ({1}). Agencies cannot buy this tour until it is active or the tour moves to another DMC; a sale exception cannot cover it.", op.code ?? label, blocked)}
          </Callout>
        </div>
      )}
    </>
  );
}

/** AA-1438: the DMC CIS suggests for a tour with no operating DMC, with Confirm (pricing.write). */
function Suggestion({ sourceId, canWrite }: { sourceId: string; canWrite: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["tour-dmc-suggestion", sourceId], queryFn: () => tourChoicesApi.suggestion(sourceId) });
  const confirm = useMutation({
    mutationFn: (supplierId: string) => tourChoicesApi.confirmSuggestion(sourceId, supplierId),
    onSuccess: (answer) => {
      if (answer.confirmed > 0) toast.success(t("Operating DMC confirmed"));
      else toast.error(t("Not confirmed: {0}", skippedReason(answer.results) || "-"));
      qc.invalidateQueries({ queryKey: ["trip-plans"] });
      qc.invalidateQueries({ queryKey: ["tour-dmc-suggestion", sourceId] });
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const suggested = q.data?.items.find((i) => i.state === "pending" && i.suggested)?.suggested;
  if (!suggested) return null;
  const merged = q.data?.items[0]?.reason === "merged_from_hidden";
  return (
    <div className="mt-3">
      <Callout
        tone="info"
        title={t("Suggested from CIS: {0}", suggested.name)}
        actions={
          canWrite && (
            <Button size="sm" variant="primary" disabled={confirm.isPending} onClick={() => confirm.mutate(suggested.id)}>
              {t("Confirm")}
            </Button>
          )
        }
      >
        {merged ? t("CIS links this tour to an old DMC that was merged into {0}.", suggested.code) : t("CIS links this tour to {0}.", suggested.code)}
      </Callout>
    </div>
  );
}

/** Why a one-tour confirm did not fill the supplier (e.g. "suggestion changed"); "" = no reason given. */
function skippedReason(results: { outcome: string; reason?: string }[]): string {
  return (results.find((r) => r.outcome !== "confirmed")?.reason ?? "").replace(/_/g, " ");
}

function DmcList({ view, canWrite }: { view: TourDmcs; canWrite: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const set = useMutation({
    mutationFn: (body: { dmc_display: DmcDisplay; supplier_id?: string | null }) => tourChoicesApi.setDmcs(view.source_id, body),
    onSuccess: (next) => {
      qc.setQueryData(["tour-dmcs", view.source_id], next);
      qc.invalidateQueries({ queryKey: ["trip-plans"] });
      toast.success(t("DMC choice saved"));
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const modes = [
    { value: "one" as const, label: t("Default DMC only") },
    { value: "all" as const, label: t("Every DMC") },
  ];
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("DMC prices agencies see")}</p>
      {canWrite ? (
        <SegmentedControl
          label={t("DMC prices agencies see")}
          options={modes.map((m) => ({ ...m, disabled: set.isPending }))}
          value={view.dmc_display}
          onChange={(mode) => set.mutate({ dmc_display: mode })}
          size="sm"
          testId="dmc-display"
        />
      ) : (
        <p className="text-type-small text-ink">{modes.find((m) => m.value === view.dmc_display)?.label}</p>
      )}
      {view.dmcs.length === 0 ? (
        <p className="mt-3 text-type-small text-muted">{t("No DMC has a ready package for this tour.")}</p>
      ) : (
        <ul className="mt-3 flex flex-col divide-y divide-line2 text-type-small" data-testid="dmc-list">
          {view.dmcs.map((d) => (
            <li key={d.supplier_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="flex min-w-0 flex-wrap items-center gap-2">
                <span className="font-medium text-ink">{d.name}</span>
                <span className="text-muted">{d.supplier_code}</span>
                {d.chosen && <Pill tone="accent" dot={false}>{t("Default")}</Pill>}
                {dmcShown(d, view.dmc_display) ? (
                  <Pill tone="success">{t("Shown to agencies")}</Pill>
                ) : (
                  <Pill tone="neutral">{t("Hidden from agencies")}</Pill>
                )}
              </span>
              {canWrite && !d.chosen && (
                <Button size="sm" variant="ghost" disabled={set.isPending} onClick={() => set.mutate({ dmc_display: view.dmc_display, supplier_id: d.supplier_id })}>
                  {t("Make default")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function DmcOverrides({ view, canWrite }: { view: TourDmcs; canWrite: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const agencies = useQuery({ queryKey: ["agency-pricing", "terms"], queryFn: () => agencyPricingApi.partnerTerms() });
  const names = new Map((agencies.data?.items ?? []).map((a) => [a.id, a.agency_name]));
  const [partner, setPartner] = useState("");
  const [mode, setMode] = useState<DmcDisplay>("one");
  const [dmc, setDmc] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["tour-dmcs", view.source_id] });
  const put = useMutation({
    mutationFn: () =>
      tourChoicesApi.setDmcOverride({ partner_id: partner, source_id: view.source_id, dmc_display: mode, supplier_id: mode === "one" && dmc ? dmc : null }),
    onSuccess: () => {
      toast.success(t("Agency override saved"));
      setPartner("");
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => tourChoicesApi.removeDmcOverride(id),
    onSuccess: () => {
      toast.success(t("Agency override removed"));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const modeText = (m: DmcDisplay, supplierName: string | null) =>
    m === "all" ? t("every DMC") : supplierName ? t("only {0}", supplierName) : t("the default DMC only");
  return (
    <div>
      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">{t("Agency overrides")}</p>
      {view.overrides.length === 0 ? (
        <p className="text-type-small text-muted">{t("No agency override: every agency sees the tour's choice.")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line2 text-type-small" data-testid="dmc-overrides">
          {view.overrides.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0">
                <span className="font-medium text-ink">{names.get(o.partner_id) ?? t("One agency")}</span>
                <span className="text-muted"> · {modeText(o.dmc_display, o.supplier_name)}</span>
              </span>
              {canWrite && (
                <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate(o.id)} ariaLabel={t("Remove this override")}>
                  <Trash2 size={14} />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && (
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <Field label={t("Agency")}>
            <Select
              value={partner}
              onChange={(e) => setPartner(e.target.value)}
              options={[{ value: "", label: t("Choose an agency") }, ...(agencies.data?.items ?? []).map((a) => ({ value: a.id, label: a.agency_name }))]}
            />
          </Field>
          <Field label={t("Sees")}>
            <Select
              value={mode}
              onChange={(e) => setMode(e.target.value as DmcDisplay)}
              options={[
                { value: "one", label: t("One DMC") },
                { value: "all", label: t("Every DMC") },
              ]}
            />
          </Field>
          {mode === "one" && (
            <Field label={t("DMC")}>
              <Select
                value={dmc}
                onChange={(e) => setDmc(e.target.value)}
                options={[{ value: "", label: t("The default DMC") }, ...view.dmcs.map((d) => ({ value: d.supplier_id, label: d.name }))]}
              />
            </Field>
          )}
          <Button size="sm" variant="primary" disabled={!partner || put.isPending} onClick={() => put.mutate()}>
            {t("Save override")}
          </Button>
        </div>
      )}
    </div>
  );
}
