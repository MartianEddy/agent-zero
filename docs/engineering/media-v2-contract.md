# Media v2: contract between the pipeline, the viewer and WhatsApp intake

Date: 2026-12-10. Status: in build.

## Why
Audit findings (context-gatherer, 2026-12-10):
- WhatsApp rejects every image and video ("I can't read images yet"). Most claims in Kenya arrive as screenshots and forwarded photos.
- The vision step only runs when the first claim contains a cue word ("shows", "sign" ...). "This photo is from the 2023 protest" is never looked at.
- The analysis copy is a full-size lossless PNG (a 20 MP photo is tens of MB in a 512 MB worker).
- Video keyframes are stored but have no asset rows, no API and no viewer.
- The perceptual hash is computed and never compared with anything.
- The viewer shows a 320 px preview only after the case finishes, with no zoom, no frames, and provenance details that are collected but never shown.
- Analyzer failures collapse into "Part of the image review could not be completed".

## Ownership (disjoint files)
| Stream | Owns |
|---|---|
| A. Pipeline | `backend/app/modules/investigations/{media_analysis.py,image_safety.py}`, `.../media/**`, `.../orchestrator/media_review.py`, the media endpoints and the media part of the results payload in `.../investigations/routes.py`, tests `backend/tests/test_media_*.py`, `test_image_safety.py` |
| B. Viewer | `frontend/**` only |
| C. WhatsApp intake | `backend/app/modules/channels/whatsapp.py`, `backend/app/modules/conversations/**`, `backend/app/tasks.py` (media task only), `backend/app/modules/investigations/service.py` (only if needed to attach a media asset), tests `backend/tests/test_whatsapp_media*.py` |

## API (stream A provides, stream B consumes)
All endpoints are owner-scoped exactly like `/results` (same `InvestigationService.get(..., also_visible=readable_by_web_user())`), return `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`, `Content-Security-Policy: default-src 'none'; img-src 'self'; sandbox`, `Content-Disposition: inline`.

1. `GET /api/v1/investigations/{id}/media-preview` (exists). Returns the normalized, metadata-stripped display copy. From v2 the copy is downscaled so its long side is at most 2048 px. Available as soon as the derivative exists, not only when the case finishes. 404 body `{"detail": "Image preview is not ready"}` while it is being prepared, 404 `"Image preview not found"` when the case has no image, 503 when storage fails.
2. `GET /api/v1/investigations/{id}/media/frames/{index}` (new). Returns keyframe JPEG `index` (0-based) of the case's video. 404 when absent.
3. `GET /api/v1/investigations/{id}/results` additions:
   - `media_assets[]` items gain `width`, `height` (ints or null) and, for keyframes, `artifact_type: "VIDEO_KEYFRAME"`, `frame_index`, `timestamp_seconds`.
   - `media_summary` (new, null when the case has no media):
     ```json
     {
       "kind": "IMAGE" | "VIDEO",
       "preview_ready": true,
       "frames": [{"index": 0, "timestamp_seconds": 3.2}],
       "file": {"format": "JPEG", "width": 4032, "height": 3024,
                "camera_details_present": true, "capture_time_present": true,
                "location_present": false, "edited_with": "Adobe Photoshop" | null},
       "provenance": {...existing public_provenance_summary...} | null,
       "analysis": [{"step": "FILE_DETAILS"|"FINGERPRINT"|"CONTENT_CREDENTIALS"|"VISUAL_REVIEW"|"KEYFRAMES",
                     "status": "DONE"|"FAILED"|"SKIPPED"|"PENDING", "reason": "plain sentence" | null}],
       "seen_before": [{"investigation_id": "...", "reference": "AZ-XXXXX", "created_at": "...",
                        "distance": 3, "match": "SAME"|"VERY_SIMILAR"}]
     }
     ```
     `seen_before` only compares with the SAME owner's other cases (privacy), Hamming distance on the 64-bit pHash: 0 to 4 SAME, 5 to 10 VERY_SIMILAR, at most 5 items, newest first. Never exact GPS, never camera serials, never raw EXIF values except the editing software name.
4. Media evidence texts shown to users must be plain sentences, never raw ffprobe JSON.

## Pipeline behaviour (stream A)
- Visual review runs for every image or video case (one bounded model call, all claims passed together), not only on cue words. Skip only when there are no claims or the budget is used. Prompt stays: describe, read visible text, no identification of people, no forensic or AI-detection claims.
- Keyframes become `MediaAsset` rows (`asset_role DERIVED`, `artifact_type VIDEO_KEYFRAME`, `metadata_json {frame_index, timestamp_seconds}`), and get a pHash.
- Every analysis step records a status with a plain reason, which feeds `media_summary.analysis` and replaces the vague catch-all limitation.

## WhatsApp intake (stream C)
- Image and video messages (and images sent as documents with image MIME) are downloaded from the Graph API with the business token (media id, then URL, then bytes; size cap `max_media_bytes`; magic-byte check identical to the web route), stored privately, and attached to a case owned by the sender's account.
- The caption becomes the claim text. With no caption, ask one short question ("What does this image claim? Type it in a sentence, or reply CHECK to have me read the text in it."). CHECK starts the case with the default media prompt.
- Same guardrails as text (safety screens run on the caption).
- Result message for media cases says what was looked at (image text, content credentials, seen before) in one line.
- Bilingual (English and Kiswahili) like the rest of the conversation.
