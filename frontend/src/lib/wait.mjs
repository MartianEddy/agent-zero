// Logic for the waiting experience. Everything here is derived from real case data (status,
// sources found, evidence read, the time the case was created). Nothing is simulated, and no
// percentage is produced: a progress bar that claims precision would be a small lie.

export const ACTIVE = new Set(["RECEIVED", "PROCESSING", "ANALYZING", "RESEARCHING", "CORROBORATING", "GENERATING_BRIEF"]);

/** Ordered stages shown to the person. `found` only exists once at least one source is known. */
export const STAGE_KEYS = ["received", "searching", "found", "reading", "weighing", "writing"];

const EARLY = new Set(["RECEIVED", "PROCESSING", "ANALYZING"]);

/**
 * Index (into STAGE_KEYS) of the stage that is happening now, from the case status and what exists.
 * @param {string} status
 * @param {{sourcesFound?: number, evidenceCount?: number}} [seen]
 */
export function activeStageIndex(status, seen = {}) {
  const sources = seen.sourcesFound ?? 0;
  const evidence = seen.evidenceCount ?? 0;
  if (EARLY.has(status)) return 0;
  if (status === "RESEARCHING") return sources > 0 ? 2 : 1;
  if (status === "CORROBORATING") return evidence > 0 ? 4 : 3;
  if (status === "GENERATING_BRIEF") return 5;
  return STAGE_KEYS.length; // finished or unknown: nothing is "now"
}

/**
 * The stages with their state. `floor` is the furthest stage already shown, so the list never goes
 * backwards when a refresh briefly returns less data.
 * @returns {{key: string, state: "done" | "now" | "next", n?: number}[]}
 */
export function buildStages(status, seen = {}, floor = 0) {
  const sources = seen.sourcesFound ?? 0;
  let active = Math.max(activeStageIndex(status, seen), Math.min(floor, STAGE_KEYS.length - 1));
  // "Found N sources" is hidden while N is 0, so it cannot be the current stage then.
  if (STAGE_KEYS[active] === "found" && sources === 0) active = 1;
  return STAGE_KEYS.flatMap((key, index) => {
    // "Found N sources" is a fact, not a step to wait for: hide it until it is true.
    if (key === "found" && sources === 0) return [];
    const state = index < active ? "done" : index === active ? "now" : "next";
    return [key === "found" ? { key, state, n: sources } : { key, state }];
  });
}

/** Milliseconds since the case was created, never negative (clocks differ), null when unknown. */
export function elapsedMs(createdAt, now = Date.now()) {
  const start = new Date(createdAt ?? "").getTime();
  if (!Number.isFinite(start)) return null;
  return Math.max(0, now - start);
}

/** "0:42", "3:05", "1:02:09". Digits only, so it reads the same in both languages. */
export function formatElapsed(ms) {
  const total = Math.max(0, Math.floor((ms ?? 0) / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const two = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${two(m)}:${two(s)}` : `${m}:${two(s)}`;
}

/** Which expectation line to show. Thresholds follow the UX document (5 minutes is "a while"). */
export function expectationFor(ms) {
  if (ms === null || ms === undefined || ms < 90_000) return "usual";
  if (ms < 300_000) return "longer";
  return "muchlonger";
}

/**
 * Delay before the next status request, in milliseconds. Starts at 3 s and backs off to 15 s.
 * After failures it backs off further, up to 30 s. Hidden tabs return null: do not poll.
 * @param {number} attempt requests made so far, starting at 0
 * @param {{hidden?: boolean, failures?: number}} [state]
 */
export function pollDelay(attempt, state = {}) {
  if (state.hidden) return null;
  const steps = [3000, 3000, 5000, 5000, 8000, 12000, 15000];
  let delay = steps[Math.min(Math.max(0, attempt), steps.length - 1)];
  const failures = state.failures ?? 0;
  if (failures > 0) delay = Math.min(30000, Math.max(delay, 5000 * 2 ** Math.min(failures - 1, 3)));
  return delay;
}

export function shouldPoll(status) {
  return ACTIVE.has(status);
}

/**
 * Why a case stopped, in a form the page can turn into plain words. Never exposes internal text.
 * @param {any} investigation
 * @param {any} [results]
 * @returns {"cancelled" | "tools" | "review" | "stopped" | null}
 */
export function failureKind(investigation, results) {
  if (!investigation) return null;
  if (investigation.status === "CANCELLED") return "cancelled";
  if (investigation.status === "NEEDS_REVIEW") return "review";
  if (investigation.status !== "FAILED") return null;
  const traces = results?.search_traces ?? [];
  const failed = traces.filter((t) => ["unavailable", "error", "budget_exceeded"].includes(t.action)).length;
  const worked = traces.filter((t) => ["search", "empty"].includes(t.action)).length;
  const reason = String(investigation.failure_reason ?? "").toLowerCase();
  if ((failed > 0 && worked === 0) || /rate limit|quota|unavailable|timed? ?out|reader|provider|api key|authenticat/.test(reason)) return "tools";
  return "stopped";
}

/** True when a retry is worth offering.
 * @param {any} investigation
 * @param {any} [results]
 */
export function canRetry(investigation, results) {
  if (!investigation) return false;
  return results?.retry_allowed === true || investigation.status === "FAILED";
}

/** Counts used for the stage list, taken from whatever results have arrived so far.
 * @param {any} [results]
 */
export function seenFrom(results) {
  return {
    sourcesFound: results?.sources?.length ?? 0,
    evidenceCount: results?.evidence?.length ?? 0,
  };
}
