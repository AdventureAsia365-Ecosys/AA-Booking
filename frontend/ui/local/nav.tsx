"use client";
// ui/local/nav.tsx (AA-994 S4b: moved from ui/, the Booking shell; not part of the kit core)
// AA-683 — the Booking navigation model (replaces CIS adminNav.tsx), shared by the Sidebar, the Topbar
// breadcrumb, the command palette (StaffPalette.tsx) and the BottomNav. Order, groups, labels and icons are UI spec §2.2
// (Figma regrouped per shell C-1/C-10). An item shows only when the profile's capabilities open its page
// (lib/rbac.ts, AA-1155 T7) AND the entry itself is marked `shipped`: later-wave routes exist (spec §3) but stay
// out of the nav until their page is built. The flag is per entry (S237), so one page of a wave can ship
// without exposing the frames of the rest of its wave.

import {
  Activity,
  Award,
  Bell,
  Briefcase,
  Building,
  Calculator,
  CalendarDays,
  CalendarRange,
  ClipboardList,
  ClipboardPen,
  Coins,
  CreditCard,
  Globe,
  Handshake,
  KeyRound,
  Landmark,
  LayoutGrid,
  Map as MapIcon,
  MapPin,
  OctagonX,
  Ticket,
  Percent,
  PartyPopper,
  Scale,
  Settings,
  Shield,
  SquareCheck,
  Store,
  Sun,
  Wrench,
} from "lucide-react";
import { canSeePage, type Tabs } from "@/lib/rbac";
import { hrefPath, navActive, type NavMatch } from "./navMatch";
import "./nav.messages";

export type Wave = 1 | 2 | 3;

export interface NavEntry extends NavMatch {
  href: string;
  label: string;
  icon: React.ReactNode;
  /** The build wave of the page (UI spec §8); informational. */
  wave: Wave;
  /** The page reads the real API: show it in the nav. Unshipped routes still render their WaveFrame. */
  shipped: boolean;
  /** Other routes that belong to this entry (active-state matching). */
  also?: string[];
  /** AA-1037: an entry that opens one tab of a page (`href` carries `?tab=<tab>`) is active only on that tab. */
  tab?: string;
  /** AA-1037: the entry of the page itself is not active on these tabs (another entry stands for them). */
  notTabs?: string[];
  /** AA-1394 (root ADR 0025 decision 3): a platform-administration page (staff accounts, role editor), hidden from the
   *  business owner's sidebar (display only: the page and Ctrl-K stay, permissions are unchanged). */
  engineering?: boolean;
}

export interface NavGroup {
  label: string;
  items: NavEntry[];
}

const ICON = 16;

// AA-1037 (root ADR 0019 d8, B2B-only model): partner agencies first. AA-1328 (S300 UI audit J-16): one entry per page,
// named like its h1: "Agency billing" (its Agencies tab is one click inside; the former "Partners" and "Settlement"
// entries named the same route twice).
const B2B_GROUP: NavGroup = {
  label: "B2B",
  items: [
    { href: "/agency-billing", label: "Agency billing", icon: <Landmark size={ICON} />, wave: 3, shipped: true },
    { href: "/b2b-desk", label: "B2B desk", icon: <Handshake size={ICON} />, wave: 3, shipped: true },
    // AA-1322: the desk's former tab, on its own page (data entry, not a queue).
    { href: "/agency-bookings", label: "Agency bookings", icon: <ClipboardPen size={ICON} />, wave: 3, shipped: true },
  ],
};

// AA-682 S4: AA's own payables. The customer invoices and payments that shared /billing are retired with the B2C half
// of Booking (AA-1046), and so are the Customers pages.
const SUPPLIER_BILLS: NavEntry = { href: "/billing", label: "Supplier bills", icon: <CreditCard size={ICON} />, wave: 3, shipped: true };

