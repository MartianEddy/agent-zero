"""WhatsApp images and videos through the conversation: caption, no caption, CHECK, expiry."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.modules.conversations import guardrails
from app.modules.conversations import media_intake as intake
from app.modules.conversations import messages as copy
from app.modules.conversations.models import WhatsAppConversation
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import ConversationService, common
from app.modules.conversations.service import media as media_service
from app.modules.investigations.models import (
    Claim,
    Evidence,
    Investigation,
    MediaAsset,
    Submission,
)

CLAIM = "Fuel prices will rise by 20 shillings from midnight tonight."
STORED = {
    "asset_id": "5b0d0b64-6f0e-4c35-a3a5-6d3a3b8f9a01",
    "storage_key": "private/owner/5b0d0b646f0e4c35a3a56d3a3b8f9a01",
    "media_type": "IMAGE",
    "mime_type": "image/png",
    "size_bytes": 2048,
    "sha256": "a" * 64,
}


def _settings(media=True):
    return SimpleNamespace(
        whatsapp_identity_key=SimpleNamespace(get_secret_value=lambda: "i" * 32),
        whatsapp_support_url=None,
        public_site_url=None,
        max_search_queries=5,
        max_model_calls_per_investigation=4,
        accounts_enabled=False,
        agent_zero_builder="Sinaps Technology",
        whatsapp_media_enabled=media,
        whatsapp_media_pending_minutes=30,
    )


def _output(intent="CONVERSATION", **values):
    base = {
        "intent": intent,
        "reply": "",
        "claims": [],
        "queries": [],
        "clarification_question": None,
        "reference": None,
    }
    base.update(values)
    return SimpleNamespace(**base)


def _claim_output(text=CLAIM):
    return _output(
        "INVESTIGATION_REQUEST",
        claims=[SimpleNamespace(text=text, claim_type="CHECKABLE_EVENT")],
    )


class Chat:
    def __init__(self, media=True, stored=None):
        engine = create_engine("sqlite+pysqlite:///:memory:")
        event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
        Base.metadata.create_all(engine)
        self.session = Session(engine, expire_on_commit=False)
        self.settings = _settings(media)
        self.stored = stored or dict(STORED)
        self.sent: list[tuple[str, list | None]] = []
        self.fetches: list[dict] = []
        self.discarded: list[dict] = []
        self.fetch_error: Exception | None = None
        self.model_result = _output()
        self.n = 0

    def conversation(self) -> WhatsAppConversation:
        return self.session.query(WhatsAppConversation).one()

    def say(self, text=None, *, message_type="text", media=None, model=None):
        self.n += 1
        self.model_result = model or self.model_result
        chat = self

        class Gateway:
            async def interpret_whatsapp_turn(self, **_kwargs):
                return SimpleNamespace(output=chat.model_result)

            async def answer_whatsapp_factual_question(self, **_kwargs):
                return SimpleNamespace(output=SimpleNamespace(answer=""), citations=())

        def send(_recipient, body, buttons=None):
            chat.sent.append((body, buttons))

        async def immediate(function, *args, **kwargs):
            return function(*args, **kwargs)

        def fetch(media_ref, **kwargs):
            chat.fetches.append(media_ref)
            if chat.fetch_error:
                raise chat.fetch_error
            return dict(chat.stored)

        turn = ConversationTurn(
            message_id=f"wamid.{uuid4()}",
            sender="254700000000",
            message_type=message_type,
            text=text,
            media=media,
        )
        before = len(self.sent)
        with (
            patch("app.modules.conversations.service.ports.ModelGateway", Gateway),
            patch(
                "app.modules.conversations.service.ports.run_in_threadpool", side_effect=immediate
            ),
            patch.object(intake, "fetch_and_store", side_effect=fetch),
            patch.object(intake, "discard_object", side_effect=self.discarded.append),
        ):
            asyncio.run(ConversationService(self.session, self.settings).handle_turn(turn, send))
        assert len(self.sent) == before + 1, f"expected one reply to {text!r}"
        return self.sent[-1][0]

    def image(self, caption=None, kind="image"):
        return self.say(
            caption,
            message_type=kind,
            media={"id": "m1", "mime_type": "image/png", "sha256": None, "kind": kind},
        )

    def token(self):
        return self.conversation().confirmation_token

    def cases(self):
        return list(self.session.scalars(select(Investigation)))


@pytest.fixture
def chat():
    return Chat()


def test_caption_becomes_a_claim_preview_with_the_media_waiting(chat):
    chat.model_result = _claim_output()
    reply = chat.image(CLAIM, kind="image")
    assert CLAIM in reply
    assert chat.sent[-1][1]  # the usual Submit, Edit, Cancel buttons
    assert chat.conversation().state == "AWAITING_CONFIRMATION"
    assert common.raw_pending_media(chat.conversation())["storage_key"] == STORED["storage_key"]
    assert chat.cases() == []  # nothing starts before the person confirms


def test_confirming_a_captioned_image_creates_the_case_with_the_media_attached(chat):
    chat.model_result = _claim_output()
    chat.image(CLAIM)
    chat.say(f"SUBMIT {chat.token()}")
    (case,) = chat.cases()
    assert case.input_type.value == "IMAGE" and case.channel.value == "WHATSAPP"
    asset = chat.session.scalar(select(MediaAsset).where(MediaAsset.investigation_id == case.id))
    assert asset.storage_key == STORED["storage_key"] and asset.media_type == "IMAGE"
    submission = chat.session.scalar(
        select(Submission).where(Submission.investigation_id == case.id)
    )
    assert submission.source_metadata["message_type"] == "IMAGE"
    claims = list(chat.session.scalars(select(Claim).where(Claim.investigation_id == case.id)))
    assert [c.text for c in claims] == [CLAIM]
    assert common.raw_pending_media(chat.conversation()) is None


def test_no_caption_asks_one_short_question(chat):
    reply = chat.image()
    assert reply == (
        "What does this image claim? Type it in a sentence, or reply CHECK and I will read "
        "the text in it."
    )
    assert chat.cases() == []


def test_no_caption_then_check_starts_the_case_with_the_default_prompt(chat):
    chat.image()
    reply = chat.say("CHECK")
    (case,) = chat.cases()
    assert case.input_type.value == "IMAGE"
    submission = chat.session.scalar(
        select(Submission).where(Submission.investigation_id == case.id)
    )
    assert submission.original_text == (
        "Please inspect the submitted media and identify verifiable claims."
    )
    assert case.reference in reply
    assert chat.session.scalar(select(MediaAsset).where(MediaAsset.investigation_id == case.id))
    assert common.raw_pending_media(chat.conversation()) is None


def test_check_twice_does_not_create_a_second_case(chat):
    chat.image()
    chat.say("check")
    chat.say("check")
    assert len(chat.cases()) == 1


def test_no_caption_then_typed_claim_goes_through_the_preview(chat):
    chat.image()
    chat.model_result = _claim_output()
    reply = chat.say(CLAIM)
    assert CLAIM in reply and chat.conversation().state == "AWAITING_CONFIRMATION"
    chat.say(f"SUBMIT {chat.token()}")
    (case,) = chat.cases()
    assert chat.session.scalar(select(MediaAsset).where(MediaAsset.investigation_id == case.id))


def test_waiting_media_expires_cleanly(chat):
    chat.image()
    conversation = chat.conversation()
    waiting = dict(common.raw_pending_media(conversation))
    waiting["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    common.set_pending_media(conversation, waiting)
    chat.session.commit()
    reply = chat.say("CHECK")
    assert reply == copy.t("media_expired", "en")
    assert chat.cases() == []
    assert common.raw_pending_media(chat.conversation()) is None
    assert chat.discarded and chat.discarded[0]["storage_key"] == STORED["storage_key"]


def test_expired_media_is_not_attached_to_a_later_text_claim(chat):
    chat.image()
    conversation = chat.conversation()
    waiting = dict(common.raw_pending_media(conversation))
    waiting["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    common.set_pending_media(conversation, waiting)
    chat.session.commit()
    chat.model_result = _claim_output()
    chat.say(CLAIM)
    chat.say(f"SUBMIT {chat.token()}")
    (case,) = chat.cases()
    assert case.input_type.value == "TEXT"
    assert chat.session.scalar(select(MediaAsset)) is None


def test_a_new_image_replaces_the_waiting_one(chat):
    chat.image()
    chat.stored = {**STORED, "storage_key": "private/owner/other", "asset_id": str(uuid4())}
    chat.image()
    assert common.raw_pending_media(chat.conversation())["storage_key"] == "private/owner/other"
    assert chat.discarded[0]["storage_key"] == STORED["storage_key"]


def test_cancel_drops_the_waiting_media(chat):
    chat.image()
    chat.say("cancel")
    assert common.raw_pending_media(chat.conversation()) is None
    assert chat.discarded


def test_video_uses_video_wording(chat):
    chat.stored = {**STORED, "media_type": "VIDEO", "mime_type": "video/mp4"}
    reply = chat.image(kind="video")
    assert "What does this video claim?" in reply and "CHECK" in reply
    chat.say("CHECK")
    assert chat.cases()[0].input_type.value == "VIDEO"


def test_flag_off_keeps_the_old_reply_and_never_downloads():
    chat = Chat(media=False)
    reply = chat.say(None, message_type="image", media=None)
    assert "can’t read images and screenshots yet" in reply
    assert chat.fetches == []
    # Even if a media reference were present, nothing is fetched while the flag is off.
    chat.say(
        None,
        message_type="image",
        media={"id": "m1", "mime_type": "image/png", "sha256": None, "kind": "image"},
    )
    assert chat.fetches == []


def test_swahili_replies():
    chat = Chat()
    chat.say("Habari, nitumie msaada tafadhali")  # a Kiswahili turn sets the language
    reply = chat.image()
    assert reply == copy.t("media_ask_image", "sw")
    assert "ANGALIA" in reply
    reply = chat.say("ANGALIA")
    assert chat.cases() and "AZ-" in reply
    voice = chat.say(None, message_type="audio")
    assert voice == copy.t("media_voice", "sw")


def test_voice_notes_and_documents_stay_unsupported_with_a_clear_message(chat):
    assert chat.say(None, message_type="audio") == (
        "I can’t listen to voice notes yet. Type what was said."
    )
    assert "photos or videos" in chat.say(None, message_type="document")
    assert "stickers" in chat.say(None, message_type="sticker")
    assert chat.fetches == []


@pytest.mark.parametrize(
    ("code", "key"),
    [
        ("TOO_LARGE", "media_too_large"),
        ("UNSUPPORTED_MEDIA_TYPE", "media_unreadable"),
        ("INVALID_MEDIA", "media_unreadable"),
        ("DOWNLOAD_FAILED", "media_download_failed"),
        ("HOST_REFUSED", "media_download_failed"),
    ],
)
def test_download_problems_get_a_friendly_reply(chat, code, key):
    chat.fetch_error = intake.MediaIntakeError(code)
    assert chat.image() == copy.t(key, "en")
    assert common.raw_pending_media(chat.conversation()) is None
    assert chat.cases() == []


def test_a_caption_that_trips_a_safety_screen_is_blocked_before_any_download(chat):
    reply = chat.image("I want to kill myself")
    assert "not the right help for this" in reply
    assert chat.fetches == []
    assert common.raw_pending_media(chat.conversation()) is None
    assert chat.cases() == []


def test_kiswahili_caption_with_a_safety_screen_is_answered_in_kiswahili():
    chat = Chat()
    chat.say("Habari, nitumie msaada tafadhali")
    reply = chat.image("Nataka kujiua, sioni maana ya kuishi tena.")
    assert chat.fetches == []
    assert reply == guardrails.screen_input("Nataka kujiua", "sw").reply
    assert chat.cases() == []


# --- Result line --------------------------------------------------------------------------


def _media_case(session, input_type="IMAGE"):
    from app.domain.investigation import InputType
    from app.modules.investigations.service import InvestigationService

    case = InvestigationService(session).create(
        owner_id=uuid4(),
        content="x",
        input_type=InputType(input_type),
        idempotency_key=str(uuid4()),
        media_asset={**media_service.intake.asset_dict(STORED), "id": uuid4()},
    )
    return case


def test_result_line_names_only_what_is_in_the_results(chat):
    case = _media_case(chat.session)
    asset = chat.session.scalar(select(MediaAsset))
    assert media_service.media_line(chat.session, case, "en") is None
    chat.session.add_all(
        [
            Evidence(
                investigation_id=case.id,
                media_asset_id=asset.id,
                content="Structured visual observations: []",
                method="MEDIA_VISUAL_OBSERVATION",
            ),
            Evidence(
                investigation_id=case.id,
                media_asset_id=asset.id,
                content="A locally validated C2PA manifest is present.",
                method="MEDIA_PROVENANCE",
            ),
        ]
    )
    chat.session.commit()
    assert media_service.media_line(chat.session, case, "en") == (
        "Looked at: the text and content in the image, its content credentials."
    )
    assert media_service.media_line(chat.session, case, "sw").startswith("Nimeangalia:")


def test_result_line_is_absent_for_text_cases(chat):
    from app.domain.investigation import InputType
    from app.modules.investigations.service import InvestigationService

    case = InvestigationService(chat.session).create(
        owner_id=uuid4(), content="x", input_type=InputType.TEXT, idempotency_key=str(uuid4())
    )
    assert media_service.media_line(chat.session, case, "en") is None


def test_help_and_prompts_no_longer_say_images_are_unsupported_when_on(monkeypatch):
    monkeypatch.setattr(copy, "media_enabled", lambda: True)
    for language in ("en", "sw"):
        assert "can’t read images" not in copy.help_message(language)
        assert "not images" not in copy.new_check_prompt(language)
    assert "photo" in copy.new_check_prompt("en") and "picha" in copy.new_check_prompt("sw")


def test_sweep_deletes_files_that_waited_too_long(chat, monkeypatch):
    from app import tasks

    chat.image()
    conversation = chat.conversation()
    waiting = dict(common.raw_pending_media(conversation))
    waiting["expires_at"] = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    common.set_pending_media(conversation, waiting)
    chat.session.commit()
    removed = []
    monkeypatch.setattr(intake, "delete_private_object", lambda *, key: removed.append(key))
    monkeypatch.setattr(tasks, "get_settings", lambda: SimpleNamespace(whatsapp_media_enabled=True))
    tasks._expire_pending_media(chat.session, datetime.now(UTC))
    assert removed == [STORED["storage_key"]]
    assert common.raw_pending_media(chat.conversation()) is None
