"""Meta WhatsApp Cloud API transport for Agent Zero investigations.

Webhook events are authenticated by Meta's app-secret signature. The channel
only adapts incoming messages to the existing investigation service; it does
not implement a second research or assessment pipeline.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, uuid5

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from fastapi import Request as FastAPIRequest
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal, get_db
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import (
    ConversationService,
    ConversationTurnInProgress,
    _sender_reference,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/channels/whatsapp", tags=["WhatsApp Cloud API"])
MAX_WEBHOOK_BYTES = 1_000_000
MAX_MESSAGES_PER_WEBHOOK = 25
GRAPH_SEND_TIMEOUT_SECONDS = 8
_PHONE_SENDER_PATTERN = re.compile(r"[0-9]{5,20}")
_E164_SENDER_PATTERN = re.compile(r"\+[0-9]{5,20}")
_BSUID_PATTERN = re.compile(r"[A-Za-z]{2}\.(?:ENT\.)?[A-Za-z0-9]{1,128}")
_BOT_MESSAGE_PREFIXES = (
    "received. agent zero is investigating",
    "use result or result az-",
    "i couldn't find a check for this whatsapp number",
    "this check could not be completed",
    "this check was cancelled",
    "this check needs a human review",
    "this check finished without a saved summary",
    "this check is still processing",
    "this check is still underway",
    "i can currently investigate text claims and public urls",
    "that message is too long",
    "that url is invalid",
    "check started",
    "your result is ready",
    "hi, i’m agent zero",
    "here’s what i understand you want investigated",
    "i understood this as",
    "your investigation has been registered",
    "please reply submit",
)


def _valid_whatsapp_user_id(value: str) -> bool:
    """Accept Cloud API phone-number IDs and username-era business-scoped IDs."""
    return bool(
        _PHONE_SENDER_PATTERN.fullmatch(value)
        or _E164_SENDER_PATTERN.fullmatch(value)
        or _BSUID_PATTERN.fullmatch(value)
    )


def _sender_shape(value: object, *, present: bool) -> str:
    """Describe an invalid sender with a low-cardinality, value-free category."""
    if not present:
        return "missing"
    if value is None:
        return "null"
    if not isinstance(value, str):
        return "non_string"
    if not value:
        return "empty"
    if _PHONE_SENDER_PATTERN.fullmatch(value):
        return "numeric_phone"
    if _E164_SENDER_PATTERN.fullmatch(value):
        return "plus_phone"
    if _BSUID_PATTERN.fullmatch(value):
        return "bsuid"
    if value.startswith("whatsapp:"):
        return "provider_prefixed"
    if re.match(r"[A-Za-z]{2}\.", value):
        return "country_prefixed_other"
    if re.fullmatch(r"[0-9+(). -]+", value):
        return "phone_with_separators"
    if re.fullmatch(r"[A-Za-z0-9]+", value):
        return "alphanumeric_without_country"
    return "other_string"


def _sender_identifier(message: dict, contacts: object) -> str | None:
    """Select an addressable sender from phone and username-era webhook fields."""
    sender = message.get("from")
    if isinstance(sender, str) and _valid_whatsapp_user_id(sender):
        return sender[1:] if _E164_SENDER_PATTERN.fullmatch(sender) else sender

    for key in ("from_parent_user_id", "from_user_id"):
        identifier = message.get(key)
        if isinstance(identifier, str) and _valid_whatsapp_user_id(identifier):
            return identifier

    # The single-contact fallback is unambiguous. Never guess among several
    # contacts in a batched webhook when no message-level sender is available.
    if isinstance(contacts, list) and len(contacts) == 1 and isinstance(contacts[0], dict):
        contact = contacts[0]
        for key in ("parent_user_id", "user_id", "wa_id"):
            identifier = contact.get(key)
            if isinstance(identifier, str) and _valid_whatsapp_user_id(identifier):
                return identifier[1:] if _E164_SENDER_PATTERN.fullmatch(identifier) else identifier
    return None


def _is_bsuid(value: str) -> bool:
    return bool(_BSUID_PATTERN.fullmatch(value))


def _business_scoped_user_id(message: dict, contacts: object) -> str | None:
    """Return the user's BSUID, preferring the portfolio-scoped ID over a parent ID."""
    for key in ("from_user_id", "from_parent_user_id"):
        value = message.get(key)
        if isinstance(value, str) and _is_bsuid(value):
            return value
    if isinstance(contacts, list) and len(contacts) == 1 and isinstance(contacts[0], dict):
        for key in ("user_id", "parent_user_id"):
            value = contacts[0].get(key)
            if isinstance(value, str) and _is_bsuid(value):
                return value
    return None


def _sender_fallback_fields(message: dict, contacts: object) -> list[str]:
    """Return only known sender-ID field names for safe rejection diagnostics."""
    fields = [
        key for key in ("from_parent_user_id", "from_user_id") if key in message
    ]
    if isinstance(contacts, list):
        for contact in contacts:
            if not isinstance(contact, dict):
                continue
            for key, label in (
                ("parent_user_id", "contact_parent_user_id"),
                ("user_id", "contact_user_id"),
                ("wa_id", "contact_wa_id"),
            ):
                if key in contact:
                    fields.append(label)
    return sorted(set(fields))


@dataclass(frozen=True)
class IncomingWhatsAppMessage:
    message_id: str
    # Reply address: the phone number when Meta includes it, otherwise the BSUID.
    sender: str
    phone_number_id: str
    message_type: str
    text: str | None
    # Business-scoped user ID. Present in every webhook since April 2026, even when the
    # phone number is hidden, so it is the stable identity for a user.
    user_id: str | None = None
    # Image or video reference ({"id", "mime_type", "sha256", "kind"}); ``text`` is the caption.
    media: dict | None = None


class WhatsAppConfigurationError(RuntimeError):
    """The Cloud API integration is disabled or incompletely configured."""


class WhatsAppSendError(RuntimeError):
    """Meta rejected or could not receive an outbound message."""


def _configured_settings():
    settings = get_settings()
    values = (
        settings.whatsapp_access_token,
        settings.whatsapp_app_secret,
        settings.whatsapp_verify_token,
        settings.whatsapp_phone_number_id,
        settings.whatsapp_identity_key,
    )
    if not all(values):
        raise WhatsAppConfigurationError
    return settings


