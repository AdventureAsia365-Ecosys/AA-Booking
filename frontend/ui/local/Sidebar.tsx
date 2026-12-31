"use client";
// ui/local/Sidebar.tsx (AA-994 S4b: moved from ui/, the Booking shell; not part of the kit core)
// AA-683 — adapted copy of AA-CIS-App frontend/app/_kit/Sidebar.tsx (CIS commit 039bb250). Same
// structure, CSS classes (ui/shell.css) and collapse behaviour (chevron + `[` key, 68 px icon rail,
// phone drawer). Booking changes (UI spec §2.1–2.2, 01-shell §0.5):
//   - nav model from ui/nav.tsx (role- and wave-filtered), logo label "Booking";
//   - active item = `--aa-side-panel` pill with gold icon + text (Figma; spec §1.2 row "Sidebar active pill");
//   - footer = staff card (initials, name, Booking role) with a sign-out button, then Settings + collapse;
//   - AA-996: the `[` key does nothing in the compact density window (the sidebar is the forced icon rail there);
//   - S264: each group folds (kit core NavGroup + useNavGroups, scope "booking"): folded unless the user opened it, the
//     group of the current page open on arrival; the icon rail (collapsed, or the compact window) shows every item;
//   - AA-1037: an entry may open one tab of a page (`tab` / `notTabs` in nav.tsx), so the active state reads `?tab=`;
//   - AA-1131 (S283 UI audit): the footer (Settings, staff card, Collapse) is pinned: only the nav scrolls, so with the
//     Supply group open at 1440 x 900 Collapse is no longer cut at the bottom edge;
//   - AA-1394 (root ADR 0025 decision 3): the business owner's sidebar leaves out the engineering entries (Staff, Roles;
//     her CIS marker read server side, GET /booking/staff/me/self-approval, only for a staff.admin holder);
//   - AA-1297: the logo and the entries are links (they were buttons with router.push), as in CIS since AA-1230: an entry
//     opens in a new tab and its address can be copied.

import { useEffect } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ChevronsLeft, ChevronsRight, LogOut } from "lucide-react";
import { K, alpha, sans, serif, TYPE } from "../core/tokens";
import { LOGO_SRC } from "../core/brand";
import { SETTINGS_ENTRY, navActive, visibleGroups, type NavEntry } from "./nav";
import { useNavGroups, useSidebarCollapsed } from "../core/useSidebar";
import { NavGroup } from "../core/NavGroup";
import { navGroupId } from "../core/sidebarStore";
import { useMediaQuery } from "../core/useMediaQuery";
import { staffDisplay, useStaff } from "./StaffContext";
import { signOut } from "./signOut";
import { COMPACT_QUERY } from "../booking/DataTable";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./Sidebar.messages";

/** AA-1394: is the signed-in person the business owner (her CIS marker, read by the API; display only)? Asked only of a
 *  holder of staff.admin, the only one an engineering entry would show to. Fails closed (no answer = the full nav). */
function useBusinessOwnerNav(permissions: readonly string[]): boolean {
  const q = useQuery({
    queryKey: ["staff", "self-approval"],
    queryFn: api.staff.selfApproval,
    staleTime: 60_000,
    retry: false,
    enabled: permissions.includes("staff.admin"),
  });
  return !!q.data?.is_business_owner;
}

