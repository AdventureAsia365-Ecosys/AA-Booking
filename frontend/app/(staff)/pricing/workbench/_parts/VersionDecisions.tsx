"use client";
// app/(staff)/pricing/workbench/_parts/VersionDecisions.tsx — AA-1241 (S310, decision D4): the decisions of one price
// list version in Price setup, moved out of VersionsDrawer.tsx (the file limit). The one maker-checker style of
// Pricing: the maker's draft is a band row (Withdraw) above the editor, whose Submit opens the Pricing propose drawer;
// a pending version waits in the kit PendingBand on top of its diff (Approve with the diff's SHA-256, Approve (self)
// for the business owner, Reject and Withdraw with the API's 300-character reason; every travel date passed: Reject
// only, ui/booking/priceVersions.ts versionBandFlags); a published version is withdrawn by a second person through a
// drawer that shows which version then prices each date. The API decides (403 maker_checker, 409 diff_changed).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { priceVersionsApi, type Person, type PriceVersion, type VersionDetail } from "@/lib/api/priceVersions";
import { Button, DateField, Field, Input, PendingBand, ProposeFormDrawer, useCan, useStaff, useT, useToast } from "@/ui";
import { draftsFrom, draftsToBody, type DraftError, type PriceDraft } from "@/ui/booking/tripPlans";
import { personText, versionActions, versionBandFlags } from "@/ui/booking/priceVersions";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { PriceMatrixEditor } from "../../../catalog/trip-plans/_parts/PriceMatrixEditor";
import { V } from "./versions.messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useSelfApproval } from "@/lib/useSelfApproval";

export function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

/** Who made or decided a change: the name, a label for the migration or the catalog sync, the id as a fallback. */
export function useWho(): (p: Person | null | undefined) => string {
  const t = useT(V);
  return (p) =>
    personText(p, {
      migration: t("byMigration") as string,
      system: t("bySync") as string,
      seed: t("bySeed") as string,
      nobody: "—",
    });
}

export function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

/** "v3 · 2027 prices · travel 1 Apr 2027 to 31 Oct 2027", and why only Reject is left when its dates have passed. */
export function useVersionTitle(): (v: PriceVersion, passed?: boolean) => string {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  return (v, passed = false) => {
    const text = t("versionItem", v.version_no, v.label, formatDay(v.travel_from), formatDay(v.travel_to)) as string;
    return passed ? `${text} · ${t("versionPassed") as string}` : text;
  };
}

/** One write on a version (approve, reject or withdraw): toast, refresh, back to the list. Errors are a toast and the
 *  promise settles, so the band's confirm and buttons come back. */
