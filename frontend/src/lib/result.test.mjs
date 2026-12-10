import test from "node:test";
import assert from "node:assert/strict";
import { KIND_META, buildShareText, interpretProbe, notCheckedItems, reportProbeUrl, reportUrl, resultKind } from "./result.mjs";
import { translate } from "./i18n.mjs";

test("each outcome code maps to its visual kind", () => {
  const cases = [
    ["SUPPORTED", "CONFIRMED_OFFICIAL", "confirmed"], ["SUPPORTED", "CONFIRMED_BY_SEVERAL", "confirmed"],
    ["CONTRADICTED", "REFUTED_OFFICIAL", "contradicted"], ["CONTRADICTED", "REFUTED_BY_SEVERAL", "contradicted"],
    ["PARTLY_TRUE", "PARTLY_TRUE", "partly"], ["NOT_VERIFIABLE", "OPINION", "opinion"],
    ["INSUFFICIENT_EVIDENCE", "SINGLE_CREDIBLE_REPORT", "reported"], ["INSUFFICIENT_EVIDENCE", "SAME_ORIGIN", "reported"],
    ["INSUFFICIENT_EVIDENCE", "CONFLICTING", "reported"], ["INSUFFICIENT_EVIDENCE", "SINGLE_CREDIBLE_CHALLENGE", "reported"],
    ["INSUFFICIENT_EVIDENCE", "NO_SOURCES_FOUND", "notenough"], ["INSUFFICIENT_EVIDENCE", "NOT_ADDRESSED", "notenough"],
  ];
  for (const [status, code, kind] of cases) assert.equal(resultKind(status, { code }), kind, code);
});

test("a technical outcome is never shown as a verdict, whatever the stored status says", () => {
  assert.equal(resultKind("INSUFFICIENT_EVIDENCE", { code: "SOURCES_NOT_READ", technical: true }), "technical");
  assert.equal(resultKind("SUPPORTED", { code: "CONFIRMED_OFFICIAL", technical: true }), "technical");
});

test("without an outcome the kind falls back to the stored status", () => {
  assert.equal(resultKind("SUPPORTED", null), "confirmed");
  assert.equal(resultKind("CONTRADICTED", undefined), "contradicted");
  assert.equal(resultKind("NOT_VERIFIABLE", null), "opinion");
  assert.equal(resultKind("WHATEVER", null), "unknown");
  assert.equal(resultKind(undefined, null), "unknown");
});

test("every kind has its own label key and its own icon, so colour is never the only cue", () => {
  const icons = Object.values(KIND_META).map((m) => m.icon);
  // question is shared by "not enough evidence" and "under review" on purpose; every other icon is unique
  assert.equal(new Set(icons).size, icons.length - 1);
  for (const meta of Object.values(KIND_META)) assert.notEqual(translate("en", meta.labelKey), meta.labelKey);
  assert.equal(KIND_META.technical.tone, "problem");
});

test("'not checked' is never empty and says so plainly when nothing was left out", () => {
  const items = notCheckedItems({});
  assert.equal(items.length, 1);
  assert.equal(items[0].key, "nc.none");
});

test("'not checked' lists provider gaps, unopened sources, media and backend limitations", () => {
  const items = notCheckedItems({ failedProviders: ["exa", "gdelt"], unretrieved: 2, sourcesTotal: 5, sourcesRetrieved: 3, hasMedia: true, limitations: ["The date was not stated.", "The date was not stated.", ""] });
  const keys = items.map((i) => i.key ?? i.text);
  assert.deepEqual(keys, ["nc.providers", "nc.unopened", "nc.media", "The date was not stated."]);
  assert.equal(items[0].vars.names, "exa, gdelt");
  assert.equal(items[1].vars.n, 2);
});

test("no search service at all, and no readable page, are called out as the main gaps", () => {
  assert.equal(notCheckedItems({ searchUnavailable: true, failedProviders: ["exa"] })[0].key, "nc.search");
  assert.equal(notCheckedItems({ sourcesTotal: 4, sourcesRetrieved: 0 })[0].key, "nc.noretrieval");
  assert.equal(notCheckedItems({ retrievalDisabled: true })[0].key, "nc.noretrieval");
});

test("share text carries the claim, the headline, the reference and the not-proof line", () => {
  const t = (k, v) => translate("en", k, v);
  const text = buildShareText(t, { claim: "Schools will close tomorrow", headline: "Reported by one credible source, not yet confirmed.", why: "Capital FM reported it.", reference: "AZ-123", url: "https://example.org/investigations/1" });
  assert.match(text, /Schools will close tomorrow/);
  assert.match(text, /Reported by one credible source, not yet confirmed\./);
  assert.match(text, /not proof either way/);
  assert.match(text, /person should decide/);
  assert.match(text, /AZ-123/);
  assert.match(text, /https:\/\/example\.org/);
  assert.doesNotMatch(text, /\.\./);
});

test("share text works without a link and in Kiswahili, and long claims are shortened", () => {
  const sw = (k, v) => translate("sw", k, v);
  const text = buildShareText(sw, { claim: "x ".repeat(400), headline: "Imethibitishwa", why: "Chanzo kimeunga.", reference: "AZ-9" });
  assert.ok(text.length < 700);
  assert.match(text, /Si uthibitisho/);
  assert.doesNotMatch(text, /\{/);
});

test("report urls and the probe only treat an explicit success as 'available'", () => {
  assert.equal(reportUrl("a b"), "/api/investigations/a%20b/report?format=pdf");
  assert.equal(reportUrl("x", "json"), "/api/investigations/x/report?format=json");
  assert.equal(reportUrl("x", "html"), "/api/investigations/x/report?format=html");
  assert.equal(reportUrl("x", "exe"), "/api/investigations/x/report?format=pdf");
  assert.match(reportProbeUrl("x"), /probe=1$/);
  for (const [status, expected] of [[200, "available"], [204, "available"], [404, "unavailable"], [405, "unavailable"], [500, "unavailable"], [401, "unavailable"], [0, "unavailable"]]) {
    assert.equal(interpretProbe(status), expected, String(status));
  }
});
