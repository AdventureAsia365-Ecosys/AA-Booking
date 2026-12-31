"use client";
// ui/local/BottomNav.tsx (AA-994 S4b: moved from ui/, the Booking shell; not part of the kit core)
// AA-683 — adapted copy of AA-CIS-App frontend/app/_kit/BottomNav.tsx (CIS commit 039bb250): fixed phone
// nav (< 768 px, ui/local/shell.css). Booking items (UI spec §2.1): Today (was Dashboard), Cases, B2B desk, Notifications,
// More (opens the drawer with the full nav). Items the role cannot open are left out. AA-1037 / AA-1046: the B2B desk
// took the place of Customers (retired with the B2C half of Booking). AA-1297: the items are links, as in CIS.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, Briefcase, Handshake, LayoutGrid, Menu } from "lucide-react";
import { K, TYPE } from "../core/tokens";
import { navActive } from "./nav";
import { useStaff } from "./StaffContext";
import { canSeePage } from "@/lib/rbac";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./BottomNav.messages";

const ITEMS = [
  { href: "/today", label: "Today", icon: LayoutGrid }, // AA-1318
  { href: "/cases", label: "Cases", icon: Briefcase },
  { href: "/b2b-desk", label: "B2B desk", icon: Handshake },
  { href: "/notifications", label: "Alerts", icon: Bell },
];

export function BottomNav({ onOpenMore }: { onOpenMore: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const pathname = usePathname();
  const { permissions, tabs } = useStaff();

  return (
    <nav className="aa-bottom-nav" data-testid="admin-bottom-nav" aria-label={t("Primary (mobile)")}>
      {ITEMS.filter((it) => canSeePage(permissions, it.href, tabs)).map((it) => {
        const Icon = it.icon;
        const active = navActive({ href: it.href }, pathname);
        return (
          <Link
            key={it.href}
            href={it.href}
            aria-current={active ? "page" : undefined}
            aria-label={tx(it.label)}
            style={bnBtn(active)}
          >
            <Icon size={20} />
            <span style={{ fontSize: TYPE.caption, fontWeight: active ? 600 : 500 }}>{tx(it.label)}</span>
          </Link>
        );
      })}
      <button onClick={onOpenMore} aria-label={t("More navigation")} style={bnBtn(false)}>
        <Menu size={20} />
        <span style={{ fontSize: TYPE.caption, fontWeight: 500 }}>{t("More")}</span>
      </button>
    </nav>
  );
}

function bnBtn(active: boolean): React.CSSProperties {
  return {
    flex: 1,
    minHeight: 44,
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    gap: 2,
    border: "none",
    textDecoration: "none",
    background: "transparent",
    cursor: "pointer",
    // AA-1199 (Dev axe): the active label is text, so accentDeep (5.83:1); the gold accent was 2.49:1 on white.
    color: active ? K.accentDeep : K.muted,
    padding: "6px 2px",
  };
}
