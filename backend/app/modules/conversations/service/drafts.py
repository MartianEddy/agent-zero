"""Claim previews: building, confirming and loop-breaking helpers."""

from __future__ import annotations

import asyncio
import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.investigation import Channel, InputType
from app.modules.conversations import messages as copy
from app.modules.conversations import understanding
from app.modules.conversations.models import (
    WhatsAppConversation,
)
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import common, identity, inbound, media, ports
from app.modules.investigations.models import (
    AuditEvent,
    Claim,
    Investigation,
    OutboxEvent,
    ProcessingJob,
    SearchTrace,
    VerificationBrief,
)
from app.modules.investigations.triage import normalize_claim_text


def _preview_code_in(text: str) -> str | None:
    match = re.search(r"\b[A-F0-9]{8}\b", text, re.IGNORECASE)
    return match.group(0).upper() if match else None


def _preview_button_code(text: str, action: str) -> str | None:
    match = re.fullmatch(rf"{re.escape(action)}\s+([A-F0-9]{{8}})", text.strip(), re.IGNORECASE)
    return match.group(1).upper() if match else None


def _typed_confirmation_code(conversation, event, command: str) -> str | None:
    """Return the current preview code when the user typed a plain approval.

    Button taps always carry their own code, so a tap from an older preview is still
    rejected. A typed approval can only refer to the latest preview, which expires after
    30 minutes and is replaced whenever the claim is edited.
    """
    if event.message_type != "text" or conversation.state != "AWAITING_CONFIRMATION":
        return None
    normalized = " ".join(command.casefold().strip(" .!?").split())
    return conversation.confirmation_token if normalized in common._STRICT_CONFIRMATIONS else None


def _looks_like_confirmation(text: str) -> bool:
    normalized = " ".join(text.casefold().strip().split())
    if "?" in normalized or len(normalized.split()) > 6:
        # "Yes the bill was withdrawn, is that true?" is a new claim, not an approval.
        return False
    return normalized in {
        "ndiyo",
        "ndio",
        "submit",
        "submit claim",
        "start",
        "start investigation",
        "confirm",
        "yes",
        "yes submit",
        "yes submit it",
        "yes go ahead",
        "go ahead",
        "go ahead and investigate",
    } or normalized.startswith(("yes ", "go ahead", "please submit", "confirm ", "submit "))


