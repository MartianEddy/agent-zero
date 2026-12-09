"""Typed commands and button taps that never need the AI model.

HELP, STOP and ALERTS ON, RETRY, RESULT, STATUS, HISTORY, CANCEL, Edit, SUBMIT or YES on a
preview, and Check as written. handle_command returns True when the message was handled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.modules.accounts import service as accounts
from app.modules.conversations import messages as copy
from app.modules.conversations.models import (
    WhatsAppNotificationPreference,
)
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import case_replies, common, drafts, identity, inbound
from app.modules.investigations.references import parse_reference


@dataclass
class Turn:
    """Everything a command needs about the current message and conversation."""

    session: Session
    conversation: object
    event: ConversationTurn
    settings: object
    send_message: object
    sender_ref: str
    now: datetime
    pending: bool
    command: str
    folded: str


_LOGIN_WORDS = {"login", "log in", "sign in", "signin", "ingia"}


async def _send_login_code(turn: Turn) -> None:
    """Send a one-time web login code. The code is never saved in the conversation."""
    language = common.language_of(turn.conversation)
    session = turn.session
    settings = turn.settings
    try:
        ref, legacy = identity._identity_refs(
            turn.event, settings.whatsapp_identity_key.get_secret_value()
        )
        refs = [(ref, "bsuid" if turn.event.user_id else "phone")]
        if legacy:
            refs.append((legacy, "phone"))
        account = accounts.get_or_create_account(session, refs=refs)
        issued = accounts.issue_chat_code(session, settings, account=account, ref=ref)
        reply = copy.login_code_message(
            accounts.format_chat_code(issued.code),
            int(settings.login_code_ttl_seconds) // 60,
            language,
        )
    except accounts.TooManyCodes:
        session.rollback()
        await inbound._send_saved_reply(
            session,
            conversation=turn.conversation,
            event=turn.event,
            send_message=turn.send_message,
            user_text=turn.command,
            reply=copy.login_too_many_codes(language),
        )
        return
    except (accounts.AccountsUnavailable, accounts.LoginRefused):
        session.rollback()
        await inbound._send_saved_reply(
            session,
            conversation=turn.conversation,
            event=turn.event,
            send_message=turn.send_message,
            user_text=turn.command,
            reply=copy.login_unavailable(language),
        )
        return
    # Save a note instead of the code, so the code does not sit in the conversation row.
    inbound._append_turn(
        turn.conversation,
        user_text=turn.command,
        reply=copy.LOGIN_CODE_SAVED_NOTE,
        message_id=turn.event.message_id,
        now=turn.now,
    )
    inbound._complete_inbound_event(session, event=turn.event, reply=copy.LOGIN_CODE_SAVED_NOTE)
    session.commit()
    await inbound._deliver(
        session, event=turn.event, send_message=turn.send_message, reply=reply
    )


async def handle_command(turn: Turn) -> bool:
    session = turn.session
    conversation = turn.conversation
    event = turn.event
    settings = turn.settings
    send_message = turn.send_message
    sender_ref = turn.sender_ref
    now = turn.now
    pending = turn.pending
    command = turn.command
    folded = turn.folded
    language = common.language_of(conversation)

    if copy.is_question_about_agent_zero(command):
        site = getattr(settings, "public_site_url", None)
        reply = copy.about_agent_zero(
            getattr(settings, "agent_zero_builder", "Sinaps Technology"),
            str(site) if site else None,
            language,
        )
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True

    if (
        not pending
        and folded
        in {
            "start",
            "start investigation",
            "submit",
            "submit claim",
            "confirm",
            "yes",
        }
        and not common.is_quick_answer(drafts._last_exchange(conversation)[1])
    ):
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=copy.t("nothing_to_submit", language),
        )
        return True
    if folded in _LOGIN_WORDS and getattr(settings, "accounts_enabled", False):
        await _send_login_code(turn)
        return True
    if folded == "help":
        reply = copy.help_message(language)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    if folded in {"stop", "mute", "alerts off", "notifications off"}:
        preference = identity._notification_preference(
            session, settings=settings, sender_ref=sender_ref
        )
        if preference is None:
            session.add(
                WhatsAppNotificationPreference(
                    owner_id=common.owner_for(session, sender_ref, create=True),
                    sender_ref=sender_ref,
                    notifications_disabled=True,
                )
            )
        else:
            preference.notifications_disabled = True
        reply = copy.t("stop_done", language)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    if folded in {"alerts on", "notifications on"}:
        preference = identity._notification_preference(
            session, settings=settings, sender_ref=sender_ref
        )
        if preference is not None:
            session.delete(preference)
        if getattr(settings, "whatsapp_support_url", None):
            reply = copy.t("alerts_on", language)
        else:
            reply = copy.t("alerts_on_unavailable", language)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    if folded == "retry" or folded == "try again" or folded.startswith("retry "):
        reference = command[5:].strip() if folded.startswith("retry ") else None
        if reference and parse_reference(reference) is None:
            reply = copy.t("retry_usage", language)
        else:
            reply = case_replies._retry_message(
                session,
                settings=settings,
                sender_ref=sender_ref,
                reference=parse_reference(reference),
                language=language,
            )
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    if folded in {"result", "results"} or folded.startswith(("result ", "results ")):
        reference = re.sub(r"^results?\s*", "", command, flags=re.IGNORECASE).strip() or None
        buttons = None
        if reference and parse_reference(reference) is None:
            reply = copy.t("result_usage", language)
        else:
            reply = case_replies._result_message(
                session,
                settings=settings,
                sender_ref=sender_ref,
                reference=parse_reference(reference),
                conversation_id=conversation.id,
                language=language,
            )
            buttons = case_replies._result_buttons(
                session,
                settings=settings,
                sender_ref=sender_ref,
                reference=parse_reference(reference),
                language=language,
            )
            if buttons and len(reply) > copy.INTERACTIVE_BODY_LIMIT:
                buttons = None
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
            buttons=buttons,
        )
        return True
    for word, build in (
        ("sources", case_replies._sources_message),
        ("share", case_replies._share_message),
    ):
        if folded == word or folded.startswith(f"{word} "):
            reference = command[len(word) :].strip() or None
            reply = build(
                session,
                settings=settings,
                sender_ref=sender_ref,
                reference=parse_reference(reference) if reference else None,
                language=language,
            )
            await inbound._send_saved_reply(
                session,
                conversation=conversation,
                event=event,
                send_message=send_message,
                user_text=command,
                reply=reply,
            )
            return True
    if folded in {"new", "new check", "check another"}:
        if pending:
            inbound._clear_conversation_draft(conversation)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=copy.new_check_prompt(language),
        )
        return True
    if folded == "status" or folded.startswith("status "):
        reference = command[6:].strip() or None
        if reference and parse_reference(reference) is None:
            reply = copy.t("status_usage", language)
        else:
            reply = case_replies._status_message(
                session,
                settings=settings,
                sender_ref=sender_ref,
                reference=parse_reference(reference),
                language=language,
            )
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    if (
        folded
        in {
            "history",
            "case history",
            "cases",
            "my checks",
            "my investigations",
            "my cases",
            "list investigations",
        }
        or folded in {"history more", "cases more"}
        or folded.startswith("history ")
    ):
        if folded in {"history more", "cases more"}:
            page = 2
        elif folded in {
            "history",
            "case history",
            "cases",
            "my checks",
            "my investigations",
            "my cases",
            "list investigations",
        }:
            page = 1
        else:
            page_text = command.split(maxsplit=1)[1]
            if page_text.isdigit() and 1 <= int(page_text) <= 100:
                page = int(page_text)
            else:
                page = 0
        reply = (
            copy.t("history_usage", language)
            if page == 0
            else case_replies._case_list_message(
                session, settings=settings, sender_ref=sender_ref, page=page, language=language
            )
        )
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    interactive_submit = event.message_type == "interactive" and folded.startswith("submit")
    if interactive_submit and (
        not pending
        or conversation.state != "AWAITING_CONFIRMATION"
        or drafts._preview_button_code(command, "SUBMIT") != conversation.confirmation_token
    ):
        # A tap on an old or already-used button must never start anything, and it must not
        # cost a model call either.
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=copy.t(
                "stale_submit_pending"
                if pending and conversation.state == "AWAITING_CONFIRMATION"
                else "stale_submit_idle",
                language,
            ),
        )
        return True
    interactive_cancel = event.message_type == "interactive" and folded.startswith("cancel")
    if interactive_cancel:
        code = drafts._preview_button_code(command, "CANCEL")
        if (
            not pending
            or conversation.state != "AWAITING_CONFIRMATION"
            or code != conversation.confirmation_token
        ):
            await inbound._send_saved_reply(
                session,
                conversation=conversation,
                event=event,
                send_message=send_message,
                user_text=command,
                reply=copy.t("stale_cancel", language),
            )
            return True
        inbound._clear_conversation_draft(conversation)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=copy.t("cancelled", language),
        )
        return True
    if folded == "cancel":
        if pending:
            inbound._clear_conversation_draft(conversation)
            reply = copy.t("cancelled", language)
        else:
            reply = copy.t("nothing_to_cancel", language)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=reply,
        )
        return True
    interactive_edit = event.message_type == "interactive" and folded.startswith("edit")
    if interactive_edit and (
        not pending
        or conversation.state != "AWAITING_CONFIRMATION"
        or drafts._preview_button_code(command, "EDIT") != conversation.confirmation_token
    ):
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=copy.t("stale_edit", language),
        )
        return True
    if (
        pending
        and conversation.state == "AWAITING_CONFIRMATION"
        and (folded in {"edit", "edit claim"} or interactive_edit)
    ):
        conversation.state = "NEEDS_CLARIFICATION"
        conversation.proposed_claims = []
        conversation.proposed_queries = []
        conversation.confirmation_token = None
        conversation.preview_version += 1
        conversation.clarification_question = common._EDIT_PROMPT
        conversation.draft_expires_at = now + timedelta(minutes=30)
        await inbound._send_saved_reply(
            session,
            conversation=conversation,
            event=event,
            send_message=send_message,
            user_text=command,
            reply=copy.t("edit_prompt", language),
        )
        return True
    if pending and conversation.state == "AWAITING_CONFIRMATION":
        folded_prefix = folded.split(maxsplit=1)[0] if folded else ""
        typed_code = drafts._typed_confirmation_code(conversation, event, command)
        short = len(folded.split()) <= 3 or drafts._preview_code_in(command) is not None
        if (folded_prefix in {"submit", "confirm"} and short) or typed_code is not None:
            code = drafts._preview_code_in(command) or typed_code
            if code is None:
                reply = copy.t("tap_submit", language)
                await inbound._send_saved_reply(
                    session,
                    conversation=conversation,
                    event=event,
                    send_message=send_message,
                    user_text=command,
                    reply=reply,
                    buttons=copy.preview_buttons(conversation.confirmation_token, language),
                )
                return True
            reply, saved = await drafts._confirm_conversation_draft(
                session,
                conversation=conversation,
                event=event,
                settings=settings,
                user_text=command,
                confirmation_code=code,
            )
            if saved:
                await inbound._deliver(session, event=event, send_message=send_message, reply=reply)
            else:
                await inbound._send_saved_reply(
                    session,
                    conversation=conversation,
                    event=event,
                    send_message=send_message,
                    user_text=command,
                    reply=reply,
                )
            return True

    if (
        pending
        and conversation.state == "NEEDS_CLARIFICATION"
        and (folded.strip(" .!") in common._CHECK_AS_IS)
    ):
        words = drafts._draft_words(conversation.draft_text or "")
        if len(words) >= 5:
            reply, buttons = drafts._prepare_preview(
                session,
                conversation=conversation,
                settings=settings,
                sender_ref=sender_ref,
                claims=[{"text": words, "claim_type": "CHECKABLE_EVENT"}],
                queries=[],
            )
            conversation.preview_version += 1
            conversation.draft_expires_at = now + timedelta(minutes=30)
            await inbound._send_saved_reply(
                session,
                conversation=conversation,
                event=event,
                send_message=send_message,
                user_text=command,
                reply=reply,
                buttons=buttons,
            )
            return True

    return False
