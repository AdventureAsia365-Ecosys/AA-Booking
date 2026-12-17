"use client";
// app/(staff)/today/_parts/OwnerDecisions.tsx
// AA-1394 (root ADR 0025 decision 5, Note S308) — "Only you decide", first on the business owner's Today: tour price
// versions, supplier payouts and bills, supplier bank-detail changes, agency terms, agency prices and billing-detail changes, each queue
// counted like its list page (GET /booking/today/owner `decide`). A row shows who it is for, the amount (USD, from
// the bill's own rate), how long it has waited and the change; it is a button that opens the drawer where she decides
// (OwnerDecisionDrawer), never an approval on the row. A tour price version is a link to that version instead: its
// approval needs the diff on screen. In the tech lead's preview the drawer only shows the item. A queue with more than its five named rows links to its list
// ("Open all N"). Under the queues, the CIS row "Tour content to approve (CIS)": a link without a number until the
// cross-app counts ship (root ADR 0025 decision 6).

import Link from "next/link";
import { useState } from "react";
import type { Decision, DecisionQueue, PriceChange } from "@/lib/api/ownerToday";
import { QUEUE_TITLES, drawerOf, moreInQueue, priceChangeWords, waitedDays, waitingTotal } from "@/lib/ownerDecisions";
import { CIS_REVIEW_PATH } from "@/lib/config";
import { ErrorState, ManagedInCisLink, Money, Pressable, Section } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useTx } from "@/ui/local/useTx";
import { OwnerDecisionDrawer } from "./OwnerDecisionDrawer";
import { MSG } from "./OwnerToday.messages";

type Tr = Translator<typeof MSG.en>;

function waitedText(tr: Tr, d: Decision, now: number): string | null {
  const days = waitedDays(d.since, now);
  if (days === null) return null;
  return days === 0 ? tr("Waiting since today") : tr("Waiting {0} days", days);
}

function AmountCell({ d }: { d: Decision }) {
  const tr = useT(MSG);
  if (!d.amount) return null;
  if (d.amount.usd !== null) return <Money amount={d.amount.usd} currency="USD" strong />;
  return (
    <span className="flex flex-col items-end">
      <Money amount={d.amount.value} currency={d.amount.currency} strong />
      <span className="text-type-caption text-muted">{tr("no USD rate on the bill")}</span>
    </span>
  );
}

function ChangeText({ d }: { d: Decision }) {
  const tr = useT(MSG);
  const tx = useTx();
  if (!d.change) return null;
  return (
    <span className="text-type-caption text-body">
      {tr("now: {0}", d.change.before ? tx(d.change.before) : tr("none"))} → {tr("new: {0}", d.change.after ? tx(d.change.after) : tr("none"))}
    </span>
  );
}

/** "Version 3, travel 1 Apr 2027 to 31 Oct 2027", then what changes: the counts, and the price before and after when it
 *  is a single one. */
function PriceLines({ d, change }: { d: Decision; change: PriceChange }) {
  const tr = useT(MSG);
  const { formatDay } = useBookingFormat();
  const words = {
    unknown: () => tr("Open it to read the change"),
    none: () => tr("No price changes"),
    counts: () => tr("{0} new, {1} up, {2} down", change.added, change.up, change.down),
    removed: () => tr("{0} new, {1} up, {2} down, {3} removed", change.added, change.up, change.down, change.removed),
  }[priceChangeWords(change)]();
  return (
    <>
      <span className="text-type-caption text-muted">
        {tr("Version {0}, travel {1} to {2}", d.version, formatDay(change.travel_from), formatDay(change.travel_to))}
      </span>
      <span className="text-type-caption text-body">
        {words}
        {change.after && (
          <>
            {" · "}
            {change.before ? <Money amount={change.before} currency={change.currency} /> : tr("none")} →{" "}
            <Money amount={change.after} currency={change.currency} strong />
          </>
        )}
      </span>
    </>
  );
}

const ROW_CLASS = "transition hover:bg-panel";

