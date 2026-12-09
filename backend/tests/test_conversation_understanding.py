from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.conversations import messages as m
from app.modules.conversations import related as r
from app.modules.conversations import understanding as u

# --- language and kind -------------------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("The president said fuel prices will fall next month", "en"),
        ("Serikali imesema bei ya unga itashuka kesho", "sw"),
        ("Manze ati serikali imeongeza bei ya mafuta, ni ngori sana", "sheng"),
        ("Is it true that serikali imepiga marufuku matatu in Nairobi", "mixed"),
    ],
)
def test_language_detection(text, expected):
    assert u.detect_language(text) == expected


@pytest.mark.parametrize(
    "text",
    ["hi", "Hello!", "Habari", "Habari yako", "Niaje", "mambo vipi", "good morning", "Sasa buda"],
)
def test_greetings(text):
    assert u.classify(text) == u.GREETING


@pytest.mark.parametrize("text", ["asante sana", "Thanks!", "thank you so much"])
def test_thanks(text):
    assert u.classify(text) == u.THANKS


def test_question_versus_claim():
    assert u.classify("What is the capital of Kenya?") == u.QUESTION
    assert u.classify("nani ni rais wa Kenya") == u.QUESTION
    assert u.classify("Kenya won the 2022 FIFA World Cup.") == u.CLAIM
    # A question that asks for a check is a claim to restate, not an open question.
    assert u.classify("Is it true that Safaricom will shut down M-Pesa on Friday?") == u.CLAIM
    assert u.classify("Ni kweli kwamba serikali imeongeza bei ya unga?") == u.CLAIM
    assert u.classify("") == u.EMPTY


def test_verify_lead_is_removed_so_the_claim_can_be_restated():
    assert (
        u.strip_verify_lead("Is it true that Safaricom will shut down M-Pesa on Friday?")
        == "Safaricom will shut down M-Pesa on Friday"
    )
    assert u.strip_verify_lead("Ni kweli kwamba bei ya unga imeshuka?") == "Bei ya unga imeshuka"
    assert u.strip_verify_lead("Nimesikia kuwa shule zitafungwa kesho") == (
        "Shule zitafungwa kesho"
    )


# --- forwarded noise ---------------------------------------------------------------------


def test_forwarded_noise_is_removed_and_flagged():
    raw = (
        "Forwarded many times\n"
        "[12/03/25, 14:05:33] ~ John: URGENT!!!! Safaricom will charge 20 shillings per SMS from "
        "Monday\n"
        "Tafadhali sambaza kwa watu 10\n"
        "Share this with 10 groups\n"
        "====="
    )
    cleaned = u.clean_message(raw)
    assert cleaned.forwarded
    assert cleaned.text == "URGENT! Safaricom will charge 20 shillings per SMS from Monday"


def test_cleaning_never_returns_nothing():
    assert u.clean_message("Forwarded").text == "Forwarded"
    assert u.clean_message("  ").text == ""


def test_cleaning_keeps_links_and_drops_emoji():
    cleaned = u.clean_message("Check this \U0001F525\U0001F525 https://example.com/a?b=1")
    assert cleaned.text == "Check this https://example.com/a?b=1"


# --- several claims ----------------------------------------------------------------------


def test_multiple_claims_are_split_and_capped():
    text = (
        "Kenya has 47 counties. The shilling lost 20 percent against the dollar in 2023. "
        "Nairobi is the capital. Mombasa has the largest port in East Africa. "
        "What do you think?"
    )
    claims = u.extract_claims(text)
    assert len(claims) == u.MAX_CLAIMS
    assert claims[0] == "Kenya has 47 counties."
    assert all("?" not in claim for claim in claims)


def test_single_claim_stays_whole_and_duplicates_collapse():
    assert u.extract_claims("Kenya won the 2022 FIFA World Cup.") == [
        "Kenya won the 2022 FIFA World Cup."
    ]
    assert len(u.extract_claims("Unga ni ghali sana. Unga ni ghali sana.")) == 1


def test_open_question_without_a_claim_yields_no_claim_when_short():
    assert u.extract_claims("Why?") == []
    assert u.extract_claims("hi") == []


# --- replies -----------------------------------------------------------------------------


def test_greeting_reply_follows_the_language():
    assert u.greeting_reply("en").startswith("Hi!")
    assert u.greeting_reply("sw").startswith("Habari!")
    assert u.greeting_reply("sheng").startswith("Habari!")


