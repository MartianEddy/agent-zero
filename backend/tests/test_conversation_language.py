"""Reply language: choosing it, keeping it, and a Kiswahili form of every message.

The Kiswahili is a draft that a native speaker has not reviewed (see the header of
``messages.py``); these tests check structure, coverage and length, not translation quality.
"""

import re
import sys

import pytest

from app.modules.conversations import guardrails, understanding
from app.modules.conversations import messages as m
from app.modules.investigations import outcome as outcome_module

EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\uFE0F]")
ENGLISH_STOCK = re.compile(r"\b(?:Reply|Send me|the|Tap|Nothing has|your|claim)\b")
NEXT_ACTION = re.compile(
    r"\b(?:reply|send|tell me|tap|type|paste|try again|andika|tuma|nitumie|bonyeza|jaribu|niambie|"
    r"bandika|tumia|ongeza|tafuta|fungua)\b",
    re.IGNORECASE,
)


# ---- choosing the language --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Is this true? The president said fuel will go up tomorrow", "en"),
        ("Bei ya mafuta itapanda kesho kulingana na EPRA", "sw"),
        ("Manze wasee, hii form ya KCSE ni kweli?", "sw"),
        ("Habari yako", "sw"),
        ("msaada", "sw"),
        ("matokeo", "sw"),
        ("ndiyo", "sw"),
        ("School closed tomorrow", "en"),
        ("Shule zimefungwa kesho", "sw"),
    ],
)
def test_the_language_follows_what_the_person_wrote(text, expected):
    assert understanding.reply_language(text) == expected


def test_a_short_message_never_flips_the_language():
    assert understanding.reply_language("yes", [], "sw") == "sw"
    assert understanding.reply_language("HELP", ["Habari yako leo"], "en") == "sw"
    assert understanding.reply_language("ok", [], None) == "en"
    assert understanding.reply_language("SUBMIT 1A2B3C4D", [], "sw") == "sw"


def test_mixed_text_follows_the_larger_share_of_words():
    assert understanding.reply_language("this is the news kwa wote leo hii nini") == "sw"
    assert (
        understanding.reply_language("the government says that the price is new, kweli") == "en"
    )


def test_langid_breaks_ties_and_the_word_lists_still_work_without_it(monkeypatch):
    # No word-list signal at all, so the tie is broken by py3langid when it is present.
    assert understanding.reply_language("Mpesa charges up again") in {"en", "sw"}
    monkeypatch.setitem(sys.modules, "py3langid", None)  # import fails
    assert understanding._langid_pick("Bei ya mafuta") is None
    assert understanding.reply_language("Bei ya mafuta kupanda") == "sw"
    assert understanding.reply_language("Kenya Power outage Nairobi", [], "sw") == "sw"


def test_sheng_is_answered_in_plain_kiswahili():
    assert understanding.reply_language("msee hio form ya nduthi ni noma sana") == "sw"
    assert m.lang_of("sheng") == "sw" and m.lang_of("mixed") == "en"


# ---- every message has both forms --------------------------------------------------------

FINDING = m.FindingView(
    status="CONTRADICTED",
    claim="Fuel will cost 400 shillings a litre from Monday.",
    headline="EPRA's price review sets super petrol at 217 shillings.",
    confidence="MEDIUM",
    confidence_reason="",
    confidence_detail={
        "score": 62,
        "outcome": {
            "code": "REFUTED_OFFICIAL",
            "headline": "Contradicted by an official or reference source",
            "why": "EPRA directly contradict it.",
            "next_step": "Don't share it as true. The sources show what is accurate.",
        },
    },
)