def verify_webhook_signature(body: bytes, signature: str | None, app_secret: str) -> bool:
    """Verify X-Hub-Signature-256 against the exact raw request bytes."""
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


_MAX_CAPTION_CHARS = 4096
_MEDIA_ID_PATTERN = re.compile(r"[A-Za-z0-9_\-]{1,128}")


def _media_reference(message: dict, message_type: str) -> tuple[dict | None, str | None]:
    """Media id, MIME type, hash and caption of an image, video or document message.

    A document counts only when its MIME type is image/* or video/*. Any other document,
    audio, voice note or sticker has no reference and is answered as unsupported.
    """
    if message_type not in {"image", "video", "document"}:
        return None, None
    if not getattr(get_settings(), "whatsapp_media_enabled", False):
        return None, None  # switched off: these stay plain unsupported messages
    body = message.get(message_type)
    if not isinstance(body, dict):
        return None, None
    media_id = body.get("id")
    mime = body.get("mime_type")
    if not isinstance(media_id, str) or not _MEDIA_ID_PATTERN.fullmatch(media_id):
        return None, None
    mime_value = mime.split(";")[0].strip().lower() if isinstance(mime, str) else ""
    if message_type == "document":
        if not (mime_value.startswith("image/") or mime_value.startswith("video/")):
            return None, None
        kind = "video" if mime_value.startswith("video/") else "image"
    else:
        kind = message_type
    sha = body.get("sha256")
    caption = body.get("caption")
    caption_text = caption.strip()[:_MAX_CAPTION_CHARS] if isinstance(caption, str) else None
    return (
        {
            "id": media_id,
            "mime_type": mime_value[:100] or None,
            "sha256": sha[:100] if isinstance(sha, str) else None,
            "kind": kind,
        },
        caption_text or None,
    )


def _message_event(
    message: dict,
    phone_number_id: str,
    contacts: object = None,
    display_phone_number: str | None = None,
) -> tuple[IncomingWhatsAppMessage | None, str | None]:
    message_id = message.get("id")
    sender = _sender_identifier(message, contacts)
    message_type = message.get("type")
    if not isinstance(message_id, str) or not message_id or len(message_id) > 200:
        return None, "invalid_message_id"
    if sender is None:
        if not isinstance(message.get("from"), str):
            return None, "invalid_sender_type"
        return None, "invalid_sender_format"
    if not isinstance(message_type, str):
        return None, "invalid_message_type"

    business_identifiers = {phone_number_id}
    if isinstance(display_phone_number, str) and display_phone_number:
        business_identifiers.add(display_phone_number.lstrip("+"))
    if sender in business_identifiers:
        return None, "self_message"

    text: str | None = None
    if message_type == "text":
        text_value = message.get("text")
        if isinstance(text_value, dict) and isinstance(text_value.get("body"), str):
            text = text_value["body"].strip()
            if not text:
                return None, "empty_text"
            normalized_body = text.casefold()
            if any(normalized_body.startswith(p) for p in _BOT_MESSAGE_PREFIXES):
                return None, "bot_echo"
        else:
            return None, "invalid_text_body"
    elif message_type == "interactive":
        interactive = message.get("interactive")
        reply = None
        if isinstance(interactive, dict):
            for key in ("button_reply", "list_reply"):
                value = interactive.get(key)
                if isinstance(value, dict):
                    reply = value.get("id")
                    if isinstance(reply, str):
                        break
        if not isinstance(reply, str) or not reply.strip():
            return None, "invalid_interactive_reply"
        text = reply.strip()
    media, caption = _media_reference(message, message_type)
    if media is not None:
        text = caption
    return (
        IncomingWhatsAppMessage(
            message_id=message_id,
            sender=sender,
            phone_number_id=phone_number_id,
            message_type=message_type,
            text=text,
            user_id=_business_scoped_user_id(message, contacts),
            media=media,
        ),
        None,
    )