function DecisionRow({ d, now, onOpen }: { d: Decision; now: number; onOpen: (d: Decision) => void }) {
  const tr = useT(MSG);
  const tx = useTx();
  const waited = waitedText(tr, d, now);
  const body = (
    <span className="flex min-h-[56px] w-full items-center gap-3 px-4 py-2.5 text-left">
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="truncate text-type-small font-semibold text-ink">{tx(d.label)}</span>
        {d.price_change ? <PriceLines d={d} change={d.price_change} /> : null}
        <span className="truncate text-type-caption text-muted">{[d.detail ? tx(d.detail) : null, waited].filter(Boolean).join(" · ")}</span>
        <ChangeText d={d} />
      </span>
      <AmountCell d={d} />
    </span>
  );
  return (
    <li className="border-b border-line">
      {drawerOf(d.kind) === "page" ? (
        <Link href={d.href} data-testid={`owner-decision-${d.id}`} className={`block ${ROW_CLASS}`}>
          {body}
        </Link>
      ) : (
        <Pressable onClick={() => onOpen(d)} testId={`owner-decision-${d.id}`} className={ROW_CLASS}>
          {body}
        </Pressable>
      )}
    </li>
  );
}

function QueueHeader({ q }: { q: DecisionQueue }) {
  const tr = useT(MSG);
  const tx = useTx();
  const title = tx(QUEUE_TITLES[q.key] ?? q.key);
  const more = q.items.length ? moreInQueue(q) : 0;
  // The link's name starts with its visible words, then the queue (WCAG 2.5.3 label in name).
  const shown = more > 0 ? tr("{0} more in the list", more) : tr("Open all {0}", q.count);
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-2 bg-panel px-4 py-2">
      <h3 className="text-type-caption font-semibold uppercase tracking-wide text-muted">
        {title}
        {q.available && q.count ? <span className="ml-2 text-ink">{q.count}</span> : null}
      </h3>
      {q.available && q.count ? (
        <Link href={q.href} className="text-type-caption font-semibold text-accent-deep hover:underline" aria-label={`${shown} – ${title}`}>
          {shown}
        </Link>
      ) : null}
      {!q.available && <span className="text-type-caption text-danger">{tr("Could not count this queue")}</span>}
    </div>
  );
}

function Queue({ q, now, onOpen }: { q: DecisionQueue; now: number; onOpen: (d: Decision) => void }) {
  const tr = useT(MSG);
  if (q.available && !q.count) return null;
  return (
    <section data-testid={`owner-queue-${q.key}`}>
      <QueueHeader q={q} />
      {q.items.length > 0 ? (
        <ul>
          {q.items.map((d) => (
            <DecisionRow key={d.id} d={d} now={now} onOpen={onOpen} />
          ))}
        </ul>
      ) : q.available ? (
        <p className="border-b border-line px-4 py-2.5 text-type-small">
          <Link href={q.href} className="font-semibold text-accent-deep hover:underline">
            {tr("Open the list")}
          </Link>
        </p>
      ) : null}
    </section>
  );
}

function CisContentRow() {
  const tr = useT(MSG);
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3" data-testid="owner-cis-content">
      <span className="flex min-w-0 flex-col">
        <span className="text-type-small font-semibold text-ink">{tr("Tour content to approve (CIS)")}</span>
        <span className="text-type-caption text-muted">{tr("Tours the staff wrote wait for your approval in the CIS review queue.")}</span>
      </span>
      <ManagedInCisLink path={CIS_REVIEW_PATH} label="Open in CIS" />
    </div>
  );
}

export function OwnerDecisions({
  queues,
  now,
  preview = false,
  error,
  onRetry,
}: {
  queues: DecisionQueue[];
  now: number;
  /** The tech lead's preview: a row opens the item without any approval. */
  preview?: boolean;
  error?: string | null;
  onRetry?: () => void;
}) {
  const tr = useT(MSG);
  const [open, setOpen] = useState<Decision | null>(null);
  const total = waitingTotal(queues);
  const shown = queues.filter((q) => !q.available || q.count);
  return (
    <Section
      testId="owner-decisions"
      title={tr("Only you decide")}
      description={tr("Tour prices, supplier payouts, bank-detail changes, agency terms and agency prices wait for your decision. Open a row to see the change and decide.")}
      actions={total > 0 ? <span className="text-type-small font-semibold text-warning">{tr("{0} waiting", total)}</span> : null}
      padded={false}
    >
      {error ? (
        <div className="p-4">
          <ErrorState message={tr("Could not load your decisions. {0}", error)} onRetry={onRetry} />
        </div>
      ) : shown.length ? (
        shown.map((q) => <Queue key={q.key} q={q} now={now} onOpen={setOpen} />)
      ) : (
        <p className="border-b border-line px-4 py-3 text-type-small text-muted">{tr("Nothing waits for your decision.")}</p>
      )}
      <CisContentRow />
      <OwnerDecisionDrawer decision={open} preview={preview} onClose={() => setOpen(null)} />
    </Section>
  );
}
