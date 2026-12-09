import test from "node:test";
import assert from "node:assert/strict";
import { classifyCreate, classifyTriage, counterState, createKeyStore, createSubmitLock, newKey, safeIdempotencyKey } from "./intake.mjs";

test("a normal triage answer is a preview", () => {
  assert.equal(classifyTriage(200, { draft_id: "d1", claims: [{ text: "x" }] }).type, "preview");
});

test("a blocked case is shown as a kind message, never as an error", () => {
  const out = classifyTriage(200, { claims: [], draft_id: null, clarification_question: "I'm really sorry you're going through this.", blocked: { kind: "self_harm" } });
  assert.equal(out.type, "blocked");
  assert.equal(out.kind, "self_harm");
  assert.match(out.message, /really sorry/);
});

test("a blocked case with no text still counts as blocked, so 'check anyway' is never offered", () => {
  assert.equal(classifyTriage(200, { claims: [], blocked: {} }).type, "blocked");
  assert.equal(classifyTriage(200, { claims: [], draft_id: null, blocked: { kind: "abuse" } }).type, "blocked");
});

test("no claim and no block is a request for one more detail", () => {
  const out = classifyTriage(200, { claims: [], draft_id: null, clarification_question: "Which county?" });
  assert.equal(out.type, "clarify");
  assert.equal(out.message, "Which county?");
  assert.equal(classifyTriage(200, { claims: [], draft_id: null }).type, "clarify");
});

test("422 with text is the same refusal; other failures are errors", () => {
  assert.deepEqual(classifyTriage(422, { detail: "This sounds urgent. Please call 999." }), { type: "blocked", message: "This sounds urgent. Please call 999." });
  assert.equal(classifyTriage(422, { detail: [{ msg: "field required" }] }).type, "error");
  assert.equal(classifyTriage(500, { detail: "x" }).type, "error");
  assert.equal(classifyTriage(503, null).type, "error");
  assert.deepEqual(classifyCreate(422, { detail: "I can only check claims." }), { type: "blocked", message: "I can only check claims." });
  assert.equal(classifyCreate(202, {}).type, "ok");
  assert.equal(classifyCreate(500, {}).type, "error");
});

test("the idempotency key is reused for the same submit and changes when the content changes", () => {
  let n = 0;
  const store = createKeyStore(() => `key-${(n += 1)}`);
  const a = store.keyFor({ claims: ["a"] });
  assert.equal(store.keyFor({ claims: ["a"] }), a);
  assert.notEqual(store.keyFor({ claims: ["b"] }), a);
  store.reset();
  assert.equal(store.keyFor("x"), "key-3");
});

test("generated keys are UUID-shaped with or without crypto.randomUUID", () => {
  const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
  assert.match(newKey({ getRandomValues: (b) => b.fill(7) }), uuid);
  assert.match(newKey({}), uuid);
  assert.match(newKey(), uuid);
  assert.equal(newKey({ randomUUID: () => "fixed" }), "fixed");
  assert.notEqual(newKey(), newKey());
});

test("the submit lock lets one call through until released", () => {
  const lock = createSubmitLock();
  assert.equal(lock.tryAcquire(), true);
  assert.equal(lock.tryAcquire(), false);
  assert.equal(lock.held, true);
  lock.release();
  assert.equal(lock.tryAcquire(), true);
});

test("the proxy accepts only short, safe idempotency keys", () => {
  assert.equal(safeIdempotencyKey("6f1d3c52-9a7e-4b1c-8d2f-0a1b2c3d4e5f"), "6f1d3c52-9a7e-4b1c-8d2f-0a1b2c3d4e5f");
  assert.equal(safeIdempotencyKey("short"), null);
  assert.equal(safeIdempotencyKey("bad key with spaces!!"), null);
  assert.equal(safeIdempotencyKey("a".repeat(200)), null);
  assert.equal(safeIdempotencyKey(null), null);
});

test("the counter nudges towards a shorter message", () => {
  assert.deepEqual(counterState(10), { n: 10, max: 20000, long: false, full: false });
  assert.equal(counterState(1500).long, true);
  assert.equal(counterState(20000).full, true);
});
