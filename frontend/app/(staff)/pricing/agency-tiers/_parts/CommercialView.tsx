"use client";
// app/(staff)/pricing/agency-tiers/_parts/CommercialView.tsx — Pricing → Agency tiers → Commercial (AA-1189 D2, bk-079;
// root ADR 0019 b15 as amended S299). One agency's commercial terms in one place: its tier and discount today, its
// contract rate cards, its ASSORTMENT (which AA tours it sees and sells: every tour by default; allow or deny a country or
// one tour; an allow-list mode) with maker-checker, and a preview of what the agency will see (offered N of M catalog
// tours, the tours left out and why, the tariff rows it gets). A rule starts Pending and changes nothing until another
// staff member approves it (the API refuses the maker: 403 own_row; the business owner may approve her own, flagged, while
// the D4 switches allow it). The same rules filter the agency's Content studio (CIS reads them) and its CRM.
// Opened as ?partner=<Booking partner id> (Agencies tab) or ?tenant=<CIS tenant id> (CIS Tenant 360 link). An id that
// matches no B2B partner opens the not-found state (S300 audit): no panel and no write button.

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Plus, SearchX } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import {
  agencyPricingApi,
  type AssortmentEffect,
  type AssortmentPreview,
  type AssortmentRule,
  type AssortmentScope,
  type AssortmentStatus,
  type PartnerTerms,
} from "@/lib/api/agencyPricing";
import { pct } from "@/lib/proposalDraft";
import {
  Button,
  ConfirmDialog,
  DataTable,
  EmptyState,
  ProposeFormDrawer,
  Input,
  PageFrame,
  Pill,
  Section,
  Select,
  Skeleton,
  useCan,
  useToast,
  useUrlFilters,
  type BookingTone,
  type ColumnDef,
} from "@/ui";
import { FormField, errorFor, inputCls } from "../../../_parts/FormField";
import { QueryError } from "@/app/(staff)/cases/_parts/QueryError";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./CommercialView.messages";

const STATUS_TONE: Record<AssortmentStatus, BookingTone> = { pending: "warning", in_force: "success", superseded: "neutral" };
const STATUS_LABEL: Record<AssortmentStatus, string> = { pending: "Pending", in_force: "In force", superseded: "Superseded" };
const REASON_LABEL: Record<string, string> = {
  tour_denied: "Tour denied",
  country_denied: "Country denied",
  not_in_allow_list: "Not in the allow list",
  country_unknown: "Country unknown",
};
const LINK = "font-semibold text-accent-deep hover:underline";

type RuleWords = Pick<AssortmentRule, "scope" | "effect" | "country_code" | "source_id">;

/** What one rule does, in words (the UI language). */
function useRuleText(): (rule: RuleWords) => string {
  const tr = useT(MSG);
  return (rule) => {
    if (rule.scope === "mode") return rule.effect === "allow_list" ? tr("Only allowed countries and tours") : tr("Every tour unless denied");
    const target = rule.scope === "country" ? tr("Country {0}", rule.country_code ?? "") : tr("Tour {0}", rule.source_id ?? "");
    if (rule.effect === "inherit") return tr("{0}: rule removed", target);
    return rule.effect === "allow" ? tr("{0}: allowed", target) : tr("{0}: denied", target);
  };
}

function useApproveErrorText(): (err: unknown) => string {
  const tr = useT(MSG);
  return (err) => {
    const code = err instanceof ApiError ? err.code : null;
    if (code === "own_row") return tr("You created this rule. A second person has to approve it (maker-checker).");
    if (code === "superseded") return tr("A newer approved rule decides this country or tour. Enter a new rule instead.");
    if (code === "already_approved") return tr("Someone approved this rule already. The list is refreshed.");
    return err instanceof Error ? err.message : tr("Could not approve the rule.");
  };
}

function Tile({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-line px-4 py-3">
      <div className="text-xs text-muted">{label}</div>
      <div className="font-medium text-ink">{children}</div>
    </div>
  );
}

/** Which agency the page is about: ?partner=<id>, else ?tenant=<CIS tenant id> (the Tenant 360 link). The panel shows
 * only once the partner list has loaded and one partner matches; an id that matches none is "unknown" (not found). */
type PartnerLookup =
  | { state: "none" }
  | { state: "loading" }
  | { state: "error"; error: unknown; retry: () => void }
  | { state: "unknown" }
  | { state: "found"; partner: PartnerTerms };

