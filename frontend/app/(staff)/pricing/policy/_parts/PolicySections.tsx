"use client";
// app/(staff)/pricing/policy/_parts/PolicySections.tsx — AA-1320: the parameters of Pricing > Policy, one section at a
// time. From 1024 px a rail of links names every section (open changes counted, "Planned" when no code reads any of it
// yet); below it one Select says the same. A row is the name, what it controls, the value in force with its scheduled
// and open change, Change and Details; Details holds the key, the version, the approver, the history and the whole
// guide. Parameters no code reads yet sit in a closed "Planned (n)" fold at the end of their section. While searching,
// every section with a match shows, its fold open, and no rail entry is current. The changes that wait are decided in
// the bands above (PolicyView.tsx), never in a row.

import { useId, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ChevronDown, ChevronRight, History, Pencil } from "lucide-react";
import type { ParamVersion, PolicyParam } from "@/lib/api/policyParams";
import type { SectionGroup } from "@/lib/policySections";
import { Button, EmptyState, ErrorState, Field, Fold, LinkButton, Pill, Section, Select, TableSkeleton, useFormat, useT } from "@/ui";
import { M, type MessageKey } from "./messages";
import { GuideDetails, GuideSummary } from "./PolicyGuide";
import { approverLabel, labelOf, person, STATUS_TONE, useNotEnforcedReason, useShow, type T } from "./policyUi";

/** What a row can open; the drawers live in PolicyView.tsx. */
interface RowActions {
  canWrite: boolean;
  onChange: (p: PolicyParam) => void;
  onHistory: (p: PolicyParam) => void;
}