async def _confirm_conversation_draft(
    session: Session,
    *,
    conversation: WhatsAppConversation,
    event: ConversationTurn,
    settings,
    user_text: str,
    confirmation_code: str | None,
) -> tuple[str, bool]:
    now = datetime.now(UTC)
    language = common.language_of(conversation)
    draft_expiry = conversation.draft_expires_at
    if draft_expiry is not None and draft_expiry.tzinfo is None:
        draft_expiry = draft_expiry.replace(tzinfo=UTC)
    if (
        conversation.state != "AWAITING_CONFIRMATION"
        or not conversation.proposed_claims
        or draft_expiry is None
        or draft_expiry <= now
    ):
        inbound._clear_conversation_draft(conversation)
        return copy.t("preview_expired", language), False

    if (
        confirmation_code is None
        or conversation.confirmation_token is None
        or not hmac.compare_digest(
            confirmation_code.casefold(), conversation.confirmation_token.casefold()
        )
    ):
        return copy.t("to_start", language), False

    idempotency_key = f"meta-wa-confirm:{conversation.id.hex}:{conversation.preview_version}"
    existing_job = session.scalar(
        select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key)
    )
    if existing_job is not None:
        existing = session.get(Investigation, existing_job.investigation_id)
        inbound._clear_conversation_draft(conversation)
        common.set_pending_media(conversation, None)
        reply = (
            copy.fit(copy.t("already_underway", language), existing.reference, language)
            if existing is not None
            else copy.t("already_underway", language)
        )
        inbound._append_turn(
            conversation,
            user_text=user_text,
            reply=reply,
            message_id=event.message_id,
            now=now,
        )
        inbound._complete_inbound_event(session, event=event, reply=reply)
        session.commit()
        return reply, True

    content = conversation.draft_text or "\n".join(
        item["text"] for item in conversation.proposed_claims
    )
    input_type = InputType(conversation.draft_input_type or InputType.TEXT.value)
    # An image or video that arrived for this claim goes onto the case.
    waiting = common.pending_media(conversation, now) if media.enabled(settings) else None
    media_asset = None
    if waiting is not None:
        input_type = InputType(str(waiting["media_type"]))
        media_asset = media.intake.asset_dict(waiting)
    investigation = ports.InvestigationService(session).create(
        # Resolved again at the write: a merge since the turn began may have moved the owner.
        owner_id=common.owner_for(session, conversation.sender_ref, create=True),
        content=content,
        input_type=input_type,
        idempotency_key=idempotency_key,
        channel=Channel.WHATSAPP,
        source_metadata={
            "platform": "meta_cloud_api",
            "sender_ref": conversation.sender_ref,
            "message_type": str(waiting["media_type"]) if waiting is not None else "TEXT",
            "conversation_id": str(conversation.id),
            "approved_preview_version": conversation.preview_version,
        },
        media_asset=media_asset,
        enqueue=False,
        commit=False,
    )
    claims = [
        Claim(
            investigation_id=investigation.id,
            text=item["text"],
            normalized_text=normalize_claim_text(item["text"]),
            claim_type=item["claim_type"],
            needs_deep_investigation=item["claim_type"] != "SETTLED_FACT",
        )
        for item in conversation.proposed_claims
    ]
    queries: list[tuple[str, dict[str, object]]] = []
    valid_freshness = {"CURRENT", "HISTORICAL", "BALANCED"}
    valid_lanes = {"PRIMARY", "REFERENCE_REPORTING", "FACT_CHECK", "SOCIAL"}
    from app.modules.investigations.orchestrator import _query_for_freshness

    for query in (conversation.proposed_queries or [])[: settings.max_search_queries]:
        text = query.get("text")
        claim_index = query.get("claim_index", 0)
        freshness = query.get("freshness", "BALANCED")
        source_lane = query.get("source_lane", "PRIMARY")
        if (
            not isinstance(text, str)
            or not text.strip()
            or not isinstance(claim_index, int)
            or not 0 <= claim_index < len(claims)
            or not isinstance(freshness, str)
            or freshness not in valid_freshness
            or not isinstance(source_lane, str)
            or source_lane not in valid_lanes
        ):
            continue
        route_metadata: dict[str, object] = {
            "claim_index": claim_index,
            "freshness": freshness,
            "topic": str(query.get("topic", "general"))[:80],
            "jurisdiction": [
                str(value)[:80]
                for value in query.get("jurisdiction", [])[:5]
                if isinstance(value, str)
            ],
            "source_lane": source_lane,
            "widening_reason": str(query.get("widening_reason", ""))[:240],
        }
        queries.append((_query_for_freshness(text.strip(), freshness), route_metadata))
    if not queries:
        queries = [
            (
                item["text"][:500],
                {
                    "claim_index": index,
                    "freshness": "BALANCED",
                    "topic": "general",
                    "jurisdiction": [],
                    "source_lane": "PRIMARY",
                    "widening_reason": "Initial primary-source pass for the confirmed claim.",
                },
            )
            for index, item in enumerate(conversation.proposed_claims)
        ]
    for query_text, route_metadata in queries:
        for provider in ("EXA", "OPENAI_WEB_SEARCH"):
            session.add(
                SearchTrace(
                    investigation_id=investigation.id,
                    provider=provider,
                    action="planned",
                    query=query_text,
                    route_metadata=route_metadata,
                    sources=[],
                    citations=[],
                )
            )
    job = ProcessingJob(
        id=uuid4(),
        investigation_id=investigation.id,
        stage="RECEIVED",
        status="QUEUED",
        idempotency_key=idempotency_key,
    )
    notification_preference = identity._notification_preference(
        session, settings=settings, sender_ref=conversation.sender_ref
    )
    notification_enabled = (
        notification_preference is None or not notification_preference.notifications_disabled
    ) and bool(getattr(settings, "whatsapp_support_url", None))
    session.add_all(
        [
            *claims,
            job,
            OutboxEvent(
                aggregate_id=investigation.id,
                event_type="INVESTIGATION_RECEIVED",
                payload={
                    "investigation_id": str(investigation.id),
                    "job_id": str(job.id),
                },
            ),
            AuditEvent(
                investigation_id=investigation.id,
                event_type="WHATSAPP_CLAIM_CONFIRMED",
                actor="whatsapp-user",
                event_metadata={
                    "conversation_id": str(conversation.id),
                    "preview_version": conversation.preview_version,
                    "completion_notification_consent": (
                        "opted_out"
                        if notification_preference is not None
                        and notification_preference.notifications_disabled
                        else "preview_submit_v1"
                        if notification_enabled
                        else "support_path_unavailable"
                    ),
                },
            ),
        ]
    )
    investigation.current_stage = "RECEIVED"
    reference = investigation.reference
    inbound._clear_conversation_draft(conversation)
    if waiting is not None:
        common.set_pending_media(conversation, None)
    if notification_preference is not None and notification_preference.notifications_disabled:
        update_expectation = copy.update_expectation("off", language)
    elif not getattr(settings, "whatsapp_support_url", None):
        update_expectation = copy.update_expectation("none", language)
    else:
        update_expectation = copy.update_expectation("on", language)
    reply = copy.registered_message(reference, update_expectation, language)
    inbound._append_turn(
        conversation,
        user_text=user_text,
        reply=reply,
        message_id=event.message_id,
        now=now,
    )
    inbound._complete_inbound_event(session, event=event, reply=reply)
    session.commit()
    wait = float(getattr(settings, "whatsapp_fast_result_wait_seconds", 0) or 0)
    if notification_enabled and wait > 0 and await _finished_within(
        session, investigation.id, wait
    ):
        # The worker is already sending the result; "I'm checking" would arrive after it.
        return "", True
    return reply, True