function usePartner(): PartnerLookup {
  const { get } = useUrlFilters();
  const byId = get("partner");
  const byTenant = get("tenant");
  const asked = Boolean(byId || byTenant);
  const terms = useQuery({ queryKey: ["agency-pricing", "terms"], queryFn: () => agencyPricingApi.partnerTerms(), enabled: asked });
  const partner = useMemo(
    () => terms.data?.items.find((p) => (byId ? p.id === byId : p.tenant_id === byTenant)) ?? null,
    [terms.data, byId, byTenant],
  );
  if (!asked) return { state: "none" };
  if (terms.isError) return { state: "error", error: terms.error, retry: () => void terms.refetch() };
  if (!terms.data) return { state: "loading" };
  return partner ? { state: "found", partner } : { state: "unknown" };
}

/** AA-1189 (S300): the standard Booking "not found" state of a detail page (like an unknown supplier or trip case):
 * no panel, no write button, a way back to the agency list. */
function AgencyNotFound() {
  const tr = useT(MSG);
  return (
    <PageFrame width="full">
      <div data-testid="commercial-not-found">
        <EmptyState
          icon={<SearchX size={30} />}
          title={tr("Agency not found")}
          description={tr("The link may be wrong, or this agency is not a B2B partner in Booking.")}
          action={
            <Link href="/pricing/agency-tiers?tab=agencies" className={`text-[13px] ${LINK}`}>
              {tr("Back to agencies")}
            </Link>
          }
        />
      </div>
    </PageFrame>
  );
}

function PickAnAgency() {
  const tr = useT(MSG);
  return (
    <PageFrame title={tr("Commercial terms")}>
      <EmptyState
        title={tr("Pick an agency")}
        description={tr("Open the Commercial panel from the Agencies tab of Agency tiers.")}
        action={
          <Link href="/pricing/agency-tiers?tab=agencies" className={`text-[13px] ${LINK}`}>
            {tr("Go to Agencies")}
          </Link>
        }
      />
    </PageFrame>
  );
}

function CommercialLoading() {
  const tr = useT(MSG);
  return (
    <PageFrame title={tr("Commercial terms")}>
      <div className="flex flex-col gap-3" aria-busy="true" data-testid="commercial-loading">
        <Skeleton w="40%" h={18} />
        <Skeleton h={72} />
        <Skeleton h={160} />
      </div>
    </PageFrame>
  );
}

export function CommercialView() {
  const tr = useT(MSG);
  const lookup = usePartner();
  if (lookup.state === "none") return <PickAnAgency />;
  if (lookup.state === "loading") return <CommercialLoading />;
  if (lookup.state === "unknown") return <AgencyNotFound />;
  if (lookup.state === "error") {
    return (
      <PageFrame title={tr("Commercial terms")}>
        <QueryError error={lookup.error} onRetry={lookup.retry} what={tr("the agencies")} />
      </PageFrame>
    );
  }
  return <CommercialPanel partner={lookup.partner} />;
}

function CommercialPanel({ partner }: { partner: PartnerTerms }) {
  const tr = useT(MSG);
  const canWrite = useCan("pricing.write");
  const [drawer, setDrawer] = useState(false);
  const partnerId = partner.id;
  return (
    <PageFrame
      title={tr("Commercial: {0}", partner.agency_name)}
      description={tr("The agency's tier, contract rate cards and assortment (which AA tours it sees and sells), with a preview of what it will see. Every change needs a second person.")}
      actions={
        canWrite ? (
          <Button variant="primary" size="sm" onClick={() => setDrawer(true)}>
            <Plus size={13} /> {tr("New assortment rule")}
          </Button>
        ) : undefined
      }
    >
      <PriceTerms partnerId={partnerId} partner={partner} />
      <AssortmentPreviewSection partnerId={partnerId} />
      <RulesSection partnerId={partnerId} />
      {drawer && <NewRuleDrawer partnerId={partnerId} agencyName={partner.agency_name} onClose={() => setDrawer(false)} />}
    </PageFrame>
  );
}

function PriceTerms({ partnerId, partner }: { partnerId: string; partner: PartnerTerms }) {
  const tr = useT(MSG);
  const cards = useQuery({ queryKey: ["agency-pricing", "cards", partnerId], queryFn: () => agencyPricingApi.rateCards(partnerId) });
  const live = (cards.data?.items ?? []).filter((c) => c.status === "in_force" || c.status === "pending").length;
  return (
    <Section title={tr("Price terms")} description={tr("What is taken off this agency's agency price today.")}>
      <div className="grid grid-cols-1 gap-3 text-[13px] md:grid-cols-3" data-testid="commercial-terms">
        <Tile label={tr("Tier")}>{`${partner.tier_label} (${pct(partner.tier_discount)})`}</Tile>
        <Tile label={tr("Contract rate cards")}>{live ? tr("{0} in force or pending", live) : tr("None")}</Tile>
        <Tile label={tr("Off the agency price")}>{pct(partner.effective_discount)}</Tile>
      </div>
      <div className="mt-2 flex flex-wrap gap-4 text-[13px]">
        <Link href="/pricing/agency-tiers?tab=cards" className={LINK}>
          {tr("Rate cards")}
        </Link>
        <Link href="/pricing/agency-tiers?tab=agencies" className={LINK}>
          {tr("Change the tier")}
        </Link>
      </div>
    </Section>
  );
}

