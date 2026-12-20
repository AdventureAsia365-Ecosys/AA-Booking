"use client";
// app/(staff)/today/_parts/TodayKpis.tsx
// AA-1318 (root ADR 0025 decision 1: at most four KPI tiles, under the list) — the numbers of the Today page, each a
// link to the list it counts, chosen by capability in this order and cut at four:
//   Profit, trips this month   profit.read        GET /booking/finance/profit/cases?from&to (travel month, limit 1)
//   In progress                trip_case.read     GET /booking/trip-cases/summary (discovery + building)
//   Proposals sent             trip_case.read     the same summary (proposals_awaiting)
//   Supplier answers pending   ops.read +         GET /booking/supplier-bookings/summary (AA-682 S1); opens the same
//                              supply.read        rows on /suppliers?bookings=requested (S309 UAT, lib/supplierAnswers.ts)
//   Inactive staff             staff.admin        GET /booking/staff?active=false (AA-1128 wording)
// The profit tile says when the margin leaves cases out: "Margin 45.5 % on 2 costed cases · 1 with no cost yet"
// (margin_costed_only, S300: a 54.7 % margin counted cases with no cost yet). Every tile keeps its hint line while it
// loads (KpiTile reserveHint), and the set of tiles depends only on the permissions, so nothing moves when the
// numbers arrive (CLS < 0.1).
// AA-1434: the choice (lib/todayKpis.ts kpiKeys) also needs the tile's page to open for the person (capabilities and
// the role's tabs), so a role sees only the tiles of its tabs.

import Link from "next/link";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { CircleDollarSign, Hammer, Hotel, Send, UserPlus } from "lucide-react";
import { api } from "@/lib/api/client";
import { financeApi, marginLabel } from "@/lib/api/finance";
import { supplierBookingsApi } from "@/lib/api/supplierBookings";
import { canSeePage } from "@/lib/rbac";
import { SUPPLIER_ANSWERS_HREF, SUPPLIER_ANSWERS_PERMS } from "@/lib/supplierAnswers";
import { kpiKeys, type KpiRule } from "@/lib/todayKpis";
import type { TripCaseStatus, TripCaseSummary } from "@/lib/api/types";
import { KpiTile, Money, periodWindow, useStaff } from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./TodayKpis.messages";

/** Worked on by staff, not yet sent to the customer (phase "Inquiry" after triage + "Proposal" building). */
const IN_PROGRESS: TripCaseStatus[] = ["discovery", "building"];

const casesHref = (statuses: readonly string[]) => `/cases?status=${encodeURIComponent(statuses.join(","))}`;

type KpiKey = "profit" | "in_progress" | "proposals" | "supplier_answers" | "inactive_staff";
/** Each tile, the permissions its number's read needs (all of them) and the page its link opens (AA-1434: the page must
 *  open for the person; lib/todayRoles.test.mjs reads this table). */
const ORDER: readonly KpiRule<KpiKey>[] = [
  { key: "profit", perms: ["profit.read"], page: "/finance" },
  { key: "in_progress", perms: ["trip_case.read"], page: "/cases" },
  { key: "proposals", perms: ["trip_case.read"], page: "/cases" },
  { key: "supplier_answers", perms: SUPPLIER_ANSWERS_PERMS, page: "/suppliers" },
  { key: "inactive_staff", perms: ["staff.admin"], page: "/staff" },
];

/** The KPI tiles the signed-in person sees, at most four (AA-1434: their pages open for her role and tabs). */
function useKpiKeys(): KpiKey[] {
  const { permissions, tabs } = useStaff();
  return kpiKeys(ORDER, permissions, (path) => canSeePage(permissions, path, tabs));
}

/** A KPI tile that opens its list. The link's name is the tile's visible text (label, number, hint); `label` says where
 *  it goes and is the title (the description a screen reader reads after the name, and the mouse tooltip). An
 *  aria-label there hid the number and the hint from the name (WCAG 2.5.3, axe label-content-name-mismatch). */
export function TileLink({ href, label, children }: { href: string; label: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      title={label}
      className="block min-w-0 rounded-lg outline-none [&>div]:h-full transition hover:-translate-y-px hover:shadow-kit-md focus-visible:ring-2 focus-visible:ring-accent-border"
    >
      {children}
    </Link>
  );
}

export function TodayKpis() {
  const keys = useKpiKeys();
  if (!keys.length) return null;
  return (
    <div className="aa-kpi-grid grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4" data-testid="today-kpis">
      {keys.includes("profit") && <ProfitTile />}
      {(keys.includes("in_progress") || keys.includes("proposals")) && <CaseTiles />}
      {keys.includes("supplier_answers") && <SupplierAnswersTile />}
      {keys.includes("inactive_staff") && <InactiveStaffTile />}
    </div>
  );
}

type Tr = Translator<typeof MSG.en>;
type Tone = "neutral" | "warning" | "danger";
type ProfitTotals = Awaited<ReturnType<typeof financeApi.profitCases>>["totals"];

/** The profit tile's hint: the costed-only margin and how many cases have no cost yet, else the plain margin. */
function profitHint(tr: Tr, t: ProfitTotals | undefined, failed: boolean): { hint?: string; tone: Tone } {
  if (failed) return { hint: tr("Could not load the profit"), tone: "danger" };
  if (!t) return { tone: "neutral" };
  const uncosted = t.uncosted ?? 0;
  if (uncosted <= 0) return { hint: tr("Margin {0}", marginLabel(t.margin)), tone: "neutral" };
  const margin = marginLabel(t.margin_costed_only ?? null);
  return { hint: tr("Margin {0} on {1} costed cases · {2} with no cost yet", margin, t.costed ?? 0, uncosted), tone: "warning" };
}

