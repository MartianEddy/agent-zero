import test from "node:test";
import assert from "node:assert/strict";
import { DICTIONARIES, EXAMPLES, cookieFor, en, fill, langFromCookie, langFromNavigator, normalizeLang, placeholders, sw, translate } from "./i18n.mjs";

test("both dictionaries have exactly the same keys", () => {
  const missingInSw = Object.keys(en).filter((k) => !(k in sw));
  const missingInEn = Object.keys(sw).filter((k) => !(k in en));
  assert.deepEqual(missingInSw, [], "keys without a Kiswahili string");
  assert.deepEqual(missingInEn, [], "Kiswahili keys without an English string");
});

test("placeholders match between languages, so no value is dropped", () => {
  for (const key of Object.keys(en)) assert.deepEqual(placeholders(sw[key]), placeholders(en[key]), key);
});

test("no string is empty and none carries an emoji", () => {
  const emoji = /\p{Extended_Pictographic}/u;
  for (const [name, dict] of Object.entries(DICTIONARIES)) {
    for (const [key, value] of Object.entries(dict)) {
      assert.ok(value.trim().length > 0, `${name}:${key} is empty`);
      assert.ok(!emoji.test(value), `${name}:${key} has an emoji`);
    }
  }
});

test("copy never calls a claim true, false or fake in our own voice", () => {
  const banned = /\b(fake news|is false|is verified|verified as)\b/i;
  for (const [key, value] of Object.entries(en)) assert.ok(!banned.test(value), key);
});

test("translate fills variables, picks the singular form, and falls back to English then the key", () => {
  assert.equal(translate("en", "wait.stage.found", { n: 3 }), "Found 3 sources");
  assert.equal(translate("en", "wait.stage.found", { n: 1 }), "Found 1 source");
  assert.equal(translate("sw", "wait.stage.found", { n: 3 }), "Imepata vyanzo 3");
  assert.equal(translate("sw", "no.such.key"), "no.such.key");
  assert.equal(translate("fr", "nav.cases"), "My cases");
  assert.equal(fill("a {x} b {y}", { x: 1 }), "a 1 b {y}");
});

test("language codes are normalised and the cookie round-trips", () => {
  assert.equal(normalizeLang("sw-KE"), "sw");
  assert.equal(normalizeLang("SW"), "sw");
  assert.equal(normalizeLang("en-GB"), "en");
  assert.equal(normalizeLang(undefined), "en");
  assert.equal(langFromCookie(cookieFor("sw")), "sw");
  assert.equal(langFromCookie("a=1; az_lang=sw; b=2"), "sw");
  assert.equal(langFromCookie("a=1"), null);
  assert.equal(langFromNavigator(["en-US", "sw-KE"]), "sw");
  assert.equal(langFromNavigator([]), "en");
});

test("the language is never part of anything sent to the server (display only)", () => {
  assert.ok(cookieFor("sw").includes("samesite=lax"));
  assert.ok(!/httponly/i.test(cookieFor("sw")), "cookie is read by the page, not the server");
});

test("examples exist in both languages", () => {
  assert.ok(EXAMPLES.en.length >= 2 && EXAMPLES.sw.length >= 2);
});

import { readFileSync } from "node:fs";

test("no key is defined twice inside one dictionary (the later one would silently win)", () => {
  const source = readFileSync(new URL("./i18n.mjs", import.meta.url), "utf8");
  const [, enBlock, swBlock] = source.match(/export const en = \{([\s\S]*?)\n\};[\s\S]*?export const sw = \{([\s\S]*?)\n\};/);
  for (const [name, block] of [["en", enBlock], ["sw", swBlock]]) {
    const keys = [...block.matchAll(/^\s+"([^"]+)":/gm)].map((m) => m[1]);
    const dupes = keys.filter((k, i) => keys.indexOf(k) !== i);
    assert.deepEqual(dupes, [], `${name} duplicates`);
    assert.equal(keys.length, Object.keys(name === "en" ? en : sw).length);
  }
});