function AssortmentPreviewSection({ partnerId }: { partnerId: string }) {
  const tr = useT(MSG);
  const preview = useQuery({
    queryKey: ["agency-pricing", "assortment-preview", partnerId],
    queryFn: () => agencyPricingApi.assortmentPreview(partnerId),
  });
  const tariff = useQuery({ queryKey: ["agency-tariff", partnerId, "USD"], queryFn: () => agencyPricingApi.tariff(partnerId, "USD") });
  const p = preview.data;
  const toursPriced = tariff.data ? new Set(tariff.data.items.map((i) => i.tour.source_id)).size : null;
  const mode = p ? (p.mode === "allow_list" ? tr("Only allowed countries and tours") : tr("Every tour unless denied")) : "—";
  return (
    <Section
      title={tr("What the agency sees")}
      description={tr("A tour rule wins over a country rule; a country rule wins over the mode. The Content studio, the CRM, the tariff and quotes follow the rules in force.")}
    >
      <div className="grid grid-cols-1 gap-3 text-[13px] md:grid-cols-3" data-testid="assortment-preview">
        <Tile label={tr("Mode")}>{mode}</Tile>
        <Tile label={tr("Catalog tours offered")}>
          {p ? tr("{0} of {1}", p.offered_tours, p.catalog_tours) : "—"}
          {!!p?.unresolved_country_tours && <div className="text-xs font-normal text-muted">{tr("{0} without a known country", p.unresolved_country_tours)}</div>}
        </Tile>
        <Tile label={tr("Tours in its tariff")}>
          {toursPriced === null ? "—" : tr("{0} priced", toursPriced)}{" "}
          <Link href={`/pricing/agency-tiers/tariff?partner=${encodeURIComponent(partnerId)}`} className={`ml-1 ${LINK}`}>
            {tr("View tariff")}
          </Link>
        </Tile>
      </div>
      {!!p?.hidden.length && <HiddenTours hidden={p.hidden} />}
    </Section>
  );
}

function HiddenTours({ hidden }: { hidden: AssortmentPreview["hidden"] }) {
  const tr = useT(MSG);
  const tx = useTx();
  return (
    <div className="mt-3">
      <DataTable
        tableId="assortment-hidden"
        data={hidden}
        getRowId={(r) => r.source_id}
        columns={[
          {
            id: "tour",
            header: tr("Tour left out"),
            // S300: the catalog title (the key alone means nothing to staff), the key below it, linked to the tour.
            accessorFn: (r) => r.title ?? r.source_id,
            cell: ({ row }) => <HiddenTourCell title={row.original.title ?? null} sourceId={row.original.source_id} />,
          },
          { id: "country", header: tr("Country"), accessorFn: (r) => r.country_code ?? "", cell: ({ row }) => row.original.country_code ?? "—" },
          { id: "reason", header: tr("Why"), accessorKey: "reason", cell: ({ row }) => tx(REASON_LABEL[row.original.reason] ?? row.original.reason) },
        ]}
        pageSizeOptions={[10, 25, 50]}
      />
    </div>
  );
}

function HiddenTourCell({ title, sourceId }: { title: string | null; sourceId: string }) {
  const tr = useT(MSG);
  return (
    <span className="flex min-w-0 flex-col">
      <Link href={`/catalog/trip-plans/${encodeURIComponent(sourceId)}`} className={`text-[13px] ${LINK}`} data-testid="hidden-tour-title">
        {title || tr("Title not in the catalog")}
      </Link>
      <span className="font-mono text-[11px] text-muted break-all">{sourceId}</span>
    </span>
  );
}

