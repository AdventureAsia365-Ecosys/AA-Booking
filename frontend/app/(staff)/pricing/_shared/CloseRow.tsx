"use client";

// app/(staff)/pricing/_shared/CloseRow.tsx — S280 (AA-1096, bk-058): Reject / Withdraw of a pending pricing rule, FX
// rate or cancellation fee schedule, and the line that says who closed a row. The buttons follow the API's per-row
// `can_reject` (a second person, with a reason) and `can_withdraw` (the maker); the API decides (403 own_row /
// not_maker, 409 already_approved / already_decided). Used by Pricing rules & FX and Pricing › Policy › Cancellation
// fees; a closed row keeps its day (the unique day of a row), so the dialogs say to enter the correction on another day.
// AA-1241 (S300 UI audit P2-08, decision D4): the pending rows of these pages rise into one kit PendingBand on top of
// their table (`PolicyPendingBand`): Approve, Reject (with a reason) and Withdraw each behind the kit confirm, the same
// style as every Pricing page. The table keeps the status pill and who closed a row.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { pricingPolicyApi, type ClosableKind, type ClosableRow } from "@/lib/api/pricingPolicy";
import { PendingBand, useT, useToast } from "@/ui";
import { REASON_MAX, pendingItems } from "@/ui/booking/proposePricing";
import { C, type CKey } from "./closeRow.messages";

type CT = ReturnType<typeof useT<typeof C.en>>;

const CODES: Record<string, CKey> = {
  own_row: "errOwnRow",
  not_maker: "errNotMaker",
  already_approved: "errAlreadyApproved",
  already_decided: "errAlreadyDecided",
  reason_required: "errReason",
  rule_not_found: "errGone",
  fx_rate_not_found: "errGone",
  cancellation_policy_not_found: "errGone",
};
const REFRESH = new Set(["already_approved", "already_decided", "rule_not_found", "fx_rate_not_found", "cancellation_policy_not_found"]);

export function closeErrorText(t: CT, err: unknown): string {
  if (!(err instanceof ApiError)) return err instanceof Error ? err.message : String(err);
  const key = CODES[err.code];
  if (key) return t(key) as string;
  if (err.fieldErrors.length) return t("errReason") as string;
  return t("errGeneric", err.code || String(err.status)) as string;
}

/** The kit PendingBand of a rules, FX or cancellation-fee table: Withdraw and Reject call the S280 close routes, Approve
 *  the page's own approve call (`approve`), each after the kit confirm; the API decides and its refusal is a toast. */
export function PolicyPendingBand<T extends ClosableRow>({
  kind, rows, what, approve, approveError, objectLabel, testId, className = "mb-3",
}: {
  kind: ClosableKind;
  rows: T[];
  what: (row: T) => string;
  approve: (row: T) => Promise<unknown>;
  /** The page's words for an approve refusal (its own codes); the close words otherwise. */
  approveError?: (err: unknown) => string;
  objectLabel: string;
  testId?: string;
  /** Spacing around the band (only drawn while a row is pending). */
  className?: string;
}) {
  const t = useT(C);
  const qc = useQueryClient();
  const toast = useToast();
  const byId = new Map(rows.map((r) => [r.id, r]));
  const close = useMutation({
    mutationFn: ({ id, step, reason }: { id: string; step: "reject" | "withdraw"; reason: string }) =>
      step === "reject" ? pricingPolicyApi.rejectRow(kind, id, reason) : pricingPolicyApi.withdrawRow(kind, id),
    onSuccess: (_, { step }) => {
      qc.invalidateQueries({ queryKey: ["pricing"] });
      toast.success(t(step === "reject" ? "rejected" : "withdrawn") as string);
    },
  });
  const guard = async (run: () => Promise<unknown>, words: (err: unknown) => string = (err) => closeErrorText(t, err)) => {
    try {
      await run();
    } catch (err) {
      if (err instanceof ApiError && REFRESH.has(err.code)) qc.invalidateQueries({ queryKey: ["pricing"] });
      toast.error(words(err));
    }
  };
  const items = pendingItems(rows, what, t("dayPassedShort") as string);
  if (items.length === 0) return null;
  return (
    <div className={className}>
    <PendingBand
      testId={testId}
      objectLabel={objectLabel}
      items={items}
      consequences={{ withdraw: t("dayStaysTaken") as string, reject: t("dayStaysTakenReject") as string }}
      reasons={{ reject: { maxLength: REASON_MAX } }}
      onWithdraw={(i) => guard(() => close.mutateAsync({ id: i.id, step: "withdraw", reason: "" }))}
      onReject={(i, reason) => guard(() => close.mutateAsync({ id: i.id, step: "reject", reason }))}
      onApprove={(i) => {
        const row = byId.get(i.id);
        return row ? guard(() => approve(row), approveError) : undefined;
      }}
    />
    </div>
  );
}

/** "Rejected by <name>: <reason>" / "Withdrawn by <name>" under a closed row; nothing for any other row. */
export function ClosedNote({ row }: { row: ClosableRow }) {
  const t = useT(C);
  if (row.status !== "rejected" && row.status !== "withdrawn") return null;
  const who = row.closed_by ? (row.closed_by.name ?? row.closed_by.id) : "—";
  const text = row.status === "rejected" ? t("closedRejected", who, row.close_reason ?? "") : t("closedWithdrawn", who);
  return <span className="block max-w-[260px] break-words text-xs leading-snug text-muted">{text as string}</span>;
}
