"use client";
// app/(staff)/pricing/workbench/_parts/VersionsDrawer.tsx — AA-1091 (bk-054, root ADR 0005b d1 / d2 / d9): the
// Versions tab of a tour in Price setup. Which version prices which dates today, the tour's season calendar, every
// version with its state, and one version at a time: the maker edits their draft (window, label, reason, the price rows
// in the price matrix editor) and submits it; a second person reads the frozen diff (old -> new per row, highlighted
// above the policy threshold, below-floor flagged) and the impact, then approves (the diff's SHA-256 goes with it) or
// rejects with a reason; a published version is withdrawn by a second person after the dialog shows which version then
// prices each date. Buttons follow ui/booking/priceVersions.ts; the API decides (403 maker_checker, 409 diff_changed /
// pending_exists). The tour's season calendar changes through a request with a reason that a second person approves.
// People show by name (ui/booking/priceVersions.ts personText). Text in versions.messages.ts (the page's language).
// AA-1241 (S310, decision D4): the one maker-checker style of Pricing. The maker's draft is a band row (Withdraw) above
// the editor, whose Submit opens the Pricing propose drawer (reason, who approves, "Submit for approval"); a pending
// version waits in the kit PendingBand on top of its diff (Approve / Approve (self) / Reject / Withdraw, reasons up to
// the API's 300 characters; every travel date passed: Reject only), and the list shows the tour's pending versions in
// a band whose rows open them. A published version is withdrawn through a drawer that shows the outcome first.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Plus } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import {
  priceVersionsApi,
  seasonsApi,
  type DiffRow,
  type Person,
  type PlanCalendar,
  type PriceVersion,
  type VersionDetail,
} from "@/lib/api/priceVersions";
import {
  Button,
  DateField,
  Drawer,
  Field,
  Input,
  LightTable,
  LinkButton,
  Money,
  PendingBand,
  Pill,
  Pressable,
  ProposeFormDrawer,
  Select,
  Tabs,
  useCan,
  useStaff,
  useT,
  useToast,
} from "@/ui";
import { draftsFrom, draftsToBody, paxBandLabel, type DraftError, type PriceDraft } from "@/ui/booking/tripPlans";
import { VERSION_TONE, changeText, personText, versionActions, versionBandFlags } from "@/ui/booking/priceVersions";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { PriceMatrixEditor } from "../../../catalog/trip-plans/_parts/PriceMatrixEditor";
import { V, type VersionMessage } from "./versions.messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useSelfApproval } from "@/lib/useSelfApproval";
import { safeDiff, safeImpact } from "@/lib/versionDiff";

type Tab = "components" | "versions";

function errorText(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback;
}

/** AA-1258 (S300 audit J-07): one width for both tabs of a tour's drawer, so switching tabs does not move its edge. */
export const TOUR_DRAWER_WIDTH = 760;

export function PlanTabs({ active, onTab }: { active: Tab; onTab: (tab: Tab) => void }) {
  const t = useT(V);
  return (
    <Tabs
      variant="underline"
      ariaLabel={t("tabVersions")}
      tabs={[
        { key: "components", label: t("tabComponents") },
        { key: "versions", label: t("tabVersions") },
      ]}
      active={active}
      onChange={(k) => onTab(k as Tab)}
      testId="plan-tabs"
    />
  );
}

/** Who made or decided a change: the name, a label for the migration or the catalog sync, the id as a fallback. */
function useWho(): (p: Person | null | undefined) => string {
  const t = useT(V);
  return (p) =>
    personText(p, {
      migration: t("byMigration") as string,
      system: t("bySync") as string,
      seed: t("bySeed") as string,
      nobody: "—",
    });
}

function VersionCard({ v, onOpen }: { v: PriceVersion; onOpen: () => void }) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  const who = useWho();
  return (
    <Pressable onClick={onOpen} testId="version-card">
      <span className="flex w-full min-w-0 flex-col gap-1 rounded-md border border-line bg-card px-3 py-2.5 text-left hover:border-accent-border">
      <span className="flex min-w-0 flex-wrap items-center gap-2">
        <span className="font-semibold text-ink">v{v.version_no}</span>
        <span className="min-w-0 break-words text-body">{v.label}</span>
        <Pill tone={VERSION_TONE[v.status] ?? "neutral"}>{t(`status_${v.status}` as VersionMessage) as string}</Pill>
        {v.source === "import" && <Pill tone="info">{t("source_import")}</Pill>}
      </span>
      <span className="text-xs text-muted">
        {t("window", formatDay(v.travel_from), formatDay(v.travel_to))} · {t("rows", v.row_count)} · {t("by", who(v.created_by))}
      </span>
      {v.reason && <span className="break-words text-xs text-body">{v.reason}</span>}
      </span>
    </Pressable>
  );
}