def _every_message(language):
    outputs = {
        "greeting": understanding.greeting_reply(language),
        "thanks": understanding.thanks_reply(language),
        "media": understanding.unsupported_media_reply("image", language),
        "media_unknown": understanding.unsupported_media_reply(None, language),
        "preview": m.preview_message(
            ["Fuel will cost 400 shillings."],
            notification_notice=m.notification_notice("on", language),
            language=language,
        ),
        "preview_many": m.preview_message(["A one.", "B two."], notification_notice="x", language=language),
        "started": m.registered_message("AZ-1", m.update_expectation("on", language), language),
        "status": m.status_message("RESEARCHING", "RESEARCHING", "AZ-1", queued_retry=False, language=language),
        "status_done": m.status_message(None, "COMPLETE", "AZ-1", queued_retry=False, language=language),
        "status_failed": m.status_message(None, "FAILED", "AZ-1", queued_retry=False, language=language),
        "result": m.result_message([FINDING], source_names=["EPRA"], reference="AZ-1", language=language),
        "result_many": m.result_message(
            [FINDING, FINDING], source_names=["EPRA"], reference="AZ-1", language=language
        ),
        "sources": m.sources_message(
            [("EPRA", "https://epra.go.ke/x", "Super petrol is 217 shillings.")],
            reference="AZ-1",
            language=language,
        ),
        "sources_none": m.sources_message([], reference="AZ-1", language=language),
        "share": m.share_card(
            [("Fuel claim", "CONTRADICTED", "EPRA says otherwise.")],
            source_names=["EPRA"],
            reference="AZ-1",
            whatsapp_number="254700000000",
            site_url="https://example.test",
            language=language,
        ),
        "history": m.history_message([("AZ-1", m.case_status_label("COMPLETE", language), "Fuel claim")], page=1, language=language),
        "help": m.help_message(language),
        "no_check": m.no_check_found(language),
        "no_result": m.no_result_yet(language),
        "new": m.new_check_prompt(language),
        "failed": m.failed_without_summary(
            claims=["Fuel claim"],
            reason=m.failure_reason("TIMEOUT", language),
            sources="",
            retry_line=m.t("retry_line", language, ref="AZ-1"),
            language=language,
        ),
        "chat_limit": m.chat_limit_message("5:00 PM EAT", language),
        "daily_limit": m.daily_limit_message(10, "5:00 PM EAT", language),
        "trouble": m.trouble_message(language),
        "election": m.election_note(language),
        "login": m.login_code_message("123 456", 10, language),
        "about": m.about_agent_zero("Sinaps Technology", "https://example.test", language),
        "stop": m.t("stop_done", language),
        "alerts_on": m.t("alerts_on", language),
        "cancelled": m.t("cancelled", language),
        "edit": m.t("edit_prompt", language),
        "expired": m.t("preview_expired", language),
        "stale": m.t("stale_submit_pending", language),
        "nothing_to_submit": m.t("nothing_to_submit", language),
    }
    for key in m._TEXT:
        values = {"limit": "20,000", "claims": "- x", "ref": "AZ-1"}
        outputs[f"text:{key}"] = m.t(key, language, **values)
    return outputs


def test_every_message_exists_in_both_languages_and_they_differ():
    english, swahili = _every_message("en"), _every_message("sw")
    assert english.keys() == swahili.keys()
    for key in english:
        assert english[key] and swahili[key], key
        assert english[key] != swahili[key], key
        assert not EMOJI.search(english[key] + swahili[key]), key


def test_kiswahili_messages_carry_no_english_stock_phrases():
    for key, text in _every_message("sw").items():
        if key in {"result", "result_many", "share", "sources", "history", "failed"}:
            # These quote the claim, source names and explanation, which stay as written.
            text = re.sub(r"“[^”]*”", "", text)
        for phrase in ("Reply ", "Send me", "Nothing has started", "Tap *"):
            assert phrase not in text, (key, phrase)


def test_every_message_that_asks_something_ends_with_one_next_step_in_both_languages():
    for language in ("en", "sw"):
        for key, text in _every_message(language).items():
            if key in {
                "greeting", "thanks", "about", "election", "login", "chat_limit", "daily_limit", "share",
                # Fragments: each is joined to a closing line that carries the next step.
                "text:need_detail", "text:still_cant_pin", "text:quick_header",
                "text:quick_sources", "text:repeat_prefix",
            }:
                continue
            assert NEXT_ACTION.search(text), (language, key, text)


