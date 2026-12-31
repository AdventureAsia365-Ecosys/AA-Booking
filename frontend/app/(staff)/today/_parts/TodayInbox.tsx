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
// AA-1390 (root ADR 0025 decision 6): `peers` adds what waits for the person in CIS, counted by CIS, as a second source
// (lib/peerRows.ts). It never holds Booking's rows back, and while CIS is loading or did not answer the list never says
// "all clear". `q` is left out for a person without My work: then the list is what CIS has for them.

import type { UseQueryResult } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { CIS_MY_WORK_PATH } from "@/lib/config";
import type { MyWorkSummary, MyWorkTile } from "@/lib/api/myWork";
import { tileHref, tileLabel, tileSpec, type MyWorkTileSpec } from "@/lib/myWork";
import { cisPeer, cisRows, cisSource, type PeersRead } from "@/lib/peerRows";
import { canSeePage } from "@/lib/rbac";
import { countsTakenAt, pickTiles, todayRows } from "@/lib/todayRows";
import { Button, ManagedInCisLink, Section, useStaff } from "@/ui";
import { NeedsYouNow } from "@/ui/core/NeedsYouNow";
import { hasWork, type NeedsRow, type NeedsSource } from "@/ui/core/needsYouNow";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { CisLink } from "./CisLink";
import { MSG } from "./TodayInbox.messages";
import { useCisWords } from "./useCisWords";

/** The Booking API as a source of this list: its state, check time and Retry. */
function bookingSource(q: UseQueryResult<MyWorkSummary, unknown>): NeedsSource[] {
  const d = q.data;
  const state = q.isFetching && !d ? "loading" : q.isError ? "error" : "ok";
  return [{ id: "booking", label: "Booking", state, checkedAt: d?.as_of ?? d?.generated_at ?? null, onRetry: () => void q.refetch() }];
}

/** Rows the list keeps room for while loading (and at least once loaded). */
const RESERVED_ROWS = 5;

type WorkQuery = UseQueryResult<MyWorkSummary, unknown>;
type Pick = { exclude?: ReadonlySet<string>; only?: ReadonlySet<string> };

/** Booking's own rows; undefined while they load, none after an error or without My work. */
function useBookingRows(q: WorkQuery | undefined, { exclude, only }: Pick, now: number): NeedsRow[] | undefined {
  const tr = useT(MSG);
  const tx = useTx();
  const staff = useStaff();
  if (!q) return [];
  if (!q.data) return q.isError ? [] : undefined;
  const labels = {
    // AA-1405: a label that names its window ("Decided by rules since {0}") is filled from the tile, then translated
    label: (spec: MyWorkTileSpec, tile: MyWorkTile) => tx(tileLabel(spec, tile)),
    itemType: (spec: { itemType?: string }) => (spec.itemType ? tx(spec.itemType) : undefined),
    open: tr("Open"),
  };
  const canOpen = (path: string) => canSeePage(staff.permissions, path, staff.tabs);
  const shown = pickTiles(q.data, tileSpec, { canOpen, exclude, only });
  return todayRows(shown, tileSpec, (spec, tile) => tileHref(spec.path, tile.filter), now, labels);
}

/** One part of the page on its own (AA-1434: the case writer's own cases): no actions. With nothing in it it speaks for
 *  itself only: the kit's "All clear: nothing is waiting on you" would speak for the whole page, CIS too. When the read
 *  (or a later refresh) failed, Booking is named as a source that did not answer, with Retry: an unknown is no zero. */
export function OwnRows({ q, only, title, testId }: { q: WorkQuery; only: ReadonlySet<string>; title: string; testId: string }) {
  const tr = useT(MSG);
  const now = countsTakenAt(q.data, 0);
  const rows = useBookingRows(q, { only }, now);
  if (q.isSuccess && rows && !rows.some(hasWork)) {
    return (
      <Section title={title} testId={testId}>
        <p className="text-type-small text-muted">{tr("Nothing assigned to you")}</p>
      </Section>
    );
  }
  const sources = q.isError ? bookingSource(q) : undefined;
  return <NeedsYouNow testId={testId} title={title} rows={rows} now={now} sources={sources} reserveRows={1} />;
}

export function TodayInbox({
  q,
  peers,
  exclude,
}: {
  /** My work of Booking; undefined for a person without it. */
  q: WorkQuery | undefined;
  /** What waits in CIS (GET /booking/today/peers). */
  peers: PeersRead & { refetch: () => unknown };
  /** AA-1394 / AA-1434: queues another part of the page already shows. */
  exclude?: ReadonlySet<string>;
}) {
  const tr = useT(MSG);
  const staff = useStaff();
  const words = useCisWords();
  // Ages and the clock of the chips are measured from the counts' own time: Booking's, else CIS's.
  const now = countsTakenAt(q?.data, Date.parse(cisPeer(peers)?.checked_at ?? "") || 0);
  const own = useBookingRows(q, { exclude }, now);
  const sources = [...(q ? bookingSource(q) : []), ...cisSource(peers, null, () => void peers.refetch())];
  const refresh = () => {
    void q?.refetch();
    void peers.refetch();
  };
  return (
    <NeedsYouNow
      testId="today-needs"
      rows={own && [...own, ...cisRows(peers, null, words)]}
      now={now}
      sources={sources}
      reserveRows={RESERVED_ROWS}
      linkAs={CisLink}
      actions={
        <span className="flex flex-wrap items-center gap-3">
          {staff.cis_role ? <ManagedInCisLink path={CIS_MY_WORK_PATH} label="CIS: My work" /> : null}
          <Button size="sm" variant="ghost" onClick={refresh} disabled={q?.isFetching || peers.isFetching} testId="today-refresh">
            <span className="inline-flex items-center gap-1.5">
              <RefreshCw size={13} /> {tr("Refresh")}
            </span>
          </Button>
        </span>
      }
    />
  );
}