function useVersionAct(detail: VersionDetail, onDone: () => void) {
  const t = useT(V);
  const toast = useToast();
  const qc = useQueryClient();
  const act = useMutation({
    mutationFn: ({ action, reason }: { action: "approve" | "reject" | "withdraw"; reason: string }) => {
      if (action === "approve") return priceVersionsApi.approve(detail.id, detail.diff_sha256 ?? "");
      if (action === "reject") return priceVersionsApi.reject(detail.id, reason);
      return priceVersionsApi.withdraw(detail.id, reason);
    },
    onSuccess: (_, { action }) => {
      toast.success(t(action === "approve" ? "approved" : action === "reject" ? "rejected" : "withdrawn"));
      qc.invalidateQueries({ queryKey: ["price-versions"] });
      qc.invalidateQueries({ queryKey: ["price-workbench"] });
      onDone();
    },
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const run = (action: "approve" | "reject" | "withdraw", reason = "") => act.mutateAsync({ action, reason }).catch(() => undefined);
  return { run, busy: act.isPending };
}

/** AA-1241 (S310): the maker's own draft is a row of a band above the editor, like a pending change: Withdraw (with
 *  the reason the API needs) behind the kit confirm. The editor keeps Save draft and opens the propose drawer. */
export function DraftBand({ detail, onDone }: { detail: VersionDetail; onDone: () => void }) {
  const t = useT(V);
  const who = useWho();
  const title = useVersionTitle();
  const { run, busy } = useVersionAct(detail, onDone);
  return (
    <PendingBand
      testId="version-draft-band"
      title={() => t("draftBandTitle")}
      objectLabel={t("versionObject") as string}
      items={[
        {
          id: detail.id,
          title: title(detail),
          by: who(detail.created_by),
          at: detail.created_at,
          approver: t("draftWaits") as string,
          mine: true,
        },
      ]}
      busyId={busy ? detail.id : null}
      consequences={{ withdraw: t("draftWithdrawBody") }}
      reasons={{ withdraw: { label: t("reasonLabel") as string, maxLength: REASON_MAX } }}
      onWithdraw={(_, reason) => run("withdraw", reason)}
    />
  );
}

export function DraftEditor({ detail }: { detail: VersionDetail }) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  const toast = useToast();
  const qc = useQueryClient();
  const [facts, setFacts] = useState({
    label: detail.label,
    tariff_year: String(detail.tariff_year),
    travel_from: detail.travel_from,
    travel_to: detail.travel_to,
    sale_from: detail.sale_from ?? "",
    sale_to: detail.sale_to ?? "",
  });
  const [rows, setRows] = useState<PriceDraft[]>(() => draftsFrom(detail.items));
  const [rowErrors, setRowErrors] = useState<DraftError[]>([]);
  const [below, setBelow] = useState("");
  const [needBelow, setNeedBelow] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [proposeError, setProposeError] = useState<string | null>(null);

  const window = { from: facts.travel_from, to: facts.travel_to };
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["price-versions"] });
    qc.invalidateQueries({ queryKey: ["price-workbench"] });
  };
  const body = (reason: string | null) => {
    const { items, errors } = draftsToBody(rows, window);
    setRowErrors(errors);
    if (errors.length) throw new Error(t("fixRows", errors.length));
    return {
      label: facts.label.trim() || null,
      tariff_year: Number(facts.tariff_year) || null,
      travel_from: facts.travel_from,
      travel_to: facts.travel_to,
      sale_from: facts.sale_from || null,
      sale_to: facts.sale_to || null,
      reason,
      items,
      below_floor_reason: below.trim() || null,
    };
  };
  const needsBelow = (err: unknown) => {
    if (err instanceof ApiError && err.code === "override_reason_required") setNeedBelow(true);
  };
  const save = useMutation({
    mutationFn: () => priceVersionsApi.save(detail.id, body(detail.reason)),
    onSuccess: () => {
      toast.success(t("saved"));
      refresh();
    },
    onError: (err) => {
      needsBelow(err);
      toast.error(errorText(err, t("failed")));
    },
  });
  // AA-1241 (S310): Submit is the Pricing propose drawer (the reason the approver reads first, who approves, "Submit
  // for approval"), the same as every other price change. The rows are saved with the reason, then submitted.
  const submit = useMutation({
    mutationFn: async (reason: string) => {
      await priceVersionsApi.save(detail.id, body(reason));
      return priceVersionsApi.submit(detail.id, reason);
    },
    onSuccess: () => {
      toast.success(t("submitted"));
      setProposing(false);
      refresh();
    },
    onError: (err) => {
      needsBelow(err);
      setProposeError(errorText(err, t("failed")));
    },
  });
  const openPropose = () => {
    const { errors } = draftsToBody(rows, window);
    setRowErrors(errors);
    if (errors.length) {
      toast.error(t("fixRows", errors.length));
      return;
    }
    setProposeError(null);
    setProposing(true);
  };
  const busy = save.isPending || submit.isPending;
  const today = todayIso();
  const belowField = needBelow && (
    <Field label={t("belowFloor")} required>
      <Input maxLength={REASON_MAX} value={below} onChange={(e) => setBelow(e.target.value)} />
    </Field>
  );
  return (
    <div className="flex flex-col gap-4" data-testid="version-draft">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field label={t("label")}>
          <Input maxLength={80} value={facts.label} onChange={(e) => setFacts({ ...facts, label: e.target.value })} />
        </Field>
        <Field label={t("tariffYear")}>
          <Input inputMode="numeric" value={facts.tariff_year} onChange={(e) => setFacts({ ...facts, tariff_year: e.target.value })} />
        </Field>
        <Field label={t("travelFrom")}>
          <DateField value={facts.travel_from} onChange={(v) => setFacts({ ...facts, travel_from: v })} aria-label={t("travelFrom")} />
        </Field>
        <Field label={t("travelTo")}>
          <DateField value={facts.travel_to} min={facts.travel_from} onChange={(v) => setFacts({ ...facts, travel_to: v })} aria-label={t("travelTo")} />
        </Field>
        <Field label={t("saleFrom")}>
          <DateField value={facts.sale_from} onChange={(v) => setFacts({ ...facts, sale_from: v })} aria-label={t("saleFrom")} />
        </Field>
        <Field label={t("saleTo")}>
          <DateField value={facts.sale_to} onChange={(v) => setFacts({ ...facts, sale_to: v })} aria-label={t("saleTo")} />
        </Field>
      </div>
      <PriceMatrixEditor rows={rows} onChange={setRows} errors={rowErrors} saved={[]} today={today} window={window} />
      {belowField}
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={busy} onClick={() => save.mutate()}>
          {t("saveDraft")}
        </Button>
        <Button variant="primary" disabled={busy} onClick={openPropose} testId="version-propose">
          {t("submit")}
        </Button>
      </div>
      {proposing && (
        <ProposeFormDrawer
          testId="version-propose-drawer"
          onClose={() => setProposing(false)}
          title={t("submitTitle", detail.version_no) as string}
          objectLabel={t("versionObject") as string}
          object={`v${detail.version_no} · ${facts.label.trim() || detail.label}`}
          intro={t("submitIntro", rows.length, formatDay(facts.travel_from), formatDay(facts.travel_to))}
          reason={{ required: true, label: t("reason") as string, maxLength: REASON_MAX, initial: detail.reason ?? "" }}
          busy={submit.isPending}
          error={proposeError}
          onSubmit={({ reason }) => {
            setProposeError(null);
            submit.mutate(reason);
          }}
        >
          {belowField || null}
        </ProposeFormDrawer>
      )}
    </div>
  );
}