/** The profit of the trips travelling this month (the Costs & profit page's own read, shared by the owner's money
 *  tiles: one request for the page). */
export function useMonthProfit() {
  const span = periodWindow("this_month", new Date());
  return useQuery({
    queryKey: ["finance", "profit", "cases", "today", span],
    queryFn: () => financeApi.profitCases({ ...span, limit: 1 }),
    retry: retryUnlessClientError,
  });
}

export function ProfitTile() {
  const tr = useT(MSG);
  const q = useMonthProfit();
  const t = q.data?.totals;
  const { hint, tone } = profitHint(tr, t, q.isError);
  const value = t ? <Money amount={t.profit_usd} currency="USD" /> : q.isError ? null : undefined;
  return (
    <TileLink href="/finance?tab=profit&period=this_month" label={tr("Profit, trips this month: open the profit by case")}>
      <KpiTile
        testId="today-kpi-profit"
        label={tr("Profit, trips this month")}
        icon={<CircleDollarSign size={16} />}
        value={value}
        valueTone={t && Number(t.profit_usd) < 0 ? "danger" : undefined}
        hint={hint}
        hintTone={tone}
        reserveHint
      />
    </TileLink>
  );
}

function CaseTiles() {
  const tr = useT(MSG);
  const keys = useKpiKeys();
  const q = useQuery({ queryKey: ["trip-cases", "summary"], queryFn: api.tripCases.summary, retry: retryUnlessClientError });
  const s = q.data;
  const v = (n: (x: TripCaseSummary) => number) => (s ? n(s) : q.isError ? null : undefined);
  const inProgress = (x: TripCaseSummary) => IN_PROGRESS.reduce((t, k) => t + (x.by_status[k] ?? 0), 0);
  // Proposals sent is the third tile: it drops out when profit already took a place and four are shown.
  const both = keys.includes("proposals");
  return (
    <>
      <TileLink href={casesHref(IN_PROGRESS)} label={tr("In progress: open the cases being worked on")}>
        <KpiTile
          testId="today-kpi-in-progress"
          label={tr("In progress")}
          icon={<Hammer size={16} />}
          value={v(inProgress)}
          hint={q.isError ? tr("Could not load the trip cases") : tr("In discovery or building")}
          hintTone={q.isError ? "danger" : "neutral"}
        />
      </TileLink>
      {both && (
        <TileLink href={casesHref(["proposal_sent"])} label={tr("Proposals sent: open the cases waiting for the customer")}>
          <KpiTile
            testId="today-kpi-proposals"
            label={tr("Proposals sent")}
            icon={<Send size={16} />}
            value={v((x) => x.proposals_awaiting)}
            hint={tr("Waiting for the customer")}
            hintTone={s && s.proposals_awaiting > 0 ? "warning" : "neutral"}
          />
        </TileLink>
      )}
    </>
  );
}

type SupplierSummary = Awaited<ReturnType<typeof supplierBookingsApi.summary>>;

/** The supplier answers tile's hint: late answers first, then bookings still to request. */
function supplierHint(tr: Tr, d: SupplierSummary | undefined, failed: boolean): { hint?: string; tone: Tone } {
  if (failed) return { hint: tr("Could not load supplier bookings"), tone: "danger" };
  if (!d) return { tone: "neutral" };
  if (d.overdue > 0) return { hint: tr("{0} waiting more than {1} days", d.overdue, d.answer_days), tone: "danger" };
  if (d.pending > 0) return { hint: tr("{0} still to request", d.pending), tone: "warning" };
  return { hint: tr("Nothing late"), tone: "neutral" };
}

/** AA-682 S1: supplier bookings waiting for the supplier's answer (requested), the late ones (past the
 *  supplier_answer_days setting) and those not yet requested. S309 UAT: opens exactly the requested rows it counts
 *  (/suppliers?bookings=requested); it opened the cases in Confirmed / Supplier confirming, another unit. */
function SupplierAnswersTile() {
  const tr = useT(MSG);
  const q = useQuery({ queryKey: ["supplier-bookings", "summary"], queryFn: supplierBookingsApi.summary, retry: retryUnlessClientError });
  const d = q.data;
  const { hint, tone } = supplierHint(tr, d, q.isError);
  return (
    <TileLink href={SUPPLIER_ANSWERS_HREF} label={tr("Supplier answers pending: open the bookings waiting for a supplier's answer")}>
      <KpiTile
        testId="today-kpi-supplier-answers"
        label={tr("Supplier answers pending")}
        icon={<Hotel size={16} />}
        value={d ? d.requested : q.isError ? null : undefined}
        hint={hint}
        hintTone={tone}
        reserveHint
      />
    </TileLink>
  );
}

function InactiveStaffTile() {
  const tr = useT(MSG);
  const q = useQuery({ queryKey: ["staff", "list", { active: false }], queryFn: () => api.staff.list(false), retry: retryUnlessClientError });
  const n = q.data?.items.length;
  const hint = q.isError
    ? tr("Could not load staff")
    : n === undefined
      ? undefined
      : n > 0
        ? tr("Not active: never signed in or deactivated")
        : tr("Nobody waiting");
  return (
    <TileLink href="/staff" label={tr("Inactive staff: open staff")}>
      <KpiTile
        testId="today-kpi-inactive-staff"
        label={tr("Inactive staff")}
        icon={<UserPlus size={16} />}
        value={n ?? (q.isError ? null : undefined)}
        hint={hint}
        hintTone={n ? "warning" : q.isError ? "danger" : "neutral"}
        reserveHint
      />
    </TileLink>
  );
}
