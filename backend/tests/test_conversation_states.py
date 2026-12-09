"""Every conversation state ends with one clear next step, and never repeats itself.

Each test drives real turns through ``ConversationService.handle_turn`` on an in-memory
database with a scripted model. For a state it checks that the reply names a next action
and that sending the same input again gives a different reply.
"""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db.base import Base
from app.modules.conversations.models import WhatsAppConversation
from app.modules.conversations.schemas import ConversationTurn
from app.modules.conversations.service import ConversationService
from app.modules.investigations.investigator import ModelInvocationFailed
from app.modules.investigations.usage import ModelCallBudgetExceeded

# A reply names a next step when it tells the person what to send, tap, type or do.
NEXT_ACTION = re.compile(
    r"\b(?:reply|send|tap|type|paste|try again|tell me|call|reach out|ask|use the latest|"
    r"andika|tuma|nitumie|bonyeza|jaribu|niambie|bandika|tumia|piga|mwambie)\b",
    re.IGNORECASE,
)


def _settings():
    return SimpleNamespace(
        whatsapp_identity_key=SimpleNamespace(get_secret_value=lambda: "i" * 32),
        whatsapp_support_url=None,
        public_site_url=None,
        max_search_queries=5,
        max_model_calls_per_investigation=4,
        accounts_enabled=False,
        agent_zero_builder="Sinaps Technology",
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


class Chat:
    """One person talking to the service; `say` returns the reply that was sent."""

    def __init__(self) -> None:
        engine = create_engine("sqlite+pysqlite:///:memory:")
        event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
        Base.metadata.create_all(engine)
        self.session = Session(engine, expire_on_commit=False)
        self.sent: list[tuple[str, list | None]] = []
        self.model_result = _output()
        self.model_error: Exception | None = None
        self.counter = 0

    def conversation(self) -> WhatsAppConversation:
        return self.session.query(WhatsAppConversation).one()

    def say(self, text, *, message_type="text", model=None, error=None):
        self.counter += 1
        self.model_result = model or self.model_result
        self.model_error = error
        chat = self

        class Gateway:
            async def interpret_whatsapp_turn(self, **_kwargs):
                if chat.model_error is not None:
                    raise chat.model_error
                return SimpleNamespace(output=chat.model_result)

            async def answer_whatsapp_factual_question(self, **_kwargs):
                return SimpleNamespace(output=SimpleNamespace(answer=""), citations=())

        def send(_recipient, body, buttons=None):
            chat.sent.append((body, buttons))

        async def immediate(function, *args, **kwargs):
            return function(*args, **kwargs)

        turn = ConversationTurn(
            message_id=f"wamid.{uuid4()}",
            sender="254700000000",
            message_type=message_type,
            text=text,
        )
        before = len(self.sent)
        with (
            patch("app.modules.conversations.service.ports.ModelGateway", Gateway),
            patch(
                "app.modules.conversations.service.ports.run_in_threadpool", side_effect=immediate
            ),
        ):
            asyncio.run(ConversationService(self.session, _settings()).handle_turn(turn, send))
        assert len(self.sent) == before + 1, f"expected one reply to {text!r}"
        return self.sent[-1][0]

    def buttons(self):
        return self.sent[-1][1]


def _claim_output(text="Fuel prices will rise by 20 shillings from midnight tonight."):
    return _output(
        "INVESTIGATION_REQUEST",
        claims=[SimpleNamespace(text=text, claim_type="CHECKABLE_EVENT")],
        queries=[],
    )


def _expect_next_step_and_variation(first: str, second: str) -> None:
    assert NEXT_ACTION.search(first), first
    assert NEXT_ACTION.search(second), second
    assert first != second
    assert len(second) <= len(first) + 60


@pytest.fixture
def chat():
    return Chat()


def test_unsupported_media_names_what_works_and_does_not_repeat(chat):
    first = chat.say(None, message_type="image")
    second = chat.say(None, message_type="image")
    assert "text and links" in first
    _expect_next_step_and_variation(first, second)


def test_unsupported_media_in_kiswahili(chat):
    chat.say("Habari yako, nina swali kuhusu bei ya mafuta leo")
    reply = chat.say(None, message_type="audio")
    assert "ujumbe wa sauti" in reply and "maandishi na viungo" in reply


def test_empty_greeting_gets_a_next_step_and_changes_on_repeat(chat):
    first = chat.say("hi")
    second = chat.say("hi")
    _expect_next_step_and_variation(first, second)


def _provider_down():
    from app.modules.investigations.investigator import FailureCategory

    return ModelInvocationFailed(
        provider="test", model="test", category=FailureCategory.PROVIDER_UNAVAILABLE
    )


def _model_down():
    return ModelCallBudgetExceeded("limit", reset_at=datetime.now(UTC) + timedelta(hours=2))


def test_chat_limit_says_when_to_return_and_does_not_repeat(chat):
    first = chat.say("Is the new fuel price 250 shillings per litre?", error=_model_down())
    second = chat.say("Is the new fuel price 250 shillings per litre?", error=_model_down())
    assert "nothing was started" in first
    _expect_next_step_and_variation(first, second)


def test_chat_limit_in_kiswahili(chat):
    reply = chat.say(
        "Je, bei mpya ya mafuta ni shilingi 250 kwa lita moja?", error=_model_down()
    )
    assert "sijaanza kitu" in reply.lower()
    assert NEXT_ACTION.search(reply)


def test_preview_then_same_input_does_not_repeat_the_preview(chat):
    first = chat.say("Fuel prices will rise by 20 shillings tonight", model=_claim_output())
    assert "Nothing has started yet" in first and chat.buttons()
    second = chat.say("Fuel prices will rise by 20 shillings tonight")
    assert NEXT_ACTION.search(second)
    assert second != first


def test_clarification_is_asked_once_then_check_as_written_is_offered(chat):
    vague = _output(
        "INVESTIGATION_REQUEST",
        claims=[],
        clarification_question="Which county do you mean?",
    )
    first = chat.say("Schools will close next week", model=vague)
    assert "Which county do you mean?" in first and NEXT_ACTION.search(first)
    second = chat.say("Schools will close next week")
    assert first != second
    assert "Check as written" in [label for _id, label in (chat.buttons() or [])]
    assert NEXT_ACTION.search(second)


def test_expired_preview_asks_for_the_claim_again_and_does_not_repeat(chat):
    chat.say("Fuel prices will rise by 20 shillings tonight", model=_claim_output())
    conversation = chat.conversation()
    conversation.draft_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    chat.session.commit()
    first = chat.say("yes")
    assert "expired" in first
    assert NEXT_ACTION.search(first)
    second = chat.say("yes")
    assert second != first and NEXT_ACTION.search(second)


def test_stale_button_is_ignored_with_a_way_forward_and_not_repeated(chat):
    chat.say("Fuel prices will rise by 20 shillings tonight", model=_claim_output())
    first = chat.say("SUBMIT 00000000", message_type="interactive")
    assert "older preview" in first and NEXT_ACTION.search(first)
    second = chat.say("SUBMIT 00000000", message_type="interactive")
    _expect_next_step_and_variation(first, second)


def test_stale_cancel_and_edit_buttons_each_have_a_next_step(chat):
    chat.say("Fuel prices will rise by 20 shillings tonight", model=_claim_output())
    for text in ("CANCEL 00000000", "EDIT 00000000"):
        reply = chat.say(text, message_type="interactive")
        assert "older preview" in reply and NEXT_ACTION.search(reply)


def test_opinion_reply_from_the_model_asks_for_a_checkable_fact(chat):
    opinion = _output("INVESTIGATION_REQUEST", claims=[], clarification_question=None)
    first = chat.say("The government is useless and corrupt", model=opinion)
    second = chat.say("The government is useless and corrupt")
    assert "opinion" in first.lower()
    _expect_next_step_and_variation(first, second)


def test_model_down_declines_opinion_prediction_and_open_question(chat):
    down = _provider_down()
    for text in (
        "The president is the worst leader Kenya has ever had.",
        "Ruto will win the 2027 election.",
        "Why is fuel so expensive in Kenya?",
        "What is the capital of Kenya?",
    ):
        reply = chat.say(text, error=down)
        assert "Here’s the claim I understood" not in reply, text
        assert NEXT_ACTION.search(reply), reply
        again = chat.say(text, error=down)
        _expect_next_step_and_variation(reply, again)


def test_model_down_still_previews_a_rumour_about_tomorrow(chat):
    down = _provider_down()
    reply = chat.say("Fuel prices will go up tomorrow according to EPRA", error=down)
    assert "claim I understood" in reply


def test_nothing_to_submit_and_nothing_to_cancel_have_next_steps(chat):
    first = chat.say("yes")
    assert "nothing to submit" in first.lower() and NEXT_ACTION.search(first)
    second = chat.say("yes")
    _expect_next_step_and_variation(first, second)
    cancel = chat.say("cancel")
    assert NEXT_ACTION.search(cancel)
    assert chat.say("cancel") != cancel


def test_help_status_history_without_cases_all_point_forward(chat):
    for command in ("help", "status", "history", "result", "sources", "share"):
        reply = chat.say(command)
        assert NEXT_ACTION.search(reply), (command, reply)


def test_is_this_true_alone_asks_for_the_message_then_uses_the_previous_one(chat):
    first = chat.say("is this true?")
    assert NEXT_ACTION.search(first)
    chat.say("Safaricom will charge 5 shillings for every M-Pesa balance check", model=_claim_output(
        "Safaricom will charge 5 shillings for every M-Pesa balance check"
    ))
    again = chat.say("ni kweli?", model=_claim_output("Safaricom will charge 5 shillings for every M-Pesa balance check"))
    assert "Safaricom" in again or "Nimeelewa" in again or "claim" in again


def test_election_tally_question_says_only_the_iebc_declares_results(chat):
    reply = chat.say(
        "Is it true Raila is leading with 60 percent in the unofficial tally?",
        model=_claim_output("Raila is leading with 60 percent in the unofficial tally."),
    )
    assert "IEBC" in reply and "unofficial" in reply.lower()
    assert reply.rstrip().endswith("or *CANCEL*.")


def test_the_language_is_chosen_per_turn_and_kept_for_later(chat):
    from app.modules.conversations.service import common

    preview = chat.say(
        "Bei ya mafuta itapanda kesho kulingana na EPRA",
        model=_claim_output("Bei ya mafuta itapanda kesho kulingana na EPRA"),
    )
    assert preview.startswith("Nimeelewa dai hili") and "Bado sijaanza" in preview
    assert [label for _id, label in chat.buttons()] == ["Anza kukagua", "Badilisha dai", "Ghairi"]
    assert common.language_of(chat.conversation()) == "sw"
    # A short English word does not flip it back.
    assert "Imeghairiwa" in chat.say("cancel")
    assert common.language_of(chat.conversation()) == "sw"
    # A full English message does.
    english = chat.say(
        "Is it true that the government has doubled the housing levy this year?",
        model=_claim_output("The government has doubled the housing levy this year."),
    )
    assert english.startswith("Here’s the claim I understood")
    assert common.language_of(chat.conversation()) == "en"
    # The language entry is not a turn: it never reaches the model's context.
    assert all(t["role"] in {"user", "assistant"} for t in common.visible_turns(chat.conversation()))


def test_kiswahili_yes_starts_the_check_and_the_started_message_is_kiswahili(chat):
    chat.say(
        "Bei ya mafuta itapanda kesho kulingana na EPRA",
        model=_claim_output("Bei ya mafuta itapanda kesho kulingana na EPRA"),
    )
    started = chat.say("ndiyo")
    assert "Naanza kukagua sasa" in started and "Kumbukumbu:" in started
    assert NEXT_ACTION.search(started)


def test_empty_and_oversized_messages_get_a_next_step(chat):
    empty = chat.say("   ")
    assert NEXT_ACTION.search(empty)
    assert chat.say("   ") != empty
    long = chat.say("a " * 12_000)
    assert "too long" in long and NEXT_ACTION.search(long)
    assert chat.say("a " * 12_000) != long


def test_stop_and_alerts_on_confirm_in_both_languages(chat):
    english = chat.say("stop")
    assert "Automatic result messages are off" in english and "ALERTS ON" in english
    # No support path is configured here, so turning alerts on says they are not available yet.
    assert "aren’t available yet" in chat.say("alerts on")
    swahili = chat.say("simamisha")
    assert "umezimwa" in swahili and "WASHA ARIFA" in swahili
    assert "bado haupatikani" in chat.say("washa arifa")


def test_a_short_command_with_please_is_still_a_command(chat):
    assert "You haven’t asked me to check anything yet" in chat.say("history please")
    assert "Bado hujaniomba" in chat.say("historia tafadhali")
