import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { blend, contrastRatio, parseHex, readColorTokens } from "./contrast.mjs";

const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
const c = readColorTokens(css);

test("contrast helper matches known WCAG values", () => {
  assert.equal(contrastRatio("#000000", "#ffffff").toFixed(1), "21.0");
  assert.equal(contrastRatio("#777777", "#ffffff").toFixed(2), "4.48");
  assert.deepEqual(parseHex("#fff"), [255, 255, 255]);
  assert.throws(() => parseHex("blue"));
});

// Pairs of (text token, surface token) that the interface actually uses.
const TEXT_PAIRS = [
  ["ink", "bg"], ["ink", "surface"], ["ink", "subtle"], ["ink-soft", "surface"], ["ink-soft", "bg"],
  ["muted", "bg"], ["muted", "surface"], ["muted", "subtle"],
  ["faint", "bg"], ["faint", "surface"], ["faint", "subtle"],
  ["brand-ink", "bg"], ["brand-ink", "surface"], ["brand-ink", "brand-soft"],
  ["ok-fg", "ok-bg"], ["bad-fg", "bad-bg"], ["mixed-fg", "mixed-bg"], ["unknown-fg", "unknown-bg"], ["opinion-fg", "opinion-bg"], ["info-fg", "info-bg"],
  ["ink", "brand"],
];

test("text colours reach 4.5:1 on the surfaces they sit on", () => {
  const failures = TEXT_PAIRS.filter(([fg, bg]) => contrastRatio(c[fg], c[bg]) < 4.5).map(([fg, bg]) => `${fg} on ${bg} = ${contrastRatio(c[fg], c[bg]).toFixed(2)}`);
  assert.deepEqual(failures, []);
});

test("result text sits on a white card, tinted by outcome, and still reaches 4.5:1", () => {
  for (const tone of ["ok", "bad", "mixed", "unknown", "opinion", "info"]) {
    assert.ok(contrastRatio(c[`${tone}-fg`], c.surface) >= 4.5, `${tone}-fg on white`);
  }
});

test("light text on the night surfaces reaches 4.5:1 at the opacities used", () => {
  for (const alpha of [0.5, 0.55, 0.6, 0.65, 0.85, 1]) {
    for (const surface of ["night", "night-2"]) {
      const ratio = contrastRatio(blend("#ffffff", alpha, c[surface]), c[surface]);
      assert.ok(ratio >= 4.5, `white at ${alpha} on ${surface} = ${ratio.toFixed(2)}`);
    }
  }
  assert.ok(contrastRatio(c.brand, c.night) >= 4.5, "brand text on night");
});

test("no source file uses white text below 50% opacity on the dark surfaces", () => {
  const offenders = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) walk(path);
      else if (/\.(tsx|ts)$/.test(name)) {
        const text = readFileSync(path, "utf8");
        for (const m of text.matchAll(/text-white\/(\d+)/g)) if (Number(m[1]) < 50) offenders.push(`${path}: ${m[0]}`);
      }
    }
  };
  walk(new URL("..", import.meta.url).pathname);
  assert.deepEqual(offenders, []);
});

test("non-text parts (focus ring, borders that carry meaning) reach 3:1", () => {
  assert.ok(contrastRatio(c["brand-ink"], c.bg) >= 3, "focus ring");
  assert.ok(contrastRatio(c["line-strong"], c.surface) >= 1.5, "decorative card line is allowed to be quiet");
});
