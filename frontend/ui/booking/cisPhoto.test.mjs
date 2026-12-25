// ui/booking/cisPhoto.test.mjs — AA-1480: CisPhoto shows the finished URL the API sends, on whichever host CIS chose,
// and never builds one from the path. No URL = the neutral tile, never a broken image. The component is transpiled and
// rendered to HTML here (no browser); the pages and the CSP are checked in e2e/layout/aa1480-photos.spec.ts.
// Run: node --test ui/booking/cisPhoto.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import { contentSecurityPolicy } from "../../lib/securityHeaders.ts";

const require = createRequire(import.meta.url);
const { outputText } = ts.transpileModule(readFileSync(new URL("./CisPhoto.tsx", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
});
const mod = { exports: {} };
new Function("require", "exports", "module", outputText)(
  (id) => (id === "@/ui/local/useTx" ? { useTx: () => (s) => s } : require(id)), mod.exports, mod);
const html = (props) => renderToStaticMarkup(createElement(mod.exports.CisPhoto, { alt: "Fern Gate", ...props }));

const PATH = "/content/photos/fern";
const URLS = [
  "https://api-cis.lumiguides.it.com/content/photos/fern?size=small",
  "https://img.lumiguides.it.com/testland/fern-600.webp?v=0a1b2c3d4e5f",
  "https://covers.example/fern.jpg?id=7",
];

test("the image is the URL as sent, on either photo host and for a hand-made cover", () => {
  for (const url of URLS) {
    assert.match(html({ url, path: PATH }), new RegExp(`<img src="${url.replace(/[.?]/g, "\\$&")}"`));
    assert.match(html({ url, path: null }), /<img /, "a hand-made cover has no path");
  }
});

test("without a URL the neutral tile shows, also when the photo has a path", () => {
  for (const url of [null, undefined, ""]) {
    const out = html({ url, path: PATH, fallbackLabel: "VN" });
    assert.doesNotMatch(out, /<img/);
    assert.match(out, /data-cis-photo="none"/);
    assert.match(out, />VN</);
  }
});

test("the page policy lets the browser load an image from every photo host", () => {
  const img = contentSecurityPolicy({ nonce: "n" }).split(";").map((d) => d.trim()).find((d) => d.startsWith("img-src"));
  assert.ok(img.split(/\s+/).includes("https:"), img);
});
