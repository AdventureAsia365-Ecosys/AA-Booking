"use client";
// app/(staff)/pricing/policy/_parts/PolicyView.tsx — Pricing → Policy (AA-1091, bk-050, root ADR 0005b decision 15).
// Every pricing policy parameter with the value in force, its open change (draft or pending) and its scheduled change,
// one row each. The tech lead rule (S278): every business policy value is adjustable here, never fixed in code.
// "Change" opens a drawer (ChangeDrawer.tsx: new value, effective day, required reason, submit now or save a draft); a
// pending change waits in a band for a second person of the parameter's approver group (pricing lead, finance or
// the administrator), and a draft in the draft band (AA-1241 S310: Open -> Submit, Withdraw; the approver group discards
// another maker's draft). The buttons follow the API's per-version can_* answers; the API
// decides (403 own_row / approver_group, 409 effective_date_passed / open_version). "History" lists every version with
// who made, approved or rejected it. The other policy answers that already are staff data (margins, FX, cancellation
// fees, agency tiers, deposit terms) are linked under the table. Own language switch (English default, Vietnamese;
// messages.ts).
// AA-1096 (S279, bk-056): every Booking threshold and policy value is a parameter here (holds, the on-request desk,
// traveller ages, departures, operations reminders, agency invoice reminders, rounding, retention windows), grouped in
// sections; a parameter no code reads yet carries a "Not enforced yet" badge with what is missing. A second tab edits
// the B2B cancellation fee schedules (same maker-checker, CancellationFees.tsx).
// AA-1096 l23: every parameter explains itself (PolicyGuide.tsx): the short "what" under the label, an Explain toggle
// with the whole guide (EN / VI), the same guide at the top of the change drawer; a decimal takes a comma or a point.
// S280 (settings UI audit): one page-wide search (label in both languages, key, guide, help, approver; sections with
// no match hide; a full-width box up to 560 px with its own label and a match count, PolicySearch) instead of a
// search box per section; every scheduled change is listed in the order it takes effect;
// another maker's draft says who made it and since when, Change says why it is locked, and the approver group can
// discard that draft (with a reason); the "Not enforced yet" reason and every API error are in the page's language.

import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { History, Pencil, Search } from "lucide-react";
import { policyParamsApi, valueToText, SECTIONS, type ParamVersion, type PolicyParam, type VersionStatus } from "@/lib/api/policyParams";
import { matchesSearch, searchText } from "@/lib/policyEdit";
import {
  Button,
  DataTable,
  Drawer,
  Input,
  KpiTile,
  LinkButton,
  PageFrame,
  PendingBand,
  ProposeFormDrawer,
  Pill,
  Section,
  Tabs,
  useCan,
  useFormat,
  useT,
  useToast,
  useUrlFilters,
  type BookingTone,
  type ColumnDef,
} from "@/ui";
import { LIST_TABS } from "@/ui/booking/listTabs";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { CancellationFees } from "./CancellationFees";
import { ChangeDrawer } from "./ChangeDrawer";
import { M, type MessageKey } from "./messages";
import { ExplainToggle, GuideSummary } from "./PolicyGuide";
import { valueOn } from "@/lib/policyEdit";
import { approverLabel, errorText, labelOf, person, useNotEnforcedReason, useShow, type T } from "./policyUi";

const STATUS_TONE: Record<VersionStatus, BookingTone> = {
  draft: "neutral",
  pending: "warning",
  in_force: "success",
  scheduled: "info",
  superseded: "neutral",
  rejected: "danger",
  withdrawn: "neutral",
};

const RELATED: { key: MessageKey; href: string }[] = [
  { key: "relMargins", href: "/pricing/rules" },
  { key: "relFx", href: "/pricing/rules?tab=fx" },
  { key: "relCancellation", href: "/pricing/policy?tab=cancellation" },
  { key: "relTiers", href: "/pricing/agency-tiers" },
  { key: "relTerms", href: "/agency-billing?tab=settings" },
];

/** The value types that may be long: a list, a map, or a choice written as words. */
const WRAP_TYPES: ReadonlySet<PolicyParam["type"]> = new Set(["code", "month_days", "codes", "domains", "currency_map", "integers", "amount_map"]);