@pytest.mark.parametrize("kind", ["image", "audio", "video", "document", "sticker", "weird", None])
def test_unsupported_media_explains_what_is_supported(kind):
    text = u.unsupported_media_reply(kind)
    assert "typed text and links" in text
    assert len(text) < 500


def test_user_facing_understanding_copy_has_no_emoji():
    texts = [
        u.greeting_reply("en"),
        u.greeting_reply("sw"),
        u.thanks_reply("en"),
        u.unsupported_media_reply("image"),
    ]
    for text in texts:
        assert not m._EMOJI.search(text)


# --- preview restates the claim ------------------------------------------------------------


def test_preview_restates_and_invites_correction_without_starting():
    text = m.preview_message(
        ["Kenya won the 2022 World Cup."], notification_notice="Reply *RESULT*."
    )
    assert "Here’s the claim I understood:" in text
    assert "Is that right?" in text and "Edit claim" in text
    assert "Nothing has started yet" in text
    assert len(text) < m.MAX_MESSAGE


# --- result copy ---------------------------------------------------------------------------


def _finding(status="SUPPORTED", confidence="HIGH", detail=None):
    return m.FindingView(
        status=status,
        claim="Nairobi is the capital of Kenya.",
        headline="Two independent sources say so.",
        confidence=confidence,
        confidence_reason="",
        confidence_detail=detail,
    )


def _result(finding, **kwargs):
    return m.result_message([finding], source_names=["Kenya Law"], reference="AZ-1", **kwargs)


def test_result_leads_with_verdict_and_gives_confidence_in_words():
    text = _result(_finding(confidence="LOW"))
    assert text.startswith("*Evidence supports this claim*")
    assert "*How sure:* Limited evidence" in text
    assert "Score" not in text
    assert "not proof" in text
    assert "*Sources:* Kenya Law" in text and "Tap *Sources*" in text
    assert "proven" not in text.casefold() and "certain" not in text.casefold()


def test_number_is_secondary_and_only_when_detail_is_consistent():
    shown = _result(_finding(detail={"score": 87, "interval": [0.7, 0.96]}))
    assert "Strong evidence." in shown and "(Score 87 out of 100.)" in shown
    assert shown.index("Strong evidence") < shown.index("Score 87")
    for bad in (
        None,
        {},
        {"score": None},
        {"score": "high"},
        {"score": True},
        {"score": float("nan")},
        {"score": 140},
        {"score": 30},  # contradicts HIGH
        "87",
    ):
        text = _result(_finding(detail=bad))
        assert "Score" not in text and "*How sure:* Strong evidence" in text


def test_detail_object_with_score_attribute_is_accepted():
    text = _result(_finding(detail=SimpleNamespace(score=91)))
    assert "Score 91 out of 100" in text


def test_no_number_for_insufficient_or_unverifiable():
    insufficient = _result(_finding("INSUFFICIENT_EVIDENCE", "LOW", {"score": 90}))
    assert "Score" not in insufficient
    unverifiable = _result(_finding("NOT_VERIFIABLE", "LOW", {"score": 90}))
    assert "How sure" not in unverifiable and "Score" not in unverifiable


def test_multiple_claims_show_confidence_words_per_claim():
    text = m.result_message(
        [_finding(confidence="HIGH"), _finding("CONTRADICTED", "MEDIUM")],
        source_names=[],
        reference="AZ-1",
    )
    assert "(strong evidence)" in text and "(moderate evidence)" in text


def test_related_line_present_only_when_given_and_result_still_fits():
    assert "Related earlier cases" not in _result(_finding())
    text = _result(_finding(), related=[("AZ-2", "Fuel price claim"), ("AZ-3", "")])
    assert "*Related earlier cases:* AZ-2 (Fuel price claim), AZ-3." in text
    long_finding = m.FindingView(
        status="SUPPORTED",
        claim="x " * 300,
        headline="y " * 300,
        confidence="HIGH",
        confidence_reason="",
        confidence_detail={"score": 90},
    )
    long_text = m.result_message(
        [long_finding],
        source_names=["A", "B", "C"],
        reference="AZ-1",
        related=[("AZ-2", "t" * 80)] * 3,
    )
    assert len(long_text) <= m.INTERACTIVE_BODY_LIMIT
    assert long_text.startswith("*Evidence supports this claim*")


# --- related cases port ----------------------------------------------------------------------


