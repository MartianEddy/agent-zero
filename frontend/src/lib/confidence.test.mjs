import test from "node:test";
import assert from "node:assert/strict";
import { driverSentence, intervalSentence, normalizeConfidenceDetail, strengthWords, tierLabel, weightWords } from "./confidence.mjs";

test("absent, null or empty detail renders as null", () => {
  assert.equal(normalizeConfidenceDetail(undefined), null);
  assert.equal(normalizeConfidenceDetail(null), null);
  assert.equal(normalizeConfidenceDetail({}), null);
  assert.equal(normalizeConfidenceDetail("x"), null);
});

test("contract example is normalised", () => {
  const d = normalizeConfidenceDetail({ score: 87, interval: [0.96, 0.71], p_true: 0.93, groups_for: 2, groups_against: 0, drivers: [{ group: "cbk.go.ke", direction: "SUPPORTS", weight: 2.94, tier: "PRIMARY" }], method: "logodds-v1" });
  assert.equal(d.score, 87);
  assert.deepEqual(d.interval, [0.71, 0.96]);
  assert.equal(d.drivers.length, 1);
});

test("null score is kept as null, never invented", () => {
  const d = normalizeConfidenceDetail({ score: null, interval: null, drivers: [{ group: "a.org", direction: "CONTRADICTS", weight: -1.2 }] });
  assert.equal(d.score, null);
  assert.equal(d.drivers[0].weight, 1.2);
});

test("malformed drivers are dropped", () => {
  const d = normalizeConfidenceDetail({ score: 50, drivers: [{ group: 1 }, { group: "ok", direction: "SIDEWAYS", weight: 1 }, null] });
  assert.deepEqual(d.drivers, []);
});

test("strength words", () => {
  assert.equal(strengthWords(87), "Strong");
  assert.equal(strengthWords(65), "Moderate");
  assert.equal(strengthWords(30), "Limited");
  assert.equal(strengthWords(null, "HIGH"), "Strong");
  assert.equal(strengthWords(null, undefined), null);
});

test("copy never claims truth", () => {
  const text = [intervalSentence([0.7, 0.96]), intervalSentence([0.1, 0.9]), driverSentence({ group: "a.org", direction: "SUPPORTS" })].join(" ");
  assert.doesNotMatch(text, /\b(proof|proven|certain|is true|is false)\b/i);
  assert.match(intervalSentence([0.1, 0.9]), /Wide range/);
});

test("labels", () => {
  assert.equal(tierLabel("PRIMARY"), "Official source");
  assert.equal(tierLabel("other"), "Source");
  assert.equal(weightWords(2.94), "Very strong");
  assert.equal(weightWords(0.2), "Weak");
});
