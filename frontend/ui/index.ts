// ui/index.ts
// AA-683 — barrel for the Booking UI. Pages import from "@/ui", never from the folders below.
//
// AA-994 S4b (root ADR 0016): three layers.
//   ui/core/     the UI kit core, a byte copy of AA-CIS-App frontend/app/_kit/core written by the root
//                tools/kit/kit-sync.sh (pinned in frontend/kit.lock.json; Frontend Build checks integrity and
//                provenance). Never edited here: a kit change is made in CIS and synced.
//   ui/local/    the Booking staff shell (sidebar, topbar, bottom nav, command palette, staff context, nav, theme
//                store bound to `bk_theme`): app-specific, inline styles on the kit tokens.
//   ui/booking/  Booking components (Tailwind utilities on the same --aa-* tokens) and pure helpers.

// ── kit core (portable) ────────────────────────────────────────────────────────────────────────────────────────
export * from "./core/tokens";
// Not BRAND, the raw hex palette (AA-1227, kit rule 14 no-brand-object): pages read the theme-aware K / token classes.
export {
  BTN_PRIMARY_TEXT, BTN_RADIUS, FONT_DISPLAY, FONT_MONO, FONT_SANS, LOGO_SRC, SITE_URL, SUPPORT_EMAIL,
} from "./core/brand";
export * from "./core/primitives";
export * from "./core/Modal";
export * from "./core/Drawer";
export * from "./core/Toast";
export * from "./core/csv";
export * from "./core/savedViews";
export { Providers } from "./core/Providers";
// AA-1040 (EU AI Act Art. 50): the one notice under AI-written text; `form="badge"` is the short "AI-assisted" label.
export { AiNotice, type AiNoticeForm } from "./core/AiNotice";
export { aiTextAttrs, showsAiBadge, type AiMark } from "./booking/aiMark";
export { useSidebarCollapsed } from "./core/useSidebar";
// AA-1091: the UI language (English default, Vietnamese second) for the pages that opt in (ui/local/lang.ts).
export { defineMessages, type Lang } from "./core/i18n";
export { I18nProvider, useT, useLang, useFormat } from "./core/useI18n";
export { LangSwitch } from "./core/LangSwitch";
export { langStore } from "./local/lang";
export { useMediaQuery, useIsPhone, PHONE_QUERY } from "./core/useMediaQuery";
// AA-994 S4a parts, upstreamed from the former ui/booking copies (same props, so pages did not change).
export { Section } from "./core/Section";
export { KpiTile } from "./core/KpiTile";
export {
  FilterBar, FilterField, useUrlFilters, filterControlStyle, FILTER_CONTROL_CLASS, type FilterSelect,
} from "./core/FilterBar";
export { RowMenu, type RowMenuItem } from "./core/RowMenu";
// The kit DateField with the kit control look (40 px, border, focus / invalid / disabled states) for forms; `size="sm"`
// next to small Inputs. The FilterBar keeps its own filter look.
export { FormDateField as DateField, type FormDateFieldProps as DateFieldProps } from "./booking/FormDateField";
// AA-994 S6a/S6d: the kit form controls (lint rule no-raw-form-control).
export {
  Field, Input, Select, Textarea, Checkbox, Radio, controlStyle, CONTROL_CLASS,
  type InputProps, type SelectProps, type SelectOption, type TextareaProps, type ChoiceProps, type ControlSize,
} from "./core/FormControls";
// AA-1320: the kit typed fields (number, percentage, day of the year, country) and the rules behind them.
export { NumberStepper, PercentField, type NumberStepperProps, type PercentFieldProps } from "./core/NumberFields";
export { MonthDayField, type MonthDayFieldProps } from "./core/MonthDayField";
export { daysInMonth } from "./core/numberFields";
export { CountrySelect, type CountrySelectProps } from "./core/CountrySelect";
export { COUNTRY_CODES, countryName } from "./core/country";
export { Money } from "./core/Money";
// AA-1219: the enabled currencies (CIS setting, AA-1191) — one picker for every currency field, a mark for old values.
export { CurrencySelect, CurrencyNotEnabled, type CurrencySelectProps } from "./core/CurrencySelect";
export { useEnabledCurrencies } from "./core/useEnabledCurrencies";
export { currencyNotEnabled, defaultCurrency, isCurrencyEnabled, offeredCurrencies } from "./core/currency";
export { BookingCurrencies, useCurrencyLists } from "./booking/currencies";
export { formatMoney, minorUnits } from "./core/format";
export { DateText, relativeTime } from "./core/DateText";
// AA-1226: the kit before / after table of an audit entry and its words (field and enum labels, names, local times).
export {
  ChangeDiff, useDiffFormat, changeRows, localizeText, looksLikeId,
  type ChangeDiffProps, type DiffFormat, type DiffLabels,
} from "./core/ChangeDiff";
// UI spec §5 name of the kit confirm dialog (ConfirmModal absorbed the Booking ConfirmDialog in S4a).
export { ConfirmModal as ConfirmDialog } from "./core/Modal";
// AA-1239 (S300 UI audit P2-06): the kit 404 (app/not-found.tsx through app/NotFoundView.tsx).
export { PageNotFound, type PageNotFoundProps } from "./core/PageNotFound";
// AA-1246 / AA-1244 (S300 UI audit P2-11 / P2-13): the record page frame, its label / value rows and the link looks.
export { RecordLayout, type RecordLayoutProps } from "./core/RecordLayout";
export { Fact, FactList } from "./core/FactList";
export { KitLink } from "./core/KitLink";
// AA-1241 (S300 UI audit P2-08): one propose / approve style — the kit drawer that proposes a change and the band of
// the proposals waiting for a second person. Pricing pages use the Booking form of the drawer (ProposeFormDrawer).
export { ProposeDrawer, proposeWritable, type ProposeAnswer, type ProposeDrawerProps } from "./core/ProposeDrawer";
export { PendingBand, pendingActions, type PendingBandProps, type PendingItem } from "./core/PendingBand";
export { PROPOSE_MESSAGES } from "./core/propose.messages";

