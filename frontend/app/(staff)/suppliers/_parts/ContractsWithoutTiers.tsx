"use client";
// app/(staff)/suppliers/_parts/ContractsWithoutTiers.tsx — supplier contracts without cancellation tiers (AA-1486).
// Without tiers the system cannot work out what the supplier charges when a booking is cancelled. So:
//   - NoTiersWarning + useNoTiersReason: the publish dialog of a draft without tiers says so and asks for a reason (the
//     kit confirm's required reason field: Publish stays off while it is blank, and it starts empty at each opening);
//     the API refuses such a publish without one (409 cancellation_tiers_missing);
//   - PublishedWithoutTiers: the published contracts not yet ended without tiers, with the reason given at publish:
//     GET /booking/contracts/without-cancellation-tiers (supply.read). Read only. On Suppliers (every supplier) and on a
//     supplier's Contracts tab (that supplier only); hidden when there is none.

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { suppliersApi, type ContractWithoutTiers, type SupplierContract } from "@/lib/api/suppliers";
import { DateText, ErrorState, LinkButton, Pill, Section, useCan, type ConfirmReason } from "@/ui";
import { Callout } from "@/ui/core/Callout";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./ContractsWithoutTiers.messages";

const LISTED = 5; // technical-constant: rows before "Show all"; the section sits above the suppliers table: a few rows first, all on request
const REASON_MAX = 500; // technical-constant: ContractPatch.no_tiers_reason max_length (input validation)

type Publishing = { kind: "publish" | "expire"; contract: SupplierContract } | null;

/** The reason field of the publish dialog, only for a draft the API says has no cancellation tiers. */
export function useNoTiersReason(move: Publishing): ConfirmReason | undefined {
  const t = useT(MSG);
  if (move?.kind !== "publish" || move.contract.has_cancellation_tiers !== false) return undefined;
  return { label: t("Reason for publishing without cancellation tiers"), required: true, maxLength: REASON_MAX };
}

export function NoTiersWarning({ contract }: { contract: Pick<SupplierContract, "has_cancellation_tiers"> | undefined }) {
  const t = useT(MSG);
  if (contract?.has_cancellation_tiers !== false) return null;
  return (
    <div className="mt-3">
      <Callout tone="warning" title={t("No cancellation tiers")} testId="no-tiers-warning">
        {t("Without them the system cannot work out what the supplier charges when a booking is cancelled: staff must find the fee by hand. Published terms never change.")}
      </Callout>
    </div>
  );
}

export function PublishedWithoutTiers({ supplier }: { /** One supplier (UUID or code); every supplier when left out. */ supplier?: string }) {
  const t = useT(MSG);
  const canSupply = useCan("supply.read");
  // Under "suppliers": a publish or an expiry refreshes it with the other supplier lists.
  const list = useQuery({
    queryKey: ["suppliers", "contracts-without-tiers", supplier ?? "all"],
    queryFn: () => suppliersApi.contractsWithoutTiers(supplier),
    enabled: canSupply,
  });
  if (!canSupply) return null;
  if (list.isError) {
    return (
      <ErrorState
        message={t("The list of contracts without cancellation tiers could not load. {0}", (list.error as Error).message)}
        onRetry={() => list.refetch()}
      />
    );
  }
  if (!list.data?.items.length) return null;
  return <WithoutTiersSection items={list.data.items} withSupplier={!supplier} />;
}

function WithoutTiersSection({ items, withSupplier }: { items: ContractWithoutTiers[]; withSupplier: boolean }) {
  const t = useT(MSG);
  const [all, setAll] = useState(false);
  return (
    <Section
      testId="contracts-without-tiers"
      title={t("Published without cancellation tiers")}
      description={t("When a booking under one of these contracts is cancelled, staff find the supplier's fee by hand. Agree the tiers with the supplier for the next contract.")}
    >
      <ul className="flex flex-col gap-4 text-type-small md:gap-2">
        {(all ? items : items.slice(0, LISTED)).map((k) => (
          <WithoutTiersRow key={k.id} k={k} withSupplier={withSupplier} />
        ))}
      </ul>
      {items.length > LISTED && !all && (
        <div className="mt-3">
          <LinkButton onClick={() => setAll(true)}>{t("Show all {0}", items.length)}</LinkButton>
        </div>
      )}
    </Section>
  );
}

function WithoutTiersRow({ k, withSupplier }: { k: ContractWithoutTiers; withSupplier: boolean }) {
  const t = useT(MSG);
  return (
    <li className="flex min-w-0 flex-wrap items-center gap-2" data-testid="contracts-without-tiers-row">
      {withSupplier && (
        <Link href={`/suppliers/${encodeURIComponent(k.supplier_code)}?tab=contracts`} className="font-semibold">
          {k.supplier_name}
        </Link>
      )}
      <span className="min-w-0 truncate text-body" title={k.title}>
        {k.title}
      </span>
      <span className="text-muted">
        <DateText value={k.valid_from} /> {t("to")} {k.valid_to ? <DateText value={k.valid_to} /> : t("open-ended")}
      </span>
      {k.reason ? (
        <span className="min-w-0 break-words text-body">{t("Reason: {0}", k.reason)}</span>
      ) : (
        <Pill tone="neutral" dot={false}>
          {t("No reason recorded")}
        </Pill>
      )}
    </li>
  );
}