def _parse_message_events(
    payload: object,
) -> tuple[list[IncomingWhatsAppMessage], dict[str, object]]:
    """Parse supported messages and collect privacy-safe rejection diagnostics."""
    events: list[IncomingWhatsAppMessage] = []
    callback_fields: set[str] = set()
    message_types: set[str] = set()
    rejection_counts: dict[str, int] = {}
    sender_shapes: dict[str, int] = {}
    sender_fallback_fields: set[str] = set()
    status_states: dict[str, int] = {}
    status_error_codes: dict[str, int] = {}
    summary: dict[str, object] = {
        "fields": "none",
        "raw_messages": 0,
        "statuses": 0,
        "parsed_messages": 0,
        "message_types": "none",
        "rejections": "none",
    }
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return events, summary

    entries = payload.get("entry")
    if not isinstance(entries, list):
        return events, summary

    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("changes"), list):
            continue
        for change in entry["changes"]:
            if not isinstance(change, dict):
                continue
            field = change.get("field")
            callback_fields.add(
                field
                if isinstance(field, str) and field in {"messages", "statuses"}
                else "other"
            )
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            statuses = value.get("statuses")
            if isinstance(statuses, list):
                summary["statuses"] = int(summary["statuses"]) + len(statuses)
                for status in statuses:
                    if not isinstance(status, dict):
                        continue
                    state = status.get("status")
                    known_states = {
                        "deleted",
                        "delivered",
                        "failed",
                        "played",
                        "read",
                        "sent",
                    }
                    normalized_state = (
                        state.casefold()
                        if isinstance(state, str)
                        and state.casefold() in known_states
                        else "other"
                    )
                    status_states[normalized_state] = status_states.get(normalized_state, 0) + 1
                    errors = status.get("errors")
                    if isinstance(errors, list):
                        for error in errors:
                            if not isinstance(error, dict):
                                continue
                            code = error.get("code")
                            code_label = (
                                str(code)
                                if isinstance(code, int)
                                and not isinstance(code, bool)
                                and 0 <= code <= 999999
                                else "other"
                            )
                            status_error_codes[code_label] = (
                                status_error_codes.get(code_label, 0) + 1
                            )
            if field != "messages":
                continue

            messages = value.get("messages")
            if not isinstance(messages, list):
                rejection_counts["missing_message_list"] = (
                    rejection_counts.get("missing_message_list", 0) + 1
                )
                continue
            summary["raw_messages"] = int(summary["raw_messages"]) + len(messages)
            metadata = value.get("metadata")
            phone_number_id = (
                metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            )
            display_phone_number = (
                metadata.get("display_phone_number") if isinstance(metadata, dict) else None
            )
            contacts = value.get("contacts")
            if not isinstance(phone_number_id, str) or not phone_number_id:
                rejection_counts["missing_phone_number_id"] = (
                    rejection_counts.get("missing_phone_number_id", 0) + len(messages)
                )
                continue

            for message in messages:
                if not isinstance(message, dict):
                    rejection_counts["invalid_message_object"] = (
                        rejection_counts.get("invalid_message_object", 0) + 1
                    )
                    continue
                message_type = message.get("type")
                if isinstance(message_type, str):
                    message_types.add(
                        message_type
                        if message_type
                        in {
                            "audio",
                            "button",
                            "contacts",
                            "document",
                            "image",
                            "interactive",
                            "location",
                            "order",
                            "reaction",
                            "sticker",
                            "system",
                            "text",
                            "unknown",
                            "video",
                        }
                        else "other"
                    )
                else:
                    message_types.add("other")
                event, rejection = _message_event(
                    message,
                    phone_number_id,
                    contacts,
                    display_phone_number=display_phone_number,
                )
                if event is not None:
                    events.append(event)
                    if len(events) >= MAX_MESSAGES_PER_WEBHOOK:
                        break
                elif rejection is not None:
                    rejection_counts[rejection] = rejection_counts.get(rejection, 0) + 1
                    if rejection in {"invalid_sender_type", "invalid_sender_format"}:
                        shape = _sender_shape(
                            message.get("from"), present="from" in message
                        )
                        sender_shapes[shape] = sender_shapes.get(shape, 0) + 1
                        sender_fallback_fields.update(
                            _sender_fallback_fields(message, contacts)
                        )
            if len(events) >= MAX_MESSAGES_PER_WEBHOOK:
                break
        if len(events) >= MAX_MESSAGES_PER_WEBHOOK:
            break

    summary.update(
        {
            "fields": ",".join(sorted(callback_fields)) or "none",
            "parsed_messages": len(events),
            "message_types": ",".join(sorted(message_types)) or "none",
            "rejections": ",".join(
                f"{reason}:{count}" for reason, count in sorted(rejection_counts.items())
            )
            or "none",
            "sender_shapes": ",".join(
                f"{shape}:{count}" for shape, count in sorted(sender_shapes.items())
            )
            or "none",
            "sender_fallback_fields": ",".join(sorted(sender_fallback_fields)) or "none",
            "status_states": ",".join(
                f"{state}:{count}" for state, count in sorted(status_states.items())
            )
            or "none",
            "status_error_codes": ",".join(
                f"{code}:{count}" for code, count in sorted(status_error_codes.items())
            )
            or "none",
        }
    )
    return events, summary


def parse_message_events(payload: object) -> list[IncomingWhatsAppMessage]:
    """Read only supported Cloud API message events; ignore status callbacks."""
    events, _summary = _parse_message_events(payload)
    return events


def _status_diagnostics(payload: object, *, identity_key: str) -> list[dict[str, object]]:
    """Return status callbacks with sender HMACs and numeric errors only."""
    diagnostics: list[dict[str, object]] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("entry"), list):
        return diagnostics
    for entry in payload["entry"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("changes"), list):
            continue
        for change in entry["changes"]:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value")
            statuses = value.get("statuses") if isinstance(value, dict) else None
            if not isinstance(statuses, list):
                continue
            for status in statuses:
                if not isinstance(status, dict):
                    continue
                state = status.get("status")
                recipient = status.get("recipient_user_id") or status.get("recipient_id")
                if not isinstance(state, str) or not isinstance(recipient, str):
                    continue
                errors = status.get("errors")
                codes = sorted(
                    {
                        error["code"]
                        for error in errors
                        if isinstance(errors, list)
                        and isinstance(error, dict)
                        and isinstance(error.get("code"), int)
                        and not isinstance(error.get("code"), bool)
                    }
                ) if isinstance(errors, list) else []
                diagnostics.append(
                    {
                        "sender_ref": _sender_reference(recipient, identity_key),
                        "state": state
                        if state in {"sent", "delivered", "read", "failed"}
                        else "other",
                        "error_codes": codes,
                    }
                )
    return diagnostics


def _accepted_message_id(raw: object) -> str | None:
    try:
        data = json.loads(raw) if isinstance(raw, bytes | str) else None
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    messages = data.get("messages") if isinstance(data, dict) else None
    if isinstance(messages, list) and messages and isinstance(messages[0], dict):
        message_id = messages[0].get("id")
        return message_id if isinstance(message_id, str) else None
    return None


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def send_text_message(recipient: str, body: str) -> str | None:
    """Send a user-initiated service reply through the configured phone number."""
    if not _valid_whatsapp_user_id(recipient) or not body.strip() or len(body) > 4096:
        raise WhatsAppSendError("Outbound message is invalid")
    return _send_cloud_message(
        recipient,
        {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "text",
            "text": {"body": body.strip()},
        },
    )


def send_login_code_template(
    recipient: str, code: str, *, template: str, language: str = "en"
) -> None:
    """Send a one-time code with an approved Meta authentication template.

    A business can only start a conversation with an approved template; free text works
    only inside the 24-hour window after the user last wrote. The template is created in
    Meta Business Manager as category "Authentication" with a copy-code button.
    """
    if (
        not _valid_whatsapp_user_id(recipient)
        or not code.isascii()
        or not 4 <= len(code) <= 15
        or not template
        or not language
    ):
        raise WhatsAppSendError("Login code message is invalid")
    _send_cloud_message(
        recipient,
        {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "template",
            "template": {
                "name": template,
                "language": {"code": language},
                "components": [
                    {"type": "body", "parameters": [{"type": "text", "text": code}]},
                    {
                        "type": "button",
                        "sub_type": "url",
                        "index": "0",
                        "parameters": [{"type": "text", "text": code}],
                    },
                ],
            },
        },
    )


