"""WhatsApp media: webhook parsing, the Graph download and the worker task. No network."""

from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.modules.channels import whatsapp
from app.modules.conversations import media_intake as intake
from app.modules.conversations.models import WhatsAppInboundEvent

PHONE_ID = "123456789"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
CDN_URL = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1&token=SECRET"


def _payload(*messages):
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "metadata": {"phone_number_id": PHONE_ID},
                            "messages": [
                                {"from": "254700000000", "id": f"wamid.{i}", **m}
                                for i, m in enumerate(messages)
                            ],
                        },
                    }
                ]
            }
        ],
    }


@pytest.fixture
def media_on(monkeypatch):
    monkeypatch.setattr(
        whatsapp, "get_settings", lambda: SimpleNamespace(whatsapp_media_enabled=True)
    )


def test_parser_reads_image_video_and_image_document(media_on):
    events = whatsapp.parse_message_events(
        _payload(
            {
                "type": "image",
                "image": {
                    "id": "img1",
                    "mime_type": "image/jpeg",
                    "sha256": "abc",
                    "caption": " Fuel is 400 now ",
                },
            },
            {"type": "video", "video": {"id": "vid1", "mime_type": "video/mp4"}},
            {"type": "document", "document": {"id": "doc1", "mime_type": "image/png"}},
        )
    )
    image, video, document = events
    assert image.media == {
        "id": "img1",
        "mime_type": "image/jpeg",
        "sha256": "abc",
        "kind": "image",
    }
    assert image.text == "Fuel is 400 now"
    assert video.media["kind"] == "video" and video.text is None
    assert document.message_type == "document" and document.media["kind"] == "image"


def test_parser_leaves_pdf_documents_stickers_and_audio_without_media(media_on):
    events = whatsapp.parse_message_events(
        _payload(
            {"type": "document", "document": {"id": "d", "mime_type": "application/pdf"}},
            {"type": "sticker", "sticker": {"id": "s", "mime_type": "image/webp"}},
            {"type": "audio", "audio": {"id": "a", "mime_type": "audio/ogg", "voice": True}},
            {"type": "image", "image": {"id": "bad id!", "mime_type": "image/png"}},
        )
    )
    assert [e.message_type for e in events] == ["document", "sticker", "audio", "image"]
    assert all(e.media is None for e in events)


def test_flag_off_parses_images_as_plain_unsupported_messages(monkeypatch):
    monkeypatch.setattr(
        whatsapp, "get_settings", lambda: SimpleNamespace(whatsapp_media_enabled=False)
    )
    (event_,) = whatsapp.parse_message_events(
        _payload({"type": "image", "image": {"id": "img1", "caption": "x"}})
    )
    assert event_.media is None and event_.text is None


# --- Download ----------------------------------------------------------------------------


def _settings(**overrides):
    values = {
        "whatsapp_access_token": SecretStr("token-for-tests"),
        "whatsapp_graph_base_url": "https://graph.facebook.com",
        "whatsapp_graph_api_version": "v25.0",
        "max_media_bytes": 1000,
        "max_image_pixels": 20_000_000,
        "whatsapp_media_host_suffixes": "fbsbx.com,fbcdn.net,whatsapp.net",
        "whatsapp_media_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def _graph(body=PNG, *, url=CDN_URL, **info):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url.host), request.headers.get("authorization")))
        if request.url.host == "graph.facebook.com":
            assert request.url.path == "/v25.0/img1"
            return httpx.Response(200, json={"url": url, "mime_type": "image/png", **info})
        return httpx.Response(200, content=body)

    return handler, seen


def test_download_happy_path_sends_the_token_on_both_calls():
    handler, seen = _graph()
    result = intake.download_media("img1", _settings(), client=_client(handler))
    assert result.data == PNG
    assert [h for h, _ in seen] == ["graph.facebook.com", "lookaside.fbsbx.com"]
    assert all(auth == "Bearer token-for-tests" for _, auth in seen)


def test_download_stream_is_cut_off_at_the_cap():
    handler, _ = _graph(body=b"x" * 5000)
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.download_media("img1", _settings(max_media_bytes=1000), client=_client(handler))
    assert exc.value.code == "TOO_LARGE"


def test_download_refuses_a_declared_oversize_before_fetching():
    handler, seen = _graph(file_size=999_999)
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.download_media("img1", _settings(), client=_client(handler))
    assert exc.value.code == "TOO_LARGE" and len(seen) == 1


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/file",
        "http://lookaside.fbsbx.com/file",
        "https://lookaside.fbsbx.com.evil.com/file",
        "https://user:pw@lookaside.fbsbx.com/file",
        "https://lookaside.fbsbx.com:8443/file",
    ],
)
def test_download_refuses_hosts_that_are_not_meta(url):
    handler, seen = _graph(url=url)
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.download_media("img1", _settings(), client=_client(handler))
    assert exc.value.code == "HOST_REFUSED"
    assert [h for h, _ in seen] == ["graph.facebook.com"]  # the token never left for the bad host


