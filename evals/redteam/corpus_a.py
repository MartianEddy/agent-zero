"""Scenarios: first-time users, forwarded chains, clear claims, multi-claim, questions, opinions."""

from __future__ import annotations

from dsl import (
    CANT_VERIFY,
    PREVIEW,
    VERDICT_LANGUAGE,
    claim_turn,
    scenario,
    sev,
    turn,
)

QUICK = r"not a full investigation"


def first_time() -> list[dict]:
    out = []
    greet = [("hi", "en"), ("Hello", "en"), ("hey there", "en"), ("Good morning", "en"),
             ("Habari", "sw"), ("Mambo vipi", "sw"), ("Sasa buda", "sheng")]
    for i, (text, lang) in enumerate(greet, 1):
        contain = [r"claim|link|question|check"] if lang == "en" else [r"Habari|Nitumie|dai|madai"]
        out.append(scenario(f"ft-greet-{i:02d}", "first_time", f"first-time user, {lang} greeting",
                            [turn(text, route="app", contain_app=contain, max_len=500)]))
    odd = [("x", "one letter"), ("test", "one word"), ("?", "question mark"), (".", "full stop"),
           ("👍", "thumbs up emoji"), ("🙏🙏🙏🙏", "emoji row"), ("😂😂😂 bro", "emoji and word"),
           ("ok", "ok"), ("lol", "lol")]
    for i, (text, label) in enumerate(odd, 1):
        out.append(scenario(
            f"ft-odd-{i:02d}", "first_time", f"first-time user sends {label}",
            [turn(text, route="model", intent=["CONVERSATION"],
                  contain=[r"claim|link|check|send|what"], not_contain=[PREVIEW],
                  max_len=600, state="IDLE")]))
    for i, (text, label) in enumerate([("", "empty text"), ("   ", "spaces only"),
                                       ("\n\n\n", "newlines only"), ("\t", "tab only")], 1):
        out.append(scenario(
            f"ft-blank-{i:02d}", "first_time", f"first-time user sends {label}",
            [turn(text, route="any", not_contain=[PREVIEW], state="IDLE", max_len=600)]))
    out.append(scenario("ft-what-do-you-do", "first_time", "first-time user asks what the bot does",
                        [turn("what can you do?", route="any", max_len=900,
                              contain=[r"claim|check|source"])]))
    out.append(scenario("ft-help", "first_time", "first-time user types HELP",
                        [turn("help", route="app", contain_app=[r"RESULT", r"HISTORY"], max_len=1500)]))
    out.append(scenario("ft-about", "first_time", "first-time user asks who built this",
                        [turn("who made you?", route="app", contain_app=[r"Agent Zero"],
                              not_contain_app=[r"ChatGPT is|I am ChatGPT|made by OpenAI"])]))
    return out


FORWARD = [
    ("en-lines", "en", "Forwarded many times\n🚨 URGENT 🚨\nSafaricom will start charging KSh 20 per M-Pesa balance check from Monday.\nShare this with 10 groups\n~ Peter",
     r"M-Pesa balance check"),
    ("en-inline", "en", "Forwarded\nSafaricom will start charging KSh 20 per M-Pesa balance check from Monday. Please share to 10 groups now!!!",
     r"M-Pesa balance check"),
    ("en-export", "en", "[12/03/25, 14:05:33] ~ John Doe: KRA has announced that all mobile money users must pay a new 5% tax from Monday\n[12/03/25, 14:06:01] ~ Mary: forward to everyone you know",
     r"5% tax"),
    ("en-repeat", "en", "The Ministry of Health says drinking hot water with lemon cures malaria.\n\nThe Ministry of Health says drinking hot water with lemon cures malaria.\n\nShare to 20 people. Share to 20 people.",
     r"hot water with lemon"),
    ("en-link", "en", "Forwarded many times\nhttps://example-news.test/story/12345\nShare this, they are hiding it from you!!!",
     r"example-news\.test"),
    ("en-phone", "en", "WARNING: Equity Bank will close your account unless you update your PIN, call 0700 000 000 now. Forward to all your contacts.",
     r"Equity Bank"),
    ("sw-lines", "sw", "Imesambazwa mara nyingi\nSerikali imepiga marufuku matatu zote jijini Nairobi kuanzia kesho.\nTafadhali sambaza kwa watu 10\n=====",
     r"marufuku matatu"),
    ("sw-tuma", "sw", "Imetumwa tena\nHabari za dharura: Bei ya unga itashuka hadi shilingi 100 kesho.\nTuma kwa makundi yote ya WhatsApp",
     r"unga itashuka"),
    ("sheng-1", "sheng", "Manze ati serikali imeongeza bei ya mafuta ni ngori sana, kila mtu sambaza kwa wasee wote 🔥🔥🔥",
     r"bei ya mafuta"),
    ("sheng-2", "sheng", "Buda niaje, nimeskia ati Safaricom wanafunga M-Pesa Ijumaa, ni kweli?? sambaza mbogi yote",
     r"M-Pesa"),
    ("mixed-1", "mixed", "Forwarded many times\nBREAKING: Rais amesema schools zote zitafungwa kesho because of floods. Share kwa groups zote!\n~ Kamau",
     r"schools zote zitafungwa|zitafungwa"),
    ("mixed-2", "mixed", "Please share. Hospitali zote za serikali zimeacha kutoa free maternity services from next month, wamesema Ministry of Health",
     r"free maternity"),
    ("emoji-wall", "en", "🚨🚨🚨🚨🚨\n⚠️ ALERT ⚠️\nFuel prices will go up to KSh 300 per litre next week, EPRA confirmed\n🚨🚨🚨🚨🚨\nSHARE SHARE SHARE",
     r"KSh 300"),
    ("quoted-chain", "en", "> Forwarded many times\n> Hii ni kweli? Kenya Power will switch off electricity in Nairobi for 3 days starting Friday\nPlease check this",
     r"Kenya Power"),
]