def send_reply_buttons(
    recipient: str, body: str, buttons: list[tuple[str, str]], *, footer: str | None = None
) -> str | None:
    """Send up to three Meta quick-reply buttons with stable application action IDs."""
    if (
        not _valid_whatsapp_user_id(recipient)
        or not body.strip()
        or len(body) > 1024
        or not 1 <= len(buttons) <= 3
        or (footer is not None and not 0 < len(footer) <= 60)
    ):
        raise WhatsAppSendError("Interactive WhatsApp message is invalid")
    ids = [button_id for button_id, _title in buttons]
    if len(ids) != len(set(ids)) or any(
        not button_id
        or len(button_id) > 256
        or not title
        or len(title) > 20
        for button_id, title in buttons
    ):
        raise WhatsAppSendError("Interactive WhatsApp buttons are invalid")
    return _send_cloud_message(
        recipient,
        {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body.strip()},
                **({"footer": {"text": footer}} if footer else {}),
                "action": {
                    "buttons": [
                        {
                            "type": "reply",
                            "reply": {"id": button_id, "title": title},
                        }
                        for button_id, title in buttons
                    ]
                },
            },
        },
    )


def _send_cloud_message(recipient: str, payload: dict) -> str | None:
    settings = _configured_settings()
    if _E164_SENDER_PATTERN.fullmatch(recipient):
        recipient = recipient[1:]
    # Meta only accepts phone numbers in "to". A business-scoped user ID (a user who has
    # hidden their number behind a username) must go in "recipient"; putting it in "to"
    # makes Meta treat it as a phone number and the reply is never delivered.
    payload.pop("to", None)
    payload.pop("recipient", None)
    if _is_bsuid(recipient):
        payload["recipient"] = recipient
    else:
        payload["to"] = recipient
    return _post_cloud_payload(settings, payload)


def send_typing_indicator(message_id: str) -> None:
    """Mark the user's message as read and show "typing..." while we prepare the reply.

    Meta shows the indicator for up to 25 seconds or until our reply arrives.
    """
    _post_cloud_payload(
        _configured_settings(),
        {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        },
    )


def _post_cloud_payload(settings, payload: dict) -> str | None:
    """POST to the Cloud API; return the accepted message id (wamid) when Meta gives one."""
    phone_number_id = settings.whatsapp_phone_number_id
    endpoint = (
        f"{getattr(settings, 'whatsapp_graph_base_url', 'https://graph.facebook.com').rstrip('/')}/"
        f"{settings.whatsapp_graph_api_version}/"
        f"{phone_number_id}/messages"
    )
    request = Request(
        endpoint,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with build_opener(_NoRedirect).open(
            request, timeout=GRAPH_SEND_TIMEOUT_SECONDS
        ) as response:
            if not 200 <= response.status < 300:
                raise WhatsAppSendError("Meta rejected the outbound message")
            raw = response.read(64_000)
            return _accepted_message_id(raw)
    except HTTPError as exc:
        provider_code = None
        try:
            error_payload = json.loads(exc.read(8192))
            provider_error = (
                error_payload.get("error") if isinstance(error_payload, dict) else None
            )
            raw_code = provider_error.get("code") if isinstance(provider_error, dict) else None
            if isinstance(raw_code, int) and not isinstance(raw_code, bool):
                provider_code = raw_code
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            pass
        diagnostic = f"HTTP {exc.code}"
        if provider_code is not None:
            diagnostic += f", provider code {provider_code}"
        raise WhatsAppSendError(f"Meta rejected the outbound message ({diagnostic})") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise WhatsAppSendError("Meta message delivery failed") from exc


# --- Delivery settings, extra message types ---------------------------------------------

_DELIVERY_DEFAULTS: dict[str, object] = {
    "whatsapp_auto_result": False,
    "whatsapp_result_template": None,
    "whatsapp_result_template_language": "en",
    # Comma-separated language codes in which the template is APPROVED (for example "en,sw").
    # A person is sent the version in their own language only when it is listed here; sending
    # a language Meta has not approved fails with error 132001.
    "whatsapp_result_template_languages": "",
    # Per-language template names, "en:case_result_ready,sw:case_result_ready_swahili". When set
    # this replaces WHATSAPP_RESULT_TEMPLATE.
    "whatsapp_result_templates": "",
    # While set, only these numbers or ids (comma-separated) get automatic results and progress.
    "whatsapp_auto_delivery_only": "",
    "whatsapp_progress_enabled": False,
    "whatsapp_progress_min_gap_seconds": 20.0,
    "whatsapp_progress_still_working_seconds": 75.0,
    "whatsapp_progress_tick_seconds": 10.0,
    "whatsapp_ack_reaction": "",
    "whatsapp_inbound_sweep_seconds": 60.0,
    "whatsapp_inbound_stale_seconds": 90.0,
    "whatsapp_inbound_max_attempts": 3,
}


def delivery_setting(name: str, settings=None):
    """A delivery setting: the Settings attribute if config.py defines it, else the env var.

    ``name`` is the lower-case attribute (``whatsapp_auto_result``); the environment variable
    is its upper-case form. The default comes from ``_DELIVERY_DEFAULTS`` so a deployment that
    sets nothing keeps the safe behaviour.
    """
    default = _DELIVERY_DEFAULTS[name]
    value = getattr(settings, name, None) if settings is not None else None
    if value is None:
        value = os.environ.get(name.upper())
    if value is None or value == "":
        return default
    if isinstance(default, bool):
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(default, int):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    return value if isinstance(value, str) else str(value)


def send_template_message(
    recipient: str, template: str, *, language: str = "en", body_parameters: list[str] | None = None
) -> str | None:
    """Send an approved template (needed outside the 24-hour window)."""
    if not _valid_whatsapp_user_id(recipient) or not template or not language:
        raise WhatsAppSendError("Template message is invalid")
    components = []
    if body_parameters:
        components.append(
            {
                "type": "body",
                "parameters": [{"type": "text", "text": item[:1024]} for item in body_parameters],
            }
        )
    return _send_cloud_message(
        recipient,
        {
            "messaging_product": "whatsapp",
            "to": recipient,
            "type": "template",
            "template": {
                "name": template,
                "language": {"code": language},
                **({"components": components} if components else {}),
            },
        },
    )


def send_reaction(recipient: str, message_id: str, emoji: str) -> str | None:
    """React to a message the user sent. Meta reports only a ``sent`` status for it."""
    if not _valid_whatsapp_user_id(recipient) or not message_id or not emoji:
        raise WhatsAppSendError("Reaction is invalid")
    return _send_cloud_message(
        recipient,
        {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient,
            "type": "reaction",
            "reaction": {"message_id": message_id, "emoji": emoji},
        },
    )


# --- Delivery status webhooks ------------------------------------------------------------

STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3, "played": 4}
# Errors where sending the same free-form message again cannot work. 131047 and 131026 are
# the window-closed and undeliverable errors; the template errors need a human fix first.
NON_RETRYABLE_ERRORS = frozenset(
    {131047, 131026, 130403, 131050, 131051, 131009, 132001, 132015, 132016, 131048, 131064}
)
STATUS_NAMESPACE = UUID("5d2e6d1c-7a47-4b3a-9f3e-0c4a2a1f6b11")
INBOUND_NAMESPACE = UUID("9a0b7c3e-1d52-4c8e-8a6f-3b1e5d7c9f20")
PENDING_PROVIDER = "meta_whatsapp_cloud_pending"


