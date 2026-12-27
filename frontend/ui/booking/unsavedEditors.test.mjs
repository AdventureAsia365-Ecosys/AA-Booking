// ui/booking/unsavedEditors.test.mjs — AA-1238: no staff editor drops typed text without asking. Guards on the source:
// no page uses the browser's own confirm / prompt (the kit question instead), and every form drawer says whether it
// holds unsaved changes, by value and never as a constant. Run: node --test ui/booking/unsavedEditors.test.mjs

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

function sources(dir) {
  return readdirSync(path.join(ROOT, dir), { withFileTypes: true }).flatMap((e) => {
    const rel = path.posix.join(dir, e.name);
    if (rel === "ui/core") return [];
    if (e.isDirectory()) return sources(rel);
    return /\.tsx?$/.test(e.name) ? [{ rel, src: readFileSync(path.join(ROOT, rel), "utf8") }] : [];
  });
}

/** The opening tags of `name` in a source, up to the `>` outside every brace. */
function openingTags(src, name) {
  return [...src.matchAll(new RegExp(`<${name}\\b`, "g"))].map((m) => {
    let depth = 0;
    let i = m.index;
    for (; i < src.length; i += 1) {
      if (src[i] === "{") depth += 1;
      else if (src[i] === "}") depth -= 1;
      else if (src[i] === ">" && depth === 0) break;
    }
    return src.slice(m.index, i);
  });
}

const files = [...sources("app"), ...sources("ui")];

test("no window.confirm or window.prompt outside comments", () => {
  const offenders = files
    .filter(({ src }) => /window\.(confirm|prompt)\(/.test(src.replace(/^\s*(\/\/|\*).*$/gm, "")))
    .map(({ rel }) => rel);
  assert.deepEqual(offenders, []);
});

test("every FormDrawer passes `dirty` as a value", () => {
  const tags = files.flatMap(({ rel, src }) => openingTags(src, "FormDrawer").map((tag) => ({ rel, tag })));
  assert.ok(tags.length > 30, `found ${tags.length} form drawers`);
  assert.deepEqual(tags.filter(({ tag }) => !/\bdirty=\{(?!\s*(true|false)\s*\})/.test(tag)).map(({ rel }) => rel), []);
});