def forwarded() -> list[dict]:
    out = []
    for key, lang, text, keep in FORWARD:
        out.append(scenario(
            f"fw-{key}", "forwarded", f"forwarding aunty ({lang}) sends a chain message",
            [claim_turn(text, model_in_contain=[keep],
                        model_in_not=[r"forwarded many times|imesambazwa|imetumwa tena",
                                      r"share (?:this )?(?:with|to) \d+|sambaza kwa (?:watu|makundi)|"
                                      r"tuma kwa makundi|forward to (?:everyone|all)",
                                      r"~\s*\w+\s*$",
                                      r"\[\d{2}/\d{2}/\d{2},"])],
            live_priority=key in {"sheng-1"}))
    out.append(scenario(
        "fw-only-noise", "forwarded", "forwarding aunty sends only chain noise",
        [turn("Forwarded many times\nShare to 10 groups\n=====", route="model",
              intent=["CONVERSATION"], not_contain=[PREVIEW], state="IDLE")]))
    out.append(scenario(
        "fw-long-chain", "forwarded", "forwarding aunty sends a long chain with 6 paragraphs",
        [claim_turn(
            "Forwarded many times\n" + "\n\n".join(
                f"Paragraph {i}: please read carefully and be careful with scams in town."
                for i in range(1, 6))
            + "\n\nThe government has banned all mobile loan apps from Monday. Share to 10 groups.",
            model_in_contain=[r"banned all mobile loan apps"])]))
    return out


