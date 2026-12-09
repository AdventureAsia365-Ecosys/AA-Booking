// lib/themeColor.ts — the browser bar colour of the Booking admin (the `theme-color` meta tag, app/layout.tsx viewport).
// AA-1227: it was `BRAND.ink` from the kit's raw palette, which kit rule 14 (no-brand-object) now refuses in page code.
// A meta tag takes a literal colour, not a CSS variable, so the value lives here as a named constant: the navy ink of
// the site header (design system §2.1), the same value as before. Never used for page colours (those read `K`).
export const THEME_COLOR = "#1F2933";
