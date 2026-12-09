// app/layout.tsx
// AA-683 — root layout: brand fonts (Fahkwang titles, Poppins UI, JetBrains Mono codes, Satisfy for the
// login splash line only; design system §2.2; AA-1199: self-hosted by next/font, ui/core/fonts.ts + ui/local/fonts.ts,
// no Google Fonts request at run time), the theme + sidebar restore scripts (before paint, no
// flash) and the app-wide providers (react-query with the Booking 401 / retry rules in
// ui/booking/QueryProvider.tsx, toasts).
// AA-994 S4b: the theme script is the kit core store's (ui/local/theme.ts, key `bk_theme`); the sidebar state is the
// kit core store's key `cis_sidebar` (ui/core/sidebarStore.ts; localStorage is per origin, so it never meets the CIS
// admin's). The sidebar script carries a stored Booking `bk_sidebar` choice over to that key once.

import type { Metadata, Viewport } from "next";
import { cookies, headers } from "next/headers";
import "./globals.css";
import { BookingQueryProvider } from "@/ui/booking/QueryProvider";
// Server component: the modules directly, not the "@/ui" barrel.
import { ToastProvider } from "@/ui/core/Toast";
import { WebVitalsReporter } from "@/ui/core/WebVitalsReporter";
import { KIT_FONT_CLASS } from "@/ui/core/fonts";
import { BOOKING_FONT_CLASS } from "@/ui/local/fonts";
import { themeStore } from "@/ui/local/theme";
import { NONCE_HEADER } from "@/lib/securityHeaders";
import { THEME_COLOR } from "@/lib/themeColor";
import { langFromCookie } from "@/ui/core/i18n";
import { langStore } from "@/ui/local/lang";

export const metadata: Metadata = {
  title: { default: "Booking · Adventure Asia", template: "%s · Booking" },
  description: "Adventure Asia staff booking admin: trip cases, proposals, customers.",
  robots: { index: false, follow: false },
  icons: { icon: "/assets/adventure-asia-logo.png" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: THEME_COLOR, // navy, as the site header (design system §2.1: not the leftover orange)
};

const SIDEBAR_RESTORE = `(function(){try{var s=localStorage.getItem('cis_sidebar');if(s===null){var o=localStorage.getItem('bk_sidebar');if(o==='collapsed'||o==='expanded'){localStorage.setItem('cis_sidebar',o);s=o;}localStorage.removeItem('bk_sidebar');}document.documentElement.setAttribute('data-sidebar',s==='collapsed'?'collapsed':'expanded');}catch(e){document.documentElement.setAttribute('data-sidebar','expanded');}})();`;

// AA-1111 (S284): the CSP allows a script only with this request's nonce (proxy.ts); reading the request headers also
// renders every page per request, so no prerendered page is served with an inline script the policy would refuse.
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const nonce = (await headers()).get(NONCE_HEADER) ?? undefined;
  // AA-1128 (B5): <html lang> follows the staff UI language (cookie bk_lang, English when absent); the language store
  // sets it again when the user switches.
  const lang = langFromCookie((await cookies()).get(langStore.cookieName)?.value);
  return (
    <html lang={lang} data-theme="light" className={`${KIT_FONT_CLASS} ${BOOKING_FONT_CLASS}`} suppressHydrationWarning>
      <head>
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: themeStore.restoreScript }} />
        <script nonce={nonce} dangerouslySetInnerHTML={{ __html: SIDEBAR_RESTORE }} />
      </head>
      <body>
        <BookingQueryProvider>
          <ToastProvider>{children}</ToastProvider>
        </BookingQueryProvider>
        {/* AA-1201: Web Vitals of each page view to the CIS ingest through app/api/web-vitals (CIS admin page
            Platform › Web Vitals). */}
        <WebVitalsReporter endpoint="/api/web-vitals" />
      </body>
    </html>
  );
}
