"use client";
// app/(staff)/pricing/agency-tiers/_parts/AgencyTiersView.tsx — Pricing → Agency tiers (AA-1030, bk-043; root ADR 0019
// b15). Three tabs: Tiers (the discount each tier takes off the agency price today, the margin it leaves under the
// b2b rule with a below-floor warning, and the dated discount rows with maker-checker), Agencies (every B2B partner
// with its tier, moved with one select; audited) and Rate cards (a partner's contract discount, for every tour or
// one tour, with maker-checker; an approved card is ended by an end card, from its "End" button). AA-1030 G3: each agency
// row links to its tariff (../tariff, printable, CSV). Reads need pricing.read; writes pricing.write and approvals pricing.approve (AA-1155), and the API refuses an
// approval by the row's creator (403 own_row): the Approve button follows each row's `can_approve`. AA-1189 D4: the
// business owner may approve her own row while the policy switches allow it (`self_approval` on the row: the button
// says so and the approval is flagged); an approved row she approved herself shows "Self-approved".

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Plus } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import {
  agencyPricingApi,
  type AgencyRowStatus,
  type PartnerTerms,
  type PartnerTier,
  type RateCardRow,
  type TierDiscountRow,
} from "@/lib/api/agencyPricing";
import { pct } from "@/lib/proposalDraft";
import {
  Button,
  ConfirmDialog,
  DataTable,
  DateText,
  PageFrame,
  Pill,
  Section,
  Select,
  Tabs,
  useCan,
  useToast,
  useUrlFilters,
  type BookingTone,
  type ColumnDef,
} from "@/ui";
import { LIST_TABS, tabCount } from "@/ui/booking/listTabs";
import { NewRateCardDrawer, NewTierDiscountDrawer, NewTierDrawer, type RateCardKind } from "./AgencyDrawers";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./AgencyTiersView.messages";

const STATUS_META: Record<AgencyRowStatus, { label: string; tone: BookingTone; help: string }> = {
  pending: { label: "Pending", tone: "warning", help: "Waiting for a second person. Not used for prices." },
  in_force: { label: "In force", tone: "success", help: "Used for quotes today." },
  scheduled: { label: "Scheduled", tone: "info", help: "Approved; takes over on its date." },
  superseded: { label: "Superseded", tone: "neutral", help: "Approved, replaced by a newer approved row." },
  expired: { label: "Expired", tone: "neutral", help: "Approved; its last day is over." },
};

function StatusPill({ status }: { status: AgencyRowStatus }) {
  const tx = useTx();
  const meta = STATUS_META[status] ?? { label: status, tone: "neutral" as const, help: "" };
  return (
    <Pill tone={meta.tone} title={tx(meta.help)}>
      {tx(meta.label)}
    </Pill>
  );
}

function approveErrorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === "own_row") return "You created this row. A second person has to approve it (maker-checker).";
    if (err.code === "already_approved") return "Someone approved this row already. The list is refreshed.";
  }
  return err instanceof Error ? err.message : "Could not approve the row.";
}

type Approving = { kind: "discount"; row: TierDiscountRow } | { kind: "card"; row: RateCardRow } | null;
type DrawerKind = "tier" | "discount" | "card" | null;
type CardPrefill = { partner: string; tour?: string; kind: RateCardKind } | null;

/** The discount of a rate card row, or what an end card does. */
function cardTerms(row: RateCardRow): string {
  return row.discount_pct === null ? "Ends contract rate" : pct(row.discount_pct);
}

