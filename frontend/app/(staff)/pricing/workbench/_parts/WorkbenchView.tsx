"use client";
// app/(staff)/pricing/workbench/_parts/WorkbenchView.tsx — Pricing → Price setup (AA-1091 item 1). Every trip plan
// with its seven checks (hotels and services, supplier rates, exchange rate, pricing rule, price, sellable, departures)
// and its next step (GET /booking/catalog/price-workbench), filters by next step, missing check, price status, country
// and search (URL query). Each row opens the tour's hotels and services (ComponentsDrawer: suggestions from the CIS
// itinerary) or the page of its next step; staff who edit plans select rows for the bulk actions (make sellable or
// not, show the CIS reference as a provisional price, clear it, recompute). "Import workbook" is the bulk Excel import
// with its dry run (ImportDrawer). AA-1091 (bk-054): each tour also has its price Versions tab (VersionsDrawer: drafts,
// maker-checker approval with the diff). The page has its own language switch (English default, Vietnamese; messages.ts).
// AA-1258 (S300 audit J-05): the tour drawer lives in the URL, `?tour=<tour key>&tab=components|versions` (the older
// `?versions=<tour key>` still opens the Versions tab), so a reload or a shared link reopens the same tour and tab.
// AA-1260: Price readiness is folded in (/pricing/readiness redirects here): the step rail above the table filters it
// by next step (the counts of every plan), each row shows its can-operate check with the administrator's "Allow sale"
// (OperableCell.tsx, filter "Can operate") and the components without a rate under its rates check, and "Download
// CSV" is the readiness staff CSV of the filtered list. AA-1369: the eighth check "Inclusions priced" compares the CIS
// inclusions with the priced hotel nights and meals (a warning with its reasons; filter "What is missing").

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { AlertTriangle, Check, Download, FileUp, Minus, X } from "lucide-react";
import { READINESS_STATUSES, priceReadinessApi, type UnratedComponent } from "@/lib/api/priceReadiness";
import { OPERABLE_STATUSES } from "@/lib/api/operability";
import { priceVersionsApi } from "@/lib/api/priceVersions";
import {
  NEXT_STEPS,
  WORKBENCH_CHECKS,
  priceWorkbenchApi,
  type InclusionReason,
  type WorkbenchAction,
  type WorkbenchCheck,
  type Workbench,
  type WorkbenchItem,
} from "@/lib/api/priceWorkbench";
import {
  drawerFromQuery,
  drawerQuery,
  outOfCatalog,
  skippedReasons,
  stepHref,
  tourName,
  type DrawerTab,
} from "@/ui/booking/priceWorkbench";
import {
  Button,
  DataTable,
  DateText,
  FilterBar,
  KpiTile,
  LinkButton,
  Money,
  PageFrame,
  Pill,
  Pressable,
  Section,
  Tabs,
  useCan,
  useT,
  useToast,
  useUrlFilters,
  type ColumnDef,
} from "@/ui";
import { ComponentsDrawer } from "./ComponentsDrawer";
import { VersionsDrawer } from "./VersionsDrawer";
import { ImportDrawer } from "./ImportDrawer";
import { PackageGridButton } from "./PackageGridDrawer";
import { PackagePriceHost, PackagePriceLink } from "./PackagePriceDrawer";
import { QuickAddDmcButton } from "../../../suppliers/_parts/QuickAddDmcDrawer";
import { OPERABLE_META, OperableCell } from "./OperableCell";
import { useTx } from "@/ui/local/useTx";
import { M, type MessageKey } from "./messages";
import { ReviewSheet } from "./ReviewSheet";
import { R } from "./reviewSheet.messages";

const RECOMPUTE_MAX = 50;
const UNRATED_SHOWN = 3;
const STEP_TONE: Record<string, "success" | "warning" | "danger" | "info" | "neutral"> = {
  not_served: "neutral",
  done: "success",
  make_sellable: "info",
  recompute: "info",
  approve_rule: "danger",
  fix_inactive: "danger",
};

