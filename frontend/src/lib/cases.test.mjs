import test from "node:test";
import assert from "node:assert/strict";
import { caseGroup, countByFilter, dayPart, matchesFilter, matchesQuery, relativeTime, sortCases } from "./cases.mjs";
import { groupBySite, reasonList, sourceFailureKey } from "./reasons.mjs";

const item = (status, created_at, extra = {}) => ({ id: created_at, status, created_at, title: "t", reference: "AZ-1", ...extra });

test("cases are grouped, filtered, counted and sorted", () => {
  const items = [item("COMPLETE", "2026-01-01"), item("RESEARCHING", "2026-01-03"), item("FAILED", "2026-01-02"), item("NEEDS_REVIEW", "2026-01-04")];
  assert.equal(caseGroup(items[1]), "running");
  assert.deepEqual(countByFilter(items), { ALL: 4, RUNNING: 1, DONE: 1, ATTENTION: 2 });
  assert.equal(items.filter((i) => matchesFilter(i, "ATTENTION")).length, 2);
  assert.equal(sortCases(items, "NEWEST")[0].created_at, "2026-01-04");
  assert.equal(sortCases(items, "OLDEST")[0].created_at, "2026-01-01");
  assert.equal(sortCases(items, "RESULT")[0].status, "NEEDS_REVIEW");
  assert.ok(matchesQuery({ title: "Maize prices", reference: "AZ-9" }, "MAIZE"));
  assert.ok(!matchesQuery({ title: "Maize prices", reference: "AZ-9" }, "wheat"));
});

test("relative time follows the chosen language and the day part follows the hour", () => {
  const now = Date.parse("2026-06-01T12:00:00Z");
  assert.match(relativeTime("2026-06-01T11:55:00Z", "en", now), /5 minutes ago/);
  assert.match(relativeTime("2026-05-31T12:00:00Z", "en", now), /yesterday/);
  assert.notEqual(relativeTime("2026-06-01T11:55:00Z", "sw", now), relativeTime("2026-06-01T11:55:00Z", "en", now));
  assert.equal(relativeTime("nonsense", "en", now), "");
  assert.deepEqual([dayPart(6), dayPart(13), dayPart(20)], ["morning", "afternoon", "evening"]);
});

test("backend reasons are shown once, plainly, without a stray .; join", () => {
  const list = reasonList([
    "The retrieved evidence does not meet the independent-source requirement for contradiction.; Only one independent source group provides relevant retrieved evidence.",
    "Only one independent source group provides relevant retrieved evidence.",
    "Source retrieval limit reached.",
  ]);
  assert.deepEqual(list.map((x) => x.key), ["reason.indep.contradict", "reason.one.group", "reason.retrievallimit"]);
  const plain = reasonList(["Something else happened.; ", "something else happened"]);
  assert.equal(plain.length, 1);
  assert.ok(!plain[0].text.includes(";"));
});

test("every failure reason maps to a key, and a read source has none", () => {
  assert.equal(sourceFailureKey({ retrieval_status: "RETRIEVED" }), null);
  assert.equal(sourceFailureKey({ retrieval_status: "FAILED", retrieval_failure_reason: "ACCESS_BLOCKED" }), "src.fail.ACCESS_BLOCKED");
  assert.equal(sourceFailureKey({ retrieval_status: "FAILED", retrieval_failure_reason: "SOMETHING_NEW" }), "src.fail.UNKNOWN");
  assert.equal(sourceFailureKey({ retrieval_status: "DISCOVERED" }), "src.fail.NOT_OPENED");
});

test("sources from the same site are grouped", () => {
  const groups = groupBySite([{ id: "1", url: "https://www.nasa.gov/a" }, { id: "2", url: "https://nasa.gov/b" }, { id: "3", url: "https://who.int/c" }]);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].sources.length, 2);
});
