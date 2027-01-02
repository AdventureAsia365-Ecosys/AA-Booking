"use client";
// ui/local/AdminShell.tsx (AA-994 S4b: moved from ui/, the Booking shell; not part of the kit core)
// The Booking staff admin's shell. AA-1297: the kit draws it (core AppShell: the sidebar, the top bar with the account menu,
// the phone's bottom bar, in the ShellFrame); this file passes the Booking configuration. The menu, the crumb and the
// account are in useBookingShell.tsx; what only Booking has stands in slots: the staff card, the Apps menu, the bell, the
// view-as banner (AA-1157) and the palette. Every page renders its own PageFrame (`main="page"`).
// A page this person may not open (lib/rbac.ts) renders a "no access" state instead of its content, so it never fires API
// calls that would only answer 403.
// AA-1128 (B5): the shell renders the ONE kit I18nProvider of the staff app (store ui/local/lang.ts, cookie `bk_lang`,
// English by default). The staff layout reads the cookie and passes `initialLang`, so a Vietnamese user gets Vietnamese
// HTML from the server (no English flash, no hydration mismatch).

import { usePathname } from "next/navigation";
import Link from "next/link";
import { ShieldOff } from "lucide-react";
import { AppsMenu } from "../booking/AppsMenu";
import { NotificationPopover } from "../booking/NotificationPopover";
import { AppShell } from "../core/AppShell";
import { LangSwitch } from "../core/LangSwitch";
import { StaffCard } from "./StaffCard";
import { StaffPalette } from "./StaffPalette";
import { MSG as PALETTE_MSG } from "./StaffPalette.messages";
import { themeStore } from "./theme";
import { useBookingAccount, useBookingNav } from "./useBookingShell";
import { EmptyState } from "../core/primitives";
import { MAIN_ID, PageFrame } from "../booking/PageFrame";
import { KitLinkProvider } from "../core/KitLink";
import { NextKitLink } from "./NextKitLink";
import { useStaff } from "./StaffContext";
import { ViewAsBanner } from "./ViewAsBanner";
import { canSeePage } from "@/lib/rbac";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./AdminShell.messages";
import { I18nProvider } from "../core/useI18n";
import type { Lang } from "../core/i18n";
import { langStore } from "./lang";
import "./phrases";

// The names the browser tests read (shell.css reads `theme`).
const TEST_IDS = { side: "admin-sidebar", nav: "sidebar-nav", collapse: "sidebar-collapse", theme: "topbar-theme", bottom: "admin-bottom-nav" };

export function AdminShell({ children, initialLang }: { children: React.ReactNode; initialLang?: Lang }) {
  return (
    <I18nProvider store={langStore} initialLang={initialLang}>
      <KitLinkProvider component={NextKitLink}>
        <ShellBody>{children}</ShellBody>
      </KitLinkProvider>
    </I18nProvider>
  );
}

function ShellBody({ children }: { children: React.ReactNode }) {
  const t = useT(MSG);
  const tp = useT(PALETTE_MSG);
  const nav = useBookingNav();
  const account = useBookingAccount();
  const pathname = usePathname();
  // AA-1155 T7: the page rules follow the profile's capabilities (root spec R4.5), never the role name.
  // AA-1432: and the role's tab list (an administrator sets it): a hidden tab typed in shows "no access".
  const { permissions, tabs } = useStaff();
  const allowed = canSeePage(permissions, pathname, tabs);

  return (
    <AppShell
      {...nav}
      account={account}
      appName="Booking"
      main="page"
      mainId={MAIN_ID}
      navScope="booking"
      sidebarId="admin-sidebar-drawer"
      // AA-996: the compact density window (768 to 1199 px) has the icon rail whatever is stored.
      forceRail
      sidebarFoot={<StaffCard />}
      searchLabel={canSeePage(permissions, "/cases", tabs) ? tp("Search pages and trip cases…") : tp("Search pages…")}
      theme={themeStore}
      langSwitch={false}
      tools={<ShellTools />}
      banner={() => <ViewAsBanner />}
      palette={(c) => <StaffPalette open={c.paletteOpen} onClose={c.closePalette} />}
      testIds={TEST_IDS}
    >
      {allowed ? (
        children
      ) : (
        <PageFrame>
          <EmptyState
            icon={<ShieldOff size={30} />}
            title={t("You do not have access to this page")}
            description={t("Your Booking role does not include this page. Ask a Booking admin if you need it.")}
            action={
              <Link href="/" className="text-type-small font-semibold text-accent-deep hover:underline">
                {t("Back to the dashboard")}
              </Link>
            }
          />
        </PageFrame>
      )}
    </AppShell>
  );
}

/** The language switch and the bell leave a phone's top bar, or the page's name would be cut: useBookingShell.tsx has them
 *  in the account menu and on Alerts in the bottom bar. In CSS (shell.css), so the server's HTML is right on a phone. */
function ShellTools() {
  return (
    <>
      <span data-bk-top="wide-only"><LangSwitch /></span>
      <AppsMenu />
      <span data-bk-top="wide-only"><NotificationPopover /></span>
    </>
  );
}
