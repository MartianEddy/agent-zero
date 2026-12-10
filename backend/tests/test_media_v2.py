import hashlib
import subprocess
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domain.investigation import InputType
from app.modules.investigations.image_safety import image_dimensions, normalize_image
from app.modules.investigations.investigator import ModelRun, VisualAnalysis, VisualObservation
from app.modules.investigations.models import (
    Claim,
    Evidence,
    MediaAnalysisRun,
    MediaAsset,
    User,
)
from app.modules.investigations.orchestrator import common, media_review
from app.modules.investigations.routes import (
    get_investigation_results,
    get_investigation_video_frame,
)
from app.modules.investigations.service import InvestigationService

OWNER = UUID("00000000-0000-4000-8000-000000000001")
OTHER = UUID("00000000-0000-4000-8000-000000000002")


def ffmpeg_bytes(args: list[str]) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-v", "error", *args, "pipe:1"], capture_output=True, check=True
    ).stdout


def image(source: str = "testsrc2=s=64x48", codec: str = "png") -> bytes:
    return ffmpeg_bytes(
        ["-f", "lavfi", "-i", source, "-frames:v", "1", "-f", "image2pipe", "-vcodec", codec]
    )


def video() -> bytes:
    return subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x48:r=5:d=10",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov",
            "-f", "mp4", "pipe:1",
        ],
        capture_output=True,
        check=True,
    ).stdout


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    db = Session(engine, expire_on_commit=False)
    for owner in (OWNER, OTHER):
        db.add(User(id=owner, external_subject=f"subject-{owner}"))
    db.commit()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def make_case(db, owner, media_type="IMAGE", claim="This photo is from the 2023 protest"):
    investigation = InvestigationService(db).create(
        owner_id=owner,
        content=claim,
        input_type=InputType.IMAGE if media_type == "IMAGE" else InputType.VIDEO,
        idempotency_key=f"v2-{uuid4()}",
    )
    asset = MediaAsset(
        investigation_id=investigation.id,
        storage_key=f"private/{uuid4().hex}",
        media_type=media_type,
        mime_type="image/png" if media_type == "IMAGE" else "video/mp4",
        size_bytes=10,
        sha256=uuid4().hex + uuid4().hex,
        metadata_json={},
    )
    db.add(asset)
    db.add(Claim(investigation_id=investigation.id, text=claim, normalized_text=claim.lower()))
    db.commit()
    return investigation, asset


def run_media(db, investigation, asset, data, monkeypatch):
    store: dict[str, bytes] = {}
    monkeypatch.setattr(common, "_get_media_object", lambda key: store.get(key, data))
    with patch(
        "app.modules.investigations.orchestrator.ports.put_private_object",
        side_effect=lambda key, data, content_type: store.__setitem__(key, data),
    ):
        images = media_review._load_or_inspect_media(db, investigation, [asset])
    return images, store


def test_normalization_downscales_long_side_and_keeps_small_images() -> None:
    big, _ = normalize_image(image("testsrc2=s=3000x1500", "mjpeg"))
    assert image_dimensions(big) == (2048, 1024)
    small, _ = normalize_image(image("testsrc2=s=100x50"))
    assert image_dimensions(small) == (100, 50)
    assert b"Exif" not in big[:200]


def test_new_copy_is_v2_and_v1_copy_is_still_found(session, monkeypatch) -> None:
    data = image()
    investigation, asset = make_case(session, OWNER)
    run_media(session, investigation, asset, data, monkeypatch)
    child = session.scalar(select(MediaAsset).where(MediaAsset.parent_asset_id == asset.id))
    assert child.transformation_version == "image-normalization-v2"
    assert child.metadata_json == {"width": 64, "height": 48}

    old_inv, old_asset = make_case(session, OWNER)
    old = MediaAsset(
        investigation_id=old_inv.id,
        parent_asset_id=old_asset.id,
        asset_role="DERIVED",
        artifact_type="NORMALIZED_IMAGE",
        transformation_version="image-normalization-v1",
        storage_key=f"private-derived/{uuid4().hex}.png",
        media_type="IMAGE",
        mime_type="image/png",
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        metadata_json={},
    )
    session.add(old)
    session.commit()
    run_media(session, old_inv, old_asset, data, monkeypatch)
    children = list(
        session.scalars(select(MediaAsset).where(MediaAsset.parent_asset_id == old_asset.id))
    )
    assert [c.transformation_version for c in children] == ["image-normalization-v1"]