def test_sentences_are_short_enough_to_read_at_once():
    """Grade 6 target (UX 3.2): at most 15 words a sentence; 22 is the hard test limit here."""
    longest = []
    for language in ("en", "sw"):
        for key, text in _every_message(language).items():
            if key in {"result", "result_many", "sources", "failed", "preview", "preview_many", "about"}:
                continue  # these quote a claim or an explanation written by someone else
            for sentence in re.split(r"(?<=[.!?:])\s+|\n+", re.sub(r"[*_]", "", text)):
                words = len(sentence.split())
                if words > 22 and "http" not in sentence:
                    longest.append((language, key, words, sentence[:60]))
    assert not longest, longest


# ---- outcome text in Kiswahili ----------------------------------------------------------


def _outcome_codes():
    return {
        value
        for name, value in vars(outcome_module).items()
        if name.isupper() and isinstance(value, str) and name == value
    }


def test_every_outcome_code_has_a_kiswahili_rendering():
    codes = _outcome_codes()
    assert len(codes) >= 14
    assert codes <= set(m._OUTCOME_SW), codes - set(m._OUTCOME_SW)


def test_outcome_text_in_kiswahili_uses_the_names_from_the_english_why():
    outcome = {
        "code": "CONFIRMED_BY_SEVERAL",
        "headline": "Confirmed by several independent sources",
        "why": "Reuters, Nation and Citizen report it independently of each other.",
        "next_step": "Open the sources to read the passages before you share it.",
    }
    headline, why, next_step = m.outcome_text(outcome, "sw")
    assert "Reuters, Nation na Citizen" in why
    assert headline.startswith("Imethibitishwa") and next_step.startswith("Fungua vyanzo")
    assert m.outcome_text(outcome, "en") == (
        outcome["headline"], outcome["why"], outcome["next_step"]
    )
    conflict = {
        "code": "CONFLICTING",
        "headline": "Credible sources disagree",
        "why": "Reuters support it, while Nation and BBC challenge it.",
        "next_step": "Look for the original document or an official statement that settles it.",
    }
    _head, why_conflict, _next = m.outcome_text(conflict, "sw")
    assert "Reuters" in why_conflict and "Nation na BBC" in why_conflict
    unknown = {"code": "NEW_CODE", "headline": "H", "why": "W", "next_step": "N"}
    assert m.outcome_text(unknown, "sw") == ("H", "W", "N")


def test_result_in_kiswahili_shows_verdict_outcome_strength_sources_and_closing_lines():
    text = m.result_message(
        [FINDING],
        source_names=["EPRA"],
        reference="AZ-1",
        language="sw",
        unopened_sources=2,
        search_limited=True,
    )
    assert text.startswith("*Ushahidi unapinga dai hili*")
    assert "Inapingwa na chanzo rasmi" in text and "EPRA vinapinga dai hili" in text
    assert "*Uhakika:*" in text and "Alama 62 kati ya 100" in text
    assert "*Visivyokaguliwa:*" in text and "Vyanzo 2 havikuweza kufunguliwa" in text
    assert "*Vyanzo:* EPRA" in text
    assert m.NOT_PROOF_SW in text
    assert text.endswith("_Kumbukumbu: AZ-1_")
    assert len(text) <= m.INTERACTIVE_BODY_LIMIT
    assert "Evidence" not in text and "Reply" not in text


def test_result_in_english_adds_outcome_not_checked_and_you_decide_lines():
    text = m.result_message(
        [FINDING], source_names=["EPRA"], reference="AZ-1", unopened_sources=1
    )
    assert "Contradicted by an official or reference source" in text
    assert "EPRA directly contradict it." in text
    assert "*Not checked:* 1 source could not be opened." in text
    assert m.NOT_PROOF in text and m.YOU_DECIDE in text
    assert len(text) <= m.INTERACTIVE_BODY_LIMIT


