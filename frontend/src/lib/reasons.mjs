// Plain-language reasons. Backend sentences about why a result is limited are mapped to short,
// translatable lines, split on their ";" joins, and shown once. Source read failures map to a
// reason a person can understand.

const KNOWN = [
  [/independent-source requirement for support/i, "reason.indep.support"],
  [/independent-source requirement for contradiction/i, "reason.indep.contradict"],
  [/Only one independent source group/i, "reason.one.group"],
  [/Two or more independent source groups.*(conflict|authority gaps)/i, "reason.two.conflict"],
  [/Two or more independent source groups/i, "reason.two.groups"],
  [/does not establish both sides/i, "reason.mixed.nodual"],
  [/minimum sufficiency requirement/i, "reason.insufficient"],
  [/Eligible retrieved evidence meets the support/i, "reason.met.support"],
  [/Eligible retrieved evidence meets the contradiction/i, "reason.met.contradict"],
  [/Source retrieval limit reached/i, "reason.retrievallimit"],
  [/Deterministically selected|relevance and meaning still require review|Localization does not establish/i, "ev.picked"],
];

/** Translation key for a backend sentence, or null when it is already plain. */
export function reasonKey(text) {
  const value = String(text ?? "");
  for (const [pattern, key] of KNOWN) if (pattern.test(value)) return key;
  return null;
}

const normal = (text) => text.toLowerCase().replace(/[\s.;,]+/g, " ").trim();

/**
 * Turns joined backend sentences into a short list with no duplicates and no stray ".;".
 * @param {(string | null | undefined)[]} texts
 * @returns {{id: string, key?: string, text?: string}[]}
 */
export function reasonList(texts) {
  const out = [];
  const seen = new Set();
  for (const raw of texts) {
    if (typeof raw !== "string") continue;
    for (const piece of raw.split(/\s*;\s*|(?<=[.!?])\s+(?=[A-Z])/)) {
      const text = piece.trim().replace(/^[.;,\s]+|[.;,\s]+$/g, "");
      if (!text) continue;
      const key = reasonKey(text);
      const id = key ?? normal(text);
      if (seen.has(id)) continue;
      seen.add(id);
      out.push(key ? { id, key } : { id, text: `${text}.` });
    }
  }
  return out;
}

const FAILURE_REASONS = new Set([
  "DOCUMENT_TOO_LARGE", "NO_READABLE_TEXT", "PAGE_NOT_FOUND", "ACCESS_BLOCKED", "SITE_TOO_SLOW", "UNSUPPORTED_FORMAT",
  "NEEDS_JAVASCRIPT", "PUBLIC_PAGE_UNAVAILABLE", "JINA_RATE_LIMITED", "JINA_QUOTA_EXHAUSTED", "JINA_AUTHENTICATION_FAILED",
]);

/**
 * Translation key explaining why a source was not read, or null when it was read.
 * @param {{retrieval_status?: string, retrieval_failure_reason?: string | null}} source
 */
export function sourceFailureKey(source) {
  if (source.retrieval_status === "RETRIEVED") return null;
  const reason = source.retrieval_failure_reason;
  if (reason && FAILURE_REASONS.has(reason)) return `src.fail.${reason}`;
  return source.retrieval_status === "FAILED" ? "src.fail.UNKNOWN" : "src.fail.NOT_OPENED";
}

/** Host name without "www.", or "" when the URL cannot be parsed. */
export function hostOf(url) {
  try { return new URL(String(url)).hostname.replace(/^www\./, ""); } catch { return ""; }
}

/** Groups sources by site. Order of first appearance is kept. @template {{domain?: string | null, url: string, id: string}} T @param {T[]} sources */
export function groupBySite(sources) {
  const groups = new Map();
  for (const source of sources) {
    const host = (source.domain || hostOf(source.url) || source.id).replace(/^www\./, "").toLowerCase();
    const list = groups.get(host);
    if (list) list.push(source); else groups.set(host, [source]);
  }
  return [...groups].map(([host, list]) => ({ host, sources: list }));
}