function DiffView({ detail }: { detail: VersionDetail }) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  // S299: a version bk-054 migrated from the price history froze {"rows": [], "migrated": true}; older diffs lack later
  // fields. safeDiff gives every field a value, so a missing one never crashes the drawer.
  const diff = safeDiff(detail.diff);
  if (!diff) return null;
  if (diff.migrated) {
    return (
      <section className="flex flex-col gap-2" data-testid="version-diff">
        <h3 className="text-[13px] font-semibold text-ink">{t("diffTitle")}</h3>
        <p className="text-xs text-muted" data-testid="version-diff-migrated">{t("migratedDiff")}</p>
      </section>
    );
  }
  const s = diff.summary;
  const impact = safeImpact(detail.impact);
  return (
    <section className="flex flex-col gap-2" data-testid="version-diff">
      <h3 className="text-[13px] font-semibold text-ink">{t("diffTitle")}</h3>
      {s && <p className="text-xs text-muted">{t("diffSummary", s.up, s.down, s.added, s.removed)}</p>}
      {diff.highlightPct !== null && <p className="text-xs text-muted">{t("highlighted", diff.highlightPct)}</p>}
      {diff.componentBasis !== undefined && (
        <p className="text-xs text-body" data-testid="version-basis-note">
          {t(diff.componentBasis ? "componentBasisNote" : "handPriceNote")}
        </p>
      )}
      <div className="rounded-md border border-line">
        <LightTable<DiffRow>
          label={t("diffTitle")}
          rows={diff.rows}
          rowKey={(r) => String(r.position)}
          columns={[
            {
              id: "band",
              header: t("colBand"),
              width: "minmax(0,1.4fr)",
              cell: (r) => (
                <span className={r.highlight ? "font-semibold text-ink" : ""}>
                  {r.channel} · {paxBandLabel(r.pax_min, r.pax_max)}
                  {r.below_floor && (
                    <span className="mt-0.5 block">
                      <Pill tone="danger">{t("belowFloorFlag")}</Pill>
                    </span>
                  )}
                </span>
              ),
            },
            { id: "dates", header: t("colDates"), width: "minmax(0,1.4fr)", cell: (r) => `${formatDay(r.valid_from)} – ${formatDay(r.valid_to)}` },
            { id: "old", header: t("colOld"), numeric: true, cell: (r) => (r.old_amount ? <Money amount={r.old_amount} currency={r.currency} /> : "—") },
            { id: "new", header: t("colNew"), numeric: true, cell: (r) => <Money amount={r.new_amount} currency={r.currency} strong /> },
            {
              id: "change",
              header: t("colChange"),
              numeric: true,
              cell: (r) => <span className={r.highlight ? "font-semibold text-warning" : "text-muted"}>{changeText(r)}</span>,
            },
            ...(diff.componentBasis
              ? [
                  {
                    id: "margin",
                    header: t("colComponentMargin"),
                    numeric: true,
                    cell: (r: DiffRow) => (
                      <span title={r.component_reason} className={r.below_floor ? "font-semibold text-danger" : "text-muted"}>
                        {r.component_margin ? `${(Number(r.component_margin) * 100).toFixed(1)} %` : "—"}
                      </span>
                    ),
                  },
                ]
              : []),
          ]}
        />
      </div>
      {diff.removed.length > 0 && (
        <p className="text-xs text-body">
          {t("removedTitle")}:{" "}
          {diff.removed
            .map((r) => `${r.channel} ${paxBandLabel(r.pax_min, r.pax_max)} ${formatDay(r.valid_from)} – ${formatDay(r.valid_to)}`)
            .join("; ")}
        </p>
      )}
      {impact && (
        <p className="text-xs text-body" data-testid="version-impact">
          {t("impactTitle")}: {t("impact", impact.quotes, impact.departures, impact.b2b)}
        </p>
      )}
    </section>
  );
}

