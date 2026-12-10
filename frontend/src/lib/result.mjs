// Presentation logic for a finished result: which of six visual kinds it is, what was not
// checked, the share text, and whether the evidence report route exists. Pure functions, so the
// wording rules can be tested without a browser.

const CODE_KIND = {
  CONFIRMED_OFFICIAL: "confirmed",
  CONFIRMED_BY_SEVERAL: "confirmed",
  REFUTED_OFFICIAL: "contradicted",
  REFUTED_BY_SEVERAL: "contradicted",
  PARTLY_TRUE: "partly",
  OPINION: "opinion",
  // Undecided, but a credible outlet did say something: reported, not confirmed.
  SINGLE_CREDIBLE_REPORT: "reported",
  SINGLE_CREDIBLE_CHALLENGE: "reported",
  SAME_ORIGIN: "reported",
  CONFLICTING: "reported",
  // Undecided because nothing usable was found.
  NO_RECOGNISED_SOURCES: "notenough",
  NOT_ADDRESSED: "notenough",
  NO_SOURCES_FOUND: "notenough",
  // SOURCES_NOT_READ is technical and handled by the flag below.
};

const STATUS_KIND = {
  SUPPORTED: "confirmed",
  CONTRADICTED: "contradicted",
  PARTLY_TRUE: "partly",
  INSUFFICIENT_EVIDENCE: "notenough",
  NOT_VERIFIABLE: "opinion",
};

/**
 * Visual kind of a result: confirmed, contradicted, partly, reported, notenough, opinion,
 * technical or unknown. A technical outcome always wins: it is our problem, not a verdict.
 * @param {string | null | undefined} status finding status
 * @param {{code?: string, technical?: boolean} | null} outcome from readOutcome()
 */
export function resultKind(status, outcome) {
  if (outcome?.technical) return "technical";
  if (outcome?.code && CODE_KIND[outcome.code]) return CODE_KIND[outcome.code];
  return STATUS_KIND[status ?? ""] ?? "unknown";
}

/** Translation key and visual tone for each kind. Colour is never the only signal: each has its own icon and label. */
export const KIND_META = {
  confirmed: { labelKey: "result.kind.confirmed", tone: "ok", icon: "check" },
  contradicted: { labelKey: "result.kind.contradicted", tone: "bad", icon: "cross" },
  partly: { labelKey: "result.kind.partly", tone: "mixed", icon: "scale" },
  reported: { labelKey: "result.kind.reported", tone: "info", icon: "megaphone" },
  notenough: { labelKey: "result.kind.notenough", tone: "unknown", icon: "question" },
  opinion: { labelKey: "result.kind.opinion", tone: "opinion", icon: "quote" },
  technical: { labelKey: "result.kind.technical", tone: "problem", icon: "wrench" },
  unknown: { labelKey: "result.kind.unknown", tone: "unknown", icon: "question" },
};

/**
 * Items for "What was not checked". Provider gaps and unopened sources come first because they
 * change how much to trust the result; the backend's own limitation sentences follow.
 * The list is never empty. Items with `key` are translated; items with `text` come from the
 * backend as written (English).
 * @param {{failedProviders?: string[], searchUnavailable?: boolean, unretrieved?: number, sourcesRetrieved?: number,
 *   sourcesTotal?: number, retrievalDisabled?: boolean, hasMedia?: boolean, limitations?: string[], extra?: (string | null | undefined)[]}} input
 * @returns {{id: string, key?: string, vars?: Record<string, string | number>, text?: string}[]}
 */
export function notCheckedItems(input = {}) {
  const items = [];
  const failed = (input.failedProviders ?? []).filter(Boolean);
  if (input.searchUnavailable) items.push({ id: "search", key: "nc.search" });
  else if (failed.length > 0) items.push({ id: "providers", key: "nc.providers", vars: { names: failed.join(", ") } });
  const total = input.sourcesTotal ?? 0;
  const retrieved = input.sourcesRetrieved ?? 0;
  if (input.retrievalDisabled || (total > 0 && retrieved === 0)) items.push({ id: "noretrieval", key: "nc.noretrieval" });
  else if ((input.unretrieved ?? 0) > 0) items.push({ id: "unopened", key: "nc.unopened", vars: { n: input.unretrieved } });
  if (input.hasMedia) items.push({ id: "media", key: "nc.media" });
  const seen = new Set();
  for (const raw of [...(input.limitations ?? []), ...(input.extra ?? [])]) {
    const text = typeof raw === "string" ? raw.trim() : "";
    if (!text || seen.has(text)) continue;
    seen.add(text);
    items.push({ id: `text-${items.length}`, text });
  }
  if (items.length === 0) items.push({ id: "none", key: "nc.none" });
  return items.slice(0, 10);
}

const oneLine = (value, max) => {
  const text = String(value ?? "").replace(/\s+/g, " ").trim();
  return text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;
};

/**
 * Text a person can paste into a group. It says what public sources say now, that it is not proof,
 * and that a person decides. It never uses "true", "false" or "fake" as our own verdict.
 * @param {(key: string, vars?: Record<string, string | number>) => string} t
 */
export function buildShareText(t, { claim, headline, why, reference, url }) {
  const vars = { claim: oneLine(claim, 200), headline: oneLine(headline, 140).replace(/[.!?]+$/, ""), why: oneLine(why, 220), ref: reference ?? "" };
  return url ? t("decide.share.template", { ...vars, url }) : t("decide.share.template.nourl", vars);
}

const REPORT_FORMATS = new Set(["pdf", "html", "json"]);

/** The branded PDF is the default download; HTML and JSON stay available for tools. */
export function reportUrl(id, format = "pdf") {
  const chosen = REPORT_FORMATS.has(format) ? format : "pdf";
  return `/api/investigations/${encodeURIComponent(id)}/report?format=${chosen}`;
}

export function reportProbeUrl(id) {
  return `${reportUrl(id, "json")}&probe=1`;
}

/** The report route may not exist yet. Only an explicit success shows the button. */
export function interpretProbe(status) {
  return status === 200 || status === 204 ? "available" : "unavailable";
}
