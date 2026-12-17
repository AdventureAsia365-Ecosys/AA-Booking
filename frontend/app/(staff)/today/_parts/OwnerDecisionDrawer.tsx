"use client";
// app/(staff)/today/_parts/OwnerDecisionDrawer.tsx
// AA-1394 (root ADR 0025 decisions 3 and 5) — where the business owner decides: a row of "Only you decide" opens this
// drawer, never an approval from the row itself. Each kind opens the drawer its own page already uses, so the checks
// and the wording are the same as there:
//   bill (approve or pay)   the Supplier bills drawer (BillDrawer: approve, record payout, payout gate)
//   bank                    the supplier's Bank accounts card (call-back note, approve or reject) in a drawer
//   price / clause          the change (now -> new), how long it waited, and Approve, which posts to the row's own
//                           approve endpoint (the API checks the maker-checker rule and the self-approval switches)
// A tour price version has no drawer here: its row is a link to the version (lib/ownerDecisions.ts drawerOf "page").
// In the tech lead's preview every kind opens PreviewDrawer: the item, who decides it, and the link to its own page,
// where his own rights apply. Nothing is approved from the preview.
// After a decision the owner's summary and My work are read again.

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BillDrawer } from "@/app/(staff)/billing/_parts/BillDrawer";
import { SupplierBankTab } from "@/app/(staff)/suppliers/_parts/SupplierBankTab";
import { agencyBillingApi } from "@/lib/api/agencyBilling";
import { agencyPricingApi } from "@/lib/api/agencyPricing";
import { ApiError } from "@/lib/api/client";
import type { Decision } from "@/lib/api/ownerToday";
import { drawerOf } from "@/lib/ownerDecisions";
import { Button, DateText, Drawer, Money, useToast } from "@/ui";
import { Callout } from "@/ui/core/Callout";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./OwnerToday.messages";

type Tr = Translator<typeof MSG.en>;

/** The approve call of a price row or a terms clause (the endpoints of their own pages). */
function approveCall(d: Decision): Promise<unknown> {
  if (d.kind === "tier_discount") return agencyPricingApi.approveDiscount(d.ref);
  if (d.kind === "rate_card") return agencyPricingApi.approveRateCard(d.ref);
  if (d.kind === "assortment") return agencyPricingApi.approveAssortmentRule(d.ref);
  return agencyBillingApi.approveClause(d.ref, d.version ?? 0);
}

function errorText(tr: Tr, err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === "own_row" || err.code === "maker_checker") return tr("You made this change. A second person approves it.");
    if (err.status === 409) return tr("Someone changed or approved it already. The list is refreshed.");
  }
  return tr("Could not approve. {0}", err instanceof Error ? err.message : "");
}

function useRefreshToday() {
  const qc = useQueryClient();
  return () => {
    qc.invalidateQueries({ queryKey: ["owner-today"] });
    qc.invalidateQueries({ queryKey: ["my-work"] });
  };
}

function ChangeLines({ d }: { d: Decision }) {
  const tr = useT(MSG);
  const tx = useTx();
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-type-small" data-testid="owner-decision-change">
      {d.amount && (
        <>
          <dt className="text-muted">{tr("Amount")}</dt>
          <dd>
            <Money amount={d.amount.value} currency={d.amount.currency} strong />
          </dd>
        </>
      )}
      {d.change && (
        <>
          <dt className="text-muted">{tr("Now")}</dt>
          <dd>{d.change.before ? tx(d.change.before) : tr("none")}</dd>
          <dt className="text-muted">{tr("New")}</dt>
          <dd className="font-semibold">{d.change.after ? tx(d.change.after) : tr("none")}</dd>
        </>
      )}
      {d.since && (
        <>
          <dt className="text-muted">{tr("Waiting since")}</dt>
          <dd>
            <DateText value={d.since} />
          </dd>
        </>
      )}
    </dl>
  );
}