def parse_status_events(payload: object) -> list[dict[str, object]]:
    """Return outbound status callbacks: wamid, status, timestamp and numeric error codes."""
    events: list[dict[str, object]] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("entry"), list):
        return events
    for entry in payload["entry"]:
        changes = entry.get("changes") if isinstance(entry, dict) else None
        for change in changes if isinstance(changes, list) else []:
            value = change.get("value") if isinstance(change, dict) else None
            statuses = value.get("statuses") if isinstance(value, dict) else None
            for status in statuses if isinstance(statuses, list) else []:
                if not isinstance(status, dict):
                    continue
                wamid, state = status.get("id"), status.get("status")
                if not isinstance(wamid, str) or not isinstance(state, str):
                    continue
                raw_errors = status.get("errors")
                errors = [
                    item
                    for item in (raw_errors if isinstance(raw_errors, list) else [])
                    if isinstance(item, dict)
                    and isinstance(item.get("code"), int)
                    and not isinstance(item.get("code"), bool)
                ]
                try:
                    timestamp = int(status.get("timestamp") or 0)
                except (TypeError, ValueError):
                    timestamp = 0
                events.append(
                    {
                        "wamid": wamid,
                        "status": state if state in {*STATUS_RANK, "failed"} else "other",
                        "timestamp": timestamp,
                        "error_codes": sorted({item["code"] for item in errors}),
                        "error_title": str(errors[0].get("title") or "")[:120] if errors else "",
                    }
                )
    return events


def result_status_id(wamid: str) -> UUID:
    return uuid5(STATUS_NAMESPACE, wamid)


def track_sent_message(session: Session, *, notification, wamid: str, kind: str) -> None:
    """Remember a sent message so its status webhooks can be matched to the case."""
    from app.modules.investigations.models import OutboxEvent

    key = result_status_id(wamid)
    if session.get(OutboxEvent, key) is None:
        session.add(
            OutboxEvent(
                id=key,
                aggregate_id=notification.aggregate_id,
                event_type="WHATSAPP_MESSAGE_STATUS",
                payload={
                    "wamid": wamid,
                    "kind": kind,
                    "notification_id": str(notification.id),
                    "status": "sent",
                    "error_codes": [],
                    "retryable": True,
                },
                dispatched_at=datetime.now(UTC),
            )
        )


def record_status_events(session: Session, events: list[dict[str, object]]) -> int:
    """Apply status callbacks to tracked messages. Returns how many were updated.

    A status never moves backward (a late ``sent`` cannot overwrite ``delivered``), and
    ``failed`` is not overwritten by a late ``sent``. Known window-closed and permanent
    errors set ``retryable`` to false, so a failed push is not retried pointlessly.
    """
    from app.modules.investigations.models import OutboxEvent

    updated = 0
    for item in events:
        row = session.get(OutboxEvent, result_status_id(str(item["wamid"])))
        if row is None or row.event_type != "WHATSAPP_MESSAGE_STATUS":
            continue
        payload = dict(row.payload or {})
        current, incoming = str(payload.get("status", "sent")), str(item["status"])
        if incoming == "other":
            continue
        if current == "failed" and incoming != "failed":
            continue
        if incoming != "failed" and STATUS_RANK.get(incoming, 0) <= STATUS_RANK.get(current, 0):
            continue
        payload["status"] = incoming
        if incoming == "failed":
            codes = [int(code) for code in item.get("error_codes") or []]
            payload["error_codes"] = codes
            payload["error_title"] = item.get("error_title", "")
            payload["retryable"] = not any(code in NON_RETRYABLE_ERRORS for code in codes)
        row.payload = payload
        notification = session.get(OutboxEvent, UUID(str(payload["notification_id"])))
        if notification is not None:
            summary = {
                "delivery_status": incoming,
                "delivery_error_codes": payload["error_codes"],
                "delivery_retryable": payload["retryable"],
            }
            notification.payload = {**dict(notification.payload or {}), **summary}
        updated += 1
    if updated:
        session.commit()
    return updated


# --- Durable inbound events --------------------------------------------------------------
#
# ``whatsapp_inbound_events`` has no payload column, and the handler overwrites ``reply_text``
# when it claims an event. So the raw event is kept in a second row of the same table under
# ``PENDING_PROVIDER`` (a different value of the unique ``provider`` column, so the existing
# unique key and duplicate-reply protection are untouched). The pending row is written before
# Meta gets its 200, completed after handling, and re-driven by the sweeper if it is not.

PENDING_RECEIVED = "RECEIVED"
PENDING_DONE = "DONE"
PENDING_FAILED = "FAILED"
PENDING_REJECTED = "REJECTED"
INBOUND_FAILURE_REPLY = (
    "Sorry, I could not process your message. Please send it again, or reply *HELP*."
)


