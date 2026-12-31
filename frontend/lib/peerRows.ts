// lib/peerRows.ts
// AA-1390 (root ADR 0025 decision 6) — what Booking Today and the Apps menu show from GET /booking/today/peers: the
// queues of CIS that wait for the signed-in person, counted by CIS. Pure (type imports only), so lib/peerRows.test.mjs
// runs it under node --test.
//
// Rules:
// - The owning app counts; nothing is recounted or guessed. A number that is not known is never 0: a queue without a
//   number is a row "not available", an app that did not answer is a source in error, so the page never says "all clear".
// - Only `none` (no access there) and `disabled` (relay off) are silent. A state the person can act on (link_required,
//   mfa_required) or that stops the count (view_as) is one row that says so, and the source counts as not answered.
// - Queues with nothing waiting are left out; a key this copy of the registry does not know is dropped (the contract).
// - The business owner sees only the CIS content-approval queues (OWNER_QUEUES, ADR 0025 Note S308); the tech lead's
//   preview of her page shows no number, because CIS answers for him, not for her.

import type { PeerCounts, PeerQueue, TodayPeers } from "./api/todayPeers";
import type { NeedsBand, NeedsQueue, NeedsSource } from "../ui/core/needsYouNow";

export interface PeerQueueSpec {
  /** English label of the registry, a key of the TodayInbox messages. */
  label: string;
  /** Path and query on the owning app's host. */
  href: string;
  countsTowardTotal: boolean;
}

/** The CIS block of docs/contracts/rules/workqueue.registry.v1.json (lib/peerRows.test.mjs keeps the two in step). The
 *  CRM block has no keys yet, so the CRM is no source here. */
export const CIS_QUEUES: Record<string, PeerQueueSpec> = {
  settings_to_approve: { label: "Settings to approve", href: "/admin/platform/settings?pending=1", countsTowardTotal: true },
  compliance_exceptions_to_approve: { label: "Compliance exceptions to approve", href: "/admin/platform/compliance?tab=exceptions", countsTowardTotal: true },
  erasure_to_approve: { label: "Data erasure to approve", href: "/admin/tenants/data-erasure?tab=offboarding", countsTowardTotal: true },
  review_assigned_to_me: { label: "Review Queue: assigned to you", href: "/admin/review?assignee=me", countsTowardTotal: false },
  review_waiting: { label: "Review Queue: ready to review", href: "/admin/review?policy=none", countsTowardTotal: true },
  content_to_publish: { label: "Sent for your approval", href: "/admin/today/to-publish", countsTowardTotal: true },
  supply_drafts: { label: "Supply copy: drafts to review", href: "/admin/supply-content?has_draft=1", countsTowardTotal: true },
  supply_no_description: { label: "Hotels and services with no description", href: "/admin/supply-content?status=draft", countsTowardTotal: true },
  aa_content_drafts: { label: "AA content: drafts", href: "/admin/aa-content?status=draft", countsTowardTotal: true },
  compliance_holds: { label: "Compliance holds", href: "/admin/tenant-qa/compliance", countsTowardTotal: true },
  ops_open_problems: { label: "Platform problems open", href: "/admin/overview", countsTowardTotal: true },
  review_held_by_policy: { label: "Held by policy", href: "/admin/review?policy=elephant_riding", countsTowardTotal: false },
  sent_for_approval: { label: "Sent for approval: yours", href: "/admin/today/to-publish?mine=1", countsTowardTotal: false },
  tours_without_cover: { label: "Live tours without a cover photo", href: "/admin/photos", countsTowardTotal: false },
  s1_decided_for_you: { label: "Decided for you: would have published", href: "/admin/review?would_publish=1", countsTowardTotal: false },
};

export const CONTENT_QUEUE = "content_to_publish";

/** The CIS queues on the business owner's Today (and in the number of her Apps menu). */
export const OWNER_QUEUES: ReadonlySet<string> = new Set([CONTENT_QUEUE, "review_waiting"]);

/** Whose Today it is: the viewer of GET /booking/today/owner, or everybody else (null). */
export type PeerViewer = "business_owner" | "preview" | null;

/** What the browser holds of the read (the parts of a react-query result this file needs). */
export interface PeersRead {
  data: TodayPeers | undefined;
  isError: boolean;
  isFetching: boolean;
}

/** loading; hidden (no source at all); fresh; old (the last counts, with their time); blocked (one row says why);
 *  failed (no counts). */
export type PeerStatus = "loading" | "hidden" | "fresh" | "old" | "blocked" | "failed";

