"use client";
// app/(staff)/agency-billing/_parts/IssueSelected.tsx — AA-1321: "Issue selected" on the Draft invoices. One confirm
// names every draft (agency, kind, what it covers, total) and says how many numbers of each series it takes; then the
// drafts are issued one at a time through the single-invoice route (lib/agencyInvoices issueInOrder), in the list's
// order, each with the due date of its agency's payment terms. A draft in a currency that is not enabled is listed as
// left out and never sent. The result names the issued numbers and says why each other draft was not issued.

import { useRef, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { issueInOrder, issuePlan, type IssueOutcome } from "@/lib/agencyInvoices";
import { KIND_LABEL, agencyBillingApi, invoiceScope, type AgencyInvoice } from "@/lib/api/agencyBilling";
import { Button, ConfirmDialog, Modal, Money } from "@/ui";
import { isCurrencyEnabled } from "@/ui/core/currency";
import { useEnabledCurrencies } from "@/ui/core/useEnabledCurrencies";
import { useLang, useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./IssueSelected.messages";

type Outcome = IssueOutcome<AgencyInvoice>;

function DraftLine({ inv }: { inv: AgencyInvoice }) {
  const tx = useTx();
  const lang = useLang();
  return (
    <>
      <span className="font-semibold text-ink">{inv.agency_name}</span>
      {" · "}{tx(KIND_LABEL[inv.invoice_kind])}{" · "}{invoiceScope(inv, tx, lang)}{" · "}
      <Money amount={inv.total} currency={inv.currency} />
    </>
  );
}

function DraftList({ rows, testId }: { rows: AgencyInvoice[]; testId: string }) {
  return (
    <ul className="mt-2 flex flex-col gap-1.5 text-type-small" data-testid={testId}>
      {rows.map((r) => <li key={r.id}><DraftLine inv={r} /></li>)}
    </ul>
  );
}

function ConfirmBody({ rows, done, busy }: { rows: AgencyInvoice[]; done: number; busy: boolean }) {
  const t = useT(MSG);
  const enabled = useEnabledCurrencies();
  const plan = issuePlan(rows, (c) => isCurrencyEnabled(c, enabled));
  return (
    <>
      <DraftList rows={plan.issue} testId="issue-selected-drafts" />
      <p className="mt-3 text-type-small">
        {t("Numbers taken:")} {plan.bySeries.map((s) => `${s.series} × ${s.count}`).join(", ")}
      </p>
      <p className="text-type-small">
        {t("Total before tax")}{" "}
        {plan.byCurrency.map((c, i) => (
          <span key={c.currency}>{i > 0 && " · "}<Money amount={c.total} currency={c.currency} strong /></span>
        ))}
      </p>
      <p className="text-type-small">{t("Due date of each invoice: from that agency's payment terms")}</p>
      <p className="mt-2">
        {t("Issuing takes the next gap-free invoice number and freezes the issuer, bill-to and tax rule. It cannot be undone: a mistake can only be voided, and the number stays used.")}
      </p>
      {plan.leftOut.length > 0 && (
        <div className="mt-3">
          <p className="text-type-small font-semibold">{t("Left out: the currency is not enabled")}</p>
          <DraftList rows={plan.leftOut} testId="issue-selected-left-out" />
        </div>
      )}
      {busy && <p role="status" className="mt-3 text-type-small">{t("{0} of {1} done. Keep this page open.", done, plan.issue.length)}</p>}
    </>
  );
}

function OutcomeText({ o }: { o: Outcome }) {
  const t = useT(MSG);
  if (o.result === "issued") {
    return (
      <Link href={`/agency-billing/invoices/${o.number ?? o.row.id}`} className="font-semibold whitespace-nowrap">
        {o.number ? t("Issued as {0}", o.number) : t("Issued")}
      </Link>
    );
  }
  if (o.result === "not_tried") return <span className="text-muted">{t("Not tried")}</span>;
  if (o.result === "refused") return <span className="text-danger">{t("Not issued: {0}", o.reason)}</span>;
  return (
    <span className="text-danger">
      {t("No clear answer: {0}", o.reason)}{" "}
      <Link href={`/agency-billing/invoices/${o.row.id}`} className="font-semibold">{t("Check this invoice")}</Link>
    </span>
  );
}

function ResultModal({ outcomes, onClose }: { outcomes: Outcome[]; onClose: () => void }) {
  const t = useT(MSG);
  const issued = outcomes.filter((o) => o.result === "issued").length;
  const stopped = outcomes.some((o) => o.result === "not_tried");
  return (
    <Modal
      open
      onClose={onClose}
      title={t("{0} of {1} invoices issued", issued, outcomes.length)}
      testId="issue-selected-result"
      footer={<div className="flex justify-end"><Button variant="primary" onClick={onClose}>{t("Close")}</Button></div>}
    >
      {stopped && <p className="mb-3 text-type-small">{t("The run stopped at the first error that was not about one draft. The drafts after it were not sent.")}</p>}
      <ul className="flex flex-col gap-3 text-type-small">
        {outcomes.map((o) => (
          <li key={o.row.id} className="[overflow-wrap:anywhere]" data-result={o.result}>
            <span className="block"><DraftLine inv={o.row} /></span>
            <OutcomeText o={o} />
          </li>
        ))}
      </ul>
    </Modal>
  );
}

/** `rows`: the selected drafts (null = closed). `onClose(issued)`: how many were issued (0 after Cancel). */
export function IssueSelected({ rows, onClose }: { rows: AgencyInvoice[] | null; onClose: (issued: number) => void }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const enabled = useEnabledCurrencies();
  const running = useRef(false); // set at once, before a second click can reach the button
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(0);
  const [outcomes, setOutcomes] = useState<Outcome[] | null>(null);

  async function run() {
    if (running.current || !rows) return;
    running.current = true;
    setDone(0);
    setBusy(true);
    const plan = issuePlan(rows, (c) => isCurrencyEnabled(c, enabled));
    const got = await issueInOrder(plan.issue, (r) => agencyBillingApi.issue(r.id), setDone);
    running.current = false;
    setBusy(false);
    setOutcomes(got);
    void qc.invalidateQueries({ queryKey: ["agency-billing"] });
  }

  if (outcomes) {
    return (
      <ResultModal
        outcomes={outcomes}
        onClose={() => {
          setOutcomes(null);
          onClose(outcomes.filter((o) => o.result === "issued").length);
        }}
      />
    );
  }
  return (
    <ConfirmDialog
      open={rows !== null}
      onClose={() => onClose(0)}
      onConfirm={() => void run()}
      title={t("Issue the selected invoices")}
      message={rows && <ConfirmBody rows={rows} done={done} busy={busy} />}
      confirmLabel={t("Issue invoices")}
      busy={busy}
      testId="confirm-issue-selected"
    />
  );
}