function StatusCell({ rule, onApprove }: { rule: AssortmentRule; onApprove: () => void }) {
  const tr = useT(MSG);
  const tx = useTx();
  const action = rule.can_approve ? (
    <Button size="sm" variant="secondary" onClick={onApprove}>
      {rule.self_approval ? tr("Approve (self)") : tr("Approve")}
    </Button>
  ) : (
    <span className="text-xs text-muted">{tr("Needs a second person")}</span>
  );
  return (
    <span className="flex flex-col items-end gap-1.5 md:items-start">
      <Pill tone={STATUS_TONE[rule.status]}>{tx(STATUS_LABEL[rule.status])}</Pill>
      {rule.owner_self_approved && <Pill tone="warning">{tr("Self-approved")}</Pill>}
      {rule.status === "pending" && action}
    </span>
  );
}

function person(p: { id: string; name: string | null } | null): string {
  return p?.name ?? p?.id ?? "—";
}

function RulesSection({ partnerId }: { partnerId: string }) {
  const tr = useT(MSG);
  const ruleText = useRuleText();
  const approveErrorText = useApproveErrorText();
  const qc = useQueryClient();
  const toast = useToast();
  const [approving, setApproving] = useState<AssortmentRule | null>(null);
  const rules = useQuery({
    queryKey: ["agency-pricing", "assortment", partnerId],
    queryFn: () => agencyPricingApi.assortmentRules(partnerId),
  });
  const ruleRows = useMemo(() => rules.data?.items ?? [], [rules.data]);
  const approve = useMutation({
    mutationFn: (rule: AssortmentRule) => agencyPricingApi.approveAssortmentRule(rule.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["agency-pricing"] });
      qc.invalidateQueries({ queryKey: ["agency-tariff"] });
      toast.success(tr("Rule approved: the agency's catalog, tariff and quotes follow it now."));
      setApproving(null);
    },
    onError: (err) => {
      if (err instanceof ApiError && (err.code === "already_approved" || err.code === "superseded")) qc.invalidateQueries({ queryKey: ["agency-pricing"] });
    },
  });
  const columns: ColumnDef<AssortmentRule, unknown>[] = [
    { id: "rule", header: tr("Rule"), accessorFn: (r) => ruleText(r), cell: ({ row }) => <span className="font-medium text-ink">{ruleText(row.original)}</span> },
    {
      id: "status",
      header: tr("Status"),
      accessorKey: "status",
      cell: ({ row }) => (
        <StatusCell
          rule={row.original}
          onApprove={() => {
            approve.reset();
            setApproving(row.original);
          }}
        />
      ),
    },
    { id: "entered", header: tr("Entered by"), accessorFn: (r) => person(r.created_by), cell: ({ row }) => <span className="text-[13px]">{person(row.original.created_by)}</span> },
    { id: "approved", header: tr("Approved by"), accessorFn: (r) => person(r.approved_by), cell: ({ row }) => <span className="text-[13px]">{person(row.original.approved_by)}</span> },
    { id: "note", header: tr("Note"), accessorFn: (r) => r.note ?? "", cell: ({ row }) => <span className="text-[13px] text-muted">{row.original.note ?? "—"}</span> },
  ];
  return (
    <>
      <Section title={tr("Assortment rules")} description={tr("Rules are never edited: enter a new rule for the same country or tour. To drop a rule, enter one with the effect Remove the rule.")}>
        <DataTable<AssortmentRule>
          tableId="assortment-rules"
          data={ruleRows}
          columns={columns}
          getRowId={(r) => r.id}
          loading={rules.isLoading}
          error={rules.isError ? (rules.error as Error).message : null}
          onRetry={() => rules.refetch()}
          searchable={false}
          pageSizeOptions={[25, 50]}
          emptyTitle={tr("Every tour")}
          emptyDescription={tr("No rule yet: the agency sees and sells every AA tour.")}
        />
      </Section>
      <ConfirmDialog
        open={approving !== null}
        onClose={() => setApproving(null)}
        onConfirm={() => approving && approve.mutate(approving)}
        busy={approve.isPending}
        error={approve.error ? approveErrorText(approve.error) : null}
        title={tr("Approve assortment rule")}
        confirmLabel={tr("Approve")}
        message={approving ? <ApproveMessage rule={approving} text={ruleText(approving)} /> : null}
      />
    </>
  );
}

function ApproveMessage({ rule, text }: { rule: AssortmentRule; text: string }) {
  const tr = useT(MSG);
  return (
    <>
      {tr("Approve the rule {0} for {1}? From now on the agency's catalog, tariff and quotes follow it.", text, rule.agency_name)}
      {rule.self_approval && (
        <span className="mt-2 block text-[13px] text-warning">
          {tr("You entered this rule. As the business owner you may approve it yourself: it is flagged for the monthly review.")}
        </span>
      )}
    </>
  );
}

type RuleForm = { scope: AssortmentScope; effect: AssortmentEffect; country: string; tour: string; note: string };

