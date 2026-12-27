// lib/kitScaleRules.test.mjs — AA-1201 (S306): the kit scale rules are on in Booking, and CI can tell which rules a
// change switches on (scripts/kit-new-rules.mjs), so their existing uses are frozen once and then only shrink.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { ESLint } from "eslint";
import { newRules } from "../scripts/kit-new-rules.mjs";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const SCALE = ["aa-kit/no-raw-font-size", "aa-kit/no-raw-spacing"];

test("eslint.config.mjs: the kit scale rules are errors on page code and the Booking components, not on the kit core", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  for (const file of [join("app", "(staff)", "example", "page.tsx"), join("app", "login", "page.tsx"), join("ui", "booking", "Example.tsx")]) {
    const cfg = await eslint.calculateConfigForFile(join(FRONTEND, file));
    for (const rule of SCALE) assert.deepEqual(cfg.rules[rule], [2], `${rule} is error on ${file}`);
  }
  const core = await eslint.calculateConfigForFile(join(FRONTEND, "ui", "core", "Section.tsx"));
  for (const rule of SCALE) assert.equal(core.rules[rule], undefined, `${rule} is off on the kit core copy`);
});

test("a raw font size or spacing in new page code fails lint with the kit message", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  const [r] = await eslint.lintText(
    `export default function Page() {\n  return <p className="text-[13px] p-[10px]" style={{ fontSize: 15 }}>x</p>;\n}\n`,
    { filePath: join(FRONTEND, "app", "(staff)", "s306-proof", "page.tsx") },
  );
  const hits = r.messages.filter((m) => SCALE.includes(m.ruleId ?? "")).map((m) => m.ruleId);
  assert.deepEqual(hits.sort(), ["aa-kit/no-raw-font-size", "aa-kit/no-raw-font-size", "aa-kit/no-raw-spacing"]);
});

test("AA-1289: no file is excused from the font size rule, so a new raw size fails lint anywhere", async () => {
  const suppressed = JSON.parse(readFileSync(join(FRONTEND, "eslint-suppressions.json"), "utf8"));
  const files = Object.keys(suppressed).filter((f) => suppressed[f]["aa-kit/no-raw-font-size"]);
  assert.deepEqual(files, [], "use a text-type-* class or TYPE.<step> instead of a suppression");
  // The shell (inline styles) is in the rule's scope too.
  const eslint = new ESLint({ cwd: FRONTEND });
  const [r] = await eslint.lintText(`export const X = () => <span style={{ fontSize: 13 }}>x</span>;\n`,
    { filePath: join(FRONTEND, "ui", "local", "Example.tsx") });
  assert.equal(r.messages.filter((m) => m.ruleId === "aa-kit/no-raw-font-size").length, 1);
});

test("a kit token class or variable passes both scale rules", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  const [r] = await eslint.lintText(
    `export default function Page() {\n  return <p className="text-type-body p-3" style={{ padding: "var(--aa-space-2)" }}>x</p>;\n}\n`,
    { filePath: join(FRONTEND, "app", "(staff)", "s306-proof", "page.tsx") },
  );
  assert.deepEqual(r.messages.filter((m) => SCALE.includes(m.ruleId ?? "")), []);
});

test("kit-new-rules: a rule is new only when on at the head and off at the base for every file listing it", async () => {
  const supp = { "app/a.tsx": { N: { count: 2 }, R: { count: 1 } }, "app/b.tsx": { N: { count: 1 }, M: { count: 1 } } };
  const head = async () => ({ rules: { N: [2], R: [2], M: [2] } });
  const base = async (f) => ({ rules: { R: [2], ...(f === "app/b.tsx" ? { M: [0] } : { M: [2] }) } });
  assert.deepEqual(await newRules(supp, head, base), ["M", "N"]);
  const baseOnForA = async (f) => ({ rules: f === "app/a.tsx" ? { N: [2], R: [2] } : {} });
  assert.deepEqual(await newRules(supp, head, baseOnForA), ["M", "N@app/b.tsx"],
    "N ran at the base for a.tsx: not new as a whole, only for b.tsx (AA-1228)");
  const headOff = async () => ({ rules: { N: [0] } });
  assert.deepEqual(await newRules(supp, headOff, async () => ({ rules: {} })), [], "off at the head: not new");
});

test("kit-new-rules: AA-1228 a rule new for only some of its files is printed as rule@file for those files", async () => {
  const supp = { "app/a.tsx": { R: { count: 1 } }, "ui/local/Sidebar.tsx": { R: { count: 4 }, N: { count: 1 } } };
  const head = async () => ({ rules: { R: [2], N: [2] } });
  // R ran on the pages at the base but not on the shell: only the shell's entry is new. N is new everywhere it is listed.
  const base = async (f) => ({ rules: f === "app/a.tsx" ? { R: [2] } : {} });
  assert.deepEqual(await newRules(supp, head, base), ["N", "R@ui/local/Sidebar.tsx"]);
  assert.deepEqual(await newRules(supp, head, async () => ({ rules: { R: [2], N: [2] } })), [], "on at the base: nothing");
});