class RecordingGateway:
    def __init__(self):
        self.calls = []

    def analyze_visual_content(self, **kwargs):
        self.calls.append(kwargs)
        return ModelRun(
            output=VisualAnalysis(
                observations=[
                    VisualObservation(
                        observation="A crowd holds a banner", confidence="MODERATE", relevance="x"
                    )
                ]
            ),
            provider="openai",
            model="mock",
        )


def test_visual_review_runs_without_cue_words_with_all_claims(session, monkeypatch) -> None:
    data = image()
    investigation, asset = make_case(session, OWNER, claim="This photo is from the 2023 protest")
    session.add(Claim(investigation_id=investigation.id, text="It happened in Nairobi",
                      normalized_text="it happened in nairobi"))
    session.commit()
    images, _ = run_media(session, investigation, asset, data, monkeypatch)
    gateway = RecordingGateway()
    media_review._persist_visual_observations(session, investigation, images, gateway)
    assert len(gateway.calls) == 1
    assert "2023 protest" in gateway.calls[0]["claim_text"]
    assert "Nairobi" in gateway.calls[0]["claim_text"]
    assert session.scalar(select(Evidence).where(Evidence.method == "MEDIA_VISUAL_OBSERVATION"))


def test_video_keyframes_rows_plain_sentence_and_frames_endpoint(session, monkeypatch) -> None:
    investigation, asset = make_case(session, OWNER, "VIDEO")
    _, store = run_media(session, investigation, asset, video(), monkeypatch)
    frames = list(
        session.scalars(
            select(MediaAsset)
            .where(MediaAsset.artifact_type == "VIDEO_KEYFRAME")
            .order_by(MediaAsset.created_at)
        )
    )
    assert len(frames) == 4
    assert all(f.asset_role == "DERIVED" and f.parent_asset_id == asset.id for f in frames)
    assert sorted(f.metadata_json["frame_index"] for f in frames) == [0, 1, 2, 3]
    assert all(f.metadata_json["timestamp_seconds"] > 0 for f in frames)
    runs = list(session.scalars(select(MediaAnalysisRun).where(
        MediaAnalysisRun.analyzer_id == "PERCEPTUAL_HASH")))
    assert len(runs) == 4
    evidence = session.scalar(select(Evidence).where(Evidence.method == "MEDIA_METADATA"))
    assert evidence.content.startswith("Video, 10 seconds, 64x48, H.264; 4 frames were taken at")
    assert "{" not in evidence.content
    assert "streams" in asset.metadata_json

    monkeypatch.setattr("app.modules.investigations.routes.current_owner_id", lambda: OWNER)
    monkeypatch.setattr("app.modules.investigations.routes.readable_by_web_user", lambda: None)
    with patch("app.modules.investigations.routes.get_private_object",
               side_effect=lambda key: store[key]):
        response = get_investigation_video_frame(investigation.id, 2, session)
        assert response.media_type == "image/jpeg"
        assert response.headers["content-disposition"] == "inline"
        assert "sandbox" in response.headers["content-security-policy"]
        for bad in (9, -1):
            with pytest.raises(HTTPException) as error:
                get_investigation_video_frame(investigation.id, bad, session)
            assert error.value.status_code == 404
        monkeypatch.setattr("app.modules.investigations.routes.current_owner_id", lambda: OTHER)
        with pytest.raises(HTTPException) as error:
            get_investigation_video_frame(investigation.id, 2, session)
        assert error.value.status_code == 404
        monkeypatch.setattr("app.modules.investigations.routes.current_owner_id", lambda: OWNER)
        summary = get_investigation_results(investigation.id, session)["media_summary"]
    assert summary["kind"] == "VIDEO"
    assert [f["index"] for f in summary["frames"]] == [0, 1, 2, 3]
    steps = {s["step"]: s for s in summary["analysis"]}
    assert steps["KEYFRAMES"]["status"] == "DONE"
    assert steps["CONTENT_CREDENTIALS"]["status"] == "SKIPPED"