const STATUS: Partial<Record<string, PeerStatus>> = {
  ok: "fresh",
  partial: "fresh",
  none: "hidden",
  disabled: "hidden",
  view_as: "blocked",
  link_required: "blocked",
  mfa_required: "blocked",
};

export function cisPeer(read: PeersRead): PeerCounts | undefined {
  return read.data?.peers.find((p) => p.app === "cis");
}

/** The state of CIS on this page. A missing entry or a state this page does not know reads as "did not answer". */
export function cisStatus(read: PeersRead): PeerStatus {
  if (!read.data) return read.isError && !read.isFetching ? "failed" : "loading";
  const peer = cisPeer(read);
  if (!peer) return "failed";
  const status = STATUS[peer.state] ?? (peer.checked_at ? "old" : "failed");
  // Booking's own read failed on a refresh: what is on screen is the answer of before.
  return read.isError && status === "fresh" ? "old" : status;
}

function hasNumber(q: PeerQueue): boolean {
  return q.available && q.counted !== null;
}

/** The queues of CIS a page shows, in the registry's order: something waiting, or no number. */
export function shownQueues(read: PeersRead, viewer: PeerViewer): PeerQueue[] {
  const status = cisStatus(read);
  if (viewer === "preview" || (status !== "fresh" && status !== "old")) return [];
  const sent = new Map((cisPeer(read)?.queues ?? []).map((q) => [q.key, q]));
  return Object.keys(CIS_QUEUES)
    .filter((key) => viewer === null || OWNER_QUEUES.has(key))
    .flatMap((key) => sent.get(key) ?? [])
    .filter((q) => !hasNumber(q) || q.counted !== 0);
}

export interface PeerWords {
  /** The row's name in the UI language, from the registry's English label ("CIS: ..."). */
  label: (english: string) => string;
  /** The words of a state that stops the count (blocked), in the UI language. */
  blocked: (state: string) => string;
  open: string;
  /** Path on the CIS admin → absolute link. */
  href: (path: string) => string;
  /** The page a blocked row opens. */
  blockedPath: string;
  /** The contract's band → the kit's (lib/todayRows.ts kitBand). */
  band: (band: string) => NeedsBand;
}

/** The CIS rows of the kit list. */
export function cisRows(read: PeersRead, viewer: PeerViewer, words: PeerWords): NeedsQueue[] {
  const state = cisPeer(read)?.state;
  if (viewer !== "preview" && state && cisStatus(read) === "blocked") {
    return [
      {
        kind: "queue",
        id: `cis:${state}`,
        source: "cis",
        band: "waiting",
        label: words.blocked(state),
        count: null,
        available: false,
        href: words.href(words.blockedPath),
        actionLabel: words.open,
      },
    ];
  }
  return shownQueues(read, viewer).map((q) => ({
    kind: "queue",
    id: `cis:${q.key}`,
    source: "cis",
    band: words.band(q.band),
    label: words.label(CIS_QUEUES[q.key].label),
    count: hasNumber(q) ? q.counted : null,
    available: hasNumber(q),
    countsTowardTotal: CIS_QUEUES[q.key].countsTowardTotal,
    href: words.href(CIS_QUEUES[q.key].href),
    actionLabel: words.open,
  }));
}

/** CIS as a source of the kit list; none when the person has nothing to do with it (hidden) or in the preview. */
export function cisSource(read: PeersRead, viewer: PeerViewer, onRetry: () => void): NeedsSource[] {
  const status = cisStatus(read);
  if (viewer === "preview" || status === "hidden") return [];
  const counted = status === "fresh" || status === "old";
  return [
    {
      id: "cis",
      label: "CIS",
      state: status === "loading" ? "loading" : status === "fresh" ? "ok" : "error",
      checkedAt: counted ? (cisPeer(read)?.checked_at ?? null) : null,
      onRetry,
    },
  ];
}

/** True when the number of these rows is the whole answer: a fresh answer in which every shown queue has a number. The
 *  Apps menu shows "–" otherwise, and the business owner's page does not say that nothing waits. */
export function cisIsKnown(read: PeersRead, viewer: PeerViewer): boolean {
  return viewer !== "preview" && cisStatus(read) === "fresh" && shownQueues(read, viewer).every(hasNumber);
}

/** The number of the business owner's content row: CIS's own count (0 included), or null when it is not known. */
export function contentCount(read: PeersRead, viewer: PeerViewer): number | null {
  const status = cisStatus(read);
  if (viewer === "preview" || (status !== "fresh" && status !== "old")) return null;
  const q = cisPeer(read)?.queues.find((x) => x.key === CONTENT_QUEUE);
  return q && hasNumber(q) ? q.counted : null;
}
