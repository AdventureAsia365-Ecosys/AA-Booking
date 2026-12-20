"use client";
// app/(staff)/today/_parts/TodayInbox.tsx
// AA-1318 (root ADR 0025 decisions 1-2) — "Needs you now" at the top of the Booking Today page: the kit NeedsYouNow fed
// by the My work v2 summary (GET /booking/my-work/summary?items=5, open_items.v1). It replaces the dashboard's My work
// band: the same queues by capability (never by person), the same counts and filtered links, but in urgency bands
// (Late → Due today → Waiting → Keep an eye on) instead of tile groups. A queue whose few items all came with the
// answer shows them by name (an on-request line by its answer deadline, a bill by its code); a larger one is a single
// row that opens its filtered list (lib/todayRows.ts). Loaded on open and on Refresh, never polled. The kit keeps the
// room of the rows while loading (fixed row height), so nothing under it jumps (CLS < 0.1).
// AA-1434: only the queues whose list page the viewer may open (capabilities and the role's tabs, lib/rbac.ts
// canSeePage); `only` draws one part of the page on its own (the case writer's own cases, "Your cases").

import Link from "next/link";
import type { UseQueryResult } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { CIS_MY_WORK_PATH } from "@/lib/config";
import type { MyWorkSummary, MyWorkTile } from "@/lib/api/myWork";
import { tileHref, tileLabel, tileSpec, type MyWorkTileSpec } from "@/lib/myWork";
import { canSeePage } from "@/lib/rbac";
import { countsTakenAt, pickTiles, todayRows } from "@/lib/todayRows";
import { Button, ManagedInCisLink, useStaff } from "@/ui";
import type { KitLinkComponent, KitLinkProps } from "@/ui/core/KitLink";
import { NeedsYouNow } from "@/ui/core/NeedsYouNow";
import type { NeedsSource } from "@/ui/core/needsYouNow";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./TodayInbox.messages";

/** The kit's links as Next links (client navigation, prefetch). */
const NextKitLink: KitLinkComponent = ({ href, children, ...rest }: KitLinkProps) => (
  <Link href={href} {...rest}>
    {children}
  </Link>
);

/** The one source of this list (the Booking API): its state, check time and Retry. */
function bookingSource(q: UseQueryResult<MyWorkSummary, unknown>): NeedsSource[] {
  const d = q.data;
  const state = q.isFetching && !d ? "loading" : q.isError ? "error" : "ok";
  return [{ id: "booking", label: "Booking", state, checkedAt: d?.as_of ?? d?.generated_at ?? null, onRetry: () => void q.refetch() }];
}

/** Rows the list keeps room for while loading (and at least once loaded). */
const RESERVED_ROWS = 5;

export function TodayInbox({
  q,
  exclude,
  only,
  title,
  testId = "today-needs",
}: {
  q: UseQueryResult<MyWorkSummary, unknown>;
  /** AA-1394: queues another band of the page already shows (the business owner's "Only you decide"). */
  exclude?: ReadonlySet<string>;
  /** AA-1434: only these queues (an own list above the others: no source chip, no actions). */
  only?: ReadonlySet<string>;
  title?: string;
  testId?: string;
}) {
  const tr = useT(MSG);
  const tx = useTx();
  const staff = useStaff();
  const d = q.data;
  const now = countsTakenAt(d, 0);
  const labels = {
    // AA-1405: a label that names its window ("Decided by rules since {0}") is filled from the tile, then translated
    label: (spec: MyWorkTileSpec, tile: MyWorkTile) => tx(tileLabel(spec, tile)),
    itemType: (spec: { itemType?: string }) => (spec.itemType ? tx(spec.itemType) : undefined),
    open: tr("Open"),
  };
  const canOpen = (path: string) => canSeePage(staff.permissions, path, staff.tabs);
  const shown = d ? pickTiles(d, tileSpec, { canOpen, exclude, only }) : d;
  const rows = shown
    ? todayRows(shown, tileSpec, (spec, tile) => tileHref(spec.path, tile.filter), now, labels)
    : q.isError
      ? []
      : undefined;
  if (only) {
    return <NeedsYouNow testId={testId} title={title} rows={rows} now={now} reserveRows={1} linkAs={NextKitLink} />;
  }
  const sources = bookingSource(q);
  return (
    <NeedsYouNow
      testId={testId}
      title={title}
      rows={rows}
      now={now}
      sources={sources}
      reserveRows={RESERVED_ROWS}
      linkAs={NextKitLink}
      actions={
        <span className="flex flex-wrap items-center gap-3">
          {staff.cis_role ? <ManagedInCisLink path={CIS_MY_WORK_PATH} label="CIS: My work" /> : null}
          <Button size="sm" variant="ghost" onClick={() => q.refetch()} disabled={q.isFetching} testId="today-refresh">
            <span className="inline-flex items-center gap-1.5">
              <RefreshCw size={13} /> {tr("Refresh")}
            </span>
          </Button>
        </span>
      }
    />
  );
}
