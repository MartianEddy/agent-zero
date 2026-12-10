"""Read-side projection of media analysis for the results payload (no raw metadata values)."""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.investigation import InvestigationStatus
from app.modules.investigations.media.fingerprints import hamming_distance
from app.modules.investigations.media.provenance import public_provenance_summary
from app.modules.investigations.models import (
    AuditEvent,
    Evidence,
    Investigation,
    MediaAnalysisRun,
    MediaAsset,
)

SAME_MAX_DISTANCE = 4
VERY_SIMILAR_MAX_DISTANCE = 10
SEEN_BEFORE_LIMIT = 5
SEEN_BEFORE_SCAN_LIMIT = 500
_ACTIVE = {
    InvestigationStatus.RECEIVED,
    InvestigationStatus.PROCESSING,
    InvestigationStatus.ANALYZING,
    InvestigationStatus.RESEARCHING,
    InvestigationStatus.CORROBORATING,
    InvestigationStatus.GENERATING_BRIEF,
}
_CODEC_LABELS = {"h264": "H.264", "hevc": "H.265", "vp8": "VP8", "vp9": "VP9", "av1": "AV1"}
_C2PA_REASONS = {
    "NOT_PRESENT": "No Content Credentials were found in the file.",
    "VALID": "Content Credentials were found and passed the check.",
    "INVALID": "Content Credentials were found, but they did not pass the check.",
    "UNSUPPORTED": "This file type could not be checked for Content Credentials.",
    "INDETERMINATE": "Content Credentials may be present, but the check was not conclusive.",
}


def _first_run(runs: list[MediaAnalysisRun], analyzer_id: str, asset_id: UUID | None):
    for run in runs:
        if run.analyzer_id == analyzer_id and run.media_asset_id == asset_id:
            return run
    return None


def _step(step: str, status: str, reason: str | None) -> dict[str, object]:
    return {"step": step, "status": status, "reason": reason}


def _by_run(
    run: MediaAnalysisRun | None, active: bool, done_reason: str | None, failed: str, step: str
) -> dict[str, object]:
    if run is None:
        return _step(step, "PENDING" if active else "SKIPPED", None if active else failed)
    if run.status == "COMPLETED":
        return _step(step, "DONE", done_reason)
    if run.status == "RUNNING":
        return _step(step, "PENDING", None)
    return _step(step, "FAILED", failed)


def _clean_software(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"[\x00-\x1f<>]", " ", value).strip()[:128]
    return text or None


def _file_summary(
    original: MediaAsset, metadata_run: MediaAnalysisRun | None
) -> dict[str, object]:
    file: dict[str, object] = {
        "format": None,
        "width": None,
        "height": None,
        "camera_details_present": False,
        "capture_time_present": False,
        "location_present": False,
        "edited_with": None,
    }
    if original.media_type == "VIDEO":
        streams = (original.metadata_json or {}).get("streams")
        video = next(
            (
                item
                for item in streams or []
                if isinstance(item, dict) and item.get("codec_type") == "video"
            ),
            {},
        )
        codec = str(video.get("codec_name") or "").lower()
        file["format"] = _CODEC_LABELS.get(codec, codec.upper()) if codec else None
        file["width"] = video.get("width")
        file["height"] = video.get("height")
        return file
    observations = metadata_run.observations_json if metadata_run else None
    if not isinstance(observations, dict):
        return file
    safe = observations.get("safe") if isinstance(observations.get("safe"), dict) else {}
    internal = (
        observations.get("internal") if isinstance(observations.get("internal"), dict) else {}
    )
    sensitive = (
        observations.get("sensitive") if isinstance(observations.get("sensitive"), dict) else {}
    )
    stamps = sensitive.get("timestamps") if isinstance(sensitive.get("timestamps"), list) else []
    file["format"] = str(safe["format"]).upper() if safe.get("format") else None
    file["width"] = safe.get("width")
    file["height"] = safe.get("height")
    file["camera_details_present"] = bool(internal.get("make") or internal.get("model"))
    file["capture_time_present"] = any(
        isinstance(item, dict)
        and item.get("source_tag") in {"DateTimeOriginal", "DateTimeDigitized"}
        for item in stamps
    )
    file["location_present"] = bool(safe.get("gps_present"))
    file["edited_with"] = _clean_software(internal.get("software"))
    return file


