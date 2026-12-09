// Plain-language presentation of the optional `confidence_detail` field (CONTRACT.md section 1).
// The score describes how settled the evidence looks. It is never the chance that a claim is true
// and never proof, so every string here talks about evidence strength, not truth.

/**
 * @typedef {{ group: string, direction: "SUPPORTS" | "CONTRADICTS", weight: number, tier?: string | null }} Driver
 * @typedef {{ score?: number | null, interval?: [number, number] | null, p_true?: number | null,
 *   groups_for?: number, groups_against?: number, drivers?: Driver[] | null, method?: string }} ConfidenceDetail
 */

const TIER_LABEL = {
  PRIMARY: "Official source",
  AUTHORITATIVE_REFERENCE: "Reference source",
  REPUTABLE_REPORTING: "News reporting",
  UNKNOWN: "Source of unknown standing",
};

/** Returns a clean detail object, or null when the field is absent or unusable. */
export function normalizeConfidenceDetail(detail) {
  if (!detail || typeof detail !== "object") return null;
  const num = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);
  const score = num(detail.score);
  const clamp01 = (value) => Math.min(1, Math.max(0, value));
  let interval = null;
  if (Array.isArray(detail.interval) && detail.interval.length === 2) {
    const [a, b] = [num(detail.interval[0]), num(detail.interval[1])];
    if (a !== null && b !== null) interval = [clamp01(Math.min(a, b)), clamp01(Math.max(a, b))];
  }
  const pTrue = num(detail.p_true);
  const drivers = Array.isArray(detail.drivers)
    ? detail.drivers
      .filter((d) => d && typeof d.group === "string" && (d.direction === "SUPPORTS" || d.direction === "CONTRADICTS") && num(d.weight) !== null)
      .map((d) => ({ group: d.group, direction: d.direction, weight: Math.abs(d.weight), tier: typeof d.tier === "string" ? d.tier : null }))
    : [];
  if (score === null && interval === null && pTrue === null && drivers.length === 0) return null;
  return {
    score: score === null ? null : Math.round(Math.min(100, Math.max(0, score))),
    interval,
    pTrue: pTrue === null ? null : clamp01(pTrue),
    groupsFor: num(detail.groups_for) ?? 0,
    groupsAgainst: num(detail.groups_against) ?? 0,
    drivers,
  };
}

/** Evidence-strength words. Uses the score when there is one, else the older LOW/MEDIUM/HIGH field. */
export function strengthWords(score, legacy) {
  if (typeof score === "number") {
    if (score >= 80) return "Strong";
    if (score >= 60) return "Moderate";
    return "Limited";
  }
  if (legacy === "HIGH") return "Strong";
  if (legacy === "MEDIUM") return "Moderate";
  if (legacy === "LOW") return "Limited";
  return null;
}

export function strengthSentence(words) {
  if (words === "Strong") return "Several independent sources point the same way.";
  if (words === "Moderate") return "Some solid sources point one way, but more would settle it.";
  if (words === "Limited") return "Only thin evidence was found, so treat this result with care.";
  return "";
}

export function intervalSentence(interval) {
  if (!interval) return "";
  const width = interval[1] - interval[0];
  const pct = (v) => `${Math.round(v * 100)}`;
  const spread = width <= 0.25 ? "Narrow range: the sources agree closely." : width <= 0.5 ? "Medium range: some uncertainty remains." : "Wide range: the evidence is thin, so the result could shift with new sources.";
  return `Plausible range ${pct(interval[0])} to ${pct(interval[1])} on a scale where 0 means sources challenge the claim and 100 means they back it. ${spread}`;
}

export function weightWords(weight) {
  if (weight >= 2.5) return "Very strong";
  if (weight >= 1.5) return "Strong";
  if (weight >= 0.8) return "Moderate";
  return "Weak";
}

export function tierLabel(tier) {
  return (tier && TIER_LABEL[tier]) || "Source";
}

export function driverSentence(driver) {
  const verb = driver.direction === "SUPPORTS" ? "backs the claim" : "challenges the claim";
  return `${driver.group} ${verb}.`;
}