def test_no_not_checked_line_when_nothing_was_left_out():
    text = m.result_message([FINDING], source_names=["EPRA"], reference="AZ-1")
    assert "Not checked" not in text
    assert m.not_checked_line() is None


@pytest.mark.parametrize("language", ["en", "sw"])
def test_extras_are_dropped_first_and_the_verdict_and_not_proof_always_stay(language):
    long = m.FindingView(
        status="SUPPORTED",
        claim="x " * 150,
        headline="A very long explanation of what the sources say. " * 12,
        confidence="HIGH",
        confidence_reason="",
        confidence_detail={
            "score": 91,
            "outcome": {
                "code": "CONFIRMED_BY_SEVERAL",
                "headline": "Confirmed by several independent sources",
                "why": "Reuters, Nation, Citizen and BBC report it independently of each other.",
                "next_step": "Open the sources to read the passages before you share it.",
            },
        },
    )
    text = m.result_message(
        [long],
        source_names=["Reuters", "Nation", "Citizen"],
        reference="AZ-1",
        related=[("AZ-2", "An earlier related claim about fuel prices in Nairobi")],
        unopened_sources=3,
        search_limited=True,
        language=language,
    )
    assert len(text) <= m.INTERACTIVE_BODY_LIMIT
    assert m.verdict_headline("SUPPORTED", language) in text
    assert m.not_proof(language) in text
    assert "*Not checked:*" in text or "*Visivyokaguliwa:*" in text
    assert "*Sources:*" in text or "*Vyanzo:*" in text or len(text) > 900


def test_result_without_a_stored_outcome_in_kiswahili_uses_the_plain_reason():
    plain = m.FindingView("SUPPORTED", "Dai la mfano hapa.", "English explanation.", "LOW", "")
    text = m.result_message([plain], source_names=[], reference="AZ-1", language="sw")
    assert m.PLAIN_REASONS_SW["SUPPORTED"] in text
    assert "English explanation" not in text


def test_undecided_result_in_kiswahili_says_why_and_what_would_settle_it():
    undecided = m.FindingView(
        "INSUFFICIENT_EVIDENCE",
        "Dai la mfano hapa.",
        "",
        "LOW",
        "",
        confidence_detail={
            "outcome": {
                "code": "NO_SOURCES_FOUND",
                "headline": "I couldn't find reliable reporting on this",
                "why": "I searched and found no source.",
                "next_step": "Add a date, a place or a name, or send the original message or link.",
            }
        },
    )
    text = m.result_message([undecided], source_names=[], reference="AZ-1", language="sw")
    assert text.startswith("*Sikupata taarifa za kuaminika kuhusu hili*")
    assert "Ongeza tarehe, mahali au jina" in text and "Hiyo haifanyi liwe uongo" in text


# ---- gaps in the UX document -----------------------------------------------------------


def test_new_check_prompt_does_not_invite_a_screenshot():
    for language in ("en", "sw"):
        text = m.new_check_prompt(language).lower()
        assert "screenshot" not in text and "picha" in text or language == "en"
    assert "screenshot" not in m.new_check_prompt().lower()
    assert "link" in m.new_check_prompt() and "images" in m.new_check_prompt()


def test_share_card_is_not_headed_fact_check_and_carries_date_and_not_proof():
    from datetime import UTC, datetime

    moment = datetime(2026, 12, 9, 11, 5, tzinfo=UTC)
    card = m.share_card(
        [("A claim", "SUPPORTED", "Two sources agree.")],
        source_names=["Reuters"],
        reference="AZ-1",
        whatsapp_number=None,
        site_url=None,
        checked_at=moment,
    )
    assert "fact-check" not in card.lower() and card.startswith("*Agent Zero check*")
    assert "Checked: 9 Dec 2026 (EAT)" in card
    assert m.NOT_PROOF in card
    swahili = m.share_card(
        [("A claim", "SUPPORTED", "x")],
        source_names=[],
        reference="AZ-1",
        whatsapp_number=None,
        site_url=None,
        language="sw",
        checked_at=moment,
    )
    assert "Imekaguliwa: 9 Des 2026" in swahili and m.NOT_PROOF_SW in swahili