type StepKind = "approve" | "reject" | "submit" | "withdraw" | "discard";
type StepFn = (kind: StepKind, param: PolicyParam, version: ParamVersion, reason?: string) => Promise<unknown>;
type DraftOf = { param: PolicyParam; version: ParamVersion };

function HistoryDrawer({ param, onClose }: { param: PolicyParam; onClose: () => void }) {
  const t = useT(M);
  const show = useShow();
  return (
    <Drawer open onClose={onClose} title={t("historyTitle", labelOf(t, param))} width={520}>
      <ol className="flex flex-col gap-3" data-testid="policy-history">
        {param.history.map((v) => (
          <li key={v.id} className="rounded-lg border border-line px-3 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-ink">{t("version", v.version_no)}</span>
              <Pill tone={STATUS_TONE[v.status]}>{t(`status_${v.status}` as MessageKey) as string}</Pill>
              <span className="text-type-small text-body">{show(param, v.value)}</span>
              <span className="text-xs text-muted">{t("since", v.effective_from)}</span>
            </div>
            <p className="mt-1 break-words text-type-small text-body">{v.reason}</p>
            <p className="mt-1 text-xs text-muted">
              {t("histMadeBy", person(t, v.created_by))}
              {v.approved_by ? ` · ${t("histApprovedBy", person(t, v.approved_by))}` : ""}
              {v.rejected_by ? ` · ${t("histRejectedBy", person(t, v.rejected_by), v.reject_reason ?? "")}` : ""}
            </p>
          </li>
        ))}
      </ol>
    </Drawer>
  );
}

/** Why the pending or draft change of a row cannot be decided by this person (or who made the draft). */
function OpenNote({ p, open, t }: { p: PolicyParam; open: ParamVersion; t: T }) {
  const { formatDate } = useFormat();
  if (open.status === "draft" && !open.can_withdraw) {
    return <span className="text-xs text-muted">{t("draftBy", person(t, open.created_by), formatDate(open.created_at))}</span>;
  }
  if (open.status === "pending" && !open.can_approve && !open.can_withdraw) {
    return <span className="text-xs text-muted">{p.can_approve_group ? t("needsSecond") : t("needsGroup", approverLabel(t, p))}</span>;
  }
  return null;
}

/** The Change column: every scheduled change in the order it takes effect, then the open change and why it waits.
 *  AA-1241 (S310): no row carries a decision or withdraw button; a pending change is decided in `ParamPendingBand`
 *  and a draft is submitted, withdrawn or discarded in `ParamDraftBand`, both above the sections. */
function ChangeCell({ p }: { p: PolicyParam }) {
  const t = useT(M);
  const show = useShow();
  const open = p.open;
  if (!open && !p.scheduled.length) return <span className="text-type-small text-muted">—</span>;
  return (
    <span className="flex flex-col items-start gap-1.5" onClick={(e) => e.stopPropagation()}>
      {p.scheduled.map((s) => (
        <span key={s.id} className="break-words text-type-small text-body">
          {t("scheduledChange", show(p, s.value), s.effective_from)}
        </span>
      ))}
      {open && (
        <>
          <Pill tone={STATUS_TONE[open.status]}>{t(`status_${open.status}` as MessageKey) as string}</Pill>
          <span className="break-words text-type-small text-body">{t("openChange", show(p, open.value), open.effective_from)}</span>
          <span className="max-w-[320px] break-words text-xs text-muted">{open.reason}</span>
          <OpenNote p={p} open={open} t={t} />
        </>
      )}
    </span>
  );
}

function ParamCell({ p }: { p: PolicyParam }) {
  const t = useT(M);
  const reason = useNotEnforcedReason()(p);
  return (
    <span className="flex min-w-0 flex-col gap-0.5">
      <span className="font-medium text-ink">{labelOf(t, p)}</span>
      <GuideSummary param={p} />
      <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
        <code className="break-all">{p.key}</code>
        <span data-testid={`policy-enforced-${p.key}`}>
          <Pill tone={p.in_use ? "success" : "warning"} dot={false} title={reason ?? undefined}>
            {p.in_use ? t("inUse") : t("notEnforced")}
          </Pill>
        </span>
      </span>
      {!p.in_use && reason && <span className="max-w-[360px] break-words text-xs text-muted">{t("notEnforcedWhy", reason)}</span>}
      <ExplainToggle param={p} />
    </span>
  );
}

