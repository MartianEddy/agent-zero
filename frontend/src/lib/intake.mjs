// Intake logic: reading the server's answer to a submitted message, the double-submit guard and the
// Idempotency-Key that goes with one submit action.

/**
 * Turns the server's answer to a triage request into what the page should do.
 * - "preview": claims were found, show step 2.
 * - "blocked": a safety or scope case (self-harm, emergency, medicine dose, private person, abuse,
 *   out of scope, other people's data). Show the message kindly. Never offer to check it anyway.
 * - "clarify": no claim found, ask for one more detail.
 * - "error": something failed on the way.
 * @param {number} status HTTP status
 * @param {any} body parsed JSON, or null
 * @returns {{type: "preview" | "blocked" | "clarify" | "error", message?: string, kind?: string}}
 */
export function classifyTriage(status, body) {
  const text = (v) => (typeof v === "string" && v.trim() ? v.trim() : "");
  if (status === 422) {
    // The server answers the same safety cases with 422 and the reply as plain text in `detail`.
    const detail = body && typeof body === "object" ? body.detail : null;
    const message = text(detail);
    if (message) return { type: "blocked", message };
    return { type: "error" };
  }
  if (status < 200 || status >= 300) return { type: "error" };
  const claims = Array.isArray(body?.claims) ? body.claims : [];
  const question = text(body?.clarification_question);
  const blockedKind = body?.blocked && typeof body.blocked === "object" ? text(body.blocked.kind) || "blocked" : null;
  if (blockedKind) return { type: "blocked", kind: blockedKind, message: question };
  if (body?.draft_id && claims.length > 0) return { type: "preview" };
  return { type: "clarify", message: question };
}

/** Same for creating the case directly (POST /investigations): 422 with text is a calm refusal. */
export function classifyCreate(status, body) {
  if (status === 422 && body && typeof body.detail === "string" && body.detail.trim()) return { type: "blocked", message: body.detail.trim() };
  return { type: status >= 200 && status < 300 ? "ok" : "error" };
}

/** A random id for an Idempotency-Key. Works without crypto.randomUUID (older phones, plain http). */
export function newKey(cryptoLike = globalThis.crypto) {
  if (cryptoLike?.randomUUID) return cryptoLike.randomUUID();
  const bytes = new Uint8Array(16);
  if (cryptoLike?.getRandomValues) cryptoLike.getRandomValues(bytes);
  else for (let i = 0; i < 16; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/**
 * One key per submit action. Pressing the button again, or retrying after an error, with the same
 * content reuses the key, so the server treats it as the same submission. Changing the content
 * starts a new submission with a new key.
 */
export function createKeyStore(makeKey = newKey) {
  let fingerprint = null;
  let key = null;
  return {
    keyFor(next) {
      const print = typeof next === "string" ? next : JSON.stringify(next);
      if (print !== fingerprint || !key) { fingerprint = print; key = makeKey(); }
      return key;
    },
    reset() { fingerprint = null; key = null; },
  };
}

/** A lock that lets only the first call through until released. Guards double clicks and double taps. */
export function createSubmitLock() {
  let held = false;
  return {
    tryAcquire() { if (held) return false; held = true; return true; },
    release() { held = false; },
    get held() { return held; },
  };
}

/** The Idempotency-Key header value is accepted only if it is short and made of safe characters. */
export function safeIdempotencyKey(value) {
  const v = typeof value === "string" ? value.trim() : "";
  return /^[A-Za-z0-9_-]{8,128}$/.test(v) ? v : null;
}

/** Character counter state: how many are used, and whether to nudge towards a shorter message. */
export function counterState(length, max = 20000, nudgeAt = 1200) {
  return { n: length, max, long: length >= nudgeAt, full: length >= max };
}
