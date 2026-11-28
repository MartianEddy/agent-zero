import test from "node:test";
import assert from "node:assert/strict";
import { safeNext } from "./safe-next.ts";
import { describeDevice } from "./device.ts";

test("safeNext keeps same-site paths", () => {
  assert.equal(safeNext("/investigations/abc?x=1"), "/investigations/abc?x=1");
  assert.equal(safeNext(["/account", "/other"]), "/account");
});

test("safeNext refuses anything that could leave the site", () => {
  for (const bad of ["https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)", "evil", "", undefined]) {
    assert.equal(safeNext(bad), "/account", String(bad));
  }
  assert.equal(safeNext("//evil.example", "/home"), "/home");
});

test("describeDevice gives a short readable name", () => {
  assert.equal(describeDevice("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"), "Chrome on Android");
  assert.equal(describeDevice("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit Version/17 Safari/604.1"), "Safari on iOS");
  assert.equal(describeDevice("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Edg/120"), "Edge on Windows");
  assert.equal(describeDevice(null), "Unknown device");
});
