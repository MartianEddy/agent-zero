// Plain explanation of a result, and highlighting of the words a passage shares with the claim.
// Both are defensive: older cases have no outcome, and passages are untrusted text.

const TEXT_LIMIT = 400;

/** The outcome stored with a finding, or null when absent or malformed. */
export function readOutcome(detail) {
  const raw = detail && typeof detail === "object" ? detail.outcome : null;
  if (!raw || typeof raw !== "object") return null;
  const clean = (v) => (typeof v === "string" ? v.trim().slice(0, TEXT_LIMIT) : "");
  const headline = clean(raw.headline);
  const why = clean(raw.why);
  if (!headline || !why) return null;
  return {
    code: clean(raw.code),
    headline,
    why,
    nextStep: clean(raw.next_step),
    technical: raw.technical === true,
  };
}

const STOP = new Set(["that", "this", "with", "from", "have", "been", "were", "will", "than", "then", "they", "their", "which", "about", "after", "before", "also", "into", "over", "under", "more", "most", "some", "such"]);

/** Words of the claim worth highlighting in a passage: 4+ letters or any number, no filler. */
export function claimTerms(claim) {
  const words = String(claim ?? "").toLowerCase().match(/[\p{L}\p{N}][\p{L}\p{N}.,'’-]*/gu) ?? [];
  const terms = new Set();
  for (const word of words) {
    const w = word.replace(/[.,'’-]+$/u, "");
    if (!w) continue;
    if (/\p{N}/u.test(w) || (w.length >= 4 && !STOP.has(w))) terms.add(w);
  }
  return [...terms].sort((a, b) => b.length - a.length);
}

/** Split text into [{text, match}] so a renderer can wrap matches in <mark>. No HTML involved. */
export function highlightSegments(text, claim) {
  const source = String(text ?? "");
  const terms = claimTerms(claim);
  if (!source || terms.length === 0) return [{ text: source, match: false }];
  const escaped = terms.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(${escaped.join("|")})`, "giu");
  const out = [];
  let last = 0;
  for (const m of source.matchAll(pattern)) {
    if (m.index > last) out.push({ text: source.slice(last, m.index), match: false });
    out.push({ text: m[0], match: true });
    last = m.index + m[0].length;
  }
  if (last < source.length) out.push({ text: source.slice(last), match: false });
  return out.length ? out : [{ text: source, match: false }];
}

/** A short excerpt centred on the first highlighted term, so the relevant fact is in view. */
export function excerptAround(text, claim, max = 260) {
  const source = String(text ?? "").replace(/\s+/g, " ").trim();
  if (source.length <= max) return source;
  const terms = claimTerms(claim);
  const lower = source.toLowerCase();
  let at = -1;
  for (const t of terms) {
    const i = lower.indexOf(t);
    if (i >= 0 && (at < 0 || i < at)) at = i;
  }
  if (at < 0) return `${source.slice(0, max).trimEnd()}…`;
  const start = Math.max(0, at - Math.floor(max / 3));
  const end = Math.min(source.length, start + max);
  return `${start > 0 ? "…" : ""}${source.slice(start, end).trim()}${end < source.length ? "…" : ""}`;
}