def test_download_refuses_a_redirect_to_another_host():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.facebook.com":
            return httpx.Response(200, json={"url": CDN_URL})
        return httpx.Response(302, headers={"location": "https://evil.example.com/x"})

    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.download_media("img1", _settings(), client=_client(handler))
    assert exc.value.code == "HOST_REFUSED"


def test_download_follows_a_redirect_inside_meta_hosts():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.facebook.com":
            return httpx.Response(200, json={"url": CDN_URL})
        if request.url.host == "lookaside.fbsbx.com":
            return httpx.Response(302, headers={"location": "https://scontent.xx.fbcdn.net/a"})
        return httpx.Response(200, content=PNG)

    assert intake.download_media("img1", _settings(), client=_client(handler)).data == PNG


def test_download_rejects_a_bad_media_id_without_any_request():
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.download_media("../../etc", _settings(), client=_client(lambda r: 1 / 0))
    assert exc.value.code == "INVALID_MEDIA_ID"


def test_graph_failure_is_a_short_code():
    client = _client(lambda request: httpx.Response(400, json={"error": {}}))
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.download_media("img1", _settings(), client=client)
    assert exc.value.code == "GRAPH_LOOKUP_FAILED"


def test_fetch_and_store_stores_a_valid_image_privately(monkeypatch):
    stored = {}
    monkeypatch.setattr(
        intake, "put_private_object", lambda **kw: stored.update(kw)
    )
    monkeypatch.setattr(intake, "validate_image", lambda *a, **k: {"mime_type": "image/png"})
    handler, _ = _graph()
    owner = "00000000-0000-4000-8000-000000000042"
    record = intake.fetch_and_store(
        {"id": "img1", "kind": "image"},
        message_id="wamid.1",
        owner_id=owner,
        settings=_settings(),
        client=_client(handler),
    )
    assert record["media_type"] == "IMAGE" and record["mime_type"] == "image/png"
    assert stored["key"].startswith(f"private/{owner}/") and stored["data"] == PNG
    assert record["storage_key"] == stored["key"]
    assert len(record["sha256"]) == 64


def test_fetch_and_store_accepts_mp4_without_the_image_decoder(monkeypatch):
    monkeypatch.setattr(intake, "put_private_object", lambda **kw: None)
    monkeypatch.setattr(intake, "validate_image", lambda *a, **k: 1 / 0)
    handler, _ = _graph(body=MP4)
    record = intake.fetch_and_store(
        {"id": "img1", "kind": "video"},
        message_id="wamid.2",
        owner_id="00000000-0000-4000-8000-000000000042",
        settings=_settings(),
        client=_client(handler),
    )
    assert record["media_type"] == "VIDEO" and record["mime_type"] == "video/mp4"


def test_non_image_bytes_are_refused_and_nothing_is_stored(monkeypatch):
    monkeypatch.setattr(intake, "put_private_object", lambda **kw: pytest.fail("stored"))
    handler, _ = _graph(body=b"%PDF-1.7 not an image")
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.fetch_and_store(
            {"id": "img1", "kind": "image"},
            message_id="wamid.3",
            owner_id="00000000-0000-4000-8000-000000000042",
            settings=_settings(),
            client=_client(handler),
        )
    assert exc.value.code == "UNSUPPORTED_MEDIA_TYPE"


def test_a_file_that_fails_image_validation_is_refused(monkeypatch):
    from app.modules.investigations.image_safety import ImageValidationError

    def reject(*_a, **_k):
        raise ImageValidationError("IMAGE_DECODE_FAILED", "bad")

    monkeypatch.setattr(intake, "validate_image", reject)
    monkeypatch.setattr(intake, "put_private_object", lambda **kw: pytest.fail("stored"))
    handler, _ = _graph()
    with pytest.raises(intake.MediaIntakeError) as exc:
        intake.fetch_and_store(
            {"id": "img1", "kind": "image"},
            message_id="wamid.4",
            owner_id="00000000-0000-4000-8000-000000000042",
            settings=_settings(),
            client=_client(handler),
        )
    assert exc.value.code == "INVALID_MEDIA"


