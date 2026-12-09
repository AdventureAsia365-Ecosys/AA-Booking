// ui/booking/skipLinkTarget.test.mjs — S309 UAT (axe skip-link, moderate): the shell's "Skip to content" link points at
// #main, but the kit PageFrame's <main> had no id, so the link had no target. The Booking PageFrame wrapper names its
// <main> MAIN_ID and the shell links to the same id. (The layout-mock Today spec checks main#main in the browser.)
// Run: node --test ui/booking/skipLinkTarget.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { test } from "node:test";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

test("the Booking page frame names its <main> and the shell's skip link targets that id", () => {
  const frame = read("./PageFrame.tsx");
  assert.match(frame, /export const MAIN_ID = "main";/);
  assert.match(frame, /<span hidden ref=\{nameMain\}/);
  assert.match(frame, /if \(main && !main\.id\) main\.id = MAIN_ID;/);
  const shell = read("../local/AdminShell.tsx");
  assert.match(shell, /mainId=\{MAIN_ID\}/);
  assert.match(read("../core/ShellFrame.tsx"), /<a href=\{`#\$\{mainId\}`\} data-kit-shell="skip"/);
});

test("every page frame of the app goes through the Booking wrapper (the kit frame is imported nowhere else)", () => {
  const root = new URL("../..", import.meta.url);
  const hits = [];
  const walk = (dir) => {
    for (const name of readdirSync(new URL(dir, root))) {
      const rel = `${dir}/${name}`;
      if (statSync(new URL(rel, root)).isDirectory()) walk(rel);
      else if (/\.tsx?$/.test(name) && /core\/PageFrame"/.test(readFileSync(new URL(rel, root), "utf8"))) hits.push(rel);
    }
  };
  for (const dir of ["app", "ui/local", "ui/booking", "lib"]) walk(dir);
  assert.deepEqual(hits, ["ui/booking/PageFrame.tsx"]);
});
