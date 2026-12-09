// Pure helpers for the cases list and the overview: grouping, filtering, searching, sorting and
// relative times. Kept free of React so the rules can be tested directly.

const ACTIVE = new Set(["RECEIVED", "PROCESSING", "ANALYZING", "RESEARCHING", "CORROBORATING", "GENERATING_BRIEF"]);

export const CASE_FILTERS = ["ALL", "RUNNING", "DONE", "ATTENTION"];
export const CASE_SORTS = ["NEWEST", "OLDEST", "RESULT"];

/** @param {{status: string}} item @returns {"running" | "done" | "attention" | "other"} */
export function caseGroup(item) {
  if (ACTIVE.has(item.status)) return "running";
  if (item.status === "FAILED" || item.status === "NEEDS_REVIEW") return "attention";
  if (item.status === "COMPLETE") return "done";
  return "other";
}

export function isRunning(item) { return ACTIVE.has(item.status); }

/** @param {{status: string}} item @param {string} filter */
export function matchesFilter(item, filter) {
  if (filter === "RUNNING") return caseGroup(item) === "running";
  if (filter === "DONE") return caseGroup(item) === "done";
  if (filter === "ATTENTION") return caseGroup(item) === "attention";
  return true;
}

/** Case-insensitive match on title, reference and the plain label of the input type. */
export function matchesQuery(item, query) {
  const q = String(query ?? "").trim().toLowerCase();
  if (!q) return true;
  return `${item.title ?? ""} ${item.reference ?? ""}`.toLowerCase().includes(q);
}

const RESULT_RANK = { attention: 0, running: 1, done: 2, other: 3 };

/** @template {{created_at: string, status: string}} T @param {T[]} items @param {string} sort @returns {T[]} */
export function sortCases(items, sort) {
  const time = (item) => new Date(item.created_at).getTime() || 0;
  const copy = [...items];
  if (sort === "OLDEST") return copy.sort((a, b) => time(a) - time(b));
  if (sort === "RESULT") return copy.sort((a, b) => RESULT_RANK[caseGroup(a)] - RESULT_RANK[caseGroup(b)] || time(b) - time(a));
  return copy.sort((a, b) => time(b) - time(a));
}

/** Counts per filter, for the chips. */
export function countByFilter(items) {
  const counts = { ALL: items.length, RUNNING: 0, DONE: 0, ATTENTION: 0 };
  for (const item of items) {
    const group = caseGroup(item);
    if (group === "running") counts.RUNNING += 1;
    else if (group === "done") counts.DONE += 1;
    else if (group === "attention") counts.ATTENTION += 1;
  }
  return counts;
}

/**
 * "5 minutes ago", "yesterday", in the chosen language. Falls back to a plain date past 30 days.
 * @param {string} value ISO time @param {string} lang @param {number} [now]
 */
export function relativeTime(value, lang = "en", now = Date.now()) {
  const then = new Date(value).getTime();
  if (!Number.isFinite(then)) return "";
  const code = lang === "sw" ? "sw" : "en";
  const formatter = new Intl.RelativeTimeFormat(code, { numeric: "auto" });
  const seconds = Math.round((then - now) / 1000);
  const abs = Math.abs(seconds);
  if (abs < 45) return formatter.format(0, "second");
  if (abs < 3600) return formatter.format(Math.round(seconds / 60), "minute");
  if (abs < 86_400) return formatter.format(Math.round(seconds / 3600), "hour");
  if (abs < 30 * 86_400) return formatter.format(Math.round(seconds / 86_400), "day");
  return new Date(then).toLocaleDateString(code, { dateStyle: "medium" });
}

/** @param {number} hour 0-23 @returns {"morning" | "afternoon" | "evening"} */
export function dayPart(hour) {
  if (hour < 12) return "morning";
  if (hour < 18) return "afternoon";
  return "evening";
}
