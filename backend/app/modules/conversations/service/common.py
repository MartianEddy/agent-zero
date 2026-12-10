"""Shared limits, markers and owner resolution."""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.accounts import service as accounts
from app.modules.conversations import messages as copy

logger = logging.getLogger(__name__)


MAX_MESSAGE_CHARS = 20_000


INBOUND_EVENT_PROVIDER = "meta_whatsapp_cloud"


INBOUND_EVENT_LEASE = timedelta(minutes=3)


_UNRESOLVED_CLAIM_PATTERN = re.compile(
    r"(?:\[[^\]\n]{1,100}\]|\b(?:tbd|todo|placeholder|lorem ipsum)\b|"
    r"\b(?:particular|specific|certain|unknown|unspecified|some)\s+"
    r"(?:date|year|time|person|place|number|amount|event)\b)",
    re.IGNORECASE,
)


_FAILURE_COPY = copy.FAILURE_REASONS


_EDIT_PROMPT = "Send the corrected claim or missing detail."


_CLARIFICATION_MARKER = "\nClarification: "


# After this many unanswered clarification rounds, stop asking and offer to check the
# user's own words, so the chat never loops on the same question. One question at most.
MAX_CLARIFICATION_ROUNDS = 1


_CHECK_AS_IS = frozenset(
    {
        "check as is",
        "check as written",
        "check it as is",
        "check my words",
        "kagua kama ilivyo",
        "kagua kama nilivyoandika",
    }
)


_RUN_FULL_CHECK = frozenset(
    {
        "check",
        "check it",
        "check this",
        "full check",
        "investigate",
        "investigate it",
        "yes",
        "yes please",
        "yes check",
        "go ahead",
        "ndiyo",
        "ndio",
        "chunguza",
        "kagua",
        "kagua hii",
        "kagua kikamilifu",
    }
)


_QUICK_ANSWER_MARKER = "(not a full investigation)"
_QUICK_ANSWER_MARKER_SW = "(si ukaguzi kamili)"


def is_quick_answer(reply: str) -> bool:
    """Whether a reply was a quick answer (English or Kiswahili), not a full check."""
    return _QUICK_ANSWER_MARKER in reply or _QUICK_ANSWER_MARKER_SW in reply


# The reply language is kept in the conversation context as one entry that is never shown
# to the model or counted as a turn, so a result sent later (by the worker) uses the same
# language the person last wrote in. It resets with the context after 24 hours.
_META_ROLE = "meta"


def visible_turns(conversation) -> list[dict]:
    """The real user and assistant turns, without the language entry."""
    turns = getattr(conversation, "context_json", None) or []
    return [t for t in turns if isinstance(t, dict) and t.get("role") != _META_ROLE]


def language_of(conversation) -> str:
    """The saved reply language for this conversation: "en" or "sw" (default "en")."""
    for item in getattr(conversation, "context_json", None) or []:
        if isinstance(item, dict) and item.get("role") == _META_ROLE:
            return "sw" if item.get("language") == "sw" else "en"
    return "en"


def raw_pending_media(conversation) -> dict | None:
    """The image or video waiting for its claim, expired or not (kept in the meta entry)."""
    for item in getattr(conversation, "context_json", None) or []:
        if isinstance(item, dict) and item.get("role") == _META_ROLE:
            pending = item.get("pending_media")
            return pending if isinstance(pending, dict) else None
    return None


def pending_media(conversation, now) -> dict | None:
    """The waiting media if it has not expired."""
    from datetime import UTC, datetime

    pending = raw_pending_media(conversation)
    if pending is None:
        return None
    try:
        expires = datetime.fromisoformat(str(pending.get("expires_at")))
    except ValueError:
        return None
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return pending if expires > now else None


def set_pending_media(conversation, pending: dict | None) -> None:
    """Keep (or clear) the waiting media next to the saved language."""
    entry: dict = {"role": _META_ROLE, "language": language_of(conversation)}
    if pending:
        entry["pending_media"] = pending
    conversation.context_json = [*visible_turns(conversation), entry]


def set_language(conversation, language: str) -> None:
    language = copy.lang_of(language)
    if language_of(conversation) == language and any(
        isinstance(t, dict) and t.get("role") == _META_ROLE
        for t in getattr(conversation, "context_json", None) or []
    ):
        return
    pending = raw_pending_media(conversation)
    entry: dict = {"role": _META_ROLE, "language": language}
    if pending:
        entry["pending_media"] = pending
    conversation.context_json = [*visible_turns(conversation), entry]


def language_for_sender(session: Session, sender_ref: str) -> str:
    """The saved language for a sender's conversation, for replies sent outside a turn."""
    from sqlalchemy import select

    from app.modules.conversations.models import WhatsAppConversation

    # session.execute (not session.scalar): a test that scripts session.scalar results keeps
    # its call order, and this lookup is read-only either way.
    conversation = (
        session.execute(
            select(WhatsAppConversation).where(
                WhatsAppConversation.owner_id == owner_for(session, sender_ref),
                WhatsAppConversation.sender_ref == sender_ref,
            )
        )
        .scalars()
        .first()
    )
    return language_of(conversation) if conversation is not None else "en"


class ConversationTurnInProgress(RuntimeError):
    """A prior delivery of this inbound event is still being processed."""


NO_OWNER = UUID(int=0)


def owner_for(session: Session, sender_ref: str, *, create: bool = False) -> UUID:
    """The owner of everything this sender has: their account's user.

    Reads only look up. A sender with no account yet gets ``NO_OWNER``, which matches
    nothing, so a lookup can never create rows (the worker uses these too). Writes pass
    ``create=True``. ``handler._handle_turn`` has already created and merged the account
    before any of this runs.

    Queries still filter by ``sender_ref`` as well, so a mistake in one place cannot expose
    another person's cases.
    """
    account = accounts.follow_merge(session, accounts.account_for_ref(session, sender_ref))
    if account is None:
        if not create:
            return NO_OWNER
        account = accounts.get_or_create_account(session, refs=[(sender_ref, "bsuid")])
    return account.user_id


# Typed phrases that unambiguously approve the preview currently on screen. Deliberately
# excludes "ok" and "sawa", which people also use to acknowledge a message. Anything that
# adds a condition ("yes but change the date") is not a confirmation.
_STRICT_CONFIRMATIONS = frozenset(
    {
        "yes",
        "yes please",
        "yes submit",
        "yes submit it",
        "yes go ahead",
        "go ahead",
        "go ahead and investigate",
        "submit",
        "submit claim",
        "confirm",
        "start",
        "proceed",
        "ndiyo",
        "ndio",
        "endelea",
        "tuma",
        "anza",
    }
)


# Time budget for one WhatsApp turn. Turns run after Meta is acknowledged, so they are not
# limited by the 18-second proxy; the user sees "typing..." meanwhile.
TURN_BUDGET_SECONDS = 50.0
CLASSIFY_BUDGET_SECONDS = 25.0
ANSWER_BUDGET_SECONDS = 25.0
# A sourced quick answer is only started if at least this much time is left.
MIN_ANSWER_SECONDS = 6.0