async def _finished_within(session: Session, investigation_id, seconds: float) -> bool:
    """Whether the case's result is saved within `seconds` (fast settled facts often are).

    The user's tap already shows a typing indicator, which lasts up to 25 seconds.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    while loop.time() < deadline:
        await asyncio.sleep(min(1.0, max(0.0, deadline - loop.time())))
        done = session.scalar(
            select(VerificationBrief.id).where(
                VerificationBrief.investigation_id == investigation_id
            )
        )
        session.commit()  # end the read so the next poll sees the worker's commits
        if done is not None:
            return True
    return False


def _draft_words(draft_text: str) -> str:
    """The user's own words from a draft, with clarification labels removed."""
    parts = [
        part.strip() for part in draft_text.split(common._CLARIFICATION_MARKER) if part.strip()
    ]
    return " ".join(parts)[:600]


def _clarification_rounds(draft_text: str | None) -> int:
    return (draft_text or "").count(common._CLARIFICATION_MARKER)


def _last_exchange(conversation: WhatsAppConversation) -> tuple[str, str]:
    turns = common.visible_turns(conversation)
    if len(turns) >= 2 and turns[-2].get("role") == "user" and turns[-1].get("role") == "assistant":
        return str(turns[-2].get("content", "")), str(turns[-1].get("content", ""))
    return "", ""


def _prepare_preview(
    session: Session,
    *,
    conversation: WhatsAppConversation,
    settings,
    sender_ref: str,
    claims: list[dict[str, str]],
    queries: list[dict[str, object]],
) -> tuple[str, list[tuple[str, str]]]:
    """Store a claim preview awaiting approval and return its message and buttons."""
    conversation.proposed_claims = claims
    conversation.proposed_queries = queries
    conversation.state = "AWAITING_CONFIRMATION"
    conversation.confirmation_token = secrets.token_hex(4).upper()
    conversation.clarification_question = None
    language = common.language_of(conversation)
    preference = identity._notification_preference(
        session, settings=settings, sender_ref=sender_ref
    )
    if preference is not None and preference.notifications_disabled:
        notice = copy.notification_notice("off", language)
    elif getattr(settings, "whatsapp_support_url", None):
        notice = copy.notification_notice("on", language)
    else:
        notice = copy.notification_notice("none", language)
    reply = copy.preview_message(
        [claim["text"] for claim in claims], notification_notice=notice, language=language
    )
    return reply, copy.preview_buttons(conversation.confirmation_token, language)


def _offer_check_as_written(conversation: WhatsAppConversation, question: str) -> tuple[str, list]:
    conversation.state = "NEEDS_CLARIFICATION"
    conversation.proposed_claims = []
    conversation.confirmation_token = None
    language = common.language_of(conversation)
    reply = f"{question}\n\n{copy.t('check_as_written_offer', language)}"
    return reply, copy.check_as_written_buttons(language)


def _reply_without_model(
    session: Session,
    *,
    conversation: WhatsAppConversation,
    settings,
    sender_ref: str,
    command: str,
    pending: bool,
    now: datetime,
) -> tuple[str, list[tuple[str, str]] | None]:
    """A useful reply built from the user's own words when the AI does not answer in time.

    The user never sees an error: a waiting preview is offered again, a greeting gets a
    greeting, and anything that reads like a claim or question becomes a claim preview.
    """
    language = common.language_of(conversation)
    if (
        pending
        and conversation.state == "AWAITING_CONFIRMATION"
        and conversation.confirmation_token
    ):
        token = conversation.confirmation_token
        claims = "\n".join(f"- {item['text']}" for item in conversation.proposed_claims or [])
        return (
            copy.t("claim_ready", language, claims=claims),
            copy.preview_buttons(token, language),
        )
    text = understanding.clean_message(command).text
    kind = understanding.classify(text)
    if kind == understanding.GREETING:
        return understanding.greeting_reply(language), None
    if kind == understanding.THANKS:
        return understanding.thanks_reply(language), None
    if understanding.is_request_only(text):
        previous_user, _ = _last_exchange(conversation)
        if not previous_user:
            return copy.t("need_the_claim", language), None
        text = understanding.clean_message(previous_user).text
    # With no model to judge, decline what plainly cannot be fact-checked instead of
    # offering a preview of it: an opinion, a prediction about a distant future, or an open
    # question. One next step: send a checkable fact.
    if understanding.looks_like_opinion(text) or understanding.looks_like_prediction(text):
        return copy.t("fallback_not_checkable", language), None
    if understanding.is_open_question(text):
        return copy.t("fallback_open_question", language), None
    claims = understanding.extract_claims(text)
    if claims:
        parsed = urlsplit(text)
        conversation.draft_text = text
        conversation.draft_input_type = (
            InputType.URL.value if parsed.scheme in {"http", "https"} else InputType.TEXT.value
        )
        conversation.preview_version += 1
        conversation.draft_expires_at = now + timedelta(minutes=30)
        return _prepare_preview(
            session,
            conversation=conversation,
            settings=settings,
            sender_ref=sender_ref,
            claims=[{"text": claim, "claim_type": "CHECKABLE_EVENT"} for claim in claims],
            queries=[],
        )
    return copy.t("what_to_check", language), None
