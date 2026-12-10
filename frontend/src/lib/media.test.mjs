import test from "node:test";
import assert from "node:assert/strict";
import { acceptedMediaType, actionKey, clampOffset, clampZoom, formatTimestamp, isShowableMediaEvidence, looksLikeJson, previewAvailable, seenBeforeKey, statusKey, stepKey, viewerItems, zoomOffset } from "./media.mjs";
import { en, sw } from "./i18n.mjs";

test("timestamps read as m:ss", () => {
  assert.equal(formatTimestamp(0), "0:00");
  assert.equal(formatTimestamp(3.2), "0:03");
  assert.equal(formatTimestamp(65), "1:05");
  assert.equal(formatTimestamp(600.9), "10:00");
  assert.equal(formatTimestamp(-4), "0:00");
  assert.equal(formatTimestamp(null), "0:00");
  assert.equal(formatTimestamp(Number.NaN), "0:00");
});

test("raw probe JSON is recognised and hidden, plain sentences are kept", () => {
  assert.equal(looksLikeJson('{"streams":[{"codec_name":"h264"}],"format":{}}'), true);
  assert.equal(looksLikeJson('  [{"a":1}]  '), true);
  assert.equal(looksLikeJson("The video is 12 seconds long."), false);
  assert.equal(looksLikeJson("Safe decoded fields: {\"format\":\"PNG\"}. Analyzed"), false);
  assert.equal(isShowableMediaEvidence({ method: "MEDIA_METADATA", content: '{"format":{"duration":"3"}}' }), false);
  assert.equal(isShowableMediaEvidence({ method: "MEDIA_METADATA", content: "The video is 3 seconds long." }), true);
  assert.equal(isShowableMediaEvidence({ method: "MEDIA_VISUAL_OBSERVATION", content: "{}" }), true);
});

test("an empty file type is accepted by extension, other types are not", () => {
  assert.equal(acceptedMediaType({ type: "", name: "IMG_0042.JPG" }), "image/jpeg");
  assert.equal(acceptedMediaType({ type: "", name: "clip.mp4" }), "video/mp4");
  assert.equal(acceptedMediaType({ type: "", name: "pic.webp" }), "image/webp");
  assert.equal(acceptedMediaType({ type: "", name: "notes.pdf" }), null);
  assert.equal(acceptedMediaType({ type: "", name: "noextension" }), null);
  assert.equal(acceptedMediaType({ type: "image/png", name: "x" }), "image/png");
  assert.equal(acceptedMediaType({ type: "application/pdf", name: "x.jpg" }), null);
  assert.equal(acceptedMediaType(null), null);
});

test("seen-before wording and check labels map to translation keys that exist in both languages", () => {
  assert.equal(en[seenBeforeKey("SAME")], "The same image");
  assert.equal(en[seenBeforeKey("VERY_SIMILAR")], "A very similar image");
  const keys = [...["FILE_DETAILS", "FINGERPRINT", "CONTENT_CREDENTIALS", "VISUAL_REVIEW", "KEYFRAMES"].map(stepKey), ...["DONE", "FAILED", "SKIPPED", "PENDING", "other"].map(statusKey),
    ...["c2pa.edited", "c2pa.created", "c2pa.cropped", "weird.thing", undefined].map(actionKey), seenBeforeKey("SAME"), seenBeforeKey("VERY_SIMILAR")];
  for (const key of keys) { assert.ok(key in en, key); assert.ok(key in sw, key); }
  assert.equal(stepKey("NOPE"), null);
});

test("the lightbox steps through frames for a video and shows one image otherwise", () => {
  const summary = { frames: [{ index: 0, timestamp_seconds: 3.2 }, { index: 1, timestamp_seconds: 9 }] };
  assert.deepEqual(viewerItems("abc", summary, { isVideo: true, previewAvailable: false }).map((i) => i.src), ["/api/investigations/abc/media/frames/0", "/api/investigations/abc/media/frames/1"]);
  assert.deepEqual(viewerItems("abc", null, { isVideo: false, previewAvailable: true }), [{ src: "/api/investigations/abc/media-preview", seconds: null }]);
  assert.deepEqual(viewerItems("abc", null, { isVideo: false, previewAvailable: false }), []);
  assert.deepEqual(viewerItems("abc", {}, { isVideo: true, previewAvailable: true }), []);
});

test("the preview shows as soon as it is ready, or at the end for older cases", () => {
  assert.equal(previewAvailable({ preview_ready: true }, false), true);
  assert.equal(previewAvailable({ preview_ready: false }, true), false);
  assert.equal(previewAvailable(null, false), false);
  assert.equal(previewAvailable(undefined, true), true);
});

test("zoom stays in range and panning cannot leave the image", () => {
  assert.equal(clampZoom(0.2), 1);
  assert.equal(clampZoom(99), 6);
  assert.equal(clampZoom(Number.NaN), 1);
  assert.equal(clampOffset(500, 800, 1000, 1), 0);
  assert.equal(clampOffset(500, 800, 1000, 2), 300);
  assert.equal(clampOffset(-500, 800, 1000, 2), -300);
  // zooming about the centre keeps the offset at zero; about a point it moves toward it
  assert.equal(zoomOffset(0, 0, 1, 2), 0);
  assert.equal(zoomOffset(0, 100, 1, 2), -100);
});
