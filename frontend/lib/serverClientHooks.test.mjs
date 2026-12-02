// lib/serverClientHooks.test.mjs — S300 Sentry fix: no Server Component calls a client-only hook.
// /suppliers/rate-sheets/[id] answered 500 for every id ("Attempted to call useT() from the server but useT is on the
// client"): its page.tsx (a Server Component, it exports `metadata`) called useT, and WaveFrame (no "use client",
// rendered from that page) called useT and useTx too. Next's build only rejects React's own hooks in a Server
// Component; a hook from a "use client" module of ours fails at request time, so neither tsc nor `next build` saw it.
// This test walks the import graph from every server entry under app/ (page, layout, template, not-found, default,
// loading without "use client"), follows each import that stays on the server (a "use client" module is the boundary:
// the walk stops there), and fails when a module on the server side imports a `use…` hook.
// Run: node --test lib/serverClientHooks.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const APP = join(ROOT, "app");
const ENTRY_NAMES = new Set(["page", "layout", "template", "not-found", "default", "loading"]);
const EXTS = [".tsx", ".ts", ".jsx", ".js", ".mjs"];
// React hooks a Server Component may call (react.dev: `use` takes no capital, so the pattern below skips it).
const SERVER_SAFE_HOOKS = new Set(["useId"]);

/** True when the module starts with a "use client" directive (comments and blank lines before it allowed). */
export function isClientModule(src) {
  const body = src.replace(/^(\s*(\/\/[^\n]*|\/\*[\s\S]*?\*\/))*\s*/, "");
  return /^["']use client["']/.test(body);
}

/** The value imports and re-exports of a module: [{ spec, names }] (type-only imports dropped). */
export function importsOf(src) {
  const out = [];
  const re = /(?:^|\n)\s*(import|export)\s+(type\s+)?([\s\S]*?)\s+from\s+["']([^"']+)["']/g;
  for (const m of src.matchAll(re)) {
    if (m[2]) continue;
    const clause = m[3];
    const names = [];
    const braces = clause.match(/\{([\s\S]*)\}/);
    if (braces) {
      for (const part of braces[1].split(",")) {
        const p = part.trim();
        if (!p || p.startsWith("type ")) continue;
        names.push(p.split(/\s+as\s+/)[0].trim());
      }
    }
    out.push({ spec: m[4], names, kind: m[1] });
  }
  for (const m of src.matchAll(/(?:^|\n)\s*import\s+["']([^"']+)["']/g)) out.push({ spec: m[1], names: [], kind: "import" });
  return out;
}

function resolveSpec(fromFile, spec) {
  let base;
  if (spec.startsWith("@/")) base = join(ROOT, spec.slice(2));
  else if (spec.startsWith(".")) base = resolve(dirname(fromFile), spec);
  else return null; // a package: not ours
  if (existsSync(base) && statSync(base).isFile()) return base;
  for (const ext of EXTS) if (existsSync(base + ext)) return base + ext;
  for (const ext of EXTS) if (existsSync(join(base, "index" + ext))) return join(base, "index" + ext);
  return null;
}

function serverEntries(dir) {
  const out = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...serverEntries(full));
    else {
      const m = entry.name.match(/^([\w-]+)\.(tsx|ts|jsx|js)$/);
      if (m && ENTRY_NAMES.has(m[1]) && !isClientModule(readFileSync(full, "utf8"))) out.push(full);
    }
  }
  return out;
}

/** Every `use…` hook a module on the server side imports: ["<file>: <hook> from <spec>"]. */
export function serverHookImports(entries) {
  const seen = new Set();
  const bad = [];
  const stack = [...entries];
  while (stack.length) {
    const file = stack.pop();
    if (seen.has(file)) continue;
    seen.add(file);
    const src = readFileSync(file, "utf8");
    if (isClientModule(src)) continue; // the client boundary: hooks below it run in the browser
    for (const { spec, names, kind } of importsOf(src)) {
      if (kind === "import") {
        for (const n of names) {
          if (/^use[A-Z]/.test(n) && !SERVER_SAFE_HOOKS.has(n)) bad.push(`${relative(ROOT, file)}: ${n} from ${spec}`);
        }
      }
      const target = resolveSpec(file, spec);
      if (target) stack.push(target);
    }
  }
  return { bad: [...new Set(bad)].sort(), walked: seen.size };
}

const ENTRIES = serverEntries(APP);

test("the walk finds the server entries", () => {
  assert.ok(ENTRIES.length > 30, `${ENTRIES.length} server entries`);
  // The page that failed (rate-sheets/[id]) is retired (S301, AA-1225); a dynamic server page stands in for it.
  assert.ok(ENTRIES.some((f) => f.endsWith(join("suppliers", "[id]", "page.tsx"))));
});

test("no Server Component imports a client-only hook", () => {
  const { bad } = serverHookImports(ENTRIES);
  assert.deepEqual(bad, [], `move the hook call into a "use client" component:\n${bad.join("\n")}`);
});

test("the guard catches a server page that calls useT (self-test)", () => {
  const page = `import type { Metadata } from "next";\nimport { useT } from "@/ui/core/useI18n";\nexport default function P() { const t = useT({}); return t("x"); }\n`;
  assert.equal(isClientModule(page), false);
  assert.deepEqual(importsOf(page).find((i) => i.spec === "@/ui/core/useI18n")?.names, ["useT"]);
  assert.equal(isClientModule(`// note\n"use client";\nimport { useT } from "x";`), true);
  assert.deepEqual(importsOf(`import { type A, useB as b } from "./m";`)[0].names, ["useB"]);
});
