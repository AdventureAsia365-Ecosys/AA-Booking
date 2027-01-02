"use client";
// ui/local/useBookingShell.tsx
// AA-1297: what the Booking staff admin passes to the kit AppShell (core/AppShell.tsx): the menu of this person, the phone's
// bottom bar, the name of the page and the account menu, as finished data. The kit draws them.
//
// - The groups and entries come from nav.tsx, filtered by capabilities and the role's tabs. A section keeps the id of its
//   English label, so what a person has folded (aa_nav_groups:booking) stays folded. Settings stands at the bottom.
// - AA-1394 (root ADR 0025 decision 3): the business owner's sidebar leaves out the engineering entries (Staff, Roles).
// - A phone's top bar has room for the longest page name (Vietnamese "Hoá đơn nhà cung cấp") only without the language
//   switch, the theme switch and the bell (shell.css): both switches are in the account menu there, and Alerts in the
//   bottom bar has the number of unread notifications.

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Bell, Briefcase, ExternalLink, Handshake, LayoutGrid, LogOut, Settings } from "lucide-react";
import { api } from "@/lib/api/client";
import { CIS_CONSOLE_URL } from "@/lib/config";
import { canSeePage } from "@/lib/rbac";
import { useUnreadNotifications } from "../booking/NotificationPopover";
import type { ShellAccount } from "../core/appShell";
import { SegmentedControl } from "../core/Buttons";
import { LangSwitch } from "../core/LangSwitch";
import { navBadgeText } from "../core/NavGroup";
import type { ShellItem, ShellSection } from "../core/sideNav";
import { navGroupId } from "../core/sidebarStore";
import { SPACE } from "../core/tokens";
import { useIsPhone } from "../core/useMediaQuery";
import { useT } from "../core/useI18n";
import { NOTIFICATIONS_ENTRY, SETTINGS_ENTRY, navActive, pageTitle, visibleGroups, type NavEntry } from "./nav";
import { MSG } from "./shell.messages";
import { signOut } from "./signOut";
import { staffDisplay, useStaff } from "./StaffContext";
import { useThemeChoice } from "./useTheme";
import { useTx } from "./useTx";

const NOTIFICATIONS = NOTIFICATIONS_ENTRY.href;

const BOTTOM = [
  { href: "/today", label: "Today", icon: <LayoutGrid size={20} /> }, // AA-1318
  { href: "/cases", label: "Cases", icon: <Briefcase size={20} /> },
  { href: "/b2b-desk", label: "B2B desk", icon: <Handshake size={20} /> },
  { href: NOTIFICATIONS, label: "Alerts", icon: <Bell size={20} /> },
];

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

/** The menu, the bottom bar, the brand link and the crumb for this person on this page. */
export function useBookingNav() {
  const t = useT(MSG);
  const tx = useTx();
  const pathname = usePathname();
  const tab = useSearchParams().get("tab");   // AA-1037: an entry may open one tab of a page
  const { permissions, tabs } = useStaff();
  const unread = useUnreadNotifications();
  const groups = visibleGroups(permissions, { businessOwner: useBusinessOwnerNav(permissions), tabs });

  const item = ({ href, label, icon }: Pick<NavEntry, "href" | "label" | "icon">): ShellItem => ({ id: href, href, label: tx(label), icon });
  const sections: ShellSection[] = [
    ...groups.map((g) => ({ id: navGroupId(g.label), label: tx(g.label), items: g.items.map(item) })),
    { id: "settings", label: null, atBottom: true, items: [item(SETTINGS_ENTRY)] },
  ];
  const entries = [...groups.flatMap((g) => g.items), SETTINGS_ENTRY, NOTIFICATIONS_ENTRY];

  return {
    sections,
    activeId: entries.find((e) => navActive(e, pathname, tab))?.href ?? null,
    bottomItems: BOTTOM.filter((b) => canSeePage(permissions, b.href, tabs)).map((b) => ({
      ...item(b),
      ...(b.href === NOTIFICATIONS && unread ? { count: unread, countLabel: t("{0} unread", navBadgeText(unread)) } : null),
    })),
    brand: {
      href: "/today", name: "Adventure Asia", detail: t("Booking"), label: t("Adventure Asia Booking, go to Today"),
      title: t("Adventure Asia Booking: Today"), testId: "sidebar-logo",
    },
    crumb: { section: t("Booking"), page: tx(pageTitle(pathname)) },
  };
}

export function useBookingAccount(): ShellAccount {
  const t = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const phone = useIsPhone();
  const staff = useStaff();
  const { name, initials, roleLabel } = staffDisplay(staff);
  return {
    name,
    initials,
    detail: [tx(roleLabel), staff.email].filter(Boolean).join(" · "),
    actions: [
      { id: "settings", label: t("Settings"), icon: <Settings size={15} />, href: SETTINGS_ENTRY.href },
      { id: "cis", label: t("Open CIS admin"), icon: <ExternalLink size={15} />, href: CIS_CONSOLE_URL, open: "tab" },
      { id: "sign-out", label: t("Sign out"), icon: <LogOut size={15} />, onSelect: () => void signOut(router) },
    ],
    extra: phone && <PhoneSwitches />,
  };
}

/** The top bar's language and theme switches, in a phone's account menu. */
function PhoneSwitches() {
  const t = useT(MSG);
  const [theme, setTheme] = useThemeChoice();
  return (
    <div style={{ display: "grid", gap: SPACE.sm }}>
      <div style={SWITCH_ROW}>
        <span>{t("Language")}</span>
        <LangSwitch />
      </div>
      <div style={SWITCH_ROW}>
        <span>{t("Theme")}</span>
        <SegmentedControl
          size="sm"
          label={t("Theme")}
          options={[{ value: "light", label: t("Light") }, { value: "dark", label: t("Dark") }, { value: "system", label: t("System") }]}
          value={theme}
          onChange={setTheme}
          testId="account-theme"
        />
      </div>
    </div>
  );
}

const SWITCH_ROW: React.CSSProperties = { display: "flex", alignItems: "center", justifyContent: "space-between", gap: SPACE.md };