/** A price row or a terms clause: the change and Approve. */
function ApproveDrawer({ d, onClose }: { d: Decision; onClose: () => void }) {
  const tr = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const refresh = useRefreshToday();
  const [error, setError] = useState<string | null>(null);
  const approve = useMutation({
    mutationFn: () => approveCall(d),
    onSuccess: () => {
      toast.success(tr("Approved"));
      refresh();
      onClose();
    },
    onError: (err) => {
      setError(errorText(tr, err));
      if (err instanceof ApiError && err.status === 409) refresh();
    },
  });
  const footer = (
    <span className="flex flex-wrap items-center justify-end gap-2">
      <Link href={d.href} className="mr-auto text-type-small font-semibold text-accent-deep hover:underline">
        {tr("Open the full page")}
      </Link>
      <Button variant="ghost" onClick={onClose}>
        {tr("Close")}
      </Button>
      <Button variant="primary" onClick={() => approve.mutate()} disabled={approve.isPending} testId="owner-decision-approve">
        {approve.isPending ? tr("Approving…") : tr("Approve")}
      </Button>
    </span>
  );
  return (
    <Drawer open onClose={onClose} title={tx(d.label)} footer={footer} width={520} testId="owner-decision-drawer">
      <div className="flex flex-col gap-4">
        {d.detail && <p className="text-type-small text-muted">{tx(d.detail)}</p>}
        <ChangeLines d={d} />
        {d.kind === "terms_clause" && d.text && (
          <section aria-label={tr("Version {0}", d.version ?? "")} className="rounded-md border border-line p-3">
            <p className="whitespace-pre-wrap text-type-small">{d.text}</p>
            <p className="mt-2 text-type-caption text-muted">{tr("Agencies see this text once it is approved.")}</p>
          </section>
        )}
        {error && (
          <p role="alert" className="text-type-small text-danger">
            {error}
          </p>
        )}
      </div>
    </Drawer>
  );
}

function BankDrawer({ d, onClose }: { d: Decision; onClose: () => void }) {
  const tr = useT(MSG);
  const refresh = useRefreshToday();
  const close = () => {
    refresh();
    onClose();
  };
  return (
    <Drawer open onClose={close} title={tr("Bank accounts of {0}", d.label)} width={720} testId="owner-decision-bank">
      <ChangeLines d={d} />
      <div className="mt-4">
        <SupplierBankTab supplierRef={d.ref} />
      </div>
    </Drawer>
  );
}

/** The preview: the item and who decides it. No approve control at all, whatever the viewer's own rights are. */
function PreviewDrawer({ d, onClose }: { d: Decision; onClose: () => void }) {
  const tr = useT(MSG);
  const tx = useTx();
  const footer = (
    <span className="flex flex-wrap items-center justify-end gap-2">
      <Link href={d.href} className="mr-auto text-type-small font-semibold text-accent-deep hover:underline">
        {tr("Open the full page")}
      </Link>
      <Button variant="ghost" onClick={onClose}>
        {tr("Close")}
      </Button>
    </span>
  );
  return (
    <Drawer open onClose={onClose} title={tx(d.label)} footer={footer} width={520} testId="owner-decision-preview">
      <div className="flex flex-col gap-4">
        {d.detail && <p className="text-type-small text-muted">{tx(d.detail)}</p>}
        <ChangeLines d={d} />
        {d.text && <p className="whitespace-pre-wrap rounded-md border border-line p-3 text-type-small">{d.text}</p>}
        <Callout tone="info">{tr("Preview only. The business owner decides this item here; nothing can be approved from the preview.")}</Callout>
      </div>
    </Drawer>
  );
}

/** The drawer of the open decision (null: none open). */
export function OwnerDecisionDrawer({ decision, preview, onClose }: { decision: Decision | null; preview: boolean; onClose: () => void }) {
  const refresh = useRefreshToday();
  if (!decision) return null;
  if (preview) return <PreviewDrawer d={decision} onClose={onClose} />;
  const kind = drawerOf(decision.kind);
  if (kind === "bill") {
    const close = () => {
      refresh();
      onClose();
    };
    return <BillDrawer billRef={decision.ref} onClose={close} />;
  }
  if (kind === "bank") return <BankDrawer d={decision} onClose={onClose} />;
  return <ApproveDrawer d={decision} onClose={onClose} />;
}