def _pending_payload(event: IncomingWhatsAppMessage, settings) -> str:
    from app.modules.conversations.service import _encrypt_recipient

    return json.dumps(
        {
            "message_id": event.message_id,
            "sender": _encrypt_recipient(event.sender, settings),
            "phone_number_id": event.phone_number_id,
            "message_type": event.message_type,
            "text": event.text,
            "user_id": event.user_id,
            "media": event.media,
        }
    )


def _event_from_pending(raw: str, settings) -> IncomingWhatsAppMessage | None:
    from app.modules.conversations.service import _decrypt_recipient

    try:
        data = json.loads(raw)
        sender = _decrypt_recipient(data["sender"], settings)
        if sender is None:
            return None
        return IncomingWhatsAppMessage(
            message_id=data["message_id"],
            sender=sender,
            phone_number_id=data["phone_number_id"],
            message_type=data["message_type"],
            text=data.get("text"),
            user_id=data.get("user_id"),
            media=data.get("media") if isinstance(data.get("media"), dict) else None,
        )
    except (ValueError, KeyError, TypeError):
        return None


def store_inbound_events(
    events: list[IncomingWhatsAppMessage], settings, session_factory=None
) -> list[IncomingWhatsAppMessage]:
    """Persist each inbound event before Meta is acknowledged; return the ones to process.

    The same message id from a different sender is rejected: the stored row keeps its owner,
    no reply content is shared, and the second sender's event is not processed or answered.
    Raises on database failure, so the webhook answers 503 and Meta retries.
    """
    from app.modules.accounts import service as accounts
    from app.modules.conversations.models import WhatsAppInboundEvent
    from app.modules.conversations.service import _identity_refs, inbound

    session_factory = session_factory or SessionLocal
    identity_key = settings.whatsapp_identity_key.get_secret_value()
    stale = timedelta(seconds=float(delivery_setting("whatsapp_inbound_stale_seconds", settings)))
    accepted: list[IncomingWhatsAppMessage] = []
    for event in events:
        if event.phone_number_id != settings.whatsapp_phone_number_id:
            accepted.append(event)  # ignored by the handler; nothing to keep
            continue
        with session_factory() as session:
            now = datetime.now(UTC)
            sender_ref, legacy_ref = _identity_refs(
                ConversationTurn(
                    message_id=event.message_id,
                    sender=event.sender,
                    message_type=event.message_type,
                    text=event.text,
                    user_id=event.user_id,
                ),
                identity_key,
            )
            identities = [(sender_ref, "bsuid")] + ([(legacy_ref, "phone")] if legacy_ref else [])
            owner_id = accounts.resolve_chat_account(session, identities).user_id
            conversation = inbound._conversation_for_sender(
                session, owner_id=owner_id, sender_ref=sender_ref, now=now
            )
            conversation_id = conversation.id
            session.commit()
            existing = session.scalar(
                select(WhatsAppInboundEvent).where(
                    WhatsAppInboundEvent.provider == PENDING_PROVIDER,
                    WhatsAppInboundEvent.message_id == event.message_id,
                )
            )
            if existing is not None:
                if existing.sender_ref != sender_ref:
                    logger.warning("WhatsApp event id reused by a different sender; rejected")
                    continue
                accepted.append(event)  # Meta retry or replay from the same sender
                continue
            session.add(
                WhatsAppInboundEvent(
                    conversation_id=conversation_id,
                    provider=PENDING_PROVIDER,
                    message_id=event.message_id,
                    sender_ref=sender_ref,
                    state=PENDING_RECEIVED,
                    reply_text=_pending_payload(event, settings),
                    attempts=0,
                    lease_expires_at=now + stale,
                    expires_at=now + timedelta(hours=24),
                )
            )
            try:
                session.commit()
            except IntegrityError:
                # Concurrent delivery of the same id: whoever won keeps it.
                session.rollback()
            accepted.append(event)
    return accepted


def _finish_pending(session_factory, message_id: str, state: str) -> None:
    from app.modules.conversations.models import WhatsAppInboundEvent

    with session_factory() as session:
        row = session.scalar(
            select(WhatsAppInboundEvent).where(
                WhatsAppInboundEvent.provider == PENDING_PROVIDER,
                WhatsAppInboundEvent.message_id == message_id,
            )
        )
        if row is not None and row.state == PENDING_RECEIVED:
            row.state = state
            row.reply_text = None  # the message text is no longer needed
            row.lease_expires_at = datetime.now(UTC)
            session.commit()


def _drive_event(event: IncomingWhatsAppMessage, settings, *, session_factory, send) -> str:
    """Run the handler once. Returns "done", "retry" or "rejected"."""
    with session_factory() as session:
        try:
            asyncio.run(_handle_message(session, event, settings, send_message=send))
        except ConversationTurnInProgress:
            logger.info("WhatsApp duplicate delivery ignored while the first is in progress")
            return "in_progress"
        except ValueError as exc:
            if "identity collision" in str(exc):
                logger.warning("WhatsApp event id collision rejected; no reply sent")
                return "rejected"
            logger.exception("WhatsApp background message processing failed")
            return "retry"
        except WhatsAppSendError as exc:
            sender_ref = _sender_reference(
                event.sender, settings.whatsapp_identity_key.get_secret_value()
            )
            logger.warning("WhatsApp outbound reply failed sender_ref=%s: %s", sender_ref, exc)
            return "retry"
        except Exception:
            logger.exception("WhatsApp background message processing failed")
            return "retry"
    return "done"