/** The nav groups (AA-1046: B2B only; the read-only group of retired traveller records went with the customer pages). */
export function navGroups(): NavGroup[] {
  return [
    {
      label: "Overview",
      items: [{ href: "/today", label: "Today", icon: <LayoutGrid size={ICON} />, wave: 1, shipped: true }], // AA-1318
    },
    B2B_GROUP,
    {
      label: "Sales",
      items: [
        { href: "/cases", label: "Trip cases", icon: <Briefcase size={ICON} />, wave: 1, shipped: true },
        { href: "/proposals", label: "Proposals", icon: <MapIcon size={ICON} />, wave: 1, shipped: true },
      ],
    },
    {
      label: "Operations",
      items: [
        SUPPLIER_BILLS,
        // AA-1074 (bk-045): departure shared costs, purchase orders, profit per case / departure / agency.
        { href: "/finance", label: "Costs & profit", icon: <Coins size={ICON} />, wave: 3, shipped: true },
        // AA-1073 rest (bk-048): the departure board (AA-1323: capacity timeline + table across trip plans).
        { href: "/departures", label: "Departures", icon: <CalendarRange size={ICON} />, wave: 3, shipped: true },
        { href: "/trip-checks", label: "Trip checks", icon: <SquareCheck size={ICON} />, wave: 3, shipped: true },
      ],
    },
    {
      label: "Supply",
      items: [
        { href: "/suppliers", label: "Suppliers", icon: <Store size={ICON} />, wave: 2, shipped: true },
        { href: "/hotels", label: "Hotels", icon: <Building size={ICON} />, wave: 2, shipped: true },
        { href: "/services", label: "Services", icon: <Activity size={ICON} />, wave: 2, shipped: true },
        // AA-1159: stop-sales on supplier contracts waiting for a second person (review, lifting).
        { href: "/stop-sales", label: "Stop-sales", icon: <OctagonX size={ICON} />, wave: 2, shipped: true },
        // AA-1151 (bk-068): optional activities per place and day (drafts, second-person publish, expiring contracts).
        { href: "/add-ons", label: "Add-ons", icon: <Ticket size={ICON} />, wave: 2, shipped: true },
      ],
    },
    {
      // AA-1328 (S300 UI audit M5): the pricing pages in one group (they were split between Sales and Supply).
      label: "Pricing",
      items: [
        { href: "/pricing/calculator", label: "Pricing calculator", icon: <Calculator size={ICON} />, wave: 1, shipped: true },
        { href: "/pricing/rules", label: "Pricing rules & FX", icon: <Percent size={ICON} />, wave: 2, shipped: true },
        { href: "/pricing/agency-tiers", label: "Agency tiers", icon: <Award size={ICON} />, wave: 2, shipped: true },
        // AA-1091: the price setup workbench (checks and next step per tour, suggested components, bulk workbook).
        // AA-1260: it absorbed Price readiness (which tours price, what the others need, whether agencies can buy them).
        { href: "/pricing/workbench", label: "Price setup", icon: <Wrench size={ICON} />, wave: 2, shipped: true },
        // AA-1091 (bk-050): the pricing policy parameters (quote validity, surcharges, deposits ...), maker-checker.
        { href: "/pricing/policy", label: "Pricing policy", icon: <Scale size={ICON} />, wave: 2, shipped: true },
        // AA-1091 (bk-055): season calendars and holiday events as data, maker-checker.
        { href: "/pricing/seasons", label: "Seasons", icon: <Sun size={ICON} />, wave: 2, shipped: true },
        { href: "/pricing/holiday-events", label: "Holiday events", icon: <PartyPopper size={ICON} />, wave: 2, shipped: true },
      ],
    },
    {
      label: "Catalog (from CIS)",
      items: [
        { href: "/catalog/trip-plans", label: "Trip plans", icon: <CalendarDays size={ICON} />, wave: 2, shipped: true },
        { href: "/catalog/destinations", label: "Destinations", icon: <MapPin size={ICON} />, wave: 2, shipped: true },
        { href: "/catalog/countries", label: "Countries", icon: <Globe size={ICON} />, wave: 2, shipped: true },
      ],
    },
    {
      label: "Admin",
      items: [
        { href: "/staff", label: "Staff", icon: <Shield size={ICON} />, wave: 1, shipped: true, engineering: true },
        // AA-1155 T7: custom staff roles (clone a built-in role, tick capabilities; owners change, admins read).
        { href: "/roles", label: "Roles", icon: <KeyRound size={ICON} />, wave: 3, shipped: true, engineering: true },
        { href: "/audit-log", label: "Audit log", icon: <ClipboardList size={ICON} />, wave: 2, shipped: true },
      ],
    },
  ];
}

export const NAV_GROUPS: NavGroup[] = navGroups();

/** Footer / avatar-menu entry (all roles). */
export const SETTINGS_ENTRY: NavEntry = {
  href: "/settings",
  label: "Settings",
  icon: <Settings size={ICON} />,
  wave: 1,
  shipped: true,
};

/** Topbar bell target (all roles). */
export const NOTIFICATIONS_ENTRY: NavEntry = {
  href: "/notifications",
  label: "Notifications",
  icon: <Bell size={ICON} />,
  wave: 1,
  shipped: true,
};

/** Every route (all waves), used for titles even when the nav hides the item. */
const ALL_ENTRIES: NavEntry[] = [...NAV_GROUPS.flatMap((g) => g.items), SETTINGS_ENTRY, NOTIFICATIONS_ENTRY];

export { hrefPath, navActive } from "./navMatch";

type Permissions = readonly string[] | null | undefined;

export function isVisible(entry: NavEntry, permissions: Permissions, tabs?: Tabs): boolean {
  return entry.shipped && canSeePage(permissions, hrefPath(entry.href), tabs);
}

/** Nav groups filtered for the profile's capabilities (empty groups dropped). AA-1394: `businessOwner` also leaves out
 *  the engineering entries (the sidebar of the business owner; the command palette keeps every page she may open).
 *  AA-1432: `tabs` (GET /booking/staff/me) leaves out the tabs the role does not see; null narrows nothing. */
export function visibleGroups(
  permissions: Permissions,
  opts: { businessOwner?: boolean; tabs?: Tabs } = {},
): NavGroup[] {
  const shown = (i: NavEntry) => isVisible(i, permissions, opts.tabs) && !(opts.businessOwner && i.engineering);
  return NAV_GROUPS.map((g) => ({ ...g, items: g.items.filter(shown) })).filter((g) => g.items.length > 0);
}

/** Flat list of visible entries plus Notifications and Settings (command palette). */
export function allEntries(permissions: Permissions, tabs?: Tabs): NavEntry[] {
  return [...visibleGroups(permissions, { tabs }).flatMap((g) => g.items), NOTIFICATIONS_ENTRY, SETTINGS_ENTRY].filter(
    (e) => canSeePage(permissions, hrefPath(e.href), tabs),
  );
}

/** The breadcrumb title for a path: the longest matching entry, or a prettified first segment. */
export function pageTitle(pathname: string): string {
  let best: NavEntry | null = null;
  for (const e of ALL_ENTRIES) {
    if (navActive(e, pathname) && (!best || e.href.length > best.href.length)) best = e;
  }
  if (best) return best.label;
  const slug = pathname.split("/").filter(Boolean)[0] ?? "";
  return slug ? slug.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) : "Today";
}