function ValueCell({ p }: { p: PolicyParam }) {
  const t = useT(M);
  const show = useShow();
  if (!p.current) return <span className="text-type-small text-danger">{t("noValue")}</span>;
  return (
    <span className="flex flex-col whitespace-nowrap" data-testid={`policy-value-${p.key}`}>
      {/* A list, a map or words wrap (a phone card is narrower than "AUD 5, EUR 5, GBP 5, SGD 5, USD 5"). */}
      <span className={`font-semibold text-ink ${WRAP_TYPES.has(p.type) ? "whitespace-normal break-words" : ""}`}>
        {show(p, p.current.value)}
      </span>
      <span className="text-xs text-muted">
        {t("version", p.current.version_no)} · {t("since", p.current.effective_from)}
      </span>
    </span>
  );
}

function ActionsCell({ p, canWrite, onChange, onHistory }: { p: PolicyParam; canWrite: boolean; onChange: () => void; onHistory: () => void }) {
  const t = useT(M);
  // Locked while a change is open (the API answers 409 open_version); the tooltip says why.
  const locked = p.open ? (t("lockedOpen", t(`status_${p.open.status}` as MessageKey) as string) as string) : undefined;
  return (
    <span className="flex flex-wrap items-center gap-3 text-type-small" onClick={(e) => e.stopPropagation()}>
      {canWrite && (
        <span title={locked} data-testid={`policy-change-${p.key}`}>
          <Button size="sm" variant="secondary" onClick={onChange} disabled={!!p.open} title={locked}>
            <Pencil size={13} /> {t("change")}
          </Button>
        </span>
      )}
      <LinkButton onClick={onHistory}>
        <History size={13} /> {t("history")}
      </LinkButton>
    </span>
  );
}

/** The words a page-wide search looks in for each parameter, in both languages. */
function useSearchIndex(items: PolicyParam[]): Map<string, string> {
  return useMemo(() => {
    const en = (k: MessageKey) => String(M.en[k]);
    const vi = (k: MessageKey) => String(M.vi[k]);
    const approver = { finance: "approverFinance", admin: "approverAdmin", pricing: "approverPricing" } as const;
    return new Map(
      items.map((p) => {
        const label = `label_${p.key}` as MessageKey;
        const extra = label in M.en ? [en(label), vi(label)] : [];
        const who = approver[p.approver] ?? "approverPricing";
        return [p.key, searchText(p, [...extra, en(who), vi(who), valueToText(p.current?.value, p.type)])];
      }),
    );
  }, [items]);
}

function useSteps(t: T, onDone: () => void) {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: ({ kind, id, reason }: { kind: StepKind; id: string; reason?: string; param: PolicyParam }) => {
      const call = {
        approve: () => policyParamsApi.approve(id),
        reject: () => policyParamsApi.reject(id, reason ?? ""),
        discard: () => policyParamsApi.discard(id, reason ?? ""),
        submit: () => policyParamsApi.submit(id),
        withdraw: () => policyParamsApi.withdraw(id),
      };
      return call[kind]();
    },
    onSuccess: (_, { kind }) => {
      qc.invalidateQueries({ queryKey: ["pricing", "policy"] });
      const done = { approve: "approved", reject: "rejected", discard: "discarded", submit: "submitted", withdraw: "withdrawn" } as const;
      toast.success(t(done[kind]) as string);
      onDone();
    },
    onError: (err, { kind, param }) => toast.error(errorText(t, err, { param, step: kind })),
  });
}

/** AA-1241 (S310): the drafts of every parameter in one band above the sections, the same band as a pending change:
 *  the maker opens their draft (the propose drawer, "Submit for approval") or withdraws it; the parameter's approver
 *  group discards another maker's draft with a reason (the band's Reject, worded as a discard). The API decides (403
 *  own_row / approver_group) and its refusal is a toast. */