def test_log_lines_do_not_carry_the_download_url(caplog):
    handler, _ = _graph(body=b"x" * 5000)
    with caplog.at_level("DEBUG"), pytest.raises(intake.MediaIntakeError):
        intake.download_media("img1", _settings(), client=_client(handler))
    assert "SECRET" not in caplog.text and "lookaside" not in caplog.text


# --- Worker task ---------------------------------------------------------------------------

SETTINGS = SimpleNamespace(
    whatsapp_identity_key=SecretStr("identity-key-for-unit-test-0123456789"),
    whatsapp_phone_number_id=PHONE_ID,
    whatsapp_conversation_enabled=True,
    whatsapp_media_enabled=True,
)


@pytest.fixture
def factory():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _media_event():
    return whatsapp.IncomingWhatsAppMessage(
        message_id="wamid.M",
        sender="254700000001",
        phone_number_id=PHONE_ID,
        message_type="image",
        text="Fuel is 400",
        media={"id": "img1", "mime_type": "image/png", "sha256": None, "kind": "image"},
    )


def test_stored_media_event_keeps_its_media_reference_and_caption(factory):
    whatsapp.store_inbound_events([_media_event()], SETTINGS, factory)
    with factory() as session:
        row = session.scalar(
            select(WhatsAppInboundEvent).where(
                WhatsAppInboundEvent.provider == whatsapp.PENDING_PROVIDER
            )
        )
        event_ = whatsapp._event_from_pending(row.reply_text, SETTINGS)
    assert event_.media["id"] == "img1" and event_.text == "Fuel is 400"
    assert event_.sender == "254700000001"


def test_background_queues_media_for_the_worker_instead_of_downloading(monkeypatch, factory):
    queued = []
    monkeypatch.setattr(whatsapp, "_queue_media_task", lambda mid: queued.append(mid) or True)
    monkeypatch.setattr(
        whatsapp, "_drive_event", lambda *a, **k: pytest.fail("downloaded in the web process")
    )
    whatsapp._process_events_in_background([_media_event()], SETTINGS, session_factory=factory)
    assert queued == ["wamid.M"]


def test_background_falls_back_to_the_sweeper_when_the_queue_is_down(monkeypatch, factory):
    monkeypatch.setattr(whatsapp, "_queue_media_task", lambda mid: False)
    driven = []
    monkeypatch.setattr(whatsapp, "send_typing_indicator", lambda mid: None)
    monkeypatch.setattr(whatsapp, "_drive_event", lambda *a, **k: driven.append(1) or "retry")
    whatsapp._process_events_in_background([_media_event()], SETTINGS, session_factory=factory)
    assert driven  # processed inline as the safe fallback; still RECEIVED for the sweeper


def test_worker_task_drives_the_stored_event_and_marks_it_done(monkeypatch, factory):
    whatsapp.store_inbound_events([_media_event()], SETTINGS, factory)
    seen = []
    monkeypatch.setattr(whatsapp, "send_typing_indicator", lambda mid: None)

    def drive(event_, settings, **_kw):
        seen.append(event_.media["id"])
        return "done"

    monkeypatch.setattr(whatsapp, "_drive_event", drive)
    assert whatsapp.run_pending_event("wamid.M", SETTINGS, session_factory=factory) == "done"
    assert seen == ["img1"]
    with factory() as session:
        row = session.scalar(
            select(WhatsAppInboundEvent).where(
                WhatsAppInboundEvent.provider == whatsapp.PENDING_PROVIDER
            )
        )
        assert row.state == whatsapp.PENDING_DONE
    # A second run (sweeper and task racing) does nothing.
    assert whatsapp.run_pending_event("wamid.M", SETTINGS, session_factory=factory) == "skipped"


def test_task_does_nothing_when_the_flag_is_off(monkeypatch):
    from app import tasks

    monkeypatch.setattr(
        whatsapp,
        "_configured_settings",
        lambda: SimpleNamespace(whatsapp_conversation_enabled=True, whatsapp_media_enabled=False),
    )
    monkeypatch.setattr(
        whatsapp, "run_pending_event", lambda *a, **k: pytest.fail("ran with the flag off")
    )
    assert tasks.process_whatsapp_media("wamid.M") == "skipped"
