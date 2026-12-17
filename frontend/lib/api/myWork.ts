// lib/api/myWork.ts
// AA-1159 — the My work band of the staff dashboard (backend routers/my_work.py, app/my_work.py).
//
//   GET /booking/my-work/summary       the caller's tiles (by capability); 403 forbidden for a role with no tile
//                                      AA-1318 (My work v2, root ADR 0025 open_items.v1): every tile also carries its
//                                      band, severity, late / due_today, due_at; ?items=N (<= 5) the first named items
//   GET /booking/my-work/price-setup   AA-1190: the trip plans per next step of the price workbench (price setup
//                                      makers: price_version.write + pricing.read)

import { bkGet } from "./client";
import type { IsoDate, IsoDateTime } from "./types";
import type { MyWorkGroup } from "../myWork";

export interface MyWorkTile {
  key: string;
  capability: string;
  group: MyWorkGroup;
  /** The target list's query string for exactly the counted items ({} = the page's default view). */
  filter: Record<string, string>;
  /** false: the count could not be read (a table not migrated yet, no policy value in force). */
  available: boolean;
  count: number | null;
  /** When the oldest counted item entered the queue (null for a tile counted by due date). */
  oldest_at: IsoDateTime | null;
  /** The earliest due date among the counted items (null for a tile counted by age). */
  earliest_due: IsoDate | null;
  /** The "due soon" window in days (supplier_bill_due_soon_days), on that tile only. */
  days: number | null;
  // ── AA-1318 (open_items.v1); optional so an older API still renders ──
  /** late | due_today | decide | do | watch (watch never counts toward the badge). */
  band?: OpenItemsBand;
  severity?: "danger" | "warn" | "info" | "none";
  /** Items past their due time; null: the queue has no due date. */
  late?: number | null;
  /** Items due by the end of today (ICT) and not late; null: no due date. */
  due_today?: number | null;
  /** The earliest due time (a day or an instant). */
  due_at?: IsoDateTime | IsoDate | null;
  counts_toward_total?: boolean;
  /** Only with ?items=N: the first named items of the queue, in its list's order. */
  items?: MyWorkItem[];
}

export type OpenItemsBand = "late" | "due_today" | "decide" | "do" | "watch";

/** One named item of a queue (a case code, a bill code; no UUID, money or issue id in the label). */
export interface MyWorkItem {
  id: string;
  label: string;
  reason: string | null;
  href: string;
  since: IsoDateTime | null;
  due_at: IsoDateTime | IsoDate | null;
}

export interface MyWorkSummary {
  /** AA-1318: "open_items.v1" (absent on an older API). */
  contract?: string;
  app?: string;
  as_of?: IsoDateTime;
  role: string;
  tiles: MyWorkTile[];
  generated_at: IsoDateTime;
  /** Only in an answer to `preview=true`: whose queues these are (null: the caller's own, the preview was refused). */
  viewer?: "business_owner" | "preview" | null;
}

export interface PriceSetupProgress {
  steps: string[];
  by_next_step: Record<string, number>;
  total: number;
  /** AA-1318: the plans an agency can be served (total - not_served). */
  served_total?: number;
  degraded: boolean;
  generated_at: IsoDateTime;
}

export const myWorkApi = {
  summary: () => bkGet<MyWorkSummary>("my-work/summary"),
  /** AA-1318: the Today page's read (the first `items` named items per queue). AA-1394: `preview` = the business owner's
   *  queues, for the tech lead's preview only (the API ignores it for anyone else). */
  today: (items = 5, preview = false) => bkGet<MyWorkSummary>("my-work/summary", preview ? { items, preview: "true" } : { items }),
  priceSetup: () => bkGet<PriceSetupProgress>("my-work/price-setup"),
};