function RowsView({ detail }: { detail: VersionDetail }) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-[13px] font-semibold text-ink">{t("rowsTitle")}</h3>
      <div className="rounded-md border border-line">
        <LightTable
          label={t("rowsTitle")}
          rows={detail.items}
          rowKey={(r) => String(r.position)}
          columns={[
            { id: "band", header: t("colBand"), cell: (r) => `${r.channel} · ${paxBandLabel(r.pax_min, r.pax_max)}${r.season ? ` · ${r.season}` : ""}` },
            { id: "dates", header: t("colDates"), cell: (r) => `${formatDay(r.valid_from)} – ${formatDay(r.valid_to)}` },
            { id: "price", header: t("colPrice"), numeric: true, cell: (r) => <Money amount={r.amount} currency={r.currency} /> },
          ]}
        />
      </div>
    </section>
  );
}

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

/** "v3 · 2027 prices · travel 1 Apr 2027 to 31 Oct 2027", and why only Reject is left when its dates have passed. */
function useVersionTitle(): (v: PriceVersion, passed?: boolean) => string {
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
function DraftBand({ detail, onDone }: { detail: VersionDetail; onDone: () => void }) {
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

function DraftEditor({ detail }: { detail: VersionDetail }) {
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

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["price-versions"] });
    qc.invalidateQueries({ queryKey: ["price-workbench"] });
  };
  const body = (reason: string | null) => {
    const { items, errors } = draftsToBody(rows);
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
    const { errors } = draftsToBody(rows);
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
      <PriceMatrixEditor rows={rows} onChange={setRows} errors={rowErrors} saved={[]} today={today} />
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
function PendingVersionBand({ detail, onDone }: { detail: VersionDetail; onDone: () => void }) {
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
function WithdrawPublished({ detail, onDone }: { detail: VersionDetail; onDone: () => void }) {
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

function VersionPanel({ id, onBack }: { id: string; onBack: () => void }) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  const who = useWho();
  const me = useStaff().cis_user_id;
  const canWrite = useCan("price_version.write");
  const q = useQuery({ queryKey: ["price-versions", "one", id], queryFn: () => priceVersionsApi.get(id) });
  const d = q.data;
  return (
    <div className="flex flex-col gap-4">
      <LinkButton className="self-start" onClick={onBack}>
        <ArrowLeft size={14} /> {t("back")}
      </LinkButton>
      {q.isLoading && <p className="text-[13px] text-muted">{t("loading")}</p>}
      {q.isError && <p className="text-[13px] text-danger">{errorText(q.error, t("loadFailed"))}</p>}
      {d && (
        <>
          <div className="flex min-w-0 flex-col gap-1">
            <span className="flex min-w-0 flex-wrap items-center gap-2">
              <span className="text-[15px] font-semibold text-ink">
                v{d.version_no} · {d.label}
              </span>
              <Pill tone={VERSION_TONE[d.status] ?? "neutral"}>{t(`status_${d.status}` as VersionMessage) as string}</Pill>
            </span>
            <span className="text-xs text-muted">
              {t("window", formatDay(d.travel_from), formatDay(d.travel_to))} · {t("tariffYear")} {d.tariff_year}
              {d.sale_from || d.sale_to ? ` · ${t("sale", formatDay(d.sale_from), formatDay(d.sale_to))}` : ""}
            </span>
            <span className="text-xs text-muted">
              {t("madeBy", who(d.created_by))}
              {d.approved_by ? ` · ${t("approvedBy", who(d.approved_by))}` : ""}
            </span>
            {d.reason && <span className="break-words text-[13px] text-body">{d.reason}</span>}
            {d.rejected_by && <span className="text-xs text-danger">{t("rejectedBy", who(d.rejected_by), d.reject_reason ?? "")}</span>}
            {d.withdrawn_by && <span className="text-xs text-muted">{t("withdrawnBy", who(d.withdrawn_by), d.withdraw_reason ?? "")}</span>}
          </div>
          {d.status === "draft" && d.created_by.id === me && canWrite ? (
            <>
              <DraftBand detail={d} onDone={onBack} />
              <DraftEditor key={d.id + d.row_count} detail={d} />
            </>
          ) : (
            <>
              <PendingVersionBand detail={d} onDone={onBack} />
              <WithdrawPublished detail={d} onDone={onBack} />
              <DiffView detail={d} />
              <RowsView detail={d} />
            </>
          )}
        </>
      )}
    </div>
  );
}

/** The tour's season calendar. AA-1241 (S300 P2-08, D4): a change is proposed in the ProposeFormDrawer (the calendar,
 *  before / after, a required reason) and waits in a kit PendingBand under the field, where a second person
 *  (season.approve) approves or rejects it and the requester may withdraw it (each with the reason the API needs). */
function PlanCalendarField({ sourceId, tourTitle }: { sourceId: string; tourTitle?: string | null }) {
  const t = useT(V);
  const toast = useToast();
  const qc = useQueryClient();
  const who = useWho();
  const me = useStaff().cis_user_id;
  const canAsk = useCan("season.write");
  const canApprove = useCan("season.approve");
  const [target, setTarget] = useState<string | null | undefined>(undefined);
  const [same, setSame] = useState(false);
  const plan = useQuery({ queryKey: ["price-versions", "calendar", sourceId], queryFn: () => priceVersionsApi.planCalendar(sourceId) });
  const calendars = useQuery({
    queryKey: ["season-calendars", "destination"],
    queryFn: () => seasonsApi.calendars("destination"),
    staleTime: 60_000,
  });
  const done = (msg: string) => (out: PlanCalendar) => {
    qc.setQueryData(["price-versions", "calendar", sourceId], out);
    qc.invalidateQueries({ queryKey: ["price-versions", "plan", sourceId] });
    toast.success(msg);
    setTarget(undefined);
  };
  const ask = useMutation({
    mutationFn: ({ id, reason }: { id: string | null; reason: string }) => priceVersionsApi.requestCalendar(sourceId, id, reason),
    onSuccess: done(t("calendarAsked") as string),
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const decide = useMutation({
    mutationFn: ({ action, reason }: { action: "approve" | "reject" | "withdraw"; reason?: string }) =>
      priceVersionsApi.decideCalendar(sourceId, action, reason),
    onSuccess: (out, { action }) => done(t(action === "approve" ? "approved" : action === "reject" ? "rejected" : "withdrawn") as string)(out),
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const run = (action: "approve" | "reject" | "withdraw", reason?: string) => decide.mutateAsync({ action, reason }).catch(() => undefined);
  const data = plan.data;
  const request = data?.request ?? null;
  const current = data?.season_calendar_id ?? null;
  const nameOf = (id: string | null | undefined, name?: string | null) =>
    id ? (name ?? calendars.data?.items.find((c) => c.id === id)?.name ?? id) : (t("calendarNone") as string);
  const mine = !!me && request?.requested_by.id === me;
  return (
    // A group, not a <label>: a label around the button named it after the whole field, so "Propose a change" was not
    // reachable by role (S310 live check). The button keeps its own name.
    <Field as="div" label={t("calendar")} hint={t("calendarHint")}>
      <div className="flex min-w-0 flex-col gap-2" data-testid="plan-calendar">
        <span className="flex min-w-0 flex-wrap items-center gap-2 text-[13px] text-body">
          <span className="min-w-0 break-words font-medium text-ink">{data ? nameOf(current) : "…"}</span>
          {canAsk && data && !request && (
            <Button size="sm" variant="secondary" disabled={ask.isPending} testId="plan-calendar-propose" onClick={() => {
              setSame(false);
              setTarget(current);
            }}>
              {t("calendarPropose")}
            </Button>
          )}
        </span>
        {request && (
          <PendingBand
            testId="plan-calendar-request"
            objectLabel={t("calendar") as string}
            items={[
              {
                id: "calendar",
                title: t("calendarItem", nameOf(request.season_calendar_id, request.season_calendar_name)) as string,
                by: who(request.requested_by),
                at: request.requested_at,
                reason: request.reason,
                mine,
                canApprove,
              },
            ]}
            consequences={{ approve: t("calendarApproveBody", nameOf(request.season_calendar_id, request.season_calendar_name)) as string }}
            reasons={{ reject: { maxLength: REASON_MAX }, withdraw: { maxLength: REASON_MAX } }}
            onApprove={() => run("approve")}
            onReject={(_, reason) => run("reject", reason)}
            onWithdraw={canAsk ? (_, reason) => run("withdraw", reason) : undefined}
          />
        )}
      </div>
      {target !== undefined && data && (
        <ProposeFormDrawer
          onClose={() => setTarget(undefined)}
          title={t("calendarProposeTitle") as string}
          objectLabel={t("calendarTour") as string}
          object={tourTitle || sourceId}
          intro={t("calendarAskBody", nameOf(target))}
          change={{
            before: { calendar: nameOf(current) },
            after: { calendar: nameOf(target) },
            fieldLabels: { calendar: t("calendar") as string },
          }}
          reason={{ required: true, label: t("reasonLabel") as string, maxLength: REASON_MAX }}
          busy={ask.isPending}
          dirty={target !== current}
          error={same ? (t("calendarSame") as string) : null}
          onSubmit={({ reason }) => {
            setSame(target === current);
            if (target !== current) ask.mutate({ id: target, reason });
          }}
        >
          <Field label={t("calendar")} required>
            <Select value={target ?? ""} onChange={(e) => setTarget(e.target.value || null)}>
              <option value="">{t("calendarNone")}</option>
              {(calendars.data?.items ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </Field>
        </ProposeFormDrawer>
      )}
    </Field>
  );
}

/** The tour's versions waiting for approval, on top of the list: each row opens the version, whose diff the approver
 *  reads before deciding it in that version's band (the approval carries the SHA-256 of the diff shown). */
function ListPendingBand({ items, onOpen }: { items: PriceVersion[]; onOpen: (id: string) => void }) {
  const t = useT(V);
  const who = useWho();
  const title = useVersionTitle();
  const me = useStaff().cis_user_id;
  const pending = items.filter((v) => v.status === "pending");
  const today = todayIso();
  return (
    <PendingBand
      testId="versions-pending"
      objectLabel={t("versionObject") as string}
      items={pending.map((v) => ({
        id: v.id,
        title: title(v, v.travel_to < today),
        by: who(v.created_by),
        at: v.submitted_at ?? v.created_at,
        reason: v.reason,
        mine: !!me && v.created_by.id === me,
        onOpen: () => onOpen(v.id),
      }))}
    />
  );
}

export function VersionsDrawer({
  sourceId,
  title,
  onClose,
  onTab,
}: {
  sourceId: string;
  title?: string | null;
  onClose: () => void;
  onTab: (tab: Tab) => void;
}) {
  const t = useT(V);
  const { formatDay } = useBookingFormat();
  const toast = useToast();
  const qc = useQueryClient();
  const canWrite = useCan("price_version.write");
  const [selected, setSelected] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["price-versions", "plan", sourceId], queryFn: () => priceVersionsApi.list(sourceId) });
  const create = useMutation({
    mutationFn: () => priceVersionsApi.create(sourceId, { copy_from: "in_force" }),
    onSuccess: (v) => {
      qc.invalidateQueries({ queryKey: ["price-versions"] });
      setSelected(v.id);
    },
    onError: (err) => toast.error(errorText(err, t("failed"))),
  });
  const data = list.data;
  return (
    <Drawer open onClose={onClose} title={t("title", title ?? sourceId)} width={TOUR_DRAWER_WIDTH}>
      <div className="flex min-w-0 flex-col gap-4" data-testid="versions-drawer">
        <PlanTabs active="versions" onTab={onTab} />
        {selected ? (
          <VersionPanel id={selected} onBack={() => setSelected(null)} />
        ) : (
          <>
            <p className="text-[13px] text-body">{t("intro")}</p>
            {list.isLoading && <p className="text-[13px] text-muted">{t("loading")}</p>}
            {list.isError && <p className="text-[13px] text-danger">{errorText(list.error, t("loadFailed"))}</p>}
            {data && (
              <>
                <section className="flex flex-col gap-1">
                  <h3 className="text-[13px] font-semibold text-ink">{t("inForce")}</h3>
                  {data.in_force.length ? (
                    data.in_force.map((s) => (
                      <span key={`${s.version_id}-${s.from}`} className="text-[13px] text-body">
                        {t("span", s.version_no, formatDay(s.from), formatDay(s.to))}
                      </span>
                    ))
                  ) : (
                    <span className="text-[13px] text-muted">{t("inForceNone")}</span>
                  )}
                </section>
                <PlanCalendarField sourceId={sourceId} tourTitle={title} />
                <section className="flex flex-col gap-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-[13px] font-semibold text-ink">{t("versions")}</h3>
                    {canWrite && (
                      <Button size="sm" variant="primary" disabled={create.isPending} onClick={() => create.mutate()}>
                        <Plus size={13} /> {t("newDraft")}
                      </Button>
                    )}
                  </div>
                  <ListPendingBand items={data.items} onOpen={setSelected} />
                  {data.items.length === 0 && <p className="text-[13px] text-muted">{t("empty")}</p>}
                  {data.items.map((v) => (
                    <VersionCard key={v.id} v={v} onOpen={() => setSelected(v.id)} />
                  ))}
                </section>
              </>
            )}
          </>
        )}
      </div>
    </Drawer>
  );
}
