// lib/supplierLink.test.mjs — AA-1411: the DMC's answer link page, the pure part (lib/supplierLink.ts) and the public
// path of proxy.ts. Run: node --test lib/supplierLink.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
// All names are invented.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { TOKEN_RE, answerBody, choicesFor, draftProblem, emptyDraft, takesAnswer } = await import(
  new URL("./supplierLink.ts", import.meta.url).href
);
const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

const PAGE = {
  state: "open",
  language: "en",
  request: { code: "SR-014110", supplier_name: "Invented Heron Lodge", net_currency: "THB", items: [] },
  answer: null,
  version: "",
  needs_price_hold: true,
  can_confirm_as_asked: true,
  currencies: ["THB", "USD"],
  result: null,
};

test("a token is 43 URL-safe characters", () => {
  assert.ok(TOKEN_RE.test("A".repeat(43)));
  assert.ok(TOKEN_RE.test("a-b_".repeat(10) + "xyz"));
  assert.ok(!TOKEN_RE.test("A".repeat(42)));
  assert.ok(!TOKEN_RE.test("A".repeat(42) + "/"));
});

test("only open and answered pages take an answer", () => {
  const takes = ["open", "answered", "locked", "closed", "expired", "unknown", "off", "busy"].filter(takesAnswer);
  assert.deepEqual(takes, ["open", "answered"]);
});

test("a new draft starts in the request's currency", () => {
  assert.equal(emptyDraft(PAGE).currency, "THB");
  assert.equal(emptyDraft({ ...PAGE, request: null }).currency, "THB");
  assert.equal(emptyDraft({ ...PAGE, request: null, currencies: [] }).currency, "");
});

test("the draft says kindly what is missing", () => {
  const d = emptyDraft(PAGE);
  assert.equal(draftProblem(d, PAGE), "choose");
  assert.equal(draftProblem({ ...d, choice: "confirm" }, PAGE), null);
  assert.equal(draftProblem({ ...d, choice: "decline" }, PAGE), null);
  const price = { ...d, choice: "new_price" };
  assert.equal(draftProblem({ ...price, amount: "12,50" }, PAGE), "amount");
  assert.equal(draftProblem({ ...price, amount: "0" }, PAGE), "zero"); // no price is a decline, never a 0 price
  assert.equal(draftProblem({ ...price, amount: "0.00", holdHours: "48" }, PAGE), "zero");
  assert.equal(draftProblem({ ...price, amount: "1250.5" }, PAGE), "hold");
  assert.equal(draftProblem({ ...price, amount: "1250.5", holdHours: "721" }, PAGE), "hold");
  assert.equal(draftProblem({ ...price, amount: "1250.5", holdHours: "48" }, PAGE), null);
  assert.equal(draftProblem({ ...price, amount: "1250.5" }, { ...PAGE, needs_price_hold: false }), null);
  assert.equal(draftProblem({ ...price, amount: "10", holdHours: "4", currency: "" }, PAGE), "currency");
  assert.equal(draftProblem({ ...d, choice: "confirm", note: "x".repeat(501) }, PAGE), "note");
  assert.equal(draftProblem({ ...d, choice: "confirm", reference: "x".repeat(101) }, PAGE), "reference");
});

test("the body carries the page's version and only what the choice needs", () => {
  const d = { ...emptyDraft(PAGE), reference: " HL-9 ", note: " Low season ", holdHours: "48", amount: "1250.50" };
  assert.deepEqual(answerBody({ ...d, choice: "new_price", currency: "thb" }, { ...PAGE, version: "v1" }), {
    choice: "new_price", version: "v1", note: "Low season", supplier_ref: "HL-9", new_net_amount: "1250.50",
    new_net_currency: "THB", price_hold_hours: 48,
  });
  assert.deepEqual(answerBody({ ...d, choice: "decline", reason: "sold_out" }, PAGE), {
    choice: "decline", version: "", note: "Low season", decline_reason: "sold_out",
  });
  assert.deepEqual(answerBody({ ...emptyDraft(PAGE), choice: "confirm" }, PAGE), { choice: "confirm", version: "" });
});

test("confirm as asked is offered only while a new price is not with the client", () => {
  assert.deepEqual(choicesFor(PAGE), ["confirm", "new_price", "decline"]);
  assert.deepEqual(choicesFor({ ...PAGE, can_confirm_as_asked: false }), ["new_price", "decline"]);
});

test("the answer page is public, every other page still needs a session", () => {
  const proxy = read("../proxy.ts");
  assert.match(proxy, /SUPPLIER_ANSWER_PATH = "\/supplier-answer"/);
  assert.match(proxy, /PUBLIC_PATHS = \["\/login", SUPPLIER_ANSWER_PATH\]/);
});

test("the server helper sends the token in a header, never in the API path", () => {
  const server = read("./supplierLinkServer.ts");
  assert.match(server, /\[LINK_HEADER\]: token/);
  assert.doesNotMatch(server, /supplier-link\/v1\/\$\{token\}/);
  const route = read("../app/api/supplier-answer/route.ts");
  assert.match(route, /isSameOrigin\(req, \{ strict: true \}\)/);
});
