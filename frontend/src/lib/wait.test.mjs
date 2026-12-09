import test from "node:test";
import assert from "node:assert/strict";
import { activeStageIndex, buildStages, canRetry, elapsedMs, expectationFor, failureKind, formatElapsed, pollDelay, seenFrom, shouldPoll } from "./wait.mjs";

test("stages come from case status and what exists, never from a timer", () => {
  assert.equal(activeStageIndex("RECEIVED"), 0);
  assert.equal(activeStageIndex("RESEARCHING", { sourcesFound: 0 }), 1);
  assert.equal(activeStageIndex("RESEARCHING", { sourcesFound: 4 }), 2);
  assert.equal(activeStageIndex("CORROBORATING", { evidenceCount: 0 }), 3);
  assert.equal(activeStageIndex("CORROBORATING", { evidenceCount: 5 }), 4);
  assert.equal(activeStageIndex("GENERATING_BRIEF"), 5);
  assert.equal(activeStageIndex("COMPLETE"), 6);
});

test("'found N sources' is only listed once it is true, and carries the real number", () => {
  const before = buildStages("RESEARCHING", { sourcesFound: 0 });
  assert.deepEqual(before.map((s) => s.key), ["received", "searching", "reading", "weighing", "writing"]);
  assert.equal(before.find((s) => s.state === "now").key, "searching");
  const after = buildStages("RESEARCHING", { sourcesFound: 7 });
  const found = after.find((s) => s.key === "found");
  assert.equal(found.n, 7);
  assert.equal(found.state, "now");
  assert.equal(after.find((s) => s.key === "searching").state, "done");
});

test("the stage list never moves backwards when a refresh returns less data", () => {
  const stages = buildStages("CORROBORATING", { sourcesFound: 0, evidenceCount: 0 }, 4);
  assert.equal(stages.find((s) => s.state === "now").key, "weighing");
  assert.equal(stages.find((s) => s.key === "reading").state, "done");
  // a hidden stage is never "now": the nearest visible earlier stage is used instead
  const edge = buildStages("RESEARCHING", { sourcesFound: 0 }, 2);
  assert.equal(edge.filter((s) => s.state === "now").length, 1);
  assert.equal(edge.find((s) => s.state === "now").key, "searching");
});

test("exactly one stage is current while a case runs", () => {
  for (const status of ["RECEIVED", "PROCESSING", "ANALYZING", "RESEARCHING", "CORROBORATING", "GENERATING_BRIEF"]) {
    const stages = buildStages(status, { sourcesFound: 3, evidenceCount: 2 });
    assert.equal(stages.filter((s) => s.state === "now").length, 1, status);
  }
});

test("elapsed time is honest and never negative", () => {
  const now = Date.parse("2026-12-09T10:01:05Z");
  assert.equal(elapsedMs("2026-12-09T10:00:00Z", now), 65_000);
  assert.equal(elapsedMs("2026-12-09T10:05:00Z", now), 0);
  assert.equal(elapsedMs("not a date", now), null);
  assert.equal(formatElapsed(65_000), "1:05");
  assert.equal(formatElapsed(9_000), "0:09");
  assert.equal(formatElapsed(3_725_000), "1:02:05");
  assert.equal(formatElapsed(null), "0:00");
});

test("the expectation line changes only when the wait is really long", () => {
  assert.equal(expectationFor(null), "usual");
  assert.equal(expectationFor(30_000), "usual");
  assert.equal(expectationFor(120_000), "longer");
  assert.equal(expectationFor(301_000), "muchlonger");
});

test("polling backs off from 3 s to 15 s, pauses when hidden, and slows after failures", () => {
  assert.equal(pollDelay(0), 3000);
  const delays = [0, 1, 2, 3, 4, 5, 6, 7, 50].map((n) => pollDelay(n));
  for (let i = 1; i < delays.length; i += 1) assert.ok(delays[i] >= delays[i - 1]);
  assert.equal(delays.at(-1), 15000);
  assert.equal(pollDelay(0, { hidden: true }), null);
  assert.ok(pollDelay(0, { failures: 1 }) >= 5000);
  assert.ok(pollDelay(10, { failures: 9 }) <= 30000);
  assert.ok(pollDelay(-3) === 3000);
});

test("polling stops on every finished status", () => {
  for (const s of ["RECEIVED", "PROCESSING", "ANALYZING", "RESEARCHING", "CORROBORATING", "GENERATING_BRIEF"]) assert.equal(shouldPoll(s), true);
  for (const s of ["COMPLETE", "FAILED", "NEEDS_REVIEW", "CANCELLED"]) assert.equal(shouldPoll(s), false);
});

test("failures are named in plain categories, without internal text", () => {
  assert.equal(failureKind({ status: "CANCELLED" }), "cancelled");
  assert.equal(failureKind({ status: "NEEDS_REVIEW" }), "review");
  assert.equal(failureKind({ status: "COMPLETE" }), null);
  assert.equal(failureKind({ status: "FAILED", failure_reason: "Jina rate limit hit" }), "tools");
  assert.equal(failureKind({ status: "FAILED" }, { search_traces: [{ action: "unavailable" }] }), "tools");
  assert.equal(failureKind({ status: "FAILED", failure_reason: "boom" }, { search_traces: [{ action: "search" }] }), "stopped");
  assert.equal(failureKind(null), null);
});

test("retry is offered for failed cases and when the server allows it", () => {
  assert.equal(canRetry({ status: "FAILED" }), true);
  assert.equal(canRetry({ status: "COMPLETE" }, { retry_allowed: true }), true);
  assert.equal(canRetry({ status: "COMPLETE" }, { retry_allowed: false }), false);
  assert.equal(canRetry(null), false);
});

test("seenFrom tolerates missing results", () => {
  assert.deepEqual(seenFrom(null), { sourcesFound: 0, evidenceCount: 0 });
  assert.deepEqual(seenFrom({ sources: [1, 2], evidence: [1] }), { sourcesFound: 2, evidenceCount: 1 });
});