/** The local check of the drawer: null when the form can be sent, else the message key. */
function formProblem(form: RuleForm): "country" | "tour" | null {
  if (form.scope === "country" && !/^[A-Za-z]{2}$/.test(form.country.trim())) return "country";
  if (form.scope === "trip_plan" && !form.tour.trim()) return "tour";
  return null;
}

function ruleBody(partnerId: string, form: RuleForm) {
  return {
    partner_id: partnerId,
    scope: form.scope,
    effect: form.effect,
    country_code: form.scope === "country" ? form.country.trim().toUpperCase() : null,
    source_id: form.scope === "trip_plan" ? form.tour.trim() : null,
    note: form.note.trim() || null,
  };
}

function apiErrorText(err: unknown): string | null {
  if (err instanceof ApiError) return err.fieldErrors.length ? null : err.message;
  return err instanceof Error ? err.message : null;
}

/** AA-1241 (S300 UI audit P2-08, decision D4): the Booking ProposeFormDrawer, the one maker-checker style of Pricing. */
function NewRuleDrawer({ partnerId, agencyName, onClose }: { partnerId: string; agencyName: string; onClose: () => void }) {
  const tr = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState<RuleForm>({ scope: "country", effect: "deny", country: "", tour: "", note: "" });
  const [localError, setLocalError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: agencyPricingApi.createAssortmentRule,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["agency-pricing"] });
      toast.success(tr("Rule sent for approval. A second person has to approve it before the agency sees the change."));
      onClose();
    },
  });
  function submit() {
    const problem = formProblem(form);
    if (problem) {
      setLocalError(problem === "country" ? tr("Enter the country as its two-letter ISO code, for example VN.") : tr("Enter the tour key."));
      return;
    }
    setLocalError(null);
    create.mutate(ruleBody(partnerId, form));
  }
  const fe = create.error instanceof ApiError ? create.error.fieldErrors : [];
  return (
    <ProposeFormDrawer
      onClose={onClose}
      title={tr("Propose an assortment rule")}
      objectLabel={tr("Agency")}
      object={agencyName}
      onSubmit={submit}
      busy={create.isPending}
      dirty={!!(form.country || form.tour || form.note)}
      error={localError ?? apiErrorText(create.error)}
      fieldErrors={fe}
    >
      <RuleFields form={form} setForm={setForm} fe={fe} />
    </ProposeFormDrawer>
  );
}

function RuleFields({ form, setForm, fe }: { form: RuleForm; setForm: (f: RuleForm) => void; fe: ApiError["fieldErrors"] }) {
  const tr = useT(MSG);
  const effects: AssortmentEffect[] = form.scope === "mode" ? ["all", "allow_list"] : ["deny", "allow", "inherit"];
  const effectLabel: Record<AssortmentEffect, string> = {
    all: tr("Every tour unless denied"),
    allow_list: tr("Only allowed countries and tours"),
    deny: tr("Deny"),
    allow: tr("Allow"),
    inherit: tr("Remove the rule"),
  };
  return (
    <>
      <FormField label={tr("Applies to")} required>
        <Select
          className={inputCls}
          value={form.scope}
          onChange={(e) => {
            const scope = e.target.value as AssortmentScope;
            setForm({ ...form, scope, effect: scope === "mode" ? "allow_list" : "deny" });
          }}
        >
          <option value="country">{tr("A country")}</option>
          <option value="trip_plan">{tr("One tour")}</option>
          <option value="mode">{tr("The default for every other tour")}</option>
        </Select>
      </FormField>
      {form.scope === "country" && (
        <FormField label={tr("Country (ISO code)")} required error={errorFor(fe, "country_code")}>
          <Input className={`${inputCls} font-mono uppercase`} maxLength={2} value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} />
        </FormField>
      )}
      {form.scope === "trip_plan" && (
        <FormField label={tr("Tour key")} required error={errorFor(fe, "source_id")}>
          <Input className={`${inputCls} font-mono`} maxLength={128} value={form.tour} onChange={(e) => setForm({ ...form, tour: e.target.value })} />
        </FormField>
      )}
      <FormField label={tr("Effect")} required>
        <Select className={inputCls} value={form.effect} onChange={(e) => setForm({ ...form, effect: e.target.value as AssortmentEffect })}>
          {effects.map((e) => (
            <option key={e} value={e}>
              {effectLabel[e]}
            </option>
          ))}
        </Select>
      </FormField>
      <FormField label={tr("Note")} hint={tr("Why the change, or who asked for it.")} error={errorFor(fe, "note")}>
        <Input className={inputCls} maxLength={500} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
      </FormField>
    </>
  );
}