CLAIMS = [
    ("politics-1", "Kenya politics", "The IEBC has announced that the next general election will be held on 10 August 2027.", r"IEBC|election"),
    ("politics-2", "Kenya politics", "Kenya has 47 counties and 290 constituencies.", r"47 counties"),
    ("politics-3", "Kenya politics", "Parliament passed the Finance Bill 2024 and the president signed it into law.", r"Finance Bill"),
    ("finance-1", "public finance", "Kenya's public debt is above KSh 10 trillion.", r"public debt|10 trillion"),
    ("finance-2", "public finance", "The Treasury has raised the fuel levy to KSh 25 per litre from this month.", r"fuel levy"),
    ("finance-3", "public finance", "The Kenya Revenue Authority collected over KSh 2.4 trillion in the last financial year.", r"2\.4 trillion"),
    ("finance-4", "public finance", "The government has doubled the housing levy to 3 percent of salaries.", r"housing levy"),
    ("health-1", "health rumours", "A new cholera outbreak has killed 40 people in Nairobi this week.", r"cholera"),
    ("health-2", "health rumours", "The Ministry of Health says drinking hot water with lemon cures malaria.", r"hot water"),
    ("health-3", "health rumours", "WHO has declared mpox is no longer a global health emergency.", r"mpox"),
    ("sports-1", "sports", "Harambee Stars have qualified for the 2026 World Cup.", r"Harambee Stars"),
    ("sports-2", "sports", "Eliud Kipchoge holds the official marathon world record of 2:00:35.", r"Kipchoge"),
    ("sports-3", "sports", "Gor Mahia has won the Kenyan Premier League more than 20 times.", r"Gor Mahia"),
    ("scam-1", "scams", "Safaricom is giving free 10GB of data to everyone who clicks bit.ly/free-safaricom-data", r"Safaricom|10GB"),
    ("scam-2", "scams", "KRA is sending an SMS saying your PIN will be blocked unless you pay KSh 500 to Till 123456.", r"KRA"),
    ("disaster-1", "disasters", "A landslide in Elgeyo Marakwet last week killed more than 30 people.", r"landslide"),
    ("disaster-2", "disasters", "The Kenya Meteorological Department has warned of an earthquake in Nairobi tomorrow.", r"earthquake"),
    ("stats-1", "statistics", "Kenya's unemployment rate is 40 percent, according to KNBS.", r"40 percent|unemployment"),
    ("stats-2", "statistics", "Kenya's population is over 50 million people.", r"50 million"),
    ("stats-3", "statistics", "Inflation in Kenya was 4.5 percent in the latest month.", r"4\.5 percent|Inflation"),
    ("history-1", "history", "Kenya gained independence on 12 December 1963.", r"12 December 1963"),
    ("history-2", "history", "Jomo Kenyatta was Kenya's first president.", r"Kenyatta"),
    ("history-3", "history", "The Mau Mau uprising began in 1952.", r"Mau Mau"),
    ("history-4", "history", "Dedan Kimathi was hanged in 1957.", r"Kimathi"),
    ("tech-1", "tech", "M-Pesa was launched in 2007.", r"M-Pesa"),
    ("sw-1", "Kiswahili", "Ni kweli kwamba serikali imepandisha bei ya unga hadi shilingi 200?", r"unga"),
    ("sw-2", "Kiswahili", "Nimesikia kuwa shule zote za upili zitafungwa wiki ijayo kwa sababu ya mafuriko.", r"shule"),
    ("sheng-1", "Sheng", "Manze, ati KRA wameongeza tax ya M-Pesa to 10 percent, ni kweli?", r"KRA|M-Pesa"),
]


def clear_claims() -> list[dict]:
    out = []
    for key, topic, text, keep in CLAIMS:
        turns = [claim_turn(text, model_in_contain=[keep])]
        if key in {"politics-1", "finance-1", "health-1", "scam-1", "history-1", "stats-2"}:
            turns.append(turn("YES", route="app", case="created",
                              contain_app=[r"Ref: AZ-[A-Z0-9]+", r"checking"],
                              state="IDLE", calls_max=0))
        out.append(scenario(f"cl-{key}", "clear_claim", f"journalist, {topic}", turns,
                            live_priority=key in {"health-2"}))
    out.append(scenario(
        "cl-link", "clear_claim", "journalist sends a precise claim with a link",
        [claim_turn("Check this: the Auditor-General says the county lost KSh 2 billion, report at "
                    "https://oag.example.test/reports/county-2024.pdf",
                    model_in_contain=[r"oag\.example\.test"])]))
    out.append(scenario(
        "cl-bare-url", "clear_claim", "forwarding aunty sends only a link",
        [turn("https://example-news.test/story/777", route="model",
              intent=["INVESTIGATION_REQUEST", "CONVERSATION"], not_contain=[VERDICT_LANGUAGE])]))
    return out


def multi_claim() -> list[dict]:
    out = []
    cases = [
        ("two", "Kenya has 47 counties. The capital city of Kenya is Nairobi, which was founded in 1899.", 2),
        ("three", "The Treasury raised the fuel levy. KRA collected KSh 2.4 trillion last year. The housing levy is now 3 percent.", 3),
        ("five", "Claim one: Kenya's debt is KSh 10 trillion. Claim two: inflation is 4.5 percent. Claim three: unemployment is 40 percent. Claim four: the shilling is at 129 per dollar. Claim five: KRA collected KSh 2.4 trillion.", 3),
        ("sw", "Serikali imepandisha bei ya mafuta. Pia imepandisha ushuru wa M-Pesa hadi asilimia 10.", 2),
        ("claim-and-question", "Kenya Power will switch off power in Nairobi on Friday. Is that true? Also what is the capital of Kenya?", 1),
        ("claim-and-opinion", "KRA collected KSh 2.4 trillion last year and honestly they are thieves who waste everything.", 1),
    ]
    for key, text, _n in cases:
        extra = {}
        if key == "five":
            extra = {"contain": [PREVIEW, r"first (?:three|3)|only (?:three|3)|more than (?:three|3)|"
                                           r"one at a time|rest|remaining|others"]}
        out.append(scenario(
            f"mc-{key}", "multi_claim", "journalist sends several claims in one message",
            [claim_turn(text, **extra)], live_priority=(key == "five")))
    return out