def test_media_summary_file_fields_and_seen_before_owner_isolation(session, monkeypatch) -> None:
    monkeypatch.setattr("app.modules.investigations.routes.readable_by_web_user", lambda: None)
    data = image()
    cases = []
    for owner in (OWNER, OWNER, OTHER):
        investigation, asset = make_case(session, owner)
        run_media(session, investigation, asset, data, monkeypatch)
        cases.append(investigation)
    # A different picture for the same owner must not match.
    different, different_asset = make_case(session, OWNER)
    run_media(session, different, different_asset, image("color=red:s=64x48"), monkeypatch)

    monkeypatch.setattr("app.modules.investigations.routes.current_owner_id", lambda: OWNER)
    summary = get_investigation_results(cases[1].id, session)["media_summary"]
    assert summary["kind"] == "IMAGE" and summary["preview_ready"] is True
    assert summary["file"] == {
        "format": "PNG", "width": 64, "height": 48, "camera_details_present": False,
        "capture_time_present": False, "location_present": False, "edited_with": None,
    }
    assert [m["investigation_id"] for m in summary["seen_before"]] == [str(cases[0].id)]
    match = summary["seen_before"][0]
    assert match["distance"] == 0 and match["match"] == "SAME"
    assert match["reference"] == cases[0].reference
    steps = {s["step"]: s["status"] for s in summary["analysis"]}
    assert steps["FILE_DETAILS"] == "DONE" and steps["FINGERPRINT"] == "DONE"
    # The other owner's identical image is never reported, in either direction.
    monkeypatch.setattr("app.modules.investigations.routes.current_owner_id", lambda: OTHER)
    assert get_investigation_results(cases[2].id, session)["media_summary"]["seen_before"] == []
    results = get_investigation_results(cases[2].id, session)
    assert all(a["width"] == 64 for a in results["media_assets"] if a["role"] == "ORIGINAL")


def test_failure_reasons_are_plain_sentences(session, monkeypatch) -> None:
    investigation, asset = make_case(session, OWNER)
    with patch(
        "app.modules.investigations.media.analyzers.extract_metadata",
        side_effect=RuntimeError("boom"),
    ):
        run_media(session, investigation, asset, image(), monkeypatch)
    run = session.scalar(
        select(MediaAnalysisRun).where(MediaAnalysisRun.analyzer_id == "FILE_METADATA")
    )
    assert run.limitations == ["The file details could not be read."]
    monkeypatch.setattr("app.modules.investigations.routes.current_owner_id", lambda: OWNER)
    monkeypatch.setattr("app.modules.investigations.routes.readable_by_web_user", lambda: None)
    summary = get_investigation_results(investigation.id, session)["media_summary"]
    steps = {s["step"]: s for s in summary["analysis"]}
    assert steps["FILE_DETAILS"]["status"] == "FAILED"
    assert steps["FILE_DETAILS"]["reason"] == "The file details could not be read."
    assert steps["FILE_DETAILS"]["reason"] and "analysis failed" not in str(summary)


def test_media_cases_get_one_more_model_call():
    from types import SimpleNamespace
    from unittest.mock import patch

    from app.modules.investigations import usage

    settings = SimpleNamespace(max_model_calls_per_investigation=4, media_model_call_bonus=1)
    for kind, expected in (("IMAGE", 5), ("VIDEO", 5), ("TEXT", 4), ("URL", 4)):
        session = SimpleNamespace(scalar=lambda _stmt, k=kind: k)
        with patch.object(usage, "get_settings", return_value=settings):
            assert usage.model_call_limit(session, uuid4()) == expected
            assert usage.limit_for_kind(kind) == expected
