// WCAG 2.x colour contrast helpers. Used by the token tests so a palette change that drops text
// below 4.5:1 (3:1 for large text and UI parts) fails the build instead of reaching people.

/** @param {string} hex "#rgb" or "#rrggbb" */
export function parseHex(hex) {
  let h = String(hex).trim().replace(/^#/, "");
  if (h.length === 3) h = [...h].map((c) => c + c).join("");
  if (!/^[0-9a-f]{6}$/i.test(h)) throw new Error(`Not a hex colour: ${hex}`);
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export function luminance(rgb) {
  const [r, g, b] = rgb.map((v) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast ratio between two colours (hex strings or [r,g,b]). */
export function contrastRatio(a, b) {
  const la = luminance(typeof a === "string" ? parseHex(a) : a);
  const lb = luminance(typeof b === "string" ? parseHex(b) : b);
  const [hi, lo] = la >= lb ? [la, lb] : [lb, la];
  return (hi + 0.05) / (lo + 0.05);
}

/** Colour of `fg` at `alpha` (0..1) laid over an opaque `bg`. */
export function blend(fg, alpha, bg) {
  const f = typeof fg === "string" ? parseHex(fg) : fg;
  const b = typeof bg === "string" ? parseHex(bg) : bg;
  return f.map((v, i) => Math.round(v * alpha + b[i] * (1 - alpha)));
}

/** Reads `--color-*: #hex;` custom properties from the @theme block of globals.css. */
export function readColorTokens(css) {
  const tokens = {};
  for (const m of css.matchAll(/--color-([a-z0-9-]+):\s*(#[0-9a-fA-F]{3,8})\s*;/g)) tokens[m[1]] = m[2].slice(0, 7);
  return tokens;
}
