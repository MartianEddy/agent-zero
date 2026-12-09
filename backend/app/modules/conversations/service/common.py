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


_CHECK_AS_IS = frozenset({"check as is", "check as written", "check it as is", "check my words"})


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
    }
)


_QUICK_ANSWER_MARKER = "(not a full investigation)"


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