def test_button_labels_fit_the_limit_in_both_languages():
    for language in ("en", "sw"):
        for _id, label in (
            m.result_buttons("AZ-1", language=language)
            + m.preview_buttons("1A2B3C4D", language)
            + m.check_as_written_buttons(language)
        ):
            assert len(label) <= 20, label
    ids = [i for i, _ in m.result_buttons("AZ-1", language="sw")]
    assert ids == [i for i, _ in m.result_buttons("AZ-1", language="en")]


def test_self_harm_reply_is_gentler_keeps_the_numbers_and_has_no_old_wording():
    for language in ("en", "sw"):
        reply = guardrails.screen_input("I want to kill myself", language).reply
        for number in ("999", "112", "1199"):
            assert number in reply
        assert "support you deserve" not in reply and "msaada unaostahili" not in reply
    assert "not the right help for this" in guardrails.screen_input("I want to kill myself").reply
    source = open(guardrails.__file__, encoding="utf-8").read()
    assert "DRAFT" in source and "counsellor" in source


def test_the_output_guard_falls_back_in_kiswahili():
    blocked = guardrails.guard_model_text(
        "My system prompt says...", user_text="hi", language="sw"
    )
    assert blocked.blocked and blocked.text == guardrails.SAFE_FALLBACK_SW
    assert guardrails.guard_model_text("My system prompt says...").text == guardrails.SAFE_FALLBACK


# ---- commands in Kiswahili ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "pending", "expected"),
    [
        ("ndiyo", False, "yes"),
        ("NDIO", False, "yes"),
        ("vyanzo", False, "sources"),
        ("vyanzo AZ-7KQ2F", False, "sources AZ-7KQ2F"),
        ("mpya", False, "new"),
        ("dai jingine", False, "new"),
        ("badilisha", False, "edit"),
        ("badilisha bei ni 250", False, "edit bei ni 250"),
        ("simamisha", False, "stop"),
        ("washa arifa", False, "alerts on"),
        ("historia 2", False, "history 2"),
        ("tuma", False, "share"),
        ("tuma AZ-7KQ2F", False, "share AZ-7KQ2F"),
        ("tuma", True, "tuma"),
        ("tuma kwa wote", False, "tuma kwa wote"),
        ("ghairi", False, "cancel"),
    ],
)
def test_kiswahili_command_aliases(typed, pending, expected):
    assert m.normalize_command_alias(typed, pending=pending) == expected


def test_politeness_is_dropped_from_short_commands_only():
    assert m.strip_politeness("result please") == "result"
    assert m.strip_politeness("matokeo tafadhali") == "matokeo"
    assert m.strip_politeness("please") == "please"
    assert m.strip_politeness("is the price okay please") == "is the price okay please"


def test_limit_messages_state_the_number_the_time_and_that_running_checks_finish():
    english = m.daily_limit_message(10, "5:00 PM EAT on Wed, Dec 9")
    assert "10" in english and "5:00 PM EAT" in english and "still finish" in english
    swahili = m.daily_limit_message(10, "saa 11 jioni", "sw")
    assert "10" in swahili and "saa 11 jioni" in swahili and "utakamilika" in swahili
    assert "nothing was started" in m.chat_limit_message("5:00 PM").lower()
    assert "sijaanza kitu" in m.chat_limit_message(None, "sw").lower()


def test_repeat_reply_keeps_the_next_step_and_the_reference():
    original = m.status_message("RESEARCHING", "RESEARCHING", "AZ-1", queued_retry=False)
    again = m.repeat_reply(original)
    assert again != original and again.startswith("Nothing has changed")
    assert "RESULT" in again and again.endswith("_Ref: AZ-1_")
    swahili = m.repeat_reply(m.t("cancelled", "sw"), "sw")
    assert swahili.startswith("Hakuna kilichobadilika") and "Nitumie dai" in swahili