def media_assets_payload(
    session: Session, media_assets: list[MediaAsset]
) -> list[dict[str, object]]:
    """Asset list items with dimensions; original image sizes come from the file-details run."""
    ids = [item.id for item in media_assets]
    sizes: dict[UUID, tuple[object, object]] = {}
    if ids:
        for run in session.scalars(
            select(MediaAnalysisRun).where(
                MediaAnalysisRun.media_asset_id.in_(ids),
                MediaAnalysisRun.analyzer_id == "FILE_METADATA",
                MediaAnalysisRun.status == "COMPLETED",
            )
        ):
            safe = (run.observations_json or {}).get("safe")
            if isinstance(safe, dict):
                sizes[run.media_asset_id] = (safe.get("width"), safe.get("height"))
    payload = []
    for item in media_assets:
        meta = item.metadata_json or {}
        width, height = meta.get("width"), meta.get("height")
        if width is None and item.id in sizes:
            width, height = sizes[item.id]
        if width is None and item.media_type == "VIDEO":
            video = next(
                (
                    s
                    for s in meta.get("streams") or []
                    if isinstance(s, dict) and s.get("codec_type") == "video"
                ),
                {},
            )
            width, height = video.get("width"), video.get("height")
        entry: dict[str, object] = {
            "id": str(item.id),
            "media_type": item.media_type,
            "mime_type": item.mime_type,
            "size_bytes": item.size_bytes,
            "role": item.asset_role,
            "artifact_type": item.artifact_type,
            "parent_asset_id": str(item.parent_asset_id) if item.parent_asset_id else None,
            "width": width if isinstance(width, int) else None,
            "height": height if isinstance(height, int) else None,
        }
        if item.artifact_type == "VIDEO_KEYFRAME":
            entry["frame_index"] = meta.get("frame_index")
            entry["timestamp_seconds"] = meta.get("timestamp_seconds")
        payload.append(entry)
    return payload


def _seen_before(
    session: Session, investigation: Investigation, own_hash: str
) -> list[dict[str, object]]:
    rows = session.execute(
        select(MediaAnalysisRun, Investigation)
        .join(Investigation, Investigation.id == MediaAnalysisRun.investigation_id)
        .join(MediaAsset, MediaAsset.id == MediaAnalysisRun.media_asset_id)
        .where(
            MediaAnalysisRun.analyzer_id == "PERCEPTUAL_HASH",
            MediaAnalysisRun.status == "COMPLETED",
            MediaAsset.artifact_type == "NORMALIZED_IMAGE",
            Investigation.owner_id == investigation.owner_id,
            Investigation.id != investigation.id,
        )
        .order_by(Investigation.created_at.desc())
        .limit(SEEN_BEFORE_SCAN_LIMIT)
    ).all()
    matches: list[dict[str, object]] = []
    seen: set[UUID] = set()
    for run, other in rows:
        other_hash = (run.observations_json or {}).get("hash")
        if other.id in seen or not isinstance(other_hash, str):
            continue
        try:
            distance = hamming_distance(own_hash, other_hash)
        except ValueError:
            continue
        if distance > VERY_SIMILAR_MAX_DISTANCE:
            continue
        seen.add(other.id)
        matches.append(
            {
                "investigation_id": str(other.id),
                "reference": other.reference,
                "created_at": other.created_at.isoformat(),
                "distance": distance,
                "match": "SAME" if distance <= SAME_MAX_DISTANCE else "VERY_SIMILAR",
            }
        )
        if len(matches) >= SEEN_BEFORE_LIMIT:
            break
    return matches


def seen_before_for(session: Session, investigation: Investigation) -> list[dict[str, object]]:
    """Earlier cases of the same owner with the same or a very similar image."""
    run = session.scalar(
        select(MediaAnalysisRun)
        .join(MediaAsset, MediaAsset.id == MediaAnalysisRun.media_asset_id)
        .where(
            MediaAnalysisRun.investigation_id == investigation.id,
            MediaAnalysisRun.analyzer_id == "PERCEPTUAL_HASH",
            MediaAnalysisRun.status == "COMPLETED",
            MediaAsset.artifact_type == "NORMALIZED_IMAGE",
        )
    )
    own = (run.observations_json or {}).get("hash") if run is not None else None
    return _seen_before(session, investigation, own) if isinstance(own, str) else []