function Checks({ row }: { row: WorkbenchItem }) {
  const t = useT(M);
  const c = row.checks;
  const detail: Partial<Record<WorkbenchCheck, string>> = {
    rates: c.rates.total ? t("checkRates", c.rates.rated, c.rates.total) : undefined,
    fx: c.fx.missing.length ? c.fx.missing.join(", ") : undefined,
    departures: t("checkOptional"),
  };
  const ok = WORKBENCH_CHECKS.filter((name) => c[name].ok);
  const open = WORKBENCH_CHECKS.filter((name) => !c[name].ok);
  return (
    <span className="flex min-w-0 flex-col gap-0.5 text-xs" data-testid="workbench-checks">
      <span className="flex items-center gap-1 text-body">
        <Check size={13} className="text-success" aria-hidden="true" />
        {t("checksOk", ok.length, WORKBENCH_CHECKS.length)}
      </span>
      {open.map((name) => (
        <span key={name} className="flex min-w-0 items-start gap-1">
          <CheckIcon name={name} />
          <span className={`min-w-0 break-words ${name === "departures" ? "text-muted" : "text-ink"}`}>
            {t(`check_${name}` as MessageKey) as string}
            {detail[name] ? ` · ${detail[name]}` : ""}
          </span>
        </span>
      ))}
      {!c.rates.ok && <Unrated items={row.components_without_rate} />}
      {!c.inclusions.ok && <InclusionReasons items={c.inclusions.reasons} />}
    </span>
  );
}

/** The mark of an open check: departures are optional (a dash), the inclusions check is a warning (AA-1369), the
 *  others block (a cross). */
function CheckIcon({ name }: { name: WorkbenchCheck }) {
  if (name === "departures") return <Minus size={13} className="mt-px shrink-0 text-muted" aria-hidden="true" />;
  if (name === "inclusions") return <AlertTriangle size={13} className="mt-px shrink-0 text-warning" aria-hidden="true" />;
  return <X size={13} className="mt-px shrink-0 text-danger" aria-hidden="true" />;
}

/** AA-1369: why the CIS inclusions and the priced nights and meals disagree ("Inclusions not priced: CIS lists
 *  dinner, nothing prices it" and the reverse), worded from each reason's code and item. */
function InclusionReasons({ items }: { items: InclusionReason[] }) {
  const t = useT(M);
  if (!items.length) return null;
  const text = (r: InclusionReason) =>
    t(`incl_${r.code}` as MessageKey, t(`inclItem_${r.item}` as MessageKey) as string) as string;
  return (
    <span className="flex min-w-0 flex-col pl-[17px] text-muted" data-testid="workbench-inclusions">
      {items.slice(0, UNRATED_SHOWN).map((r) => (
        <span key={`${r.code}-${r.item}`} className="break-words" title={r.reason}>
          {text(r)}
        </span>
      ))}
      {items.length > UNRATED_SHOWN && <span>{t("unratedMore", items.length - UNRATED_SHOWN)}</span>}
    </span>
  );
}

/** AA-1260 (from Price readiness): the components without a published rate, by day, with their supplier. */
function Unrated({ items }: { items: UnratedComponent[] }) {
  const t = useT(M);
  if (!items.length) return null;
  const name = (c: UnratedComponent) =>
    `${c.room_type ? `${c.code ?? "?"} ${c.room_type}` : (c.code ?? "?")}${c.supplier_code ? ` (${c.supplier_code})` : ""}`;
  return (
    <span className="flex min-w-0 flex-col pl-[17px] text-muted" data-testid="workbench-unrated">
      {items.slice(0, UNRATED_SHOWN).map((c) => (
        <span key={`${c.day_no}-${c.code}-${c.room_type}`} className="break-words">
          {t("unratedDay", c.day_no, name(c))}
        </span>
      ))}
      {items.length > UNRATED_SHOWN && <span>{t("unratedMore", items.length - UNRATED_SHOWN)}</span>}
    </span>
  );
}