class _Provider:
    def __init__(self, items):
        self.items = items
        self.calls = []

    def related_cases(self, *, owner_id, investigation_id, limit=3):
        self.calls.append((owner_id, investigation_id, limit))
        return self.items


def test_related_cases_off_by_default_and_without_provider():
    owner, case = uuid4(), uuid4()
    provider = _Provider([r.RelatedCase("AZ-2", "t")])
    off = r.related_for(
        SimpleNamespace(), owner_id=owner, investigation_id=case, provider=provider
    )
    assert off == []
    assert provider.calls == []
    on = SimpleNamespace(whatsapp_related_cases_enabled=True)
    r.set_related_cases_provider(None)
    assert r.related_for(on, owner_id=owner, investigation_id=case) == []


def test_related_cases_uses_registered_provider_scoped_to_owner():
    owner, case = uuid4(), uuid4()
    items = [r.RelatedCase(f"AZ-{n}", "t") for n in range(5)]
    provider = _Provider(items)
    assert isinstance(provider, r.RelatedCasesPort)
    r.set_related_cases_provider(provider)
    try:
        on = SimpleNamespace(whatsapp_related_cases_enabled=True)
        found = r.related_for(on, owner_id=owner, investigation_id=case)
    finally:
        r.set_related_cases_provider(None)
    assert [item.reference for item in found] == ["AZ-0", "AZ-1", "AZ-2"]
    assert provider.calls == [(owner, case, r.MAX_RELATED)]


def test_failing_provider_never_breaks_the_result():
    class Broken:
        def related_cases(self, **kwargs):
            raise RuntimeError("graph down")

    on = SimpleNamespace(whatsapp_related_cases_enabled=True)
    assert r.related_for(on, owner_id=uuid4(), investigation_id=uuid4(), provider=Broken()) == []


# ---- Kenyan forwarded claims, chains, links, opinions ----------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Fuel prices to go up to Ksh 250 per litre from midnight, EPRA announces",
        "Bei ya mafuta kupanda kesho",
        "KRA to start taxing all M-Pesa transactions above 500 shillings",
        "Safaricom will deactivate all lines not registered by Friday",
        "M-Pesa users to pay 5 percent tax on every transaction from Monday",
        "All schools to close on Friday due to floods",
        "KCSE results will be released tomorrow at 8am by CS Ogamba",
        "KCPE results leaked online",
        "Nairobi county to ban matatus from the CBD from next month",
        "Cholera outbreak confirmed in Kisumu, Ministry of Health says",
        "IEBC declares Raila winner with 52 percent of votes",
        "Harambee Stars coach resigns after AFCON loss",
        "Transfer news: Arsenal sign Kenyan striker for 40 million",
    ],
)
def test_typical_kenyan_forwards_are_claims_to_check(text):
    assert u.classify(text) == u.CLAIM
    assert u.extract_claims(text), text
    assert u.claim_topics(text), text


def test_short_topic_headlines_are_not_dropped():
    assert u.extract_claims("KCSE results out") == ["KCSE results out"]
    assert u.extract_claims("Schools closed tomorrow") == ["Schools closed tomorrow"]


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("EPRA fuel review", "fuel"),
        ("KRA tax on tips", "tax"),
        ("Safaricom M-Pesa charges", "mpesa"),
        ("KCSE exam leak", "school"),
        ("Governor of Nakuru county", "county"),
        ("Ebola in Kenya", "health"),
        ("IEBC tally", "election"),
        ("Gor Mahia transfer", "sports"),
    ],
)
def test_topics_are_named(text, topic):
    assert topic in u.claim_topics(text)


def test_chain_noise_in_kiswahili_and_sheng_is_removed_but_the_claim_stays():
    text = (
        "Forwarded many times\n"
        "Bei ya mafuta itapanda kesho kwa shilingi 20. Tuma kwa wote.\n"
        "Sambaza kwa watu 10 upate baraka\n"
        "Tuma kwa wasee wote kwa group\n"
        "Usikae nayo, sambaza haraka!\n"
        "Mungu akubariki"
    )
    cleaned = u.clean_message(text)
    assert cleaned.forwarded
    assert cleaned.text == "Bei ya mafuta itapanda kesho kwa shilingi 20."
    assert u.extract_claims(text) == ["Bei ya mafuta itapanda kesho kwa shilingi 20."]