export function AgencyTiersView() {
  const tr = useT(MSG);
  const tx = useTx();
  const canWrite = useCan("pricing.write");
  const qc = useQueryClient();
  const toast = useToast();
  const { get, set } = useUrlFilters();
  const tab = get("tab") === "agencies" ? "agencies" : get("tab") === "cards" ? "cards" : "tiers";
  const [drawer, setDrawer] = useState<DrawerKind>(null);
  const [approving, setApproving] = useState<Approving>(null);
  const [cardPrefill, setCardPrefill] = useState<CardPrefill>(null);
  // AA-1241 (S300 UI audit J-01 / P2-08): a tier move is reversible, so it is an undoable change, not a one-click
  // write: the select shows the new tier at once, the toast offers Undo, and the API is called when the toast closes.
  const [moving, setMoving] = useState<Record<string, string>>({});

  const tiers = useQuery({ queryKey: ["agency-pricing", "tiers"], queryFn: () => agencyPricingApi.tiers() });
  const discounts = useQuery({ queryKey: ["agency-pricing", "discounts"], queryFn: () => agencyPricingApi.discounts() });
  const partners = useQuery({ queryKey: ["agency-pricing", "terms"], queryFn: () => agencyPricingApi.partnerTerms() });
  const cards = useQuery({ queryKey: ["agency-pricing", "cards"], queryFn: () => agencyPricingApi.rateCards() });
  const tierRows = useMemo(() => tiers.data?.items ?? [], [tiers.data]);
  const discountRows = useMemo(() => discounts.data?.items ?? [], [discounts.data]);
  const partnerRows = useMemo(() => partners.data?.items ?? [], [partners.data]);
  const cardRows = useMemo(() => cards.data?.items ?? [], [cards.data]);
  const rule = tiers.data?.b2b_rule ?? null;

  const approve = useMutation({
    mutationFn: (a: NonNullable<Approving>): Promise<TierDiscountRow | RateCardRow> =>
      a.kind === "discount" ? agencyPricingApi.approveDiscount(a.row.id) : agencyPricingApi.approveRateCard(a.row.id),
    onSuccess: (row, a) => {
      qc.invalidateQueries({ queryKey: ["agency-pricing"] });
      toast.success(tr("{0} approved: {1}.", a.kind === "discount" ? tr("Discount") : tr("Rate card"), tx(STATUS_META[row.status]?.label) ?? row.status));
      setApproving(null);
    },
    onError: (err) => {
      if (err instanceof ApiError && err.code === "already_approved") qc.invalidateQueries({ queryKey: ["agency-pricing"] });
    },
  });

  const moveTier = useMutation({
    mutationFn: ({ partner, tier }: { partner: PartnerTerms; tier: string }) => agencyPricingApi.setPartnerTier(partner.id, tier),
    onSuccess: (row) => {
      qc.invalidateQueries({ queryKey: ["agency-pricing"] });
      toast.success(tr("{0} is now {1} ({2} off the agency price).", row.agency_name, row.tier_label, pct(row.effective_discount)));
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : tr("Could not change the tier.")),
  });
  const forget = (id: string) =>
    setMoving((m) => {
      const rest = { ...m };
      delete rest[id];
      return rest;
    });
  function startMove(partner: PartnerTerms, tier: string) {
    if (tier === partner.tier_code) return forget(partner.id);
    setMoving((m) => ({ ...m, [partner.id]: tier }));
    const label = tierRows.find((x) => x.code === tier)?.label ?? tier;
    toast.undoable(tr("{0} moves to {1}. Undo within a few seconds.", partner.agency_name, tx(label)), {
      onCommit: async () => {
        await moveTier.mutateAsync({ partner, tier }).catch(() => undefined);
        forget(partner.id);
      },
      onUndo: () => forget(partner.id),
    });
  }

  function statusCell(row: TierDiscountRow | RateCardRow, onApprove: () => void) {
    const { status, can_approve: canApprove } = row;
    if (status !== "pending") {
      if (!row.owner_self_approved) return <StatusPill status={status} />;
      return (
        <span className="flex flex-col items-end gap-1 md:items-start">
          <StatusPill status={status} />
          <Pill tone="warning">{tr("Self-approved")}</Pill>
        </span>
      );
    }
    return (
      <span className="flex flex-col items-end gap-1.5 md:items-start">
        <StatusPill status={status} />
        {canApprove ? (
          <span onClick={(e) => e.stopPropagation()}>
            <Button
              size="sm"
              variant="secondary"
              onClick={onApprove}
              title={row.self_approval ? tr("Your own row: the approval is flagged as a business-owner self-approval") : tr("Approve this row (maker-checker)")}
            >
              {row.self_approval ? tr("Approve (self)") : tr("Approve")}
            </Button>
          </span>
        ) : (
          <span className="block text-xs leading-snug text-muted md:max-w-[96px]">{canWrite ? tr("Needs a second person") : tr("Waiting")}</span>
        )}
      </span>
    );
  }

  const tierColumns: ColumnDef<PartnerTier, unknown>[] = [
    {
      id: "tier",
      header: tr("Tier"),
      accessorKey: "label",
      cell: ({ row }) => (
        <span className="flex flex-col">
          <span className="font-medium text-ink">{tx(row.original.label)}</span>
          <span className="font-mono text-xs text-muted">{row.original.code}</span>
        </span>
      ),
    },
    { id: "discount", header: tr("Discount today"), accessorFn: (r) => Number(r.discount_in_force), cell: ({ row }) => pct(row.original.discount_in_force) },
    {
      id: "margin",
      header: tr("AA margin left"),
      accessorFn: (r) => Number(r.margin_after_discount ?? -1),
      cell: ({ row }) =>
        row.original.margin_after_discount === null ? (
          <span className="text-muted">—</span>
        ) : (
          <span className="flex flex-col items-end gap-1 md:items-start">
            <span className="tabular-nums">{pct(row.original.margin_after_discount)}</span>
            {row.original.below_floor && (
              <Pill tone="danger" title={tr("The margin left is under the b2b rule's floor. Quotes still use the discount.")}>
                {tr("Below floor")}
              </Pill>
            )}
          </span>
        ),
    },
    { id: "partners", header: tr("Agencies"), accessorKey: "partners" },
    {
      id: "pending",
      header: tr("Waiting for approval"),
      accessorKey: "pending",
      cell: ({ row }) => (row.original.pending ? <Pill tone="warning">{row.original.pending}</Pill> : <span className="text-muted">—</span>),
    },
  ];

  const discountColumns: ColumnDef<TierDiscountRow, unknown>[] = [
    { id: "tier", header: tr("Tier"), accessorKey: "tier_label", cell: ({ row }) => <span className="font-medium text-ink">{tx(row.original.tier_label)}</span> },
    { id: "discount", header: tr("Discount"), accessorFn: (r) => Number(r.discount_pct), cell: ({ row }) => pct(row.original.discount_pct) },
    { id: "valid_from", header: tr("Valid from"), accessorKey: "valid_from", cell: ({ row }) => <DateText value={row.original.valid_from} /> },
    {
      id: "status",
      header: tr("Status"),
      accessorKey: "status",
      cell: ({ row }) =>
        statusCell(row.original, () => {
          approve.reset();
          setApproving({ kind: "discount", row: row.original });
        }),
    },
    { id: "entered", header: tr("Entered by"), accessorFn: (r) => r.created_by?.name ?? r.created_by?.id ?? "", cell: ({ row }) => personText(row.original.created_by) },
    { id: "approved", header: tr("Approved by"), accessorFn: (r) => r.approved_by?.name ?? r.approved_by?.id ?? "", cell: ({ row }) => personText(row.original.approved_by) },
    { id: "note", header: tr("Note"), accessorFn: (r) => r.note ?? "", cell: ({ row }) => <span className="text-[13px] text-muted">{row.original.note ?? "—"}</span> },
  ];

  const partnerColumns: ColumnDef<PartnerTerms, unknown>[] = [
    {
      id: "agency",
      header: tr("Agency"),
      accessorKey: "agency_name",
      cell: ({ row }) => (
        <span className="flex flex-col">
          <span className="font-medium text-ink">{row.original.agency_name}</span>
          {row.original.status === "suspended" && <span className="text-xs text-muted">{tr("Suspended")}</span>}
        </span>
      ),
    },
    {
      id: "tier",
      header: tr("Tier"),
      accessorKey: "tier_label",
      cell: ({ row }) =>
        canWrite ? (
          <span onClick={(e) => e.stopPropagation()}>
            <Select
              size="sm"
              aria-label={tr("Tier of {0}", row.original.agency_name)}
              value={moving[row.original.id] ?? row.original.tier_code}
              disabled={moveTier.isPending}
              onChange={(e) => startMove(row.original, e.target.value)}
            >
              {tierRows.map((t) => (
                <option key={t.code} value={t.code}>
                  {tx(t.label)}
                </option>
              ))}
            </Select>
          </span>
        ) : (
          row.original.tier_label
        ),
    },
    { id: "tier_discount", header: tr("Tier discount"), accessorFn: (r) => Number(r.tier_discount), cell: ({ row }) => pct(row.original.tier_discount) },
    {
      id: "card",
      header: tr("Rate card"),
      accessorFn: (r) => Number(r.card_discount ?? -1),
      cell: ({ row }) => (
        <span className="flex flex-col">
          <span>{row.original.card_discount ? tr("{0} every tour", pct(row.original.card_discount)) : "—"}</span>
          {row.original.plan_cards > 0 && (
            <span className="text-xs text-muted">
              {tr("+ {0} tour card{1}", row.original.plan_cards, row.original.plan_cards > 1 ? "s" : "")}
            </span>
          )}
        </span>
      ),
    },
    {
      id: "effective",
      header: tr("Off the agency price"),
      accessorFn: (r) => Number(r.effective_discount),
      cell: ({ row }) => <strong className="tabular-nums text-ink">{pct(row.original.effective_discount)}</strong>,
    },
    {
      // AA-1030 G3: the agency's own price per tour, season and pax band (printable, CSV).
      id: "tariff",
      header: tr("Tariff"),
      enableSorting: false,
      cell: ({ row }) => (
        <Link
          href={`/pricing/agency-tiers/tariff?partner=${encodeURIComponent(row.original.id)}`}
          onClick={(e) => e.stopPropagation()}
          className="whitespace-nowrap text-[13px] font-semibold text-accent-deep hover:underline"
        >
          {tr("View tariff")}
        </Link>
      ),
    },
    {
      // AA-1189 D2: the agency's Commercial panel (tier, rate cards, assortment with maker-checker, preview).
      id: "commercial",
      header: tr("Commercial"),
      enableSorting: false,
      cell: ({ row }) => (
        <Link
          href={`/pricing/agency-tiers/commercial?partner=${encodeURIComponent(row.original.id)}`}
          onClick={(e) => e.stopPropagation()}
          className="whitespace-nowrap text-[13px] font-semibold text-accent-deep hover:underline"
        >
          {tr("Assortment")}
        </Link>
      ),
    },
  ];

  const cardColumns: ColumnDef<RateCardRow, unknown>[] = [
    { id: "agency", header: tr("Agency"), accessorKey: "agency_name", cell: ({ row }) => <span className="font-medium text-ink">{row.original.agency_name}</span> },
    {
      id: "scope",
      header: tr("Tours"),
      accessorFn: (r) => r.source_id ?? "",
      cell: ({ row }) =>
        row.original.source_id ? (
          <span className="block max-w-[160px] truncate font-mono text-xs" title={row.original.source_id}>
            {row.original.source_id}
          </span>
        ) : (
          tr("Every tour")
        ),
    },
    {
      id: "discount",
      header: tr("Discount"),
      accessorFn: (r) => (r.discount_pct === null ? -1 : Number(r.discount_pct)),
      cell: ({ row }) =>
        row.original.discount_pct === null ? <span className="text-[13px] text-muted">{tx(cardTerms(row.original))}</span> : cardTerms(row.original),
    },
    {
      id: "validity",
      header: tr("Valid"),
      accessorKey: "valid_from",
      cell: ({ row }) => (
        <span className="flex flex-col whitespace-nowrap text-[13px]">
          <DateText value={row.original.valid_from} />
          <span className="text-xs text-muted">{row.original.valid_to ? <>{tr("to")} <DateText value={row.original.valid_to} /></> : tr("no end date")}</span>
        </span>
      ),
    },
    {
      id: "status",
      header: tr("Status"),
      accessorKey: "status",
      cell: ({ row }) =>
        statusCell(row.original, () => {
          approve.reset();
          setApproving({ kind: "card", row: row.original });
        }),
    },
    { id: "ref", header: tr("Contract"), accessorFn: (r) => r.contract_ref ?? "", cell: ({ row }) => <span className="text-[13px] text-muted">{row.original.contract_ref ?? "—"}</span> },
    { id: "entered", header: tr("Entered by"), accessorFn: (r) => r.created_by?.name ?? "", cell: ({ row }) => personText(row.original.created_by) },
    {
      id: "end",
      header: "",
      enableSorting: false,
      cell: ({ row }) =>
        canWrite && row.original.discount_pct !== null && (row.original.status === "in_force" || row.original.status === "scheduled") ? (
          <Button
            variant="ghost"
            size="sm"
            title={tr("Add an end card for this agency and tours (back to the tier); a second person approves it")}
            onClick={() =>
              setCardPrefill({ partner: row.original.partner_id, tour: row.original.source_id ?? undefined, kind: "end" })
            }
          >
            {tr("End")}
          </Button>
        ) : null,
    },
  ];

  const pendingCount = discountRows.filter((r) => r.status === "pending").length;
  const pendingCards = cardRows.filter((r) => r.status === "pending").length;

  return (
    <PageFrame
      title={tr("Agency tiers")}
      description={tr("Each agency's tier takes its discount off the agency price of every B2B quote; a contract rate card replaces the tier for one agency. The suggested retail price stays the same for every agency.")}
      actions={
        canWrite ? (
          <div className="flex flex-wrap gap-2">
            {tab === "tiers" && (
              <>
                <Button variant="secondary" size="sm" onClick={() => setDrawer("tier")}>
                  <Plus size={13} /> {tr("New tier")}
                </Button>
                <Button variant="primary" size="sm" onClick={() => setDrawer("discount")} disabled={!tierRows.length}>
                  <Plus size={13} /> {tr("New discount")}
                </Button>
              </>
            )}
            {tab !== "tiers" && (
              <Button variant="primary" size="sm" onClick={() => setDrawer("card")} disabled={!partnerRows.length}>
                <Plus size={13} /> {tr("New rate card")}
              </Button>
            )}
          </div>
        ) : undefined
      }
    >
      <div className="rounded-lg border border-accent-border bg-accent-tint px-4 py-3 text-[13px] text-body">
        <strong className="text-ink">{tr("Maker-checker.")}</strong> {tr("A new discount or rate card starts as")} <em>{tr("Pending")}</em> {tr("and is not used until another staff member approves it. Rows are never edited: enter a new row with a later date.")}{" "}
        {rule && (
          <>
            {tr("B2B rule in force: target margin {0}, floor {1}, card fee {2}{3}.", pct(rule.target_margin), pct(rule.floor_margin), pct(rule.card_fee_pct), rule.rrp_markup_pct ? tr(", suggested retail price = agency price + {0}", pct(rule.rrp_markup_pct)) : "")}
          </>
        )}
      </div>
      <Tabs
        {...LIST_TABS}
        ariaLabel={tx("Saved filters")}
        tabs={[
          { key: "tiers", label: tr("Tiers"), count: tabCount(pendingCount || undefined) },
          { key: "agencies", label: tr("Agencies") },
          { key: "cards", label: tr("Rate cards"), count: tabCount(pendingCards || undefined) },
        ]}
        active={tab}
        onChange={(key) => set("tab", key === "tiers" ? null : key)}
      />
      {tab === "tiers" && (
        <>
          <Section title={tr("Tiers")} description={tr("The discount in force today and the margin AA keeps on a B2B price after it.")}>
            <DataTable<PartnerTier>
              tableId="agency-tiers"
              data={tierRows}
              columns={tierColumns}
              getRowId={(r) => r.code}
              loading={tiers.isLoading}
              error={tiers.isError ? (tiers.error as Error).message : null}
              onRetry={() => tiers.refetch()}
              searchable={false}
              pageSizeOptions={[25, 50]}
              emptyTitle={tr("No tiers")}
              emptyDescription={tr("The standard, silver and gold tiers come with the database update that adds tiers.")}
            />
          </Section>
          <Section title={tr("Discount history")} description={tr("Dated discount rows of every tier. The newest approved row on or before today is in force.")}>
            <DataTable<TierDiscountRow>
              tableId="agency-tier-discounts"
              data={discountRows}
              columns={discountColumns}
              getRowId={(r) => r.id}
              loading={discounts.isLoading}
              error={discounts.isError ? (discounts.error as Error).message : null}
              onRetry={() => discounts.refetch()}
              searchable={false}
              pageSizeOptions={[25, 50, 100]}
              emptyTitle={tr("No discount rows")}
              emptyDescription={tr("Add a discount to a tier; a second person approves it.")}
            />
          </Section>
        </>
      )}
      {tab === "agencies" && (
        <Section title={tr("Agencies")} description={tr("Every B2B partner and what is taken off its agency price today. Changing the tier is recorded in the audit log.")}>
          <DataTable<PartnerTerms>
            tableId="agency-terms"
            data={partnerRows}
            columns={partnerColumns}
            getRowId={(r) => r.id}
            loading={partners.isLoading}
            error={partners.isError ? (partners.error as Error).message : null}
            onRetry={() => partners.refetch()}
            pageSizeOptions={[25, 50, 100]}
            emptyTitle={tr("No B2B partners yet")}
            emptyDescription={tr("Agencies appear here when their Content studio tenant is projected into Booking.")}
          />
        </Section>
      )}
      {tab === "cards" && (
        <Section
          title={tr("Contract rate cards")}
          description={tr("A card in force replaces the agency's tier discount; a card for one tour wins over a card for every tour. To stop a card, add an end card (End): the agency is back on its tier from that day.")}
        >
          <DataTable<RateCardRow>
            tableId="agency-rate-cards"
            data={cardRows}
            columns={cardColumns}
            getRowId={(r) => r.id}
            loading={cards.isLoading}
            error={cards.isError ? (cards.error as Error).message : null}
            onRetry={() => cards.refetch()}
            pageSizeOptions={[25, 50, 100]}
            emptyTitle={tr("No rate cards")}
            emptyDescription={tr("Agencies are priced by their tier until a contract rate card is approved.")}
          />
        </Section>
      )}

      <ConfirmDialog
        open={approving !== null}
        onClose={() => setApproving(null)}
        onConfirm={() => approving && approve.mutate(approving)}
        busy={approve.isPending}
        error={approve.error ? approveErrorText(approve.error) : null}
        title={approving?.kind === "card" ? tr("Approve rate card") : tr("Approve tier discount")}
        confirmLabel={tr("Approve")}
        message={
          <>
          {approving?.kind === "discount" ? (
            <>
              {tr("Approve")} <strong className="text-ink">{tx(approving.row.tier_label)}</strong> {tr("at")}
              <strong className="text-ink">{pct(approving.row.discount_pct)}</strong> {tr("off the agency price from")}
              <DateText value={approving.row.valid_from} />{tr("? Quotes priced on or after that day use it.")}
            </>
          ) : approving?.kind === "card" && approving.row.discount_pct === null ? (
            <>
              {tr("Approve ending the contract rate of")} <strong className="text-ink">{approving.row.agency_name}</strong> {tr("on {0} from", approving.row.source_id ? tr("one tour") : tr("every tour"))} <DateText value={approving.row.valid_from} />{tr("? From that day the agency's quotes use its tier discount again{0}.", approving.row.source_id ? tr(" (or its card for every tour)") : "")}
            </>
          ) : approving?.kind === "card" ? (
            <>
              {tr("Approve")} <strong className="text-ink">{pct(approving.row.discount_pct)}</strong> {tr("for")}
              <strong className="text-ink">{approving.row.agency_name}</strong> {tr("on {0} from", approving.row.source_id ? tr("one tour") : tr("every tour"))} <DateText value={approving.row.valid_from} />{tr("? It replaces the agency's tier discount while it is valid.")}
            </>
          ) : null}
          <SelfApprovalNote approving={approving} />
          </>
        }
      />
      {drawer === "tier" && <NewTierDrawer onClose={() => setDrawer(null)} />}
      {drawer === "discount" && <NewTierDiscountDrawer tiers={tierRows} onClose={() => setDrawer(null)} />}
      {drawer === "card" && <NewRateCardDrawer partners={partnerRows} onClose={() => setDrawer(null)} />}
      {cardPrefill && (
        <NewRateCardDrawer
          partners={partnerRows}
          initialPartner={cardPrefill.partner}
          initialTour={cardPrefill.tour}
          initialKind={cardPrefill.kind}
          onClose={() => setCardPrefill(null)}
        />
      )}
    </PageFrame>
  );
}

/** AA-1189 D4: the confirm dialog's note when the business owner approves her own row (flagged). */
function SelfApprovalNote({ approving }: { approving: { row: TierDiscountRow | RateCardRow } | null }) {
  const tr = useT(MSG);
  if (!approving?.row.self_approval) return null;
  return (
    <span className="mt-2 block text-[13px] text-warning" data-testid="self-approval-note">
      {tr("You entered this row. As the business owner you may approve it yourself: it is flagged and listed under Business-owner self-approvals in the audit log for the monthly review.")}
    </span>
  );
}

function personText(person: { id: string; name: string | null } | null) {
  if (!person) return <span className="text-[13px] text-muted">—</span>;
  const label = person.id.startsWith("seed") ? "Migration seed" : (person.name ?? person.id);
  return <span className="text-[13px] text-ink">{label}</span>;
}