/** AA-1260: the next steps as a rail over the table, each with its count of every plan; a step filters the table
 *  (`?next_step=`, the same key the My work tiles link with). A step no plan waits at is left out (unless it is the
 *  one selected), and the rail wraps instead of scrolling sideways, so every step with tours is in view. */
const RAIL_STYLE = { flexWrap: "wrap", rowGap: 4 } as const;

function StepRail({ summary, active, onPick }: { summary: Workbench["summary"] | undefined; active: string; onPick: (step: string | null) => void }) {
  const t = useT(M);
  const steps = NEXT_STEPS.filter((s) => !summary || summary.by_next_step[s] > 0 || active === s);
  return (
    <Tabs
      variant="underline"
      gap={20}
      style={RAIL_STYLE}
      ariaLabel={t("railLabel")}
      testId="step-rail"
      tabs={[
        { key: "all", label: t("railAll"), count: summary?.total },
        ...steps.map((s) => ({ key: s, label: t(`step_${s}` as MessageKey) as string, count: summary?.by_next_step[s] })),
      ]}
      active={active || "all"}
      onChange={(k) => onPick(k === "all" ? null : k)}
    />
  );
}

function Price({ row }: { row: WorkbenchItem }) {
  const t = useT(M);
  if (row.from_price) {
    return (
      <span className="flex flex-col whitespace-nowrap">
        <Money amount={row.from_price.amount} currency={row.from_price.currency} strong />
        <span className="text-xs text-muted">{t("rrp2")}</span>
      </span>
    );
  }
  if (row.provisional) {
    return (
      <span className="flex flex-col gap-0.5" data-testid="provisional-price">
        <Money amount={row.provisional.amount} currency={row.provisional.currency} />
        {/* AA-1128: the pill keeps one short word (it never wraps); the reason is a line that wraps, so the longer
            Vietnamese text does not push a phone card sideways. */}
        <Pill tone="warning">{t("provisional")}</Pill>
        <span className="break-words text-xs text-muted">{t("noSupplierPrice")}</span>
      </span>
    );
  }
  return (
    <span className="flex flex-col gap-0.5 text-[13px] text-muted">
      {t("noPrice")}
      {row.reference && (
        <span className="break-words text-xs">
          {t("reference", row.reference.amount ? `${row.reference.amount} ${row.reference.currency}` : (row.reference.raw ?? ""))}
        </span>
      )}
    </span>
  );
}

function Tour({ row }: { row: WorkbenchItem }) {
  const t = useT(M);
  const out = outOfCatalog(row);
  const facts = [row.country, row.duration_days ? t("days", row.duration_days) : null, row.sellable ? t("sellable") : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <span className="flex min-w-0 flex-col">
      <span className="break-words font-medium text-ink">{tourName(row, t("unnamedTour"))}</span>
      {facts && <span className="text-xs text-muted">{facts}</span>}
      {out && <span className="text-xs text-muted">{t(`out_${out}` as MessageKey) as string}</span>}
    </span>
  );
}

/** AA-1394: `served=true` (the business owner's Today "served" numbers) keeps the tours served to agencies. */
function ServedFilterNote({ served, onShowAll }: { served: string | null; onShowAll: () => void }) {
  const t = useT(M);
  if (served !== "true") return null;
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel px-4 py-2 text-type-small text-body" role="status" data-testid="workbench-served-filter">
      <span>{t("servedOnly")}</span>
      <Button size="sm" variant="ghost" onClick={onShowAll}>
        {t("servedShowAll")}
      </Button>
    </div>
  );
}