function sectionText(t: T, prefix: "section" | "sectionHint", section: string): string {
  const key = `${prefix}_${section}` as MessageKey;
  if (key in M.en) return t(key) as string;
  return prefix === "section" ? section : "";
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

/** Every scheduled change in the order it takes effect, then the open change and why it waits. AA-1241 (S310): no row
 *  carries a decision or withdraw button; the bands above the sections do. */
function ChangeCell({ p }: { p: PolicyParam }) {
  const t = useT(M);
  const show = useShow();
  const open = p.open;
  return (
    <>
      {p.scheduled.map((s) => (
        <span key={s.id} className="break-words text-type-small text-body">
          {t("scheduledChange", show(p, s.value), s.effective_from)}
        </span>
      ))}
      {open && (
        <span className="flex min-w-0 flex-col items-start gap-1">
          <span className="flex flex-wrap items-center gap-1.5 text-type-small text-body">
            <Pill tone={STATUS_TONE[open.status]}>{t(`status_${open.status}` as MessageKey) as string}</Pill>
            <span className="min-w-0 break-words">{t("openChange", show(p, open.value), open.effective_from)}</span>
          </span>
          <span className="break-words text-xs text-muted">{open.reason}</span>
          <OpenNote p={p} open={open} t={t} />
        </span>
      )}
    </>
  );
}

function ParamCell({ p, nameId }: { p: PolicyParam; nameId: string }) {
  const t = useT(M);
  const reason = useNotEnforcedReason()(p);
  return (
    <div className="flex min-w-0 flex-col gap-0.5 md:col-span-2 xl:col-span-1">
      <span id={nameId} className="break-words text-type-body font-medium text-ink">
        {labelOf(t, p)}
      </span>
      <GuideSummary param={p} />
      {!p.in_use && (
        <span className="break-words text-xs text-muted" data-testid={`policy-enforced-${p.key}`}>
          {reason ? t("notEnforcedWhy", reason) : t("notEnforced")}
        </span>
      )}
    </div>
  );
}

function ValueCell({ p }: { p: PolicyParam }) {
  const t = useT(M);
  const show = useShow();
  return (
    <div className="flex min-w-0 flex-col items-start gap-1">
      {p.current ? (
        <span className="max-w-full break-words text-type-body font-semibold text-ink" data-testid={`policy-value-${p.key}`}>
          <span className="sr-only">{t("colValue")}: </span>
          {show(p, p.current.value)}
        </span>
      ) : (
        <span className="text-type-small text-danger">{t("noValue")}</span>
      )}
      <ChangeCell p={p} />
    </div>
  );
}

function ActionsCell({ p, nameId, detailsId, details, onDetails, actions }: {
  p: PolicyParam;
  nameId: string;
  detailsId: string;
  details: boolean;
  onDetails: () => void;
  actions: RowActions;
}) {
  const t = useT(M);
  // Locked while a change is open (the API answers 409 open_version); the tooltip says why.
  const locked = p.open ? (t("lockedOpen", t(`status_${p.open.status}` as MessageKey) as string) as string) : undefined;
  const Icon = details ? ChevronDown : ChevronRight;
  return (
    <div className="flex flex-wrap items-center gap-4 self-start text-type-small">
      {actions.canWrite && (
        <span title={locked} data-testid={`policy-change-${p.key}`}>
          <Button size="sm" variant="secondary" aria-describedby={nameId} onClick={() => actions.onChange(p)} disabled={!!p.open} title={locked}>
            <Pencil size={13} /> {t("change")}
          </Button>
        </span>
      )}
      <LinkButton aria-expanded={details} aria-controls={details ? detailsId : undefined} aria-describedby={nameId} onClick={onDetails}>
        <Icon size={13} aria-hidden /> {t("details")}
      </LinkButton>
    </div>
  );
}

function DetailFact({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <div className="flex min-w-0 flex-col" data-testid={testId}>
      <dt className="text-xs font-semibold text-ink">{label}</dt>
      <dd className="m-0 break-words text-xs text-body">{children}</dd>
    </div>
  );
}

function ParamDetails({ p, id, nameId, onHistory }: { p: PolicyParam; id: string; nameId: string; onHistory: () => void }) {
  const t = useT(M);
  return (
    <div id={id} className="flex min-w-0 flex-col items-start gap-3 md:col-span-2 xl:col-span-3" data-testid={`policy-details-${p.key}`}>
      <dl className="m-0 flex flex-wrap gap-x-8 gap-y-2">
        <DetailFact label={t("detailKey") as string}>
          <code className="break-all">{p.key}</code>
        </DetailFact>
        {p.current && (
          <DetailFact label={t("colValue") as string}>
            {t("version", p.current.version_no)} · {t("since", p.current.effective_from)}
          </DetailFact>
        )}
        <DetailFact label={t("colApprover") as string}>{approverLabel(t, p)}</DetailFact>
        {p.in_use && (
          <DetailFact label={t("detailUse") as string} testId={`policy-enforced-${p.key}`}>
            {t("inUse")}
          </DetailFact>
        )}
      </dl>
      <LinkButton aria-describedby={nameId} onClick={onHistory}>
        <History size={13} aria-hidden /> {t("history")}
      </LinkButton>
      <GuideDetails param={p} testId={`policy-guide-${p.key}`} />
    </div>
  );
}

function ParamRow({ p, actions }: { p: PolicyParam; actions: RowActions }) {
  const [details, setDetails] = useState(false);
  const id = useId();
  const nameId = `${id}-name`;
  const detailsId = `${id}-details`;
  return (
    <li
      className="grid gap-x-5 gap-y-2 px-5 py-3 md:grid-cols-[minmax(0,1fr)_auto] xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)_auto]"
      data-testid={`policy-row-${p.key}`}
    >
      <ParamCell p={p} nameId={nameId} />
      <ValueCell p={p} />
      <ActionsCell p={p} nameId={nameId} detailsId={detailsId} details={details} onDetails={() => setDetails((o) => !o)} actions={actions} />
      {details && <ParamDetails p={p} id={detailsId} nameId={nameId} onHistory={() => actions.onHistory(p)} />}
    </li>
  );
}

function ParamRows({ params, actions }: { params: PolicyParam[]; actions: RowActions }) {
  return (
    <ul className="m-0 flex list-none flex-col divide-y divide-line p-0">
      {params.map((p) => (
        <ParamRow key={p.key} p={p} actions={actions} />
      ))}
    </ul>
  );
}

function PolicySection({ g, query, actions }: { g: SectionGroup; query: string; actions: RowActions }) {
  const t = useT(M);
  return (
    <Section title={sectionText(t, "section", g.section)} description={sectionText(t, "sectionHint", g.section) || undefined} padded={false}>
      <div data-testid={`policy-section-${g.section}`}>
        {g.used.length > 0 && <ParamRows params={g.used} actions={actions} />}
        {g.allPlanned && <p className="px-5 pt-3 text-type-small text-body">{t("allPlanned")}</p>}
        {g.planned.length > 0 && (
          <div className={g.used.length > 0 ? "border-t border-line" : undefined}>
            {/* A new search opens the fold again: a match must not stay hidden in it. */}
            <Fold key={query} startOpen={!!query} testId="policy-planned" inset label={t("plannedCount", g.planned.length)}>
              <ParamRows params={g.planned} actions={actions} />
            </Fold>
          </div>
        )}
      </div>
    </Section>
  );
}

/** What a section's entry says after its name: the open changes waiting in it, and "Planned" when nothing is used. */
function sectionMarks(t: T, g: SectionGroup): string[] {
  const marks = g.waiting ? [t("waitingCount", g.waiting) as string] : [];
  return g.allPlanned ? [...marks, t("planned") as string] : marks;
}

interface PickerProps {
  groups: SectionGroup[];
  /** The open section; null while searching. */
  current: string | null;
  onPick: (section: string) => void;
}

function RailItem({ g, on, onPick }: { g: SectionGroup; on: boolean; onPick: (section: string) => void }) {
  const t = useT(M);
  return (
    <li>
      {/* onNavigate: a plain click goes through the page's one URL writer; a new tab uses the href. */}
      <Link
        href={`/pricing/policy?section=${encodeURIComponent(g.section)}`}
        prefetch={false}
        onNavigate={(e) => {
          e.preventDefault();
          onPick(g.section);
        }}
        aria-current={on ? "true" : undefined}
        className={`flex flex-col rounded-md px-3 py-1.5 text-type-small hover:bg-panel hover:text-ink ${on ? "bg-panel font-semibold text-ink" : "text-body"}`}
      >
        <span>{sectionText(t, "section", g.section)}</span>
        {sectionMarks(t, g).map((mark) => (
          <span key={mark} className="text-xs font-normal text-muted">
            {mark}
          </span>
        ))}
      </Link>
    </li>
  );
}

function SectionRail({ groups, current, onPick }: PickerProps) {
  const t = useT(M);
  return (
    <nav aria-label={t("sectionsLabel") as string} className="hidden lg:block" data-testid="policy-rail">
      <ul className="sticky top-4 m-0 flex list-none flex-col gap-1 p-0">
        {groups.map((g) => (
          <RailItem key={g.section} g={g} on={g.section === current} onPick={onPick} />
        ))}
      </ul>
    </nav>
  );
}

function SectionSelect({ groups, current, onPick }: PickerProps) {
  const t = useT(M);
  const options = groups.map((g) => ({ value: g.section, label: [sectionText(t, "section", g.section), ...sectionMarks(t, g)].join(" · ") }));
  return (
    <div className="lg:hidden" data-testid="policy-pick">
      <Field label={t("sectionLabel") as string}>
        <Select
          value={current ?? ""}
          onChange={(e) => e.target.value && onPick(e.target.value)}
          options={options}
          placeholder={current ? undefined : (t("sectionSearch") as string)}
          style={{ width: "100%" }}
        />
      </Field>
    </div>
  );
}

/** The first load, a failed load (with Retry) and an answer without parameters. */
export function PolicyListState({ loading, error, onRetry }: { loading: boolean; error: string | null; onRetry: () => void }) {
  const t = useT(M);
  const empty = <EmptyState title={t("emptyTitle") as string} description={t("emptyHint") as string} />;
  return (
    <Section title={t("sectionParams")} testId="policy-list-state">
      {loading ? <TableSkeleton cols={3} /> : error ? <ErrorState message={error} onRetry={onRetry} /> : empty}
    </Section>
  );
}

/** The section picker and the sections `shown`: the open one, or every section with a match while `query` is set. */
export function PolicySections({ groups, shown, query, onPick, ...actions }: RowActions & {
  groups: SectionGroup[];
  shown: SectionGroup[];
  query: string;
  onPick: (section: string) => void;
}) {
  const top = useRef<HTMLDivElement>(null);
  const current = query ? null : (shown[0]?.section ?? null);
  const pick = (section: string) => {
    // Picked from far down a long section: the next one starts at its first row, not at the same scroll offset.
    // <main> scrolls below the top bar, so "out of sight" is measured from its edge.
    const edge = top.current?.closest("main")?.getBoundingClientRect().top ?? 0;
    if (top.current && top.current.getBoundingClientRect().top < edge) top.current.scrollIntoView({ block: "start" });
    onPick(section);
  };
  return (
    <div ref={top} className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[200px_minmax(0,1fr)]" data-testid="policy-sections">
      <SectionRail groups={groups} current={current} onPick={pick} />
      <SectionSelect groups={groups} current={current} onPick={pick} />
      <div className="flex min-w-0 flex-col gap-5">
        {shown.map((g) => (
          <PolicySection key={g.section} g={g} query={query} actions={actions} />
        ))}
      </div>
    </div>
  );
}