export function Sidebar({ onNavigate, drawerOpen = false }: { onNavigate?: () => void; drawerOpen?: boolean }) {
  const tr = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const pathname = usePathname();
  // AA-1037: two entries open one page (Agency billing: Partners = its Agencies tab, Settlement = the rest).
  const tab = useSearchParams().get("tab");
  const staff = useStaff();
  const { name, initials, roleLabel } = staffDisplay(staff);
  const [collapsed, setCollapsed] = useSidebarCollapsed();
  const groups = visibleGroups(staff.permissions, {
    businessOwner: useBusinessOwnerNav(staff.permissions),
    tabs: staff.tabs,
  });
  // The icon rail: collapsed, or the compact density window (forced rail, app/globals.css); never the phone drawer.
  const compact = useMediaQuery(COMPACT_QUERY);
  const rail = (collapsed || compact) && !drawerOpen;
  const activeGroup = groups.find((g) => g.items.some((n) => navActive(n, pathname, tab)));
  const navGroups = useNavGroups("booking", activeGroup ? navGroupId(activeGroup.label) : null, pathname);

  // `[` toggles collapse, ignored while typing. AA-996: also ignored in the compact density window (768-1199 px), where
  // the sidebar is forced to its icon rail and the toggle button is hidden (app/globals.css): a toggle there would change
  // nothing visible but flip the stored preference used from 1200 px.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "[" || e.metaKey || e.ctrlKey || e.altKey) return;
      if (window.matchMedia?.(COMPACT_QUERY).matches) return;
      const t = e.target as HTMLElement | null;
      const tag = t?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || t?.isContentEditable) return;
      e.preventDefault();
      setCollapsed(!collapsed);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [collapsed, setCollapsed]);

  return (
    <aside
      className="aa-admin-sidebar aa-shell-sidebar"
      data-testid="admin-sidebar"
      data-collapsed={collapsed ? "true" : "false"}
      style={{
        width: collapsed ? 68 : 248,
        flexShrink: 0,
        background: "var(--aa-side-bg)",
        color: "var(--aa-side-text)",
        padding: "22px 14px 18px",
        display: "flex",
        flexDirection: "column",
        gap: 22,
        height: "100vh",
        overflow: "hidden",
        transition: "width .18s ease",
      }}
    >
      {/* Brand → Today (AA-1318) */}
      <div style={{ paddingBottom: 16, borderBottom: "1px solid rgba(255,255,255,0.07)" }}>
        <Link
          href="/today"
          onClick={onNavigate}
          data-testid="sidebar-logo"
          title={tr("Adventure Asia Booking: Today")}
          aria-label={tr("Adventure Asia Booking, go to Today")}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            width: "100%",
            background: "none",
            border: "none",
            cursor: "pointer",
            padding: 0,
            textDecoration: "none",
          }}
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={LOGO_SRC}
            alt="Adventure Asia"
            width={38}
            height={24}
            style={{ width: 38, height: "auto", flexShrink: 0, display: "block" }}
          />
          <span className="aa-sidebar-label" style={{ flex: 1, minWidth: 0, textAlign: "left" }}>
            <span
              style={{
                display: "block",
                fontFamily: serif,
                fontSize: TYPE.body,
                fontWeight: 500,
                color: "var(--aa-side-title)",
                letterSpacing: "-0.01em",
                lineHeight: 1.2,
              }}
            >
              Adventure Asia
            </span>
            {/* The space keeps "Adventure Asia" and "Booking" two words in the visible text, so the aria-label holds
                them (WCAG 2.5.3, axe label-content-name-mismatch read "AsiaBooking"). */}
            {" "}
            <span
              style={{
                display: "block",
                fontSize: TYPE.caption,
                textTransform: "uppercase",
                letterSpacing: "0.18em",
                color: K.accent,
                fontWeight: 600,
                marginTop: 1,
              }}
            >
              {tr("Booking")}
            </span>
          </span>
        </Link>
      </div>

      {/* Nav */}
      <nav
        aria-label={tr("Primary")}
        data-testid="sidebar-nav"
        style={{
          flex: "1 1 auto",
          minHeight: 0,
          overflowY: "auto",
          overflowX: "hidden",
          // A thin, dark-surface scrollbar (the page's global light track would be a white strip on the sidebar).
          scrollbarWidth: "thin",
          scrollbarColor: "rgba(255,255,255,0.18) transparent",
          display: "flex",
          flexDirection: "column",
          gap: 18,
        }}
      >
        {groups.map((group) => {
          const id = navGroupId(group.label);
          return (
            <NavGroup
              key={group.label}
              id={id}
              label={tx(group.label)}
              open={navGroups.isOpen(id)}
              onToggle={() => navGroups.toggle(id)}
              rail={rail}
              active={group.items.some((n) => navActive(n, pathname, tab))}
              itemsStyle={{ gap: 2 }}
            >
              {group.items.map((n) => (
                <NavItem key={n.href} entry={n} active={navActive(n, pathname, tab)} onNavigate={onNavigate} />
              ))}
            </NavGroup>
          );
        })}
      </nav>

      {/* Settings, staff card, collapse (pinned: outside the scrolling nav) */}
      <div style={{ display: "flex", flexDirection: "column", gap: 8, flex: "none" }}>
        <NavItem entry={SETTINGS_ENTRY} active={navActive(SETTINGS_ENTRY, pathname)} onNavigate={onNavigate} />
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "10px 8px 4px",
            borderTop: "1px solid rgba(255,255,255,0.07)",
          }}
        >
          <span
            aria-hidden="true"
            title={`${name} (${roleLabel})`}
            style={{
              width: 32,
              height: 32,
              borderRadius: "50%",
              flexShrink: 0,
              display: "grid",
              placeItems: "center",
              background: alpha(K.accent, 22),
              // sideTitle, not the accent: accent on its own 22 % tint over the dark sidebar was 4.04:1 in the light
              // theme (axe color-contrast).
              color: K.sideTitle,
              fontSize: TYPE.caption,
              fontWeight: 700,
              fontFamily: sans,
            }}
          >
            {initials}
          </span>
          <span className="aa-sidebar-label" style={{ flex: 1, minWidth: 0 }}>
            <span
              style={{
                display: "block",
                fontSize: TYPE.small,
                fontWeight: 600,
                color: "var(--aa-side-title)",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {name}
            </span>
            <span style={{ display: "block", fontSize: TYPE.caption, color: "var(--aa-side-text2)" }}>{tx(roleLabel)}</span>
          </span>
          <button
            className="aa-sidebar-label"
            onClick={() => signOut(router)}
            title={tr("Sign out")}
            aria-label={tr("Sign out")}
            style={{
              display: "grid",
              placeItems: "center",
              width: 30,
              height: 30,
              borderRadius: 8,
              border: "1px solid rgba(255,255,255,0.10)",
              background: "transparent",
              color: "var(--aa-side-text2)",
              cursor: "pointer",
              flexShrink: 0,
            }}
          >
            <LogOut size={14} />
          </button>
        </div>
        <button
          onClick={() => setCollapsed(!collapsed)}
          data-testid="sidebar-collapse"
          title={collapsed ? tr("Expand sidebar ([)") : tr("Collapse sidebar ([)")}
          aria-label={collapsed ? tr("Expand sidebar") : tr("Collapse sidebar")}
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            width: "100%",
            padding: "8px 10px",
            borderRadius: 7,
            border: "none",
            background: "transparent",
            color: "var(--aa-side-text2)",
            cursor: "pointer",
            fontSize: TYPE.caption,
            fontFamily: sans,
          }}
        >
          {collapsed ? <ChevronsRight size={16} /> : <ChevronsLeft size={16} />}
          <span className="aa-sidebar-label">{tr("Collapse")}</span>
        </button>
      </div>
    </aside>
  );
}

function NavItem({ entry, active, onNavigate }: { entry: NavEntry; active: boolean; onNavigate?: () => void }) {
  const tx = useTx();
  return (
    <Link
      href={entry.href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      title={tx(entry.label)}
      aria-label={tx(entry.label)}
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        width: "100%",
        boxSizing: "border-box",
        textDecoration: "none",
        padding: "8px 10px",
        borderRadius: 10,
        border: active ? "1px solid rgba(255,255,255,0.06)" : "1px solid transparent",
        background: active ? "var(--aa-side-panel)" : "transparent",
        color: active ? K.accent : "var(--aa-side-text)",
        fontSize: TYPE.small,
        fontWeight: active ? 600 : 500,
        cursor: "pointer",
        textAlign: "left",
        fontFamily: sans,
        transition: "background .15s, color .15s",
      }}
    >
      <span style={{ flexShrink: 0, opacity: active ? 1 : 0.8, display: "flex" }}>{entry.icon}</span>
      <span
        className="aa-sidebar-label"
        style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}
      >
        {tx(entry.label)}
      </span>
    </Link>
  );
}