def build_media_summary(
    session: Session, investigation: Investigation, media_assets: list[MediaAsset]
) -> dict[str, object] | None:
    originals = sorted(
        (a for a in media_assets if a.asset_role == "ORIGINAL"), key=lambda a: a.created_at
    )
    if not originals:
        return None
    original = originals[0]
    is_video = original.media_type == "VIDEO"
    active = investigation.status in _ACTIVE
    derived = [a for a in media_assets if a.parent_asset_id == original.id]
    normalized = next(
        (
            a
            for a in sorted(derived, key=lambda a: a.created_at, reverse=True)
            if a.artifact_type == "NORMALIZED_IMAGE"
        ),
        None,
    )
    keyframes = sorted(
        (a for a in derived if a.artifact_type == "VIDEO_KEYFRAME"),
        key=lambda a: (a.metadata_json or {}).get("frame_index", 0),
    )
    runs = list(
        session.scalars(
            select(MediaAnalysisRun).where(MediaAnalysisRun.investigation_id == investigation.id)
        )
    )
    metadata_run = _first_run(runs, "FILE_METADATA", original.id)
    phash_run = _first_run(runs, "PERCEPTUAL_HASH", normalized.id if normalized else None)
    c2pa_run = _first_run(runs, "C2PA", original.id)

    if is_video:
        has_details = bool((original.metadata_json or {}).get("format"))
        if has_details:
            details = _step("FILE_DETAILS", "DONE", None)
        else:
            details = _step(
                "FILE_DETAILS",
                "PENDING" if active else "FAILED",
                None if active else "The video details could not be read.",
            )
        frame_runs = [_first_run(runs, "PERCEPTUAL_HASH", k.id) for k in keyframes]
        if any(r is not None and r.status == "COMPLETED" for r in frame_runs):
            fingerprint = _step("FINGERPRINT", "DONE", None)
        elif keyframes:
            fingerprint = _step(
                "FINGERPRINT",
                "PENDING" if active else "FAILED",
                None if active else "The video frames could not be fingerprinted.",
            )
        else:
            fingerprint = _step(
                "FINGERPRINT",
                "PENDING" if active else "SKIPPED",
                None if active else "No video frames were available to fingerprint.",
            )
        credentials = _step(
            "CONTENT_CREDENTIALS", "SKIPPED", "Content Credentials are checked for images only."
        )
        if keyframes:
            keyframe_step = _step("KEYFRAMES", "DONE", f"{len(keyframes)} frames were taken.")
        else:
            keyframe_step = _step(
                "KEYFRAMES",
                "PENDING" if active else "FAILED",
                None if active else "No frames could be taken from the video.",
            )
    else:
        details = _by_run(
            metadata_run, active, None, "The file details could not be read.", "FILE_DETAILS"
        )
        fingerprint = _by_run(
            phash_run, active, None, "The image fingerprint could not be calculated.", "FINGERPRINT"
        )
        state = (c2pa_run.observations_json or {}).get("state") if c2pa_run else None
        credentials = _by_run(
            c2pa_run,
            active,
            _C2PA_REASONS.get(str(state)),
            "The Content Credentials check could not be completed.",
            "CONTENT_CREDENTIALS",
        )
        keyframe_step = _step(
            "KEYFRAMES", "SKIPPED", "This is an image, so no video frames were taken."
        )

    visual_done = session.scalar(
        select(Evidence.id).where(
            Evidence.investigation_id == investigation.id,
            Evidence.method == "MEDIA_VISUAL_OBSERVATION",
        )
    )
    audit_types = set(
        session.scalars(
            select(AuditEvent.event_type).where(
                AuditEvent.investigation_id == investigation.id,
                AuditEvent.event_type.in_(
                    ["MEDIA_VISUAL_ANALYSIS_FAILED", "MEDIA_VISUAL_ANALYSIS_EMPTY"]
                ),
            )
        )
    )
    if visual_done:
        visual = _step("VISUAL_REVIEW", "DONE", None)
    elif "MEDIA_VISUAL_ANALYSIS_FAILED" in audit_types:
        visual = _step(
            "VISUAL_REVIEW", "FAILED", "The visual review was unavailable for this file."
        )
    elif "MEDIA_VISUAL_ANALYSIS_EMPTY" in audit_types:
        visual = _step("VISUAL_REVIEW", "DONE", "Nothing relevant to the claim was described.")
    elif active:
        visual = _step("VISUAL_REVIEW", "PENDING", None)
    else:
        visual = _step("VISUAL_REVIEW", "SKIPPED", "The visual review was not run for this case.")

    provenance = None
    if c2pa_run is not None and isinstance(c2pa_run.observations_json, dict):
        provenance = {
            **public_provenance_summary(c2pa_run.observations_json),
            "analysis_run_id": str(c2pa_run.id),
        }
    seen_before: list[dict[str, object]] = []
    own_hash = (phash_run.observations_json or {}).get("hash") if phash_run else None
    if not is_video and isinstance(own_hash, str):
        seen_before = _seen_before(session, investigation, own_hash)
    return {
        "kind": original.media_type,
        "preview_ready": normalized is not None and not is_video,
        "frames": [
            {
                "index": (k.metadata_json or {}).get("frame_index"),
                "timestamp_seconds": (k.metadata_json or {}).get("timestamp_seconds"),
            }
            for k in keyframes
        ],
        "file": _file_summary(original, metadata_run),
        "provenance": provenance,
        "analysis": [details, fingerprint, credentials, visual, keyframe_step],
        "seen_before": seen_before,
    }