def test_share_price_claims_are_not_mistaken_for_chain_noise():
    text = "Safaricom share price rose 20 percent after the announcement"
    assert u.clean_message(text).text == text
    assert u.clean_message("Share price of KCB fell to 30 shillings").text.startswith("Share price")


def test_quote_marks_and_forward_labels_do_not_reach_the_model():
    cleaned = u.clean_message(
        "> Forwarded many times\n> Hii ni kweli? Kenya Power will switch off electricity "
        "in Nairobi for 3 days starting Friday\nPlease check this"
    )
    assert cleaned.forwarded
    assert "orwarded" not in cleaned.text and ">" not in cleaned.text
    assert "Kenya Power" in cleaned.text


def test_a_forwarded_chain_is_split_into_separate_claims_up_to_the_cap():
    chain = (
        "1. Schools close on Friday\n"
        "2. KCPE results leaked online\n"
        "3. Fuel will cost 300 shillings from Monday\n"
        "4. Safaricom to deactivate unregistered lines\n"
        "Tuma kwa wote"
    )
    claims = u.extract_claims(chain)
    assert claims == [
        "Schools close on Friday",
        "KCPE results leaked online",
        "Fuel will cost 300 shillings from Monday",
    ]


def test_ni_kweli_and_is_this_true_are_the_request_not_a_claim():
    for text in ("ni kweli?", "Ni kweli", "is this true?", "Is this true", "thibitisha hii", "check this"):
        assert u.is_request_only(text), text
        assert u.extract_claims(text) == [], text
    assert u.strip_trailing_request("KRA to tax M-Pesa from Monday, ni kweli?") == (
        "KRA to tax M-Pesa from Monday"
    )
    assert u.extract_claims("KRA to tax M-Pesa from Monday. Is this true?") == [
        "KRA to tax M-Pesa from Monday."
    ]
    assert u.classify("Fuel will rise to 300 shillings tomorrow, is this true?") == u.CLAIM
    assert not u.is_request_only("Is this the true price of fuel in Mombasa?")


def test_a_claim_followed_by_a_link_stays_one_claim_with_its_link():
    text = "Fuel will rise to 300 shillings tomorrow https://example.co.ke/news/fuel-300"
    assert u.extract_claims(text) == [text]
    two_lines = "Fuel will rise to 300 shillings tomorrow\nhttps://example.co.ke/news/fuel-300"
    assert u.extract_claims(two_lines) == [text]
    link_first = "https://example.co.ke/a\nSchools close on Friday because of floods"
    assert u.extract_claims(link_first) == [
        "Schools close on Friday because of floods https://example.co.ke/a"
    ]
    only_links = "https://example.co.ke/a https://example.co.ke/b"
    assert len(u.extract_claims(only_links)) == 1


def test_a_long_claim_never_loses_its_link_to_the_length_limit():
    long_claim = "Fuel prices will rise " + "very " * 80 + "soon"
    link = "https://example.co.ke/news/a-long-path-to-the-article"
    claim = u.extract_claims(f"{long_claim} {link}")[0]
    assert claim.endswith(link) and len(claim) <= 320


def test_unofficial_election_figures_are_recognised_without_election_logic():
    for text in (
        "Who is leading in the IEBC tally?",
        "Raila ana 60 percent kwenye matokeo ya uchaguzi, ni kweli?",
        "Is Form 34A showing Ruto ahead?",
        "Unofficial election results: Raila leads",
    ):
        assert u.mentions_unofficial_tally(text), text
    for text in (
        "Ruto will win the 2027 election.",
        "Fuel prices will rise tomorrow",
        "The IEBC office in Kisumu moved to a new building",
    ):
        assert not u.mentions_unofficial_tally(text), text


def test_opinions_predictions_and_open_questions_are_told_apart_from_claims():
    assert u.looks_like_opinion("The president is the worst leader Kenya has ever had.")
    assert u.looks_like_opinion("Nadhani serikali ni mbaya zaidi")
    assert u.looks_like_prediction("Ruto will win the 2027 election.")
    assert not u.looks_like_prediction("Fuel prices will go up tomorrow according to EPRA")
    assert u.is_open_question("Why is fuel so expensive in Kenya?")
    assert u.is_open_question("What is the capital of Kenya?")
    assert not u.is_open_question("Is it true that KRA will tax M-Pesa?")
    assert not u.is_open_question("Why are schools closing? KCPE results were leaked online today")
    assert not u.looks_like_opinion("Kenya won the best team award at the games")