/** AA-1241 (S310): a pending version waits in the kit PendingBand on top of its diff, the one maker-checker style of
 *  Pricing: a second person approves (with the SHA-256 of the diff shown below) or rejects it with a reason, its maker
 *  withdraws it with a reason, and the business owner may approve her own (flagged). Every travel date before today:
 *  Reject only. The API decides (403 maker_checker, 409 diff_changed). */
export function PendingVersionBand({ detail, onDone }: { detail: VersionDetail; onDone: () => void }) {
  const t = useT(V);
  const who = useWho();
  const title = useVersionTitle();
  const me = useStaff().cis_user_id;
  const actions = versionActions(detail, me, useCan("price_version.write"), useCan("price_version.approve"), useSelfApproval().approve);
  const { run, busy } = useVersionAct(detail, onDone);
  if (detail.status !== "pending") return null;
  const f = versionBandFlags(detail, actions, me, todayIso());
  return (
    <PendingBand
      testId="version-pending"
      objectLabel={t("versionObject") as string}
      items={[
        {
          id: detail.id,
          title: title(detail, f.passed),
          by: who(detail.created_by),
          at: detail.submitted_at ?? detail.created_at,
          reason: detail.reason,
          mine: f.mine,
          canApprove: f.canApprove,
          canReject: f.canReject,
          selfApprove: f.selfApprove,
        },
      ]}
      busyId={busy ? detail.id : null}
      consequences={{ approve: t("approveBody"), reject: t("rejectBody"), withdraw: t("withdrawPendingBody") }}
      reasons={{ reject: { maxLength: REASON_MAX }, withdraw: { label: t("reasonLabel") as string, maxLength: REASON_MAX } }}
      onApprove={() => run("approve")}
      onReject={(_, reason) => run("reject", reason)}
      onWithdraw={f.canWithdraw ? (_, reason) => run("withdraw", reason) : undefined}
    />
  );
}

/** A second person takes a published version out of force (d2): the drawer shows which version then prices each date
 *  and which dates can no longer be quoted, and asks for the reason. It takes effect at once (no second approval). */
export function WithdrawPublished({ detail, onDone }: { detail: VersionDetail; onDone: () => void }) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  const me = useStaff().cis_user_id;
  const actions = versionActions(detail, me, useCan("price_version.write"), useCan("price_version.approve"));
  const [open, setOpen] = useState(false);
  const { run, busy } = useVersionAct(detail, onDone);
  const preview = useQuery({
    queryKey: ["price-versions", "withdraw-preview", detail.id],
    queryFn: () => priceVersionsApi.withdrawPreview(detail.id),
    enabled: open,
  });
  if (detail.status !== "published" || !actions.includes("withdraw")) return null;
  const after = preview.data && (
    <span className="flex flex-col gap-0.5 text-xs text-body" data-testid="withdraw-preview">
      <span className="font-semibold">{t("withdrawPreview")}</span>
      {preview.data.priced_by.map((p) => (
        <span key={`${p.version_id}-${p.from}`}>{t("pricedBy", p.version_no, formatDay(p.from), formatDay(p.to))}</span>
      ))}
      {preview.data.unquotable.map((g) => (
        <span key={g.from} className="text-danger">
          {t("unquotable", formatDay(g.from), formatDay(g.to))}
        </span>
      ))}
      {!preview.data.priced_by.length && !preview.data.unquotable.length && <span>{t("nothingElse")}</span>}
    </span>
  );
  return (
    <>
      <Button size="sm" variant="secondary" className="self-start" onClick={() => setOpen(true)} testId="version-withdraw-published">
        {t("withdrawPublished")}
      </Button>
      {open && (
        <ProposeFormDrawer
          testId="version-withdraw-drawer"
          onClose={() => setOpen(false)}
          title={t("withdrawPublishedTitle", detail.version_no) as string}
          objectLabel={t("versionObject") as string}
          object={`v${detail.version_no} · ${detail.label}`}
          intro={t("withdrawBody")}
          preview={after || undefined}
          reason={{ required: true, label: t("reasonLabel") as string, maxLength: REASON_MAX }}
          whoCanApprove={t("withdrawPublishedWho")}
          submitLabel={t("withdraw") as string}
          busy={busy}
          onSubmit={({ reason }) => void run("withdraw", reason)}
        />
      )}
    </>
  );
}
