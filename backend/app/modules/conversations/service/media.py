"""WhatsApp images and videos inside the conversation (behind WHATSAPP_MEDIA_ENABLED).

An incoming image or video is downloaded and stored privately first. With a caption, the
caption goes through the same screens and claim preview as a typed claim, and the stored file
is attached to the case when the person confirms. Without a caption the person is asked one
short question; typing the claim continues as above, and CHECK starts the case with the
default media prompt. A waiting file lasts ``whatsapp_media_pending_minutes`` (30), counted
from the last message, then it is deleted.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.domain.investigation import Channel, InputType
from app.modules.conversations import guardrails, understanding
from app.modules.conversations import media_intake as intake
from app.modules.conversations import messages as copy
from app.modules.conversations.models import WhatsAppConversation
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import common, identity, inbound, ports

CHECK_WORDS = frozenset(
    {"check", "check it", "check this", "angalia", "angalia hii", "kagua", "kagua hii"}
)
CANCEL_WORDS = frozenset({"cancel", "ghairi", "hapana", "no"})

_ERROR_COPY = {
    "TOO_LARGE": "media_too_large",
    "IMAGE_TOO_LARGE": "media_too_large",
    "UNSUPPORTED_MEDIA_TYPE": "media_unreadable",
    "INVALID_MEDIA": "media_unreadable",
    "EMPTY": "media_unreadable",
}


def enabled(settings) -> bool:
    return bool(getattr(settings, "whatsapp_media_enabled", False))


def expire_waiting(conversation: WhatsAppConversation, now: datetime) -> bool:
    """Delete a waiting file whose time ran out. True when one expired."""
    raw = common.raw_pending_media(conversation)
    if raw is None or common.pending_media(conversation, now) is not None:
        return False
    intake.discard_object(raw)
    common.set_pending_media(conversation, None)
    return True


def keep_waiting(conversation: WhatsAppConversation, settings, now: datetime) -> dict | None:
    """The waiting file, with its time restarted (one minute longer than the draft)."""
    waiting = common.pending_media(conversation, now)
    if waiting is None:
        return None
    waiting = {
        **waiting,
        "expires_at": (intake.expiry(settings, now) + timedelta(minutes=1)).isoformat(),
    }
    common.set_pending_media(conversation, waiting)
    return waiting


async def accept(
    session: Session,
    *,
    conversation: WhatsAppConversation,
    event: ConversationTurn,
    settings,
    send_message,
    owner_id,
    now: datetime,
) -> ConversationTurn | None:
    """Take in one image or video message.

    Returns the event to continue with as a typed claim (the caption), or None when a reply
    has already been sent.
    """
    language = common.language_of(conversation)
    media = event.media or {}
    kind = "video" if media.get("kind") == "video" else "image"
    caption = (event.text or "").strip()

    async def reply(text: str, user_text: str) -> None:
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=user_text,
            reply=text,
        )

    if len(caption) > common.MAX_MESSAGE_CHARS:
        await reply(
            copy.t("too_long", language, limit=f"{common.MAX_MESSAGE_CHARS:,}"), f"[{kind}]"
        )
        return None
    if caption:
        # Same safety screens as typed text, before anything is downloaded or stored.
        screened = guardrails.screen_input(
            understanding.clean_message(caption).text or caption, language
        )
        if screened is not None:
            common.logger.info("WhatsApp guardrail screen kind=%s (media caption)", screened.kind)
            await reply(screened.reply, caption)
            return None

    try:
        stored = await ports.run_in_threadpool(
            lambda: intake.fetch_and_store(
                media, message_id=event.message_id, owner_id=owner_id, settings=settings
            )
        )
    except intake.MediaIntakeError as exc:
        common.logger.info("WhatsApp media refused code=%s", exc.code)
        key = _ERROR_COPY.get(exc.code, "media_download_failed")
        await reply(copy.t(key, language), caption or f"[{kind}]")
        return None

    previous = common.raw_pending_media(conversation)
    if previous and previous.get("storage_key") != stored["storage_key"]:
        intake.discard_object(previous)
    stored["expires_at"] = (intake.expiry(settings, now) + timedelta(minutes=1)).isoformat()
    common.set_pending_media(conversation, stored)
    # A new file starts a new question; an earlier unconfirmed text draft is dropped.
    inbound._clear_conversation_draft(conversation)

    if not caption:
        key = "media_ask_video" if stored["media_type"] == "VIDEO" else "media_ask_image"
        await reply(copy.t(key, language), f"[{kind}]")
        return None
    return dataclasses.replace(event, message_type="text", text=caption, media=None)


async def start_check(
    session: Session,
    *,
    conversation: WhatsAppConversation,
    event: ConversationTurn,
    settings,
    waiting: dict,
    send_message,
) -> None:
    """CHECK: open the case on the stored file with the default media prompt."""
    language = common.language_of(conversation)
    media_type = str(waiting["media_type"])
    investigation = ports.InvestigationService(session).create(
        owner_id=common.owner_for(session, conversation.sender_ref, create=True),
        content=intake.DEFAULT_MEDIA_PROMPT,
        input_type=InputType(media_type),
        idempotency_key=f"meta-wa-media-check:{waiting['asset_id']}",
        channel=Channel.WHATSAPP,
        source_metadata={
            "platform": "meta_cloud_api",
            "sender_ref": conversation.sender_ref,
            "message_type": media_type,
            "conversation_id": str(conversation.id),
            "media_default_prompt": True,
        },
        media_asset=intake.asset_dict(waiting),
    )
    common.set_pending_media(conversation, None)
    inbound._clear_conversation_draft(conversation)
    preference = identity._notification_preference(
        session, settings=settings, sender_ref=conversation.sender_ref
    )
    if preference is not None and preference.notifications_disabled:
        expectation = copy.update_expectation("off", language)
    elif not getattr(settings, "whatsapp_support_url", None):
        expectation = copy.update_expectation("none", language)
    else:
        expectation = copy.update_expectation("on", language)
    await inbound._send_saved_reply(
        session,
        conversation=conversation,
        event=event,
        send_message=send_message,
        user_text=event.text or "CHECK",
        reply=copy.registered_message(investigation.reference, expectation, language),
    )


def media_line(session: Session, investigation, language: str) -> str | None:
    """One line saying what was looked at, only for what the results actually hold."""
    from sqlalchemy import select

    from app.modules.investigations.models import Evidence

    kind = getattr(investigation.input_type, "value", investigation.input_type)
    if kind not in {"IMAGE", "VIDEO"}:
        return None
    methods = {
        row[0]: row[1]
        for row in session.execute(
            select(Evidence.method, Evidence.content).where(
                Evidence.investigation_id == investigation.id,
                Evidence.media_asset_id.is_not(None),
            )
        )
    }
    sw = copy.lang_of(language) == "sw"
    is_video = kind == "VIDEO"
    items: list[str] = []
    if "MEDIA_VISUAL_OBSERVATION" in methods:
        items.append(
            ("fremu za video" if sw else "frames from the video")
            if is_video
            else (
                "kilichoonekana na kuandikwa kwenye picha"
                if sw
                else "the text and content in the image"
            )
        )
    if str(methods.get("MEDIA_PROVENANCE", "")).startswith(
        "A locally validated C2PA manifest is present."
    ):
        items.append("stakabadhi zake za maudhui" if sw else "its content credentials")
    from app.modules.investigations.media.summary import seen_before_for

    earlier = seen_before_for(session, investigation)
    if earlier:
        reference = earlier[0]["reference"]
        items.append(
            f"ukaguzi wako wa awali {reference} wenye picha hiyo hiyo"
            if sw
            else f"your earlier check {reference} with the same image"
        )
    if not items:
        return None
    return copy.media_looked_at(items, language)

