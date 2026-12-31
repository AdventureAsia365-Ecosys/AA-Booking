"use client";
// ui/booking/useTodayPeers.ts
// AA-1390 — the browser's one read of GET /booking/today/peers, shared by Today and the Apps menu (same query key, so the
// menu's number and the page's rows are one answer). Never polled; `enabled` keeps every other page from asking.

import { useQuery } from "@tanstack/react-query";
import { todayPeersApi } from "@/lib/api/todayPeers";

export const TODAY_PEERS_KEY = ["today-peers"] as const;

/** The key of the read that says whose Today it is (GET /booking/today/owner). */
export const ownerTodayKey = (preview: boolean) => ["owner-today", preview] as const;

export function useTodayPeers(enabled: boolean) {
  return useQuery({
    queryKey: TODAY_PEERS_KEY,
    queryFn: todayPeersApi.get,
    enabled,
    retry: false, // the source says "did not answer" with its own Retry; a second try would hold the tiles back
  });
}