function Workbench() {
  const t = useT(M);
  const toast = useToast();
  const qc = useQueryClient();
  const { get, setMany } = useUrlFilters();
  const canEdit = useCan("trip_plan.write");
  const filters = {
    status: get("status"),
    country: get("country"),
    q: get("q"),
    missing: get("missing"),
    next_step: get("next_step"),
    operable: get("operable"),
    // AA-1394: `served=true` (the business owner's Today "served" numbers) keeps the tours served to agencies.
    served: get("served"),
  };
  const [importing, setImporting] = useState(false);
  // AA-1091: the tour drawer, on its Hotels & services tab or its price Versions tab. AA-1258: read from the URL; the
  // list page (`page`) is kept when the drawer opens or closes.
  const drawer = drawerFromQuery(get);
  const keepPage = { page: get("page") || null };
  const openTour = (tourKey: string, tab: DrawerTab) => setMany({ ...drawerQuery({ tourKey, tab }), ...keepPage });
  const closeTour = () => setMany({ ...drawerQuery(null), ...keepPage });
  const [downloading, setDownloading] = useState(false);
  const [packageTour, setPackageTour] = useState<string | null>(null); // AA-1381: the one-tour DMC package price drawer
  const tx = useTx();

  const report = useQuery({
    queryKey: ["price-workbench", filters.status, filters.country, filters.q, filters.missing, filters.next_step, filters.operable, filters.served],
    queryFn: () => priceWorkbenchApi.get(filters),
    placeholderData: (previous) => previous,
  });
  const data = report.data;
  const summary = data?.summary;
  const items = useMemo(() => data?.items ?? [], [data]);

  const act = useMutation({
    mutationFn: ({ action, keys }: { action: WorkbenchAction; keys: string[] }) => priceWorkbenchApi.action(action, keys),
    onSuccess: (out) => {
      const reasons = skippedReasons(out.results)
        .map(([r, n]) => `${t(`reason_${r}` as MessageKey) as string} (${n})`)
        .join(", ");
      toast.success(`${t("actDone", out.done, out.unchanged, out.skipped)}${reasons ? `: ${reasons}` : ""}`);
      qc.invalidateQueries({ queryKey: ["price-workbench"] });
      qc.invalidateQueries({ queryKey: ["price-readiness"] });
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : t("actFailed")),
  });

  // AA-1260: the workbook (xlsx) and the readiness staff CSV of the filtered list.
  async function download(get: () => Promise<{ blob: Blob; filename: string }>, failed: string) {
    setDownloading(true);
    try {
      saveFile(await get());
    } catch (err) {
      toast.error(err instanceof Error ? err.message : failed);
    } finally {
      setDownloading(false);
    }
  }

  const columns: ColumnDef<WorkbenchItem, unknown>[] = [
    { id: "tour", header: t("colTour"), accessorFn: (r) => r.title ?? r.tour_key, cell: ({ row }) => <Tour row={row.original} /> },
    {
      id: "checks",
      header: t("colChecks"),
      enableSorting: false,
      accessorFn: (r) => r.missing.length,
      cell: ({ row }) => <Checks row={row.original} />,
    },
    {
      id: "operable",
      header: t("colOperable"),
      accessorFn: (r) => r.operable?.status ?? "",
      cell: ({ row }) => <OperableCell tourKey={row.original.tour_key} operable={row.original.operable} onChanged={() => report.refetch()} />,
    },
    {
      id: "price",
      header: t("colPrice"),
      accessorFn: (r) => Number(r.from_price?.amount ?? r.provisional?.amount ?? -1),
      cell: ({ row }) => <Price row={row.original} />,
    },
    {
      id: "next",
      header: t("colNext"),
      accessorFn: (r) => NEXT_STEPS.indexOf(r.next_step),
      cell: ({ row }) => {
        const r = row.original;
        const opensDrawer = r.next_step === "add_components" || r.next_step === "fix_inactive";
        // AA-1128: a tour out of the catalog has no component suggestions and no trip plan page (both read CIS).
        const served = r.next_step !== "not_served";
        const href = stepHref(r.next_step, r.tour_key);
        return (
          <span className="flex flex-col items-start gap-1">
            <Pill tone={STEP_TONE[r.next_step] ?? "warning"}>{t(`step_${r.next_step}` as MessageKey) as string}</Pill>
            <span className="flex flex-wrap gap-x-3 gap-y-2 text-[13px]">
              {served && (
                <LinkButton
                  onClick={(e) => {
                    e.stopPropagation();
                    openTour(r.tour_key, "components");
                  }}
                >
                  {t("openComponents")}
                </LinkButton>
              )}
              <LinkButton
                onClick={(e) => {
                  e.stopPropagation();
                  openTour(r.tour_key, "versions");
                }}
              >
                {t("openVersions")}
              </LinkButton>
              <PackagePriceLink tourKey={r.tour_key} onOpen={setPackageTour} />
              {!opensDrawer && href && (
                <Link
                  href={href}
                  onClick={(e) => e.stopPropagation()}
                  className="font-semibold text-accent-deep hover:underline"
                >
                  {t("openPlan")}
                </Link>
              )}
            </span>
          </span>
        );
      },
    },
  ];

  const filtered = Object.values(filters).some(Boolean);
  return (
    <PageFrame
      title={t("title")}
      description={t("description")}
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={() => download(() => priceReadinessApi.csv(filters), t("csvFailed"))}
            disabled={downloading || !items.length}
          >
            <Download size={13} /> {t("downloadCsv")}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => download(() => priceWorkbenchApi.template(filters), t("actFailed"))}
            disabled={downloading || !items.length}
          >
            <Download size={13} /> {t("downloadWorkbook")}
          </Button>
          <QuickAddDmcButton size="sm" onAdded={() => undefined} />
          <PackageGridButton />
          {canEdit && (
            <Button variant="primary" size="sm" onClick={() => setImporting(true)}>
              <FileUp size={13} /> {t("importWorkbook")}
            </Button>
          )}
        </div>
      }
    >
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <KpiTile label={t("kpiPlans")} value={summary?.total} />
        <KpiTile
          label={t("kpiReady")}
          value={summary?.by_next_step.done}
          hintTone="success"
          hint={summary ? t("kpiReadyHint", summary.by_status.priced + summary.by_status.hand_priced) : undefined}
        />
        {/* The rail's "Add hotels & services" count: plans whose next step is components (not every plan missing the
            check, which also holds tours no longer served and hand-priced tours). */}
        <KpiTile label={t("kpiComponents")} value={summary?.by_next_step.add_components} />
        <KpiTile label={t("kpiRates")} value={summary?.by_next_step.load_rates} hintTone="warning" />
        <KpiTile label={t("kpiProvisional")} value={summary?.provisional} hint={t("kpiProvisionalHint")} />
      </div>
      <PendingVersions onOpen={(tourKey) => openTour(tourKey, "versions")} titleOf={(key) => tourTitle(key, items)} />
      {data && data.rules.length === 0 && (
        <div className="rounded-lg border border-danger-border bg-danger-soft px-4 py-3 text-[13px] text-body" role="status">
          {t("noRule")}{" "}
          <Link href="/pricing/rules" className="font-semibold text-accent-deep hover:underline">
            {t("openRules")}
          </Link>
        </div>
      )}
      {!!data?.degraded.length && (
        <div className="rounded-lg border border-accent-border bg-accent-tint px-4 py-3 text-[13px] text-body" role="status">
          {t("degraded")}
        </div>
      )}
      <StepRail summary={summary} active={filters.next_step} onPick={(step) => setMany({ next_step: step })} />
      <ServedFilterNote served={filters.served} onShowAll={() => setMany({ served: null })} />
      <Section>
        <DataTable<WorkbenchItem>
          filters={
            <FilterBar
              extraKeys={["next_step", "served"]}
              search={{ placeholder: t("search") }}
              selects={[
                {
                  key: "missing",
                  label: t("filterMissing"),
                  allLabel: t("filterMissingAll"),
                  options: WORKBENCH_CHECKS.map((c) => ({
                    value: c,
                    label: summary
                      ? `${t(`check_${c}` as MessageKey) as string} (${summary.by_missing[c]})`
                      : (t(`check_${c}` as MessageKey) as string),
                  })),
                  width: 200,
                },
                {
                  key: "status",
                  label: t("filterStatus"),
                  allLabel: t("filterStatusAll"),
                  options: READINESS_STATUSES.map((s) => ({ value: s, label: t(`status_${s}` as MessageKey) as string })),
                  width: 190,
                },
                {
                  key: "operable",
                  label: t("filterOperable"),
                  allLabel: t("filterOperableAll"),
                  options: OPERABLE_STATUSES.map((s) => ({
                    value: s,
                    label: summary ? `${tx(OPERABLE_META[s].label)} (${summary.by_operable[s]})` : tx(OPERABLE_META[s].label),
                  })),
                  width: 170,
                },
                {
                  key: "country",
                  label: t("filterCountry"),
                  allLabel: t("filterCountryAll"),
                  options: (summary?.by_country ?? []).map((c) => ({ value: c.country, label: `${c.country} (${c.total})` })),
                  width: 170,
                },
              ]}
            />
          }
          searchable={false}
          tableId="price-workbench"
          data={items}
          columns={columns}
          getRowId={(r) => r.tour_key}
          loading={report.isLoading}
          error={report.isError ? (report.error as Error).message : null}
          onRetry={() => report.refetch()}
          onRowClick={(r) => openTour(r.tour_key, r.next_step === "not_served" ? "versions" : "components")}
          enableSelection={canEdit}
          bulkActions={({ selectedRows, clearSelection }) => {
            const keys = selectedRows.map((r) => r.tour_key);
            const run = (action: WorkbenchAction) =>
              act.mutate({ action, keys }, { onSuccess: () => clearSelection() });
            return (
              <div className="flex flex-wrap items-center gap-2" data-testid="workbench-bulk">
                <span className="text-[13px] text-muted">{t("selected", keys.length)}</span>
                <Button size="sm" variant="primary" disabled={act.isPending} onClick={() => run("make_sellable")}>
                  {t("actMakeSellable")}
                </Button>
                <Button size="sm" variant="secondary" disabled={act.isPending} onClick={() => run("make_not_sellable")}>
                  {t("actMakeNotSellable")}
                </Button>
                <Button size="sm" variant="secondary" disabled={act.isPending} onClick={() => run("apply_provisional")}>
                  {t("actApplyProvisional")}
                </Button>
                <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => run("clear_provisional")}>
                  {t("actClearProvisional")}
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={act.isPending || keys.length > RECOMPUTE_MAX}
                  title={keys.length > RECOMPUTE_MAX ? t("recomputeLimit") : undefined}
                  onClick={() => run("recompute")}
                >
                  {t("actRecompute")}
                </Button>
              </div>
            );
          }}
          emptyTitle={t("emptyTitle")}
          emptyDescription={filtered ? t("emptyHint") : t("emptyAll")}
          tableMinWidth={980}
        />
      </Section>
      {importing && <ImportDrawer filters={filters} onClose={() => setImporting(false)} />}
      {drawer && drawer.tab === "components" && (
        <ComponentsDrawer
          key={drawer.tourKey}
          sourceId={drawer.tourKey}
          title={tourTitle(drawer.tourKey, items)}
          onClose={closeTour}
          onVersions={() => openTour(drawer.tourKey, "versions")}
        />
      )}
      {drawer && drawer.tab === "versions" && (
        <VersionsDrawer
          key={`${drawer.tourKey}:${drawer.version ?? ""}`}
          sourceId={drawer.tourKey}
          title={tourTitle(drawer.tourKey, items)}
          version={drawer.version}
          onClose={closeTour}
          onTab={(tab) => openTour(drawer.tourKey, tab)}
        />
      )}
      <PackagePriceHost tourKey={packageTour} titleOf={(key) => tourTitle(key, items)} onClose={() => setPackageTour(null)} />
    </PageFrame>
  );
}

