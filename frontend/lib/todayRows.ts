// lib/todayRows.ts
// AA-1318 — the Booking Today page (root ADR 0025 decisions 1-2): the My work v2 summary (GET
// /booking/my-work/summary?items=5, open_items.v1) as the rows of the kit NeedsYouNow. Pure (type imports only), so
// lib/todayRows.test.mjs runs it under node --test.
//
// Rules:
// - The API counts; this file never recounts or refilters (a queue row shows the tile's count as it came).
// - A queue whose named items are all here (count <= items sent) is drawn as those items, one row each with its own
//   link, age and due chip; a larger queue is ONE row (its count, its earliest due, a link to the filtered list).
// - Bands: the API's late / due_today / watch as they are; decide and do are the kit's "waiting". An item row takes
//   "late" when its own due time has passed, "due_today" when it falls due before the end of the viewer's day, else
//   its queue's band (so one late line of a queue that is otherwise on time still sorts first).
// - A tile that could not be read is a queue row "not available" (never a 0).
// - The tiles with nothing waiting are queue rows with count 0: the kit folds them into one line; AA-1405: a tile whose
//   spec says hideWhenEmpty (a watch row such as "Decided by rules") is left out instead when it read 0.

import type { MyWorkItem, MyWorkSummary, MyWorkTile } from "./api/myWork";
import type { NeedsBand, NeedsItem, NeedsQueue, NeedsRow } from "../ui/core/needsYouNow";
import type { MyWorkTileSpec } from "./myWork";

/** The Today read asks for this many named items per queue (the API's maximum). */
export const TODAY_ITEMS = 5;

/** The open_items.v1 band → the kit band (an unknown or missing band reads as "waiting"). */
export function kitBand(band: string | undefined): NeedsBand {
  if (band === "late" || band === "due_today" || band === "watch") return band;
  return "waiting";
}

const ISO_DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** The instant a due value stands for (ms): a calendar day is due at the end of that day in the viewer's zone. */
export function dueMs(due: string | null | undefined): number | null {
  if (!due) return null;
  const day = ISO_DAY.exec(due);
  const at = day ? new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]), 23, 59, 59, 999).getTime() : Date.parse(due);
  return Number.isNaN(at) ? null : at;
}

function endOfDay(now: number): number {
  const d = new Date(now);
  return new Date(d.getFullYear(), d.getMonth(), d.getDate(), 23, 59, 59, 999).getTime();
}

/** The band of one named item: late once its due time passed, due today before the day ends, else its queue's. */
export function itemBand(item: Pick<MyWorkItem, "due_at">, queueBand: NeedsBand, now: number): NeedsBand {
  if (queueBand === "watch") return "watch";
  const at = dueMs(item.due_at);
  if (at === null) return queueBand === "late" || queueBand === "due_today" ? "waiting" : queueBand;
  if (at < now) return "late";
  if (at <= endOfDay(now)) return "due_today";
  return "waiting";
}

/** True when the queue is drawn as its named items (all of them are here). */
export function showsItems(tile: MyWorkTile): boolean {
  const items = tile.items ?? [];
  return tile.available && items.length > 0 && (tile.count ?? 0) <= items.length;
}

export interface TodayLabels {
  /** The queue's name in the UI language (AA-1405: with the tile, for a label that names its window). */
  label: (spec: MyWorkTileSpec, tile: MyWorkTile) => string;
  /** The type word before an item's title ("On-request line"), in the UI language. */
  itemType: (spec: MyWorkTileSpec) => string | undefined;
  /** The button text of a row. */
  open: string;
}

/** The rows of one tile. */
export function tileRows(
  spec: MyWorkTileSpec,
  tile: MyWorkTile,
  href: string,
  now: number,
  labels: TodayLabels,
): NeedsRow[] {
  if (spec.hideWhenEmpty && tile.available && tile.count === 0) return [];
  const band = kitBand(tile.band);
  if (showsItems(tile)) {
    return (tile.items ?? []).map(
      (it): NeedsItem => ({
        kind: "item",
        id: `${spec.key}:${it.id}`,
        band: itemBand(it, band, now),
        type: labels.itemType(spec),
        title: it.label,
        reason: it.reason ?? undefined,
        since: it.since,
        dueAt: it.due_at,
        action: { label: labels.open, href: it.href },
      }),
    );
  }
  const queue: NeedsQueue = {
    kind: "queue",
    id: spec.key,
    band,
    label: labels.label(spec, tile),
    count: tile.available ? tile.count : null,
    available: tile.available,
    oldestAt: tile.oldest_at,
    dueAt: tile.due_at ?? tile.earliest_due,
    countsTowardTotal: tile.counts_toward_total !== false,
    href,
    actionLabel: labels.open,
  };
  return [queue];
}

/** Every row of the summary, in the API's tile order (the kit sorts by band, due and age). */
export function todayRows(
  summary: Pick<MyWorkSummary, "tiles">,
  specOf: (key: string) => MyWorkTileSpec | undefined,
  hrefOf: (spec: MyWorkTileSpec, tile: MyWorkTile) => string,
  now: number,
  labels: TodayLabels,
): NeedsRow[] {
  return summary.tiles.flatMap((tile) => {
    const spec = specOf(tile.key);
    return spec ? tileRows(spec, tile, hrefOf(spec, tile), now, labels) : [];
  });
}

/** When the counts were taken (ms): the summary's as_of, else generated_at, else `fallback`. */
export function countsTakenAt(summary: Pick<MyWorkSummary, "as_of" | "generated_at"> | undefined, fallback: number): number {
  const at = Date.parse(summary?.as_of ?? summary?.generated_at ?? "");
  return Number.isNaN(at) ? fallback : at;
}
