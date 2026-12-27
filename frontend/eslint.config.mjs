import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
import { BRAND_RULES, DATE_FIELD_RULES, SCALE_RULES, STAGED_RULES, brandConfig, kitConfig } from "./ui/core/eslint-kit.mjs";

// AA-994 S4b (root ADR 0016 decision 7, plan guards G1-G11) — the UI kit conformance rules, vendored with the kit core
// (ui/core/eslint-kit.mjs, byte-identical in every app), `tailwind` preset at `error`:
//   no-raw-main, no-raw-table, no-raw-dialog, no-hex-colour, no-hand-styled-button, no-raw-aa-var,
//   no-aa-var-definition, no-legacy-kit.
// They replace the three AA-683 page rules (no raw <table>, no hand-rolled dialog, no raw hex). className stays allowed:
// Booking pages use Tailwind utilities generated from the same --aa-* variables (UI spec Q2).
// Scope: page code (app/**) and the Booking components (ui/booking/**). The kit core (ui/core, a byte copy of CIS) and
// the shell (ui/local, inline styles on K like the CIS shell) are not in scope. Inside ui/booking a component may style
// its own <button> (the plan's G5 applies outside ui/**).
// Violations that existed before S4b are frozen in eslint-suppressions.json (ESLint bulk suppressions); Frontend Build
// prunes it and fails when it is stale or grows (check-kit-copy.mjs --suppressions).
// AA-994 S6d: the staged rule 8 `no-raw-form-control` (STAGED_RULES) is on too: every page form uses the kit Field /
// Input / Select / Textarea / Checkbox / Radio / DateField (file inputs and hidden inputs stay allowed by the rule).
// AA-1201 (S306): the staged scale rules 12 `no-raw-font-size` and 13 `no-raw-spacing` (SCALE_RULES) are on too: a
// raw font size or spacing length (`fontSize: 13`, `text-[13px]`, `p-[10px]`) is refused in new code; the uses that
// existed when they were switched on are frozen in eslint-suppressions.json and only shrink (the codemod slices).
// AA-1289 (S325): no font size is frozen any more (lib/kitScaleRules.test.mjs keeps it so); spacing still has frozen uses.
// CI's "Suppressions do not grow" lets a rule this change switches on start its baseline once (scripts/kit-new-rules.mjs).
// AA-1227 / AA-1228 (S309, S300 UI audit P1-01 / P1-04): every path that renders UI is in the kit lint. The shell
// (ui/local/**: sidebar, topbar, command palette, view-as banner) takes the `inline` preset, as the CIS shell does: it
// is inline styles on `K`, so `className` and raw values are refused there too; its existing violations were frozen in
// eslint-suppressions.json when it came in (scripts/kit-new-rules.mjs prints rule@file for a rule whose scope widened)
// and only shrink (the one app shell work rewrites them). Rule 14 `no-brand-object` (BRAND_RULES: no raw BRAND palette,
// read the theme-aware K / token classes) is on everywhere, with no use left; brandConfig() runs it alone on lib/.
// Only the kit core copy (ui/core) stays out: it is the kit itself.
// AA-1242 (S310, S300 UI audit P2-09): rule 16 `no-native-date-input` (DATE_FIELD_RULES) is on in the same three
// scopes: a day is entered with the kit DateField (`DateField` from "@/ui", the "YYYY-MM-DD" value, the kit day format
// and the typed day read back in words), never `type="date"`. Switched on with no use left (nothing frozen);
// `datetime-local` is not a day field and stays out of the rule.
const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  globalIgnores([".next/**", "out/**", "build/**", "next-env.d.ts"]),
  kitConfig({
    preset: "tailwind",
    files: ["app/**/*.{ts,tsx}"],
    rules: { ...STAGED_RULES, ...SCALE_RULES, ...BRAND_RULES, ...DATE_FIELD_RULES },
  }),
  kitConfig({
    preset: "tailwind",
    files: ["ui/booking/**/*.{ts,tsx}"],
    rules: { ...STAGED_RULES, ...SCALE_RULES, ...BRAND_RULES, ...DATE_FIELD_RULES, "aa-kit/no-hand-styled-button": "off" },
  }),
  kitConfig({
    preset: "inline",
    files: ["ui/local/**/*.{ts,tsx}"],
    rules: { ...STAGED_RULES, ...SCALE_RULES, ...BRAND_RULES, ...DATE_FIELD_RULES },
  }),
  brandConfig({ files: ["lib/**/*.{ts,tsx}", "ui/index.ts", "*.ts"] }),
  // The kit DataTable uses TanStack's useReactTable, which the React Compiler skips (same warning in CIS). The file is
  // the kit core copy, so the rule is silenced here instead of editing it.
  {
    files: ["ui/core/DataTable.tsx"],
    rules: {
      "react-hooks/incompatible-library": "off",
    },
  },
]);

export default eslintConfig;
