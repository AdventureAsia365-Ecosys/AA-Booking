// ui/booking/unsavedEditors.test.mjs — AA-1238: no staff editor drops typed text without asking. Guards on the source:
// no page uses the browser's own confirm / prompt (the kit question instead), and every form drawer says whether it
// holds unsaved changes, by value and never as a constant. AA-1484: an editor that keeps a picked file asks too, and the
// drawers with their own frame close only through their guarded close. Run: node --test ui/booking/unsavedEditors.test.mjs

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

// The bill's "Add file" row: one file, uploaded by the button beside it (AA-1484 notes, "Should know").
const FILE_EXEMPT = ["app/(staff)/billing/_parts/BillFiles.tsx"];

test("an editor that keeps a picked file in its state asks before it closes", () => {
  const keepsFile = files.filter(({ src }) => /useState<File \| null>/.test(src));
  assert.ok(keepsFile.length >= 7, `found ${keepsFile.length} editors with a picked file`);
  const silent = keepsFile.filter(({ rel, src }) => !FILE_EXEMPT.includes(rel) && !/\buse(UnsavedClose|Changed)\(|\bdirty=\{/.test(src));
  assert.deepEqual(silent.map(({ rel }) => rel), []);
});

test("the drawers that ask by themselves pass their guarded close, not onClose", () => {
  const own = [
    "app/(staff)/pricing/workbench/_parts/ComponentsDrawer.tsx",
    "app/(staff)/pricing/workbench/_parts/ImportDrawer.tsx",
    "app/(staff)/suppliers/_parts/DmcListDrawer.tsx",
    "app/(staff)/suppliers/_parts/SupplierPackDrawer.tsx",
    "app/(staff)/suppliers/_parts/SupplierProfileChoices.tsx",
  ];
  for (const rel of own) {
    const { src } = files.find((f) => f.rel === rel);
    assert.match(src, /\buseUnsavedClose\(/, rel);
    const drawers = openingTags(src, "Drawer");
    assert.equal(drawers.length, 1, rel);
    assert.match(drawers[0], /\bonClose=\{close\}/, rel);
    assert.doesNotMatch(src, /onClick=\{onClose\}/, rel);
  }
});
