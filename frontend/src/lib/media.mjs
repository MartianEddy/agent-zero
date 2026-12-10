// Pure helpers for the media viewer. No React here, so they can be tested directly.

export const MEDIA_MIME_TYPES = ["image/jpeg", "image/png", "image/webp", "video/mp4", "video/webm"];
const EXTENSION_TYPES = { jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp", mp4: "video/mp4", webm: "video/webm" };

/**
 * The media type to treat a chosen file as. Some browsers give an empty type for files from chat apps
 * or file managers, so a known extension is accepted too. The server still checks the real bytes.
 * @param {{ type?: string; name?: string } | null | undefined} file
 * @returns {string | null}
 */
export function acceptedMediaType(file) {
  if (!file) return null;
  const type = (file.type ?? "").toLowerCase();
  if (MEDIA_MIME_TYPES.includes(type)) return type;
  if (type) return null;
  const extension = /\.([a-z0-9]+)$/i.exec(file.name ?? "")?.[1]?.toLowerCase();
  return (extension && EXTENSION_TYPES[extension]) || null;
}

/** Seconds as m:ss. Anything that is not a finite, non-negative number reads as 0:00. @param {number | null | undefined} seconds */
export function formatTimestamp(seconds) {
  const total = Number.isFinite(seconds) && seconds > 0 ? Math.floor(seconds) : 0;
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** True when text is a raw JSON object or array, such as probe output. @param {unknown} content */
export function looksLikeJson(content) {
  if (typeof content !== "string") return false;
  const text = content.trim();
  if (!/^[{[]/.test(text) || !/[}\]]$/.test(text)) return false;
  try { JSON.parse(text); return true; } catch { return /"[\w-]+"\s*:/.test(text); }
}

/** Evidence the person should see. Raw metadata dumps are dropped. @param {{ method?: string; content?: string }} item */
export function isShowableMediaEvidence(item) {
  return !(item.method === "MEDIA_METADATA" && looksLikeJson(item.content));
}

/** @param {string} id */
export const previewUrl = (id) => `/api/investigations/${encodeURIComponent(id)}/media-preview`;
/** @param {string} id @param {number} index */
export const frameUrl = (id, index) => `/api/investigations/${encodeURIComponent(id)}/media/frames/${index}`;

/**
 * What the lightbox can step through. An image is one item. A video is its keyframes.
 * @param {string} id
 * @param {{ kind?: string; preview_ready?: boolean; frames?: { index: number; timestamp_seconds?: number | null }[] } | null | undefined} summary
 * @param {{ isVideo: boolean; previewAvailable: boolean }} state
 * @returns {{ src: string; seconds: number | null }[]}
 */
export function viewerItems(id, summary, { isVideo, previewAvailable }) {
  if (isVideo) {
    return (summary?.frames ?? []).map((frame) => ({ src: frameUrl(id, frame.index), seconds: frame.timestamp_seconds ?? 0 }));
  }
  return previewAvailable ? [{ src: previewUrl(id), seconds: null }] : [];
}

/** Whether the preview can be requested. Without a summary (older cases), wait for the case to finish. @param {{ preview_ready?: boolean } | null | undefined} summary @param {boolean} finished */
export function previewAvailable(summary, finished) {
  return summary ? summary.preview_ready === true : finished;
}

/** @param {string | undefined} match */
export function seenBeforeKey(match) {
  return match === "SAME" ? "media.seen.same" : "media.seen.similar";
}

const STEP_KEYS = { FILE_DETAILS: "media.step.file", FINGERPRINT: "media.step.fingerprint", CONTENT_CREDENTIALS: "media.step.credentials", VISUAL_REVIEW: "media.step.visual", KEYFRAMES: "media.step.frames" };
const STATUS_KEYS = { DONE: "media.status.done", FAILED: "media.status.failed", SKIPPED: "media.status.skipped", PENDING: "media.status.pending" };
/** @param {string} step */
export const stepKey = (step) => STEP_KEYS[step] ?? null;
/** @param {string} status */
export const statusKey = (status) => STATUS_KEYS[status] ?? STATUS_KEYS.PENDING;

const ACTION_KEYS = {
  created: "media.act.created", opened: "media.act.opened", edited: "media.act.edited", cropped: "media.act.cropped",
  resized: "media.act.resized", filtered: "media.act.filtered", color_adjustments: "media.act.filtered", placed: "media.act.placed",
  converted: "media.act.converted", published: "media.act.published", transcoded: "media.act.converted",
};
/** Translation key for a credential action such as "c2pa.edited". @param {string | undefined} action */
export function actionKey(action) {
  const name = String(action ?? "").toLowerCase().replace(/^c2pa\./, "").replace(/^[a-z]+\./, "");
  return ACTION_KEYS[name] ?? "media.act.other";
}

export const MIN_ZOOM = 1;
export const MAX_ZOOM = 6;
export const ZOOM_STEP = 1.5;
/** @param {number} value */
export function clampZoom(value) {
  if (!Number.isFinite(value)) return MIN_ZOOM;
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, value));
}

/**
 * Next pan offset after zooming from scale `from` to `to` around a point `d` (pixels from the stage centre),
 * so the point under the cursor stays put.
 * @param {number} offset @param {number} d @param {number} from @param {number} to
 */
export function zoomOffset(offset, d, from, to) {
  return d - (d - offset) * (to / from);
}

/** Keep the image from being dragged off screen. @param {number} offset @param {number} imageSize @param {number} stageSize @param {number} scale */
export function clampOffset(offset, imageSize, stageSize, scale) {
  const limit = Math.max(0, (imageSize * scale - stageSize) / 2);
  return Math.min(limit, Math.max(-limit, offset));
}