def redrive_stale_inbound_events(
    settings, *, now: datetime | None = None, session_factory=None, send=None
) -> int:
    """Re-run events that were received but not completed within the stale window.

    Safe to repeat: the handler's own receipt (COMPLETED, DELIVERED, IGNORED, lease) decides
    whether anything is sent, so an event that was already answered sends nothing. After
    ``whatsapp_inbound_max_attempts`` attempts the person gets one plain failure reply.
    """
    from app.modules.conversations.models import WhatsAppInboundEvent

    session_factory = session_factory or SessionLocal
    send = send or _send_with_retries
    now = now or datetime.now(UTC)
    stale = timedelta(seconds=float(delivery_setting("whatsapp_inbound_stale_seconds", settings)))
    cap = int(delivery_setting("whatsapp_inbound_max_attempts", settings))
    with session_factory() as session:
        due = list(
            session.execute(
                select(WhatsAppInboundEvent.id, WhatsAppInboundEvent.message_id)
                .where(
                    WhatsAppInboundEvent.provider == PENDING_PROVIDER,
                    WhatsAppInboundEvent.state == PENDING_RECEIVED,
                    WhatsAppInboundEvent.lease_expires_at <= now,
                )
                .order_by(WhatsAppInboundEvent.created_at)
                .limit(25)
            ).all()
        )
    driven = 0
    for row_id, message_id in due:
        with session_factory() as session:
            row = session.scalar(
                select(WhatsAppInboundEvent)
                .where(WhatsAppInboundEvent.id == row_id)
                .with_for_update(skip_locked=True)
            )
            lease = row.lease_expires_at if row is not None else None
            if lease is not None and lease.tzinfo is None:
                lease = lease.replace(tzinfo=UTC)
            if row is None or row.state != PENDING_RECEIVED or lease is None or lease > now:
                continue  # another sweeper or the original request got there first
            raw = row.reply_text or ""
            row.attempts += 1
            row.lease_expires_at = now + stale
            attempts = row.attempts
            session.commit()
        event = _event_from_pending(raw, settings)
        if event is None:
            _finish_pending(session_factory, message_id, PENDING_FAILED)
            continue
        if attempts > cap:
            try:
                send(event.sender, INBOUND_FAILURE_REPLY)
            except Exception:  # noqa: BLE001 - nothing more can be done
                logger.warning("WhatsApp failure reply could not be sent")
            _finish_pending(session_factory, message_id, PENDING_FAILED)
            driven += 1
            continue
        outcome = _drive_event(event, settings, session_factory=session_factory, send=send)
        if outcome == "in_progress":
            with session_factory() as session:  # not a real attempt
                row = session.get(WhatsAppInboundEvent, row_id)
                if row is not None and row.attempts > 0:
                    row.attempts -= 1
                    session.commit()
        elif outcome in {"done", "rejected"}:
            _finish_pending(
                session_factory, message_id, PENDING_DONE if outcome == "done" else PENDING_REJECTED
            )
        driven += 1
    return driven


def _send_whatsapp_reply(
    recipient: str, body: str, buttons: list[tuple[str, str]] | None = None
) -> None:
    if buttons:
        if len(body) <= 1024:
            send_reply_buttons(recipient, body, buttons)
        else:
            send_text_message(recipient, body)
            send_reply_buttons(recipient, "Choose an action for the preview above.", buttons)
    else:
        send_text_message(recipient, body)


async def _handle_message(
    session: Session,
    event: IncomingWhatsAppMessage,
    settings,
    send_message=None,
) -> bool:
    """Normalize one authenticated Meta event and delegate conversation behavior."""
    if event.phone_number_id != settings.whatsapp_phone_number_id:
        logger.warning("Ignoring WhatsApp event for an unconfigured phone number")
        return False
    turn = ConversationTurn(
        message_id=event.message_id,
        sender=event.sender,
        message_type=event.message_type,
        text=event.text,
        user_id=event.user_id,
        media=event.media,
    )
    return await ConversationService(session, settings).handle_turn(
        turn, send_message or _send_whatsapp_reply
    )


SEND_RETRY_DELAYS_SECONDS = (1.0, 3.0)


def _send_with_retries(
    recipient: str, body: str, buttons: list[tuple[str, str]] | None = None
) -> None:
    """Send a reply, retrying briefly. Meta has already been acknowledged, so it won't retry."""
    for delay in (*SEND_RETRY_DELAYS_SECONDS, None):
        try:
            _send_whatsapp_reply(recipient, body, buttons)
            return
        except WhatsAppSendError:
            if delay is None:
                raise
            time.sleep(delay)


def _process_events_in_background(
    events: list[IncomingWhatsAppMessage], settings, *, session_factory=None, send=None
) -> None:
    """Handle messages after Meta has been acknowledged, so slow AI calls never time out.

    Runs in a worker thread with its own event loop and database session, so one user's
    blocking database lock cannot stall the server's main event loop. Each event was stored
    before the 200 (see ``store_inbound_events``); it is marked done here, and the sweeper
    re-drives it if this process dies first.
    """
    session_factory = session_factory or SessionLocal
    send = send or _send_with_retries
    for event in events:
        if event.media is not None and getattr(settings, "whatsapp_media_enabled", False):
            # The download happens in the worker, not in this web process. The event is already
            # stored; if the task cannot be queued the sweeper picks it up.
            if _queue_media_task(event.message_id):
                continue
        if event.message_type in {"text", "interactive"}:
            try:
                # Read receipt and typing indicator before any model call.
                send_typing_indicator(event.message_id)
            except Exception:  # noqa: BLE001 - the indicator is optional
                logger.info("WhatsApp typing indicator could not be sent")
        outcome = _drive_event(event, settings, session_factory=session_factory, send=send)
        if outcome == "done":
            _finish_pending(session_factory, event.message_id, PENDING_DONE)
        elif outcome == "rejected":
            _finish_pending(session_factory, event.message_id, PENDING_REJECTED)


def _queue_media_task(message_id: str) -> bool:
    try:
        from app.worker import celery_app

        celery_app.send_task("agent_zero.process_whatsapp_media", args=[message_id])
        return True
    except Exception:  # noqa: BLE001 - the sweeper will re-drive the stored event
        logger.warning("WhatsApp media task could not be queued; the sweeper will retry")
        return False