function ParamDraftBand({ items, onStep, onOpen }: { items: PolicyParam[]; onStep: StepFn; onOpen: (d: DraftOf) => void }) {
  const t = useT(M);
  const show = useShow();
  const drafts = items.flatMap((p) => (p.open?.status === "draft" ? [{ param: p, version: p.open }] : []));
  if (!drafts.length) return null;
  const byVersion = new Map(drafts.map((x) => [x.version.id, x]));
  const step = (kind: StepKind, id: string, reason?: string) => {
    const x = byVersion.get(id);
    return x ? onStep(kind, x.param, x.version, reason) : undefined;
  };
  return (
    <div className="mb-4">
      <PendingBand
        testId="param-drafts"
        title={(n) => t("draftBandTitle", n)}
        objectLabel={t("colParam") as string}
        items={drafts.map(({ param, version }) => {
          const mine = version.can_withdraw || version.can_submit;
          return {
            id: version.id,
            title: `${labelOf(t, param)}: ${t("openChange", show(param, version.value), version.effective_from) as string}`,
            by: version.created_by ? person(t, version.created_by) : null,
            at: version.created_at,
            reason: version.reason,
            approver: mine ? (t("draftWaitsYou") as string) : (t("draftWaitsMaker", person(t, version.created_by)) as string),
            mine,
            canReject: !!version.can_discard,
            onOpen: version.can_submit ? () => onOpen({ param, version }) : undefined,
          };
        })}
        consequences={{ withdraw: t("draftWithdrawBody"), reject: t("discardBandBody") }}
        reasons={{ reject: { label: t("discardReason") as string, maxLength: REASON_MAX } }}
        onWithdraw={(i) => step("withdraw", i.id)}
        onReject={(i, why) => step("discard", i.id, why)}
      />
    </div>
  );
}

/** The maker's own draft in the Pricing propose drawer: the value on its day against the draft's, its reason, and
 *  "Submit for approval" (the draft goes to the parameter's approver group as it is). */
function SubmitDraftDrawer({ d, busy, onClose, onSubmit }: { d: DraftOf; busy: boolean; onClose: () => void; onSubmit: () => void }) {
  const t = useT(M);
  const show = useShow();
  const label = labelOf(t, d.param);
  const onDay = d.version.diff?.from ?? valueOn(d.param, d.version.effective_from)?.value;
  return (
    <ProposeFormDrawer
      testId="param-draft-drawer"
      onClose={onClose}
      title={t("submitDraftTitle", label) as string}
      objectLabel={t("colParam") as string}
      object={label}
      intro={d.version.reason ? t("submitDraftIntro", d.version.reason) : undefined}
      change={{
        before: { value: show(d.param, onDay) },
        after: { value: show(d.param, d.version.value), effective_from: d.version.effective_from },
        fieldLabels: { value: t("fieldValue") as string, effective_from: t("fieldEffective") as string },
      }}
      whoCanApprove={t("needsGroup", approverLabel(t, d.param))}
      busy={busy}
      onSubmit={onSubmit}
    />
  );
}

/** The pending changes of every parameter, waiting for the parameter's approver group: Approve, Reject (with a reason)
 *  and Withdraw (the maker) behind the kit confirm. The API decides (403 own_row / approver_group, 409
 *  effective_date_passed / open_version) and its refusal is a toast. */
function ParamPendingBand({ items, onStep }: {
  items: PolicyParam[];
  onStep: (kind: "approve" | "reject" | "withdraw", p: PolicyParam, version: ParamVersion, reason?: string) => Promise<unknown>;
}) {
  const t = useT(M);
  const show = useShow();
  const pending = items.flatMap((p) => (p.open?.status === "pending" ? [{ p, open: p.open }] : []));
  if (!pending.length) return null;
  const byVersion = new Map(pending.map((x) => [x.open.id, x]));
  const step = (kind: "approve" | "reject" | "withdraw", id: string, reason?: string) => {
    const x = byVersion.get(id);
    return x ? onStep(kind, x.p, x.open, reason) : undefined;
  };
  return (
    <div className="mb-4">
      <PendingBand
        testId="param-pending"
        objectLabel={t("colParam") as string}
        items={pending.map(({ p, open }) => {
          return {
            id: open.id,
            title: `${labelOf(t, p)}: ${t("openChange", show(p, open.value), open.effective_from) as string}`,
            by: open.created_by ? person(t, open.created_by) : null,
            at: open.submitted_at ?? open.created_at,
            reason: open.reason,
            approver: approverLabel(t, p),
            mine: open.can_withdraw,
            canApprove: open.can_approve,
            selfApprove: open.can_withdraw && open.can_approve,
          };
        })}
        reasons={{ reject: { maxLength: REASON_MAX } }}
        onApprove={(i) => step("approve", i.id)}
        onReject={(i, why) => step("reject", i.id, why)}
        onWithdraw={(i) => step("withdraw", i.id)}
      />
    </div>
  );
}