// AA-1293 / AA-1294: the command palette and what a page adds to it and to the `?` list.
export { CommandPalette, type CommandPaletteProps } from "./core/CommandPalette";
export type { PaletteAction, PaletteAnswer, PaletteRow, PaletteSource } from "./core/commandPalette";
export type { Shortcut } from "./core/shortcuts";
export { usePaletteActions, useShortcuts } from "./core/useShortcuts";

// AA-996: `DataTable` is the Booking wrapper (compact density for zoomed laptops, CSV through the formula guard,
// `filters` in the toolbar) around the kit table.
export type { DataTableProps, ColumnDef } from "./core/DataTable";
export { createColumnHelper } from "./core/DataTable";
export { DataTable, COMPACT_QUERY, useIsCompact, csvMoney, type BookingDataTableProps, type CsvColumn } from "./booking/DataTable";

// ── Booking staff shell ────────────────────────────────────────────────────────────────────────────────────────
export { AdminShell } from "./local/AdminShell";
export { Sidebar } from "./local/Sidebar";
export { Topbar } from "./local/Topbar";
export { BottomNav } from "./local/BottomNav";
export * from "./local/nav";
export * from "./local/StaffContext";
export { signOut } from "./local/signOut";
export { themeStore, THEME_KEY, type ThemeChoice, type ResolvedTheme } from "./local/theme";
export { useThemeChoice, useResolvedTheme } from "./local/useTheme";

// ── Booking components (UI spec §5) ────────────────────────────────────────────────────────────────────────────
// PageFrame: the kit frame with the Booking defaults (wide column, Booking gutter); see ui/booking/PageFrame.tsx.
export { PageFrame } from "./booking/PageFrame";
// AA-1008 (S6e): the kit shell frame (ui/local/AdminShell.tsx is the Booking configuration of it).
export { ShellFrame, useShell, type ShellControls } from "./core/ShellFrame";
export { TimeField } from "./booking/TimeField";
export * from "./booking/dates";
// AA-1128 (vi): the date / number / money formatters bound to the UI language.
export { useBookingFormat, type BookingFormat } from "./local/useBookingFormat";
export * from "./booking/StatusBadge";
export * from "./booking/Stepper";
export * from "./booking/FormDrawer";
// AA-1238: an editor asks before typed text is lost (the kit question) and what counts as changed.
export { useUnsavedClose } from "./core/useUnsavedClose";
export { useChanged } from "./booking/useChanged";
export * from "./booking/ProposeFormDrawer";
export * from "./booking/ExportCsvButton";
export * from "./booking/WaveFrame";
export * from "./booking/FromCis";
export * from "./booking/CisPhoto";
export * from "./booking/PersonCell";
export * from "./booking/Code";
export * from "./booking/NotificationPopover";
export * from "./booking/notifications";
export * from "./booking/NotificationItem";
export * from "./booking/audit";
export * from "./booking/LightTable";
export { Fold } from "./booking/Fold";

// Kit loading placeholders under the spec names (UI spec §5 "Skeleton").
export { SkeletonBar as Skeleton } from "./core/primitives";

// Name clash: the kit StatusBadge maps job-runner states (CIS). In Booking, `StatusBadge` is the
// per-entity map of UI spec §1.3; the kit one stays reachable as KitStatusBadge.
export { StatusBadge } from "./booking/StatusBadge";
export { StatusBadge as KitStatusBadge } from "./core/primitives";
export * from "./booking/financePeriod";
