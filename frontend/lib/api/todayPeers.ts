// lib/api/todayPeers.ts
// AA-1390 (root ADR 0025 decision 6): GET /booking/today/peers, the open-item counts of the signed-in person in the other
// apps, counted by those apps (backend app/workqueue_peers.py). Always 200 with one entry per app and its state; an app
// that did not answer is a state, never a 0. The rules of what a page shows from it: lib/peerRows.ts.

import { bkGet } from "./client";
import type { IsoDateTime } from "./types";

export type PeerState =
  | "ok"
  | "partial"
  | "stale"
  | "unavailable"
  | "rate_limited"
  | "none"
  | "link_required"
  | "mfa_required"
  | "view_as"
  | "disabled";

export interface PeerQueue {
  key: string;
  band: string;
  /** null: the owning app could not count it (never shown as 0). */
  counted: number | null;
  late: number | null;
  due_today: number | null;
  available: boolean;
}

export interface PeerCounts {
  app: "cis" | "partner";
  state: PeerState;
  /** When Booking last got an answer. */
  checked_at: IsoDateTime | null;
  age_s: number | null;
  queues: PeerQueue[];
}

export interface TodayPeers {
  peers: PeerCounts[];
}

export const todayPeersApi = {
  get: () => bkGet<TodayPeers>("today/peers"),
};
