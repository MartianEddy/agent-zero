import test from "node:test";
import assert from "node:assert/strict";
import { claimTerms, excerptAround, highlightSegments, readOutcome } from "./outcome.mjs";

test("a missing or malformed outcome is null, never invented", () => {
  assert.equal(readOutcome(undefined), null);
  assert.equal(readOutcome({}), null);
  assert.equal(readOutcome({ outcome: "x" }), null);
  assert.equal(readOutcome({ outcome: { headline: "", why: "w" } }), null);
});

test("a well-formed outcome is read with its next step and technical flag", () => {
  const o = readOutcome({ outcome: { code: "SOURCES_NOT_READ", headline: "H", why: "W", next_step: "N", technical: true } });
  assert.deepEqual(o, { code: "SOURCES_NOT_READ", headline: "H", why: "W", nextStep: "N", technical: true });
});

test("overlong outcome text is clipped", () => {
  const o = readOutcome({ outcome: { headline: "h".repeat(2000), why: "w" } });
  assert.equal(o.headline.length, 400);
});

test("claim terms keep numbers and long words, drop filler", () => {
  const terms = claimTerms("Kenya's population was 47.6 million in the 2019 census");
  assert.ok(terms.includes("47.6"));
  assert.ok(terms.includes("2019"));
  assert.ok(terms.includes("population"));
  assert.ok(!terms.includes("was"));
});

test("matches are split out for a renderer, case-insensitively, without any HTML", () => {
  const parts = highlightSegments("The 2019 Census counted 47.6 million people", "population 47.6 million 2019 census");
  const marked = parts.filter((p) => p.match).map((p) => p.text.toLowerCase());
  assert.ok(marked.includes("2019") && marked.includes("census") && marked.includes("47.6"));
  assert.equal(parts.map((p) => p.text).join(""), "The 2019 Census counted 47.6 million people");
});

test("hostile text is passed through as plain segments", () => {
  const parts = highlightSegments("<script>alert(1)</script> 2019", "2019");
  assert.equal(parts.map((p) => p.text).join(""), "<script>alert(1)</script> 2019");
});

test("an excerpt is centred on the first relevant term", () => {
  const text = `${"filler ".repeat(80)}the population was 47.6 million ${"tail ".repeat(80)}`;
  const out = excerptAround(text, "population 47.6 million", 120);
  assert.ok(out.includes("47.6"));
  assert.ok(out.length <= 130);
});