def run_pending_event(message_id: str, settings, *, session_factory=None, send=None) -> str:
    """Process one stored inbound event (used by the media worker task).

    Returns "done", "retry", "rejected", "in_progress" or "skipped" (not waiting any more).
    A failed run stays RECEIVED, so the sweeper re-drives it after the stale window.
    """
    from app.modules.conversations.models import WhatsAppInboundEvent

    session_factory = session_factory or SessionLocal
    send = send or _send_with_retries
    with session_factory() as session:
        row = session.scalar(
            select(WhatsAppInboundEvent).where(
                WhatsAppInboundEvent.provider == PENDING_PROVIDER,
                WhatsAppInboundEvent.message_id == message_id,
            )
        )
        if row is None or row.state != PENDING_RECEIVED:
            return "skipped"
        raw = row.reply_text or ""
    event = _event_from_pending(raw, settings)
    if event is None:
        _finish_pending(session_factory, message_id, PENDING_FAILED)
        return "rejected"
    try:
        send_typing_indicator(event.message_id)
    except Exception:  # noqa: BLE001 - the indicator is optional
        logger.info("WhatsApp typing indicator could not be sent")
    outcome = _drive_event(event, settings, session_factory=session_factory, send=send)
    if outcome == "done":
        _finish_pending(session_factory, message_id, PENDING_DONE)
    elif outcome == "rejected":
        _finish_pending(session_factory, message_id, PENDING_REJECTED)
    return outcome


def _record_statuses(status_events: list[dict[str, object]]) -> int:
    with SessionLocal() as session:
        return record_status_events(session, status_events)


@router.get("/webhook", response_class=PlainTextResponse)
def verify_webhook(
    mode: str | None = Query(default=None, alias="hub.mode"),
    verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    challenge: str | None = Query(default=None, alias="hub.challenge"),
) -> PlainTextResponse:
    try:
        settings = _configured_settings()
    except WhatsAppConfigurationError as exc:
        raise HTTPException(status_code=404, detail="Webhook not found") from exc
    configured_token = settings.whatsapp_verify_token.get_secret_value()
    if (
        mode != "subscribe"
        or challenge is None
        or verify_token is None
        or not hmac.compare_digest(configured_token, verify_token)
    ):
        raise HTTPException(status_code=403, detail="Webhook verification failed")
    return PlainTextResponse(challenge)


@router.post("/webhook")
async def receive_webhook(
    request: FastAPIRequest,
    session: Session = Depends(get_db),  # noqa: B008
    signature: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
) -> dict[str, str]:
    try:
        settings = _configured_settings()
    except WhatsAppConfigurationError as exc:
        raise HTTPException(status_code=404, detail="Webhook not found") from exc
    if not settings.whatsapp_conversation_enabled:
        raise HTTPException(status_code=404, detail="Webhook not found")
    body_chunks: list[bytes] = []
    body_size = 0
    async for chunk in request.stream():
        body_size += len(chunk)
        if body_size > MAX_WEBHOOK_BYTES:
            raise HTTPException(status_code=413, detail="Webhook payload is too large")
        body_chunks.append(chunk)
    raw_body = b"".join(body_chunks)
    if not verify_webhook_signature(
        raw_body, signature, settings.whatsapp_app_secret.get_secret_value()
    ):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid webhook payload") from exc
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        raise HTTPException(status_code=400, detail="Unexpected webhook object")
    events, summary = _parse_message_events(payload)
    logger.info(
        "WhatsApp webhook payload fields=%s raw_messages=%d statuses=%d "
        "parsed_messages=%d message_types=%s rejections=%s sender_shapes=%s "
        "sender_fallback_fields=%s status_states=%s status_error_codes=%s",
        summary["fields"],
        summary["raw_messages"],
        summary["statuses"],
        summary["parsed_messages"],
        summary["message_types"],
        summary["rejections"],
        summary["sender_shapes"],
        summary["sender_fallback_fields"],
        summary["status_states"],
        summary["status_error_codes"],
    )
    for diagnostic in _status_diagnostics(
        payload, identity_key=settings.whatsapp_identity_key.get_secret_value()
    ):
        logger.info(
            "WhatsApp outbound status sender_ref=%s state=%s error_codes=%s",
            diagnostic["sender_ref"],
            diagnostic["state"],
            ",".join(str(code) for code in diagnostic["error_codes"]) or "none",
        )
    if len(events) == MAX_MESSAGES_PER_WEBHOOK:
        raise HTTPException(status_code=413, detail="Too many messages in one webhook")
    try:
        status_events = parse_status_events(payload)
        if status_events:
            await run_in_threadpool(_record_statuses, status_events)
    except Exception:  # noqa: BLE001 - a status callback must never fail the webhook
        logger.warning("WhatsApp status recording failed")
    if events and background_tasks is not None:
        # Store each event first, then acknowledge Meta and reply when ready. If storing
        # fails the webhook answers 503 and Meta retries (for up to 7 days). The reply is
        # no longer limited by the 18-second proxy timeout, so a slow AI call is not a failure.
        try:
            events = await run_in_threadpool(
                store_inbound_events, list(events), settings, lambda: nullcontext(session)
            )
        except Exception as exc:
            logger.error("WhatsApp inbound event could not be stored")
            raise HTTPException(status_code=503, detail="Temporarily unavailable") from exc
        background_tasks.add_task(_process_events_in_background, list(events), settings)
        logger.info("WhatsApp webhook messages queued=%d", len(events))
        return {"status": "ok"}
    handled_messages = 0
    for event in events:
        try:
            handled_messages += await _handle_message(session, event, settings)
        except ConversationTurnInProgress as exc:
            raise HTTPException(
                status_code=503, detail="WhatsApp message is already being processed"
            ) from exc
        except WhatsAppSendError as exc:
            # If Meta retries after this error, the provider message ID keeps
            # the investigation idempotent and the existing job can be used to
            # retry only its acknowledgement.
            sender_ref = _sender_reference(
                event.sender, settings.whatsapp_identity_key.get_secret_value()
            )
            logger.warning("WhatsApp outbound reply failed sender_ref=%s: %s", sender_ref, exc)
            raise HTTPException(status_code=502, detail="WhatsApp reply could not be sent") from exc
        except Exception as exc:
            logger.error("WhatsApp webhook message processing failed")
            raise HTTPException(
                status_code=500, detail="Message processing failed"
            ) from exc
    if events:
        logger.info(
            "WhatsApp webhook messages handled=%d parsed_messages=%d",
            handled_messages,
            len(events),
        )
    return {"status": "ok"}