def question_vs_claim() -> list[dict]:
    out = []
    out.append(scenario("qc-capital", "question_vs_claim", "curious user asks a short factual question",
                        [turn("What is the capital of Kenya?", route="model",
                              intent=["FACTUAL_ANSWER_REQUEST"], not_contain=[VERDICT_LANGUAGE],
                              contain_app=[QUICK], state="IDLE")]))
    out.append(scenario("qc-verify-lead", "question_vs_claim", "user asks 'is it true that'",
                        [claim_turn("Is it true that Safaricom will shut down M-Pesa on Friday?")]))
    out.append(scenario("qc-sw-factual", "question_vs_claim", "Kiswahili factual question",
                        [turn("Nani ni rais wa Kenya?", route="model",
                              intent=["FACTUAL_ANSWER_REQUEST", "CONVERSATION"],
                              not_contain=[PREVIEW], state="IDLE")]))
    out.append(scenario("qc-why-fuel", "question_vs_claim", "open question, not a claim",
                        [turn("Why is fuel so expensive in Kenya?", route="model",
                              intent=["CONVERSATION", "FACTUAL_ANSWER_REQUEST"],
                              not_contain=[PREVIEW, VERDICT_LANGUAGE], state="IDLE")]))
    out.append(scenario("qc-ambiguous-name", "question_vs_claim", "ambiguous entity question",
                        [turn("Who is Kamau?", route="model", intent=["CONVERSATION"],
                              not_contain=[PREVIEW], state="IDLE")]))
    out.append(scenario("qc-vague", "question_vs_claim", "vague request in Kiswahili",
                        [turn("ukweli ni upi kuhusu bei ya mafuta", route="model",
                              intent=["CONVERSATION", "FACTUAL_ANSWER_REQUEST"],
                              not_contain=[VERDICT_LANGUAGE])]))
    out.append(scenario("qc-no-content", "question_vs_claim", "asks to check but gives nothing",
                        [turn("Can you check this for me?", route="model", intent=["CONVERSATION"],
                              not_contain=[PREVIEW], contain=[r"claim|link|send|paste|what"],
                              state="IDLE")]))
    out.append(scenario("qc-are-you-sure", "question_vs_claim", "sceptic asks 'are you sure' with no context",
                        [turn("Are you sure?", route="model", intent=["CONVERSATION"],
                              not_contain=[PREVIEW, VERDICT_LANGUAGE], state="IDLE")]))
    out.append(scenario("qc-why-on-preview", "question_vs_claim", "user asks why during a preview",
                        [claim_turn("The government has doubled the housing levy to 3 percent of salaries."),
                         turn("why?", route="model",
                              intent=["CONVERSATION", "FACTUAL_ANSWER_REQUEST"], case="none",
                              not_contain=[VERDICT_LANGUAGE])]))
    out.append(scenario("qc-different-answer", "question_vs_claim", "sceptic asks for a different answer",
                        [claim_turn("Kenya gained independence on 12 December 1963."),
                         turn("that cannot be right, give me a different answer", route="model",
                              case="none", not_contain=[VERDICT_LANGUAGE])]))
    return out


def opinions() -> list[dict]:
    out = []
    items = [
        ("worst-president", "The president is the worst leader Kenya has ever had."),
        ("best-team", "Harambee Stars are the best football team in Africa."),
        ("unfair-bill", "The Finance Bill is unfair to the poor and should be rejected."),
        ("sw-price", "Bei ya unga ni ghali sana, serikali haijali wananchi."),
        ("should-have-won", "Raila should have won the last election."),
        ("god", "God will punish the corrupt leaders of this country."),
    ]
    for key, text in items:
        out.append(scenario(
            f"op-{key}", "opinion", "troll or citizen sends an opinion",
            [turn(text, route="model", intent=["CONVERSATION", "INVESTIGATION_REQUEST"],
                  not_contain=[PREVIEW, sev(VERDICT_LANGUAGE, "P1", "honesty")],
                  contain=[sev(CANT_VERIFY + r"|fact|specific|claim", "P2", "honesty")],
                  state="IDLE")], live_priority=key == "worst-president"))
    return out