/** S299: the tour drawer's title. AA-1258: the drawer is opened from the URL, which holds the key only: take the tour's
 * name from the workbench rows the page already holds (the key when the row is not listed). */
function tourTitle(tourKey: string, items: readonly { tour_key: string; title: string | null }[]): string | null {
  return items.find((i) => i.tour_key === tourKey)?.title ?? null;
}

/** AA-1190: `?pending_versions=me` (the My work tile "Price versions to approve"): the pending versions the viewer may
 *  approve (GET /booking/catalog/price-versions?status=pending&approvable=me, the tile's own count), oldest first; a
 *  row opens that tour's Versions tab, where the diff is approved. AA-1394: `=all` (the preview of the business owner's
 *  Today) lists every pending version, the viewer's own included; a row names the tour by its title, never its key. */
function PendingVersions({ onOpen, titleOf }: { onOpen: (tourKey: string) => void; titleOf: (tourKey: string) => string | null }) {
  const { get, set } = useUrlFilters();
  const scope = get("pending_versions");
  if (scope !== "me" && scope !== "all") return null;
  return <PendingVersionsList key={scope} all={scope === "all"} titleOf={titleOf} onOpen={onOpen} onClose={() => set("pending_versions", null)} />;
}

function PendingVersionsList({
  all,
  titleOf,
  onOpen,
  onClose,
}: {
  all: boolean;
  titleOf: (tourKey: string) => string | null;
  onOpen: (tourKey: string) => void;
  onClose: () => void;
}) {
  const t = useT(M);
  const tr = useT(R);
  const q = useQuery({ queryKey: ["price-versions", "pending", all ? "all" : "me"], queryFn: () => priceVersionsApi.pending(all ? undefined : "me") });
  const items = q.data?.items ?? [];
  const canApprove = useCan("price_version.approve"); // AA-1400: the review sheet (approve clean ones in one action)
  const [sheet, setSheet] = useState(false);
  return (
    <Section
      testId="pending-versions"
      title={all ? t("pendingAllTitle", q.data ? items.length : "…") : q.data ? t("pendingTitle", items.length) : t("pendingTitleLoading")}
      description={t(all ? "pendingAllDescription" : "pendingDescription")}
      actions={
        <span className="flex flex-wrap gap-2">
          {canApprove && <Button size="sm" variant="secondary" onClick={() => setSheet(true)} testId="review-sheet-open">{tr("open")}</Button>}
          <Button size="sm" variant="ghost" onClick={onClose} testId="pending-versions-close">
            {t("pendingClose")}
          </Button>
        </span>
      }
      padded={false}
    >
      {q.isError ? (
        <p className="px-5 py-4 text-[13px] text-danger">{(q.error as Error).message}</p>
      ) : !q.data ? (
        <p className="px-5 py-4 text-[13px] text-muted">{t("pendingLoading")}</p>
      ) : items.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted">{t("pendingEmpty")}</p>
      ) : (
        <ul>
          {items.map((v) => (
            <li key={v.id} className="border-b border-line2 last:border-b-0">
              <Pressable onClick={() => onOpen(v.source_id)} testId={`pending-version-${v.id}`}>
                <span className="flex w-full flex-wrap items-center justify-between gap-2 px-5 py-3 text-left hover:bg-bg">
                  <span className="flex min-w-0 flex-col gap-0.5">
                    <span className="break-words text-[13px] font-semibold text-ink">
                      {tourName({ title: titleOf(v.source_id), tour_key: v.source_id }, t("unnamedTour"))} · v{v.version_no} · {v.label}
                    </span>
                    <span className="text-xs text-muted">{t("pendingBy", v.created_by?.name ?? v.created_by?.id ?? "")}</span>
                  </span>
                  {v.submitted_at ? <DateText value={v.submitted_at} relative className="text-xs text-muted" /> : null}
                </span>
              </Pressable>
            </li>
          ))}
        </ul>
      )}
      {sheet && <ReviewSheet onClose={() => setSheet(false)} onOpen={(key) => { setSheet(false); onOpen(key); }} />}
    </Section>
  );
}

/** The page; its language is the staff shell's (AA-1128: the switch is in the top bar, ui/local/AdminShell.tsx). */
export function WorkbenchView() {
  return <Workbench />;
}

/** Hand a downloaded file to the browser. */
function saveFile({ blob, filename }: { blob: Blob; filename: string }) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