/** The page's one search over every section: a full-width box up to 560 px (URL `q`, written 300 ms after the last
 *  key, like the kit FilterBar) and, while searching, how many parameters match across all sections. */
function PolicySearch({ found }: { found: number | null }) {
  const t = useT(M);
  const { get, set } = useUrlFilters();
  const urlQ = get("q");
  const [q, setQ] = useState(urlQ);
  useEffect(() => {
    if (q === urlQ) return;
    const id = window.setTimeout(() => set("q", q.trim() || null), 300);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);
  return (
    <div className="flex flex-col gap-1.5" role="search" data-testid="policy-search">
      <div className="relative w-full max-w-[560px]">
        <Search size={14} aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted" />
        <Input
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label={t("searchLabel") as string}
          placeholder={t("searchPlaceholder") as string}
          style={{ width: "100%", paddingLeft: 30 }}
          data-testid="policy-search-input"
        />
      </div>
      {found !== null && (
        <span className="text-xs text-muted" aria-live="polite" data-testid="policy-search-count">
          {found ? t("searchResults", found, urlQ.trim()) : t("searchNone", urlQ.trim())}
        </span>
      )}
    </div>
  );
}

function ParamSections({ items, columns, loading, error, onRetry }: {
  items: PolicyParam[];
  columns: ColumnDef<PolicyParam, unknown>[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const t = useT(M);
  const { get } = useUrlFilters();
  const index = useSearchIndex(items);
  const q = get("q");
  const shown = items.filter((p) => matchesSearch(index.get(p.key) ?? "", q));
  const sections = SECTIONS.map((s) => ({ section: s, params: shown.filter((p) => p.section === s) })).filter((g) => g.params.length > 0);
  const search = items.length > 0 && <PolicySearch found={q.trim() ? shown.length : null} />;
  if (search && q.trim() && sections.length === 0) return search;
  if (loading || error || sections.length === 0) {
    return (
      <Section title={t("sectionParams")}>
        <DataTable<PolicyParam>
          tableId="pricing-policy"
          data={[]}
          columns={columns}
          getRowId={(p) => p.key}
          loading={loading}
          error={error}
          onRetry={onRetry}
          searchable={false}
          emptyTitle={t("emptyTitle")}
          emptyDescription={t("emptyHint")}
          tableMinWidth={960}
        />
      </Section>
    );
  }
  return (
    <>
      {search}
      {sections.map((g) => (
        <Section key={g.section} title={t(`section_${g.section}` as MessageKey) as string} description={t(`sectionHint_${g.section}` as MessageKey) as string}>
          <div data-testid={`policy-section-${g.section}`}>
            <DataTable<PolicyParam>
              tableId={`pricing-policy-${g.section}`}
              data={g.params}
              columns={columns}
              getRowId={(p) => p.key}
              searchable={false}
              emptyTitle={t("emptyTitle")}
              emptyDescription={t("emptyHint")}
              tableMinWidth={960}
            />
          </div>
        </Section>
      ))}
    </>
  );
}

function Kpis({ items, ready }: { items: PolicyParam[]; ready: boolean }) {
  const t = useT(M);
  const pending = items.filter((p) => p.open?.status === "pending").length;
  const scheduled = items.reduce((n, p) => n + p.scheduled.length, 0);
  const inUse = items.filter((p) => p.in_use).length;
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
      <KpiTile label={t("kpiParams")} value={ready ? items.length : undefined} />
      <KpiTile label={t("kpiPending")} value={ready ? pending : undefined} hint={pending ? t("kpiPendingHint") : undefined} hintTone="warning" />
      <KpiTile label={t("kpiScheduled")} value={ready ? scheduled : undefined} />
      <KpiTile label={t("kpiInUse")} value={ready ? inUse : undefined} />
    </div>
  );
}

function Related() {
  const t = useT(M);
  return (
    <Section title={t("sectionRelated")} description={t("relatedHint")}>
      <ul className="flex flex-col gap-2 text-type-small" data-testid="policy-related">
        {RELATED.map((r) => (
          <li key={r.key} className="flex flex-wrap items-center gap-2">
            <span className="text-body">{t(r.key) as string}</span>
            <Link href={r.href} className="font-semibold text-accent-deep hover:underline">
              {t("open")}
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Parameters() {
  const t = useT(M);
  const canWrite = useCan("pricing_policy.write");
  const [changing, setChanging] = useState<PolicyParam | null>(null);
  const [history, setHistory] = useState<PolicyParam | null>(null);
  const [submitting, setSubmitting] = useState<DraftOf | null>(null);
  const listing = useQuery({ queryKey: ["pricing", "policy"], queryFn: () => policyParamsApi.list() });
  const items = useMemo(() => listing.data?.items ?? [], [listing.data]);
  const step = useSteps(t, () => setSubmitting(null));
  const onStep: StepFn = (kind, param, version, reason) => step.mutateAsync({ kind, id: version.id, reason, param }).catch(() => undefined);
  const columns: ColumnDef<PolicyParam, unknown>[] = [
    { id: "param", header: t("colParam"), cell: ({ row }) => <ParamCell p={row.original} /> },
    { id: "value", header: t("colValue"), cell: ({ row }) => <ValueCell p={row.original} /> },
    { id: "change", header: t("colStatus"), cell: ({ row }) => <ChangeCell p={row.original} /> },
    {
      id: "approver",
      header: t("colApprover"),
      cell: ({ row }) => <span className="whitespace-nowrap text-type-small text-body">{approverLabel(t, row.original)}</span>,
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => (
        <ActionsCell p={row.original} canWrite={canWrite} onChange={() => setChanging(row.original)} onHistory={() => setHistory(row.original)} />
      ),
    },
  ];
  return (
    <>
      <Kpis items={items} ready={!!listing.data} />
      <ParamPendingBand items={items} onStep={onStep} />
      <ParamDraftBand items={items} onStep={onStep} onOpen={setSubmitting} />
      <ParamSections
        items={items}
        columns={columns}
        loading={listing.isLoading}
        error={listing.isError ? errorText(t, listing.error) : null}
        onRetry={() => listing.refetch()}
      />
      <Related />
      {changing && <ChangeDrawer param={changing} items={items} onClose={() => setChanging(null)} />}
      {history && <HistoryDrawer param={history} onClose={() => setHistory(null)} />}
      {submitting && (
        <SubmitDraftDrawer
          d={submitting}
          busy={step.isPending}
          onClose={() => setSubmitting(null)}
          onSubmit={() => void onStep("submit", submitting.param, submitting.version)}
        />
      )}
    </>
  );
}

function Policy() {
  const t = useT(M);
  const { get, set } = useUrlFilters();
  const tab = get("tab") === "cancellation" ? "cancellation" : "parameters";
  return (
    <PageFrame title={t("title")} description={t("description")}>
      <Tabs
        {...LIST_TABS}
        ariaLabel={t("tabsLabel") as string}
        tabs={[
          { key: "parameters", label: t("tabParameters") as string },
          { key: "cancellation", label: t("tabCancellation") as string },
        ]}
        active={tab}
        onChange={(key) => set("tab", key === "parameters" ? null : key)}
      />
      {tab === "cancellation" ? <CancellationFees /> : <Parameters />}
    </PageFrame>
  );
}

/** The page; its language is the staff shell's (AA-1128: the switch is in the top bar, ui/local/AdminShell.tsx). */
export function PolicyView() {
  return <Policy />;
}
