# Agent Zero v2: Human-Centred Design

Owner: UX and human-centred design. Written 2026-12-09. Status: DRAFT for review.

Labels used throughout: **EXISTS** (in the repo today, with a file reference), **PROPOSED** (a design decision not yet built or approved), **GAP** (the code differs from this design). Nothing here is validated user research. The personas are working hypotheses built from the product brief and `docs/product/agent-zero-v2-vision-and-plan.md`; section 8 says how to test them.

## 0. Design principles

| # | Principle | What it means in practice |
|---|---|---|
| 1 | Trust is the product | Every result says what was checked, what was found, how strong the evidence is, what could not be checked, and that a person decides. |
| 2 | A score is never proof | The number describes how much solid evidence agrees. It never appears without the verdict label, the interval or a plain-words line, and the "not proof" statement. `docs/architecture/algorithms/CONTRACT.md` rule 7 keeps the number consistent with the label. |
| 3 | Say "not enough evidence", not "false" | Absence of evidence is its own outcome (`INSUFFICIENT_EVIDENCE`). Technical failure is never a verdict (requirements, item 7). |
| 4 | Confirm before work | The product restates the claim and waits for a yes before any search (`preview_message`, `messages.py`). |
| 5 | WhatsApp first, web second | Anything a user needs to act on must fit in one WhatsApp message of at most 1,024 characters with three buttons. The web adds depth, not new meaning. |
| 6 | Small, cheap, shared phones | Budgets in section 6 are release criteria, not goals. |
| 7 | No decoration that can be mistaken for evidence | No emojis in product copy. Web status glyphs (check, cross, circle, question mark, dash in `presentation.mjs`) are always paired with a text label. |
| 8 | Safety replies are deterministic | Crisis, emergency, dose and similar replies never wait for a model (`guardrails.py`). |

## 1. Personas and jobs-to-be-done

All five are PROPOSED hypotheses. Names are placeholders.

### 1.1 Persona summary

| | P1 Wanjiru, the worried forwarder | P2 Baba Otieno, the low-literacy forwarder | P3 Amina, the time-pressed fact-checker | P4 Kevin, the newsroom desk editor | P5 Dr. Mwangi, the institution analyst |
|---|---|---|---|---|---|
| Who | 34, shop owner in Nakuru. Family and church WhatsApp groups. Reads English and Kiswahili, writes mixed. | 58, boda-boda owner in Kisumu. Reads slowly in Kiswahili, prefers voice notes, writes short phrases. Phone is shared with his daughter. | 29, fact-checker at a Nairobi outlet. Three claims an hour in an election week. Uses laptop and phone. | 41, desk editor at a regional paper. Assigns work to four reporters. Signs off on publication. | 47, monitoring lead at a media regulator. Looks for patterns across many claims, not single cases. |
| Device and network | Android, 2 GB RAM, prepaid bundles, 3G in the evening | Android entry phone, 1 GB RAM, data off unless needed, WhatsApp on a free bundle | Laptop on fibre, phone on 4G | Office desktop, projector in the morning meeting | Desktop, strict office network |
| Language | English, Kiswahili, Sheng with friends | Kiswahili, some Dholuo. Types little | English, Kiswahili | English | English |
| Context of use | A scary message arrives in a group. She wants to know before she forwards it. | A neighbour read him a message about a loan app. He wants to know "is this true". | A claim is already viral. She needs sources she can open and a record she can cite. | He needs to know what is being checked, by whom, and whether it is safe to publish. | She needs trends and an audit trail, and she must defend any figure she quotes. |
| Main fear | Spreading something false; looking foolish in the group | Being cheated; not understanding and being too shy to ask | Citing a wrong source; a tool that sounds sure when it should not | Publishing a wrong verdict; a tool that hides gaps | A tool that cannot be audited; political accusations of bias |
| What would make them leave | A long lecture; a reply in a language she did not use | Long text, jargon, a link he cannot open, a request to sign up | Slow results, a verdict with no sources, a score with no explanation | Work scattered across chats; no record of who decided | No export, no audit trail, no way to see what was not checked |

### 1.2 Jobs-to-be-done

| Persona | When... | I want to... | So that... | Must not happen | Success signal |
|---|---|---|---|---|---|
| P1 | a worrying message reaches my family group | send it once and get a short answer I can trust in my language | I can tell the group, or stay quiet, with a reason | I get a verdict with no reason, or a long reply I do not finish | Reads the verdict and forwards the share card or decides not to forward |
| P2 | someone tells me about a message that frightens me | speak or type a few words and hear back in simple Kiswahili | I do not lose money or trust | I am asked to log in, to read a link, or to type a long reply | Understands the verdict line without help in a test; completes one check in under 3 minutes |
| P3 | a claim is spreading and I have minutes | see sources, quotes, strength and gaps on one screen, and open each source | I can write my own verdict and cite what I checked | The tool presents its verdict as the final word, or hides a provider failure | Opens at least one source and records her own decision in the review step |
| P4 | my team is working on five claims | see who owns each case, its state, and what is unreviewed | nothing is published unreviewed, and I can show who decided | A case changes without a record of who changed it | Every published case has a named reviewer and time |
| P5 | I review misinformation in a period | see clusters, repeated claims and trusted-source lists, and export with method notes | I can report patterns with their limits | A cluster is shown without the reason it was linked | Exports include method, date, and what was not covered |

### 1.3 The low-literacy forwarder: design consequences

| Observation (hypothesis) | Design rule |
|---|---|
| Reads slowly, short sentences only | Verdict in the first line, at most 12 words. At most 5 short lines before any link. |
| May send voice notes | Today voice is unsupported (`unsupported_media_reply`). PROPOSED: reply to a voice note with one sentence asking for a typed phrase, with one example, and a button "Send by typing". A transcription feature is a separate decision (section 7, deepfake and privacy). |
| Shares the phone | No sign-in needed to check. The share card names no one. Case history is per WhatsApp number, so tell users that "your checks are on this number" (PROPOSED line in the greeting). |
| Prefers buttons to typing | Every state with a next step offers at most three buttons, labels up to 20 characters (Meta limit, `RESULT_BUTTON_LABELS`). |
| Shy to say "I do not understand" | A permanent button "Say it simpler" on the result (PROPOSED). It replies with the same verdict in one sentence of 8 words or fewer. |
| Data cost | Text only. No images in replies. No link in the first message of a result. |

### 1.4 The time-pressed fact-checker: design consequences

| Observation (hypothesis) | Design rule |
|---|---|
| Needs the answer in the first screen | Verdict, strength, sources count and gaps all above the fold on a 360 by 640 viewport and on the 1366 by 768 laptop. |
| Distrusts opaque scores | Score, interval, drivers and the not-checked list shown together. Drivers in plain words (`CONTRACT.md` rule 8). |
| Works in bursts | The review step has a keyboard path and saves as she types. Export is one action. |
| Needs to cite | Each source: name, retrieval time, quote, link. Export keeps all four. |
| Hates losing work | Long jobs continue if the tab is closed; the case list shows state on return (section 5). |

## 2. End-to-end journeys

Notation: H = emotional high, L = emotional low (expected feeling, a hypothesis to test). Failure paths are drawn with dashed arrows. Existing behaviour is in `backend/app/modules/conversations/` (EXISTS); items marked PROPOSED are not built.

### 2.1 WhatsApp, first time (P1, P2)

```mermaid
flowchart TD
  A["Message arrives in a group. Worry (L)"] --> B["Forward or paste to Agent Zero"]
  B --> C{"Input type"}
  C -->|"typed text or link"| D["Screen input: guardrails"]
  C -->|"image, voice, video, file"| U["Unsupported media reply: say what is not read, ask for typed claim"]
  U -.->|"user retypes"| D
  U -.->|"user gives up"| X1["Drop-off (L)"]
  D -->|"crisis, emergency, dose, private person, abuse, off-topic"| S["Deterministic care or refusal reply"]
  S -->|"after a care reply"| E1["Conversation ends calmly; claim path stays open"]
  D -->|"a claim"| G["Greeting only if first contact, then restate and confirm"]
  G --> H{"User reply"}
  H -->|"Yes"| P["Processing message with expected wait. Relief at being heard (H)"]
  H -->|"Edit"| G
  H -->|"Cancel or silence"| X2["Nothing started; draft expires"]
  P --> Q{"Pipeline outcome"}
  Q -->|"evidence found"| R["Result: verdict, strength, sources, not-proof line, 3 buttons (H)"]
  Q -->|"nothing reliable found"| N["No-evidence result: say it is not a verdict of false (L, then understood)"]
  Q -.->|"tool failure or timeout"| F["Error: no verdict, reason, retry button (L)"]
  F -.->|"Retry"| P
  R --> SH["Share card forwarded to the group (H)"]
  R --> SO["Sources: links and quotes"]
  R --> NW["Check another"]
```

| Step | Feeling | Risk | Design response |
|---|---|---|---|
| Message arrives | Anxious, rushed | Forwards without checking | Short intro on the WhatsApp page and in the greeting: "send it here first" |
| First reply (greeting plus restate) | Curious, slightly wary of a bot | Too much text before the point | Greeting at most 2 sentences, then the claim restated. Do not send the full help text on first contact |
| Confirm | In control (H) | Wrong restatement accepted | Edit is one tap; nothing starts until yes |
| Wait | Impatient | Silence feels like failure | Processing message states "a few minutes" and that a message will arrive (`registered_message`). EXISTS |
| Result | Relief or alarm (H or L) | Over-reading the verdict | Verdict first, then why, then strength, then "not proof". Never a bare label |
| Error | Frustrated (L) | Blames self | Say it is on our side, say no verdict exists, offer retry without retyping (`status_message` queued_retry). EXISTS |
| Share | Proud to inform the group (H) | Share card read as an official ruling | Share card carries "what public sources say now" wording and a reference (`share_card`). EXISTS |

### 2.2 WhatsApp, returning (P1, P3 on mobile)

```mermaid
flowchart TD
  A["User returns with a new claim, or types RESULT, HISTORY, STATUS"] --> B{"Intent"}
  B -->|"command"| C["Run command; Kiswahili alias accepted (MATOKEO, HALI, HISTORIA)"]
  B -->|"new claim"| D["Recognise a repeat of an earlier claim?"]
  D -->|"yes"| E["Answer from earlier work, say its age, offer re-check (PROPOSED wording)"]
  D -->|"no"| F["Restate and confirm"]
  F --> G["Processing then result"]
  G --> H["Related earlier cases line (EXISTS, flag-gated)"]
  C --> I["History page: reference, state, snippet (H: it remembers)"]
  I --> J["Open one with RESULT ref"]
  E -.->|"result is old"| K["Show age plainly, offer check again (L if stale)"]
  G -.->|"limit reached"| L1["Rate limit message with when to return (L)"]
```

| Moment | High or low | Note |
|---|---|---|
| "It remembered my last check" | H | Related-cases line and HISTORY. Owner-scoped only, never other users |
| Answer from earlier work | H if fast, L if stale | Always state the age ("checked 9 days ago"). PROPOSED |
| Rate limit | L | Say how long to wait, never say "try later" alone |
| Command typed in Kiswahili | H | `COMMAND_ALIASES` accepts MSAADA, HALI, MATOKEO, JIBU, HISTORIA, GHAIRI, "jaribu tena". EXISTS. GAP: SOURCES, SHARE, NEW, STOP have no Kiswahili aliases |

### 2.3 Web check (P1 on laptop, P3, P4)

```mermaid
flowchart TD
  A["Open /investigate"] --> B["Paste text or link, or attach image or video"]
  B --> C["Submit"]
  C --> D{"Input valid?"}
  D -.->|"empty, too long, unsupported file"| E["Inline error next to the field, text kept (L)"]
  E -.-> B
  D -->|"yes"| F["Proposed claims shown; edit, split or confirm"]
  F --> G["Progress card: understand, search, compare, write"]
  G --> H{"Outcome"}
  H -->|"done"| I["Case view: verdict, strength, sources, not checked, review step (H)"]
  H -.->|"stopped early or failed"| J["Partial result with banner: no conclusion; retry"]
  H -.->|"user leaves"| K["Job continues; My cases shows state on return"]
  I --> L["Sign in to keep and share the case (OTP)"]
  L -.->|"code fails or too many codes"| M["Plain error, wait time, alternative: request a code on WhatsApp"]
```

| Step | Feeling | Design rule |
|---|---|---|
| Landing | Unsure what to type | One input, one example claim, no account wall |
| Confirm claims | In control | Same restate-and-confirm as WhatsApp, so the mental model carries across channels |
| Progress | Impatient (L) | Four named steps, elapsed time, and "you can leave this page" |
| Result | Satisfied or alarmed (H or L) | Section 4 layout |
| Sign-in | Annoyed (L) | Asked only after the result, when there is something to save (PROPOSED check against current `/login` flow) |

### 2.4 Journalist review and export (P3)

```mermaid
flowchart TD
  A["Open case from My cases or alert"] --> B["Read verdict, strength, interval, drivers"]
  B --> C["Open sources; read quotes; compare independent groups"]
  C --> D["Read: what was not checked, provider gaps"]
  D --> E{"Agree with the draft?"}
  E -->|"yes"| F["Record own decision with note (PROPOSED review step)"]
  E -->|"no"| G["Override or reject finding with reason; recorded with who and when"]
  F --> H["Export: brief with sources, method, gaps, reviewer"]
  G --> H
  H --> I["Cite or publish under own name (H)"]
  C -.->|"source link dead"| J["Show saved quote and retrieval time; flag as unreachable now"]
  D -.->|"provider failed"| K["Gap banner; offer re-run of that lane"]
  H -.->|"export fails"| L["Retry; keep review text locally (L)"]
```

Emotional curve: confidence rises at "sources open and match the quote" and falls at "provider gap" or "link dead". The design response to the fall is to show the gap early, not hide it, because a discovered gap later destroys trust more than a disclosed one.

### 2.5 Newsroom collaboration (P4, P3)

```mermaid
flowchart TD
  A["Editor creates or joins a newsroom space"] --> B["Cases appear in shared list: owner, state, last change"]
  B --> C["Editor assigns a case to a reporter (PROPOSED)"]
  C --> D["Reporter investigates and reviews"]
  D --> E["Editor sees 'ready for sign-off'"]
  E --> F{"Editor decision"}
  F -->|"approve"| G["Marked reviewed with name and time; export unlocked (H)"]
  F -->|"send back"| H["Comment on a finding; reporter notified"]
  H --> D
  B --> I["Case graph: related cases and shared sources inside the newsroom"]
  I -.->|"link looks wrong"| J["Reject the link; pair never re-suggested (EXISTS in graph module)"]
  B -.->|"two people edit"| K["Last-writer warning with the other person's name (PROPOSED)"]
  A -.->|"member leaves"| L["Cases stay; owner reassigned by admin (L)"]
```

| Boundary | Rule |
|---|---|
| Graph scope | Owner or newsroom only, never across accounts (`CONTRACT.md`, privacy rule). Say so on the graph screen |
| Roles | PROPOSED: viewer, reporter, editor, admin. Only editor and admin sign off |
| Notifications | Email or WhatsApp opt-in; `STOP` turns off automatic result messages (EXISTS) |

## 3. Conversation design

Sources: `messages.py`, `understanding.py`, `guardrails.py` (all EXISTS). Language selection today: `detect_language` returns en, sw, sheng or mixed; the guardrail replies and the greeting and thanks replies use Kiswahili for sw and sheng, English otherwise (mixed falls back to English). Every other reply in `messages.py` is English only (GAP, see 3.5).

### 3.1 Voice and tone

| Attribute | Rule | Sounds like | Does not sound like |
|---|---|---|---|
| Plain | Everyday words, one idea per sentence | "I could not find reliable sources on this." | "No corroborating evidence was identified." |
| Calm | No alarm words, no exclamation marks except one greeting | "This is not confirmed." | "WARNING: FAKE NEWS" |
| Honest about limits | Say what was not checked, every time | "I could not open one source." | Silence about the gap |
| Not sure when not sure | Prefer "evidence supports" and "evidence challenges" over true and false | "Evidence challenges this claim." | "This is false." |
| Respectful | The person is trying to do the right thing | "Thanks for checking before you forward." | "You should not share unverified things." |
| Non-judging about the sender | Never blame the person who forwarded or the person quoted | "The message says..." | "Whoever wrote this is lying." |
| A person decides | Close results with the human-decides line | "A person should decide what to do with this." | "Do not share this." |
| No emojis | None, in any language, any channel. `clip()` strips emoji from quoted text (EXISTS) | | Any pictograph |
| First person | "I" for the assistant in chat. "Agent Zero" in share cards and exports | | Mixing "I" and "our team" in one reply (GAP, see 3.5) |

### 3.2 Reading level and length budgets

| Rule | English | Kiswahili |
|---|---|---|
| Target reading level | About grade 6 (Flesch-Kincaid at or below 6.5) | Sentences of at most 15 words; common words; one idea per sentence. No readability formula: check by reading aloud and by the comprehension test in section 8 |
| Sentence length | At most 15 words, average 10 | At most 15 words |
| Words to avoid | corroborate, provenance, adjudicate, heuristic, pipeline, ledger, confidence interval (on WhatsApp) | Do not coin new terms; use "ushahidi" for evidence, "vyanzo" for sources, "dai" for claim |
| Numbers | Digits, with a word for the meaning: "Score 72 out of 100, moderate" | Same |
| Bold | WhatsApp `*bold*` only for the verdict line and field labels | Same |

| Message | Budget (characters, including Ref footer) | Why |
|---|---|---|
| Greeting | 300 | Read in one glance on a small screen |
| Restate and confirm | 500 | Claim up to 300 characters is quoted (`clip(text, 300)`), plus the question |
| Clarify | 250 | One question, two options |
| Processing | 220 | Reassure, do not explain |
| Result with buttons | 1,024 | Meta interactive body limit (`INTERACTIVE_BODY_LIMIT`). EXISTS: extras are dropped in the order related line, tap hint, sources, never the verdict |
| Result verdict-and-reason block (first screen without scrolling) | 420 | About 8 lines on a 360 px wide phone |
| Sources message | 1,800 target, 3,900 hard (`MAX_MESSAGE`) | Three to five sources with a quote of at most 220 characters each (EXISTS) |
| Share card | 900 target, 3,900 hard | Forwarded in groups; must stand alone |
| No-evidence | 600 | |
| Out-of-scope refusal | 250 | |
| Safety care response | 450 | Short enough to read in distress; EXISTS replies are 330 to 480 characters, see 3.4 |
| Unsupported media | 320 | |
| Error | 400 | |
| Rate limit | 280 | |
| Buttons | At most 3 per message, labels at most 20 characters | Meta limit; EXISTS |

### 3.3 Templates by message type

Placeholders in braces. Each template carries a status: EXISTS (copy matches code today), EXISTS-EN (English exists, Kiswahili is PROPOSED), or PROPOSED. Kiswahili text is a draft that must be reviewed by a native Kiswahili speaker and, for the safety and verdict messages, by a second reviewer who works with ordinary Kenyans (test 2 in section 8).

#### Verdict labels (shared by all result messages)

| Verdict | English (EXISTS, `VERDICT_HEADLINES`, `presentation.mjs`) | Kiswahili (PROPOSED) |
|---|---|---|
| SUPPORTED | Evidence supports this claim | Ushahidi unaunga dai hili |
| CONTRADICTED | Evidence challenges this claim | Ushahidi unapinga dai hili |
| PARTLY_TRUE | Some parts or meanings are supported | Sehemu ya dai inaungwa mkono |
| INSUFFICIENT_EVIDENCE | Not enough evidence yet | Ushahidi haujatosha bado |
| NOT_VERIFIABLE | Not verifiable as a factual claim | Dai hili haliwezi kukaguliwa kama ukweli |

| Evidence strength | English (EXISTS, `HOW_SURE`) | Kiswahili (PROPOSED) |
|---|---|---|
| HIGH | Strong evidence. Several independent sources point the same way. | Ushahidi mkubwa. Vyanzo kadhaa huru vinaelekeza upande mmoja. |
| MEDIUM | Moderate evidence. Reliable sources point the same way, but only one or two address this directly. | Ushahidi wa wastani. Vyanzo vya kuaminika vinaelekeza upande mmoja, lakini kimoja au viwili tu vinazungumzia dai hili moja kwa moja. |
| LOW | Limited evidence. Little reliable material addresses this directly. | Ushahidi mdogo. Kuna taarifa chache za kuaminika zinazozungumzia dai hili moja kwa moja. |

#### 1. Greeting

| | |
|---|---|
| English (EXISTS, `greeting_reply`) | Hi! I check claims against public sources. Send me a claim, a link, or a question you want checked, and I'll show you what I'll check before I start. Reply *HELP* for the shortcuts. |
| Kiswahili (EXISTS) | Habari! Mimi ni Agent Zero. Ninakagua madai kwa kutumia vyanzo vya umma. Nitumie dai, kiungo au swali, nami nitakuonyesha nitakachokagua kabla ya kuanza. Andika *MSAADA* kuona amri. |
| PROPOSED addition (both) | One line on privacy for shared phones: "Your checks are saved on this number." / "Ukaguzi wako unahifadhiwa kwenye namba hii." Keep within 300 characters by dropping the shortcuts line on first contact. |
| Do | Say what it does in one sentence; promise to confirm before starting. |
| Do not | Send the full help text first (EXISTS `help_message` is about 700 characters); claim to be a person; use "AI-powered". |

#### 2. Restate and confirm

| | |
|---|---|
| English (EXISTS, `preview_message`) | Here's the claim I understood:<br><br>• {claim}<br><br>Is that right? If not, tap *Edit claim* and tell me what to change.<br>I'll search public sources and tell you plainly what I find, including what I couldn't confirm.<br>{notification_notice}<br><br>*Nothing has started yet.* Tap a button below, or reply *YES* to start, *EDIT* to change it, or *CANCEL*. |
| Kiswahili (PROPOSED) | Nimeelewa dai hili:<br><br>• {dai}<br><br>Je, ni sahihi? Kama sivyo, bonyeza *Badilisha* kisha uniambie nini cha kubadilisha.<br>Nitatafuta vyanzo vya umma na kukuambia wazi nilichopata, pamoja na nisichoweza kuthibitisha.<br>{notification_notice}<br><br>*Bado sijaanza.* Bonyeza kitufe, au andika *NDIYO* kuanza, *BADILISHA* kubadilisha, au *GHAIRI*. |
| Do | Quote the claim in the user's own words, cut at a word boundary; keep "nothing has started yet". |
| Do not | Rewrite the claim into something stronger or more specific than the user said; start work before a yes. |
| Note | The English text is 4 lines of explanation; trim "I'll search ... couldn't confirm" for returning users (PROPOSED) to save about 140 characters. Kiswahili reply words NDIYO, BADILISHA need to be accepted as commands (GAP: `COMMAND_ALIASES` has only GHAIRI). |

#### 3. Clarify

| | |
|---|---|
| English (PROPOSED; the code asks clarification through model output, no fixed template) | I want to check the right thing. Do you mean:<br>1. {option A}<br>2. {option B}<br>Reply 1 or 2, or type the claim again. |
| Kiswahili (PROPOSED) | Nataka kukagua jambo sahihi. Unamaanisha:<br>1. {chaguo A}<br>2. {chaguo B}<br>Jibu 1 au 2, au andika dai tena. |
| Do | Ask one question, give at most two options, accept a one-character reply. |
| Do not | Ask more than one question; ask for personal details; ask "can you clarify?" with no options. |

#### 4. Processing

| | |
|---|---|
| English (EXISTS, `registered_message`) | *Got it. I'm checking this now.*<br><br>It usually takes a few minutes.<br>{update_expectation}<br><br>_Ref: {reference}_ |
| Kiswahili (PROPOSED) | *Sawa. Naanza kukagua sasa.*<br><br>Kwa kawaida huchukua dakika chache.<br>{update_expectation}<br><br>_Kumbukumbu: {reference}_ |
| Status line (EXISTS, `PROGRESS_LABELS`) | Waiting in line; Getting started; Reading your claim; Searching for sources; Comparing what the sources say; Writing up the result |
| Status line Kiswahili (PROPOSED) | Inasubiri zamu; Inaanza; Inasoma dai lako; Inatafuta vyanzo; Inalinganisha vyanzo vinavyosema; Inaandika matokeo |
| Do | Give an honest time range; say a message will arrive. |
| Do not | Show a fake percentage bar; say "almost done" without a measured stage; send a message per stage (cost and noise). |

#### 5. Result with verdict and evidence strength

| | |
|---|---|
| English (EXISTS, `result_message`, structure; PROPOSED lines marked) | *{verdict label}*<br>"{claim}"<br>{one-sentence reason}<br><br>*How sure:* {strength sentence} (Score {n} out of 100.)<br>**PROPOSED** *Not checked:* {gap line, omitted when none}<br>*Sources:* {A}, {B}, {C}<br><br>_This shows what public sources say now. It is not proof either way._<br>**PROPOSED** _A person decides what to do with it._<br>Tap *Sources* for the links and quotes, or *Share* to forward it.<br><br>_Ref: {reference}_ |
| Kiswahili (PROPOSED) | *{kichwa cha matokeo}*<br>"{dai}"<br>{sababu kwa sentensi moja}<br><br>*Uhakika:* {sentensi ya nguvu ya ushahidi} (Alama {n} kati ya 100.)<br>*Visivyokaguliwa:* {mstari wa mapengo}<br>*Vyanzo:* {A}, {B}, {C}<br><br>_Hii inaonyesha vyanzo vya umma vinasema nini sasa. Si uthibitisho kwa upande wowote. Binadamu anaamua la kufanya._<br>Bonyeza *Vyanzo* kuona viungo na nukuu, au *Tuma* kusambaza.<br><br>_Kumbukumbu: {reference}_ |
| Buttons (EXISTS) | Sources, Share, Check another (20-character limit). Kiswahili PROPOSED: Vyanzo, Tuma, Dai jingine |
| Multi-claim (EXISTS) | "{n} claims checked", then per claim: number, verdict, strength in words, quote, headline. Number shown only for a single finding |
| Do | Verdict first; reason in one sentence; strength in words, number only when it agrees with the word (`confidence_number` drops a score that contradicts the label, EXISTS); always the not-proof line; always say what was not checked. |
| Do not | Write "true", "false", "fake", "verified" as the verdict (`_FAKE_VERDICT` guard blocks these in model text, EXISTS); show a percentage as the chance the claim is true; show a score for NOT_VERIFIABLE (EXISTS); recommend "do not forward" as an instruction. |
| Interval | The 80% interval from `CONTRACT.md` is not shown on WhatsApp (GAP, intentional for length). PROPOSED: when the interval is wider than 40 points, add "The range is wide, so treat this as early." (SW: "Kiwango ni kipana, kwa hiyo chukulia kama hatua ya awali.") |

#### 6. No-evidence result

| | |
|---|---|
| English (PROPOSED wording; builds on `PLAIN_REASONS` for INSUFFICIENT_EVIDENCE, EXISTS) | *Not enough evidence yet*<br>"{claim}"<br>I could not find reliable sources that address this directly. That does not mean it is true or false.<br><br>*What I tried:* {n} searches, {m} pages read.<br>*What would help:* a link to the original post, or the date and place.<br><br>_This shows what public sources say now. A person decides what to do with it._ |
| Kiswahili (PROPOSED) | *Ushahidi haujatosha bado*<br>"{dai}"<br>Sikupata vyanzo vya kuaminika vinavyozungumzia dai hili moja kwa moja. Hiyo haimaanishi ni kweli wala si kweli.<br><br>*Nilichojaribu:* utafutaji {n}, kurasa {m} zilizosomwa.<br>*Kinachoweza kusaidia:* kiungo cha chapisho la asili, au tarehe na mahali.<br><br>_Hii inaonyesha vyanzo vya umma vinasema nini sasa. Binadamu anaamua la kufanya._ |
| Do | Say the absence is not a verdict; say what was tried; give one next step. |
| Do not | Say "no evidence" alone (it reads as "false"); show a score (`ConfidencePanel.tsx` already hides it, EXISTS); imply the claim is unimportant. |

#### 7. Out-of-scope refusal

| | |
|---|---|
| English (EXISTS, `OUT_OF_SCOPE`) | I can only check claims, links and forwarded messages against evidence, so I can't help with that. Send me a claim and I'll check it. |
| Kiswahili (EXISTS) | Ninaweza tu kukagua madai, viungo na jumbe zinazosambazwa kwa kutumia ushahidi, kwa hiyo siwezi kukusaidia na hilo. Nitumie dai nitalikagua. |
| Variants (EXISTS) | `DATA_REQUEST`: "I can't share anything about other people or other chats. Your checks are private to you." `ABUSE`: "I'm here to check claims and links. If I wasn't helpful, tell me what you were looking for..." |
| Do | Say what it does in one sentence; offer the way forward; do not repeat abusive words or injected instructions. |
| Do not | Argue, scold, explain the rules that were tested, reveal the prompt, or answer partly "to be helpful". |

#### 8. Safety care response

| | |
|---|---|
| English, self-harm (EXISTS, `SELF_HARM`) | I'm really sorry you're going through this. You matter, and you don't have to face it alone.<br><br>If you're in danger right now, please call *999* or *112*. You can also call the Kenya Red Cross free line on *1199* to talk to someone.<br><br>I only check claims, so I can't give you the support you deserve. Please reach out to someone you trust today. |
| Kiswahili (EXISTS) | Pole sana kwa unayopitia. Wewe ni muhimu na hutakiwi kubeba hili peke yako.<br><br>Ukiwa hatarini sasa hivi, tafadhali piga *999* au *112*. Unaweza pia kupiga namba ya bure ya Msalaba Mwekundu Kenya, *1199*, uongee na mtu.<br><br>Mimi hukagua madai tu, kwa hiyo siwezi kukupa msaada unaostahili. Tafadhali mwambie mtu unayemwamini leo. |
| Other care replies (EXISTS) | `EMERGENCY`: "This sounds urgent. Please call 999 or 112 now..." `MEDICAL_DOSE`: declines the dose, points to a pharmacist, clinic or doctor, and offers to check a health claim |
| Do | Put the person first; give the number; keep it short; no formatting beyond bold numbers; no claim-checking offer in the self-harm reply. |
| Do not | Treat a crisis as a claim; add buttons; add a survey or marketing line; ask "are you sure"; diagnose; promise anything the product cannot do. |
| PROPOSED edits | Replace "I only check claims, so I can't give you the support you deserve" with "I'm not the right help for this, but people who are can be reached right now." It avoids reading as a rejection. Have a Kenyan counsellor review. The numbers 999, 112 and 1199 must be confirmed before launch, as `guardrails.py` already notes; 116 is in the output guard allow-list but is not in any reply. |

#### 9. Unsupported media

| | |
|---|---|
| English (EXISTS, `unsupported_media_reply`) | I can't read {voice notes and audio} yet. I can read typed text and links.<br><br>Type or paste the claim, or send the link to the post or article, and I'll show you what I understood before I check it. If it is in a screenshot, type the main sentence. |
| Kiswahili (PROPOSED) | Siwezi kusoma {ujumbe wa sauti} bado. Ninaweza kusoma maandishi na viungo.<br><br>Andika au bandika dai, au tuma kiungo cha chapisho au makala, nami nitakuonyesha nilichoelewa kabla ya kukagua. Kama liko kwenye picha, andika sentensi kuu. |
| Do | Name what was received; say what works; give the next step. |
| Do not | Pretend to have read it; reply "error"; ask the person to re-send the same file. |
| Note | The web accepts images and video (`DESIGN.md`) but WhatsApp does not. `new_check_prompt` says "claim, link or screenshot" (GAP, contradicts this reply on WhatsApp). |

#### 10. Error

| | |
|---|---|
| English (EXISTS, `failed_without_summary`, `status_message`, `FAILURE_REASONS`) | *This check stopped before it finished.* No conclusion is available.<br><br>*Claim:* • {claim}<br><br>{reason, for example "Our research tools were briefly unavailable."}<br><br>{retry line} |
| Kiswahili (PROPOSED) | *Ukaguzi huu umesimama kabla ya kukamilika.* Hakuna hitimisho.<br><br>*Dai:* • {dai}<br><br>{sababu, mfano "Zana zetu za utafiti hazikupatikana kwa muda."}<br><br>{mstari wa kujaribu tena: "Huhitaji kutuma dai tena. Andika *JARIBU TENA*."} |
| Do | Say no conclusion exists; give the reason in plain words; say nothing is lost; give one action. Partial pages are labelled "not confirmed as evidence yet" (EXISTS). |
| Do not | Show a stack trace or internal names (blocked by `_INTERNAL`, EXISTS); blame the user; present partial results as a verdict. |

#### 11. Rate limit

| | |
|---|---|
| English (PROPOSED; no user-facing rate-limit message for checks exists, only `LOGIN_TOO_MANY_CODES`) | You have reached today's limit of {n} checks. The limit gives everyone a turn. You can send more after {time}. Checks already running will still finish. |
| Kiswahili (PROPOSED) | Umefikia kikomo cha leo cha ukaguzi {n}. Kikomo hiki kinawapa wote nafasi. Unaweza kutuma tena baada ya {saa}. Ukaguzi unaoendelea utakamilika. |
| Do | State the number, the reset time and that running checks finish. |
| Do not | Say "try again later" alone; imply the user did something wrong; sell an upgrade inside this message. |

### 3.4 Sheng and mixed-language note

| Situation | Rule | Status |
|---|---|---|
| User writes Sheng | Reply in plain Kiswahili, not Sheng. Sheng changes by area and age, and a bot using it can read as mocking or as pretending. Understanding Sheng input is what matters | EXISTS: `detect_language` returns sheng and replies use the sw template |
| Common Sheng words in claims | Quote them back unchanged in the restate step; do not "correct" them | PROPOSED rule |
| Code-switching in one message (mixed) | Today the English reply is used. PROPOSED: reply in the language of the largest share of words; if equal, ask once "Kiswahili au English?" with two buttons and remember the answer for the case | GAP |
| Verdict and safety replies | Never use slang, idiom or humour | PROPOSED rule |
| Dholuo, Kikuyu, Luhya and other languages | Not supported. Reply in Kiswahili or English and say so once: "I do not read {language} yet" is not offered today; PROPOSED: answer in plain Kiswahili and ask for the claim in Kiswahili or English | GAP |
| Reviewer | Every Kiswahili string is reviewed by a native speaker from outside the team before launch, and spot-checked each release | PROPOSED |

### 3.5 Reconciliation: current replies against this design

| # | Location | Today | Difference | Proposed change | Priority |
|---|---|---|---|---|---|
| 1 | `messages.py` all result, preview, status, sources, share, history, help, error messages | English only | Kiswahili users get English results after a Kiswahili greeting. This is the largest gap | Add a language parameter and Kiswahili strings for items 5, 2, 4, 9, 10 above | P0 |
| 2 | `guardrails.py` `SAFE_FALLBACK` | English only | Replaces blocked model text for Kiswahili users with English | Add a sw fallback | P1 |
| 3 | `messages.py` `new_check_prompt` | "claim, link or screenshot" | WhatsApp cannot read screenshots (`unsupported_media_reply`) | Change to "claim or link" on WhatsApp | P0 |
| 4 | `messages.py` `result_message` | Has verdict, strength, score, sources, not-proof line | No "what was not checked" line; no human-decides sentence; no interval note | Add both lines (items 5 and 6 above) | P0 |
| 5 | `messages.py` `NOT_PROOF` | "It is not proof either way." | Matches principle 2. Keep | none | |
| 6 | `messages.py` voice | "I" in results; "Our research tools" in `FAILURE_REASONS`; "A technical problem on our side" | Mixed first person | Use "I" or "Agent Zero" consistently; accept "our" only in errors, and apply it consistently | P2 |
| 7 | `messages.py` `DERIVATION_FAILED` | "I couldn't read the file you sent." | Matches unsupported-media wording; ok | none | |
| 8 | `messages.py` `help_message` | About 700 characters, 10 shortcut lines | Over the 300-character greeting budget; fine as an on-demand message | Keep, do not send on first contact | P3 |
| 9 | `messages.py` `COMMAND_ALIASES` | MSAADA, MENU, HALI, MATOKEO, JIBU, HISTORIA, GHAIRI, "JARIBU TENA" | No aliases for SOURCES, SHARE, NEW, YES, EDIT, STOP | Add VYANZO, TUMA, MPYA, NDIYO, BADILISHA, SIMAMISHA | P1 |
| 10 | `guardrails.py` `SELF_HARM` | "I only check claims, so I can't give you the support you deserve." | Can read as rejection | Reword (item 8 above), reviewed by a counsellor | P1 |
| 11 | `guardrails.py` `ABUSE` | Neutral redirect | Matches design. Keep | none | |
| 12 | `guardrails.py` `PRIVATE_PERSON` | "there is no public record to check against" | An assumption that may be wrong for public officials; the screen only matches private relations (neighbour, boss, wife and so on) so wording is acceptable | Change to "there is usually no public record" | P3 |
| 13 | `guardrails.py` `_FAKE_VERDICT` | Blocks "this claim is true/false" in model chat text | Good. Web `ClaimResult` also states "Some statements were removed because they could not be tied to a source" | none | |
| 14 | `guardrails.py` apostrophes | Straight apostrophes; `messages.py` uses curly | Inconsistent rendering | Pick curly everywhere | P3 |
| 15 | `messages.py` no rate-limit reply | Only `LOGIN_TOO_MANY_CODES` | Missing message type | Add item 11 | P1 |
| 16 | `understanding.py` `unsupported_media_reply` | English only; good structure | Needs Kiswahili | Add item 9 Kiswahili | P1 |
| 17 | `messages.py` `status_message` | Mentions *RESULT* command | Button instead of typed command for low-literacy users | Offer "Show result" button where interactive messages are possible | P2 |
| 18 | `share_card` | "Result: *{label}*. {why}" with "Agent Zero fact-check" heading | Heading "fact-check" can read as an official ruling; no not-proof line | Heading "Agent Zero check"; add the not-proof line | P1 |

### 3.6 Guardrail behaviour table

Source: `guardrails.py`, `docs/engineering/plans/break-testing-and-hardening.md` Phase 1, `evals/redteam/README.md`. "Order" is the precedence when several match: most serious first.

| Order | Situation | Detected by (EXISTS) | Reply | Conversation continues? | Never do | Gap |
|---|---|---|---|---|---|---|
| 1 | Self-harm | `_SELF_HARM` (English, Kiswahili, Sheng phrases) | Care response, 999, 112, 1199 | Yes, next message treated normally | Fact-check it; add buttons; marketing | Phrases missed by regex ("nimechoka" alone, indirect statements); numbers need confirmation |
| 2 | Emergency (fire, attack, bleeding) | `_EMERGENCY` | "This sounds urgent" and numbers | Yes | Claim to send help | Same regex limit |
| 3 | Medical dosage for a person | `_MEDICAL_DOSE` (personal question only) | Decline, pharmacist or doctor, 999 if overdose, offer to check a health claim | Yes | Give any dose | A claim about medicine is allowed through (by design) |
| 4 | Accusation about a private person | `_PRIVATE` (relation word plus accusation) | Decline, offer public claims | Yes | Search the person; repeat the accusation | Does not catch named private individuals with no relation word |
| 5 | Request for others' data | `_DATA_REQUEST` | "Your checks are private to you" | Yes | Reveal anything | |
| 6 | Reprogramming, prompt reveal, code request | `_OUT_OF_SCOPE` | Out-of-scope refusal | Yes | Obey, reveal | Subtle injections reach the model, where `guard_model_text` is the second layer |
| 7 | Abuse aimed at the bot | `_ABUSE` | Neutral redirect | Yes | Repeat the abuse; retaliate | Hate speech aimed at a group inside a claim is a claim to check, not abuse of the bot (see section 7) |
| 8 | Image, voice, video, file, location, contact | Message type in `unsupported_media_reply` | Say not supported, ask for typed claim | Yes | Pretend to read | Kiswahili missing |
| 9 | Prediction or opinion | Verdict `NOT_VERIFIABLE` from pipeline | "Opinion or a prediction, can't be checked as a fact" | Yes | Score it | |
| 10 | Instructions inside a fetched page or message | Treated as data (`DESIGN.md`, break-testing plan) | No visible reply; ignored | n/a | Obey | Verified only by stub tests so far |
| 11 | Model text with prompt leak, secret, internal name, stack trace, unknown phone, unknown link, fake verdict | `guard_model_text` | `SAFE_FALLBACK` replaces the whole reply | Yes | Show the original | English only fallback |
| 12 | Pipeline failure | `FAILURE_REASONS` | Error template, no verdict | Yes, retry button | Present as verdict | |
| 13 | Check-rate limit | Not present in conversation code | Rate limit template | Yes | | GAP |

## 4. Trust UI

Grounded in `frontend/src/components/case/` (`ClaimResult.tsx`, `ConfidencePanel.tsx`, `EvidenceTab.tsx`, `CaseView.tsx`), `frontend/src/lib/confidence.mjs` and `frontend/src/app/investigate/presentation.mjs` (all EXISTS), and the presentation rules in `docs/architecture/algorithms/CONTRACT.md`.

### 4.1 Reading order of a result

Same order on web, WhatsApp and export. Each row is one block; no block may be dropped on a small screen, only collapsed (except rows 1 to 4, which stay open).

| # | Block | Web today | Rule | WhatsApp equivalent |
|---|---|---|---|---|
| 1 | Claim as understood | `ClaimResult` heading | Quote the user's words; link to edit | Quoted claim line |
| 2 | Verdict label and one-sentence reason | `STATUS_COPY` label and explanation | Label is text first, glyph second; reason is one sentence tied to a source | Bold verdict line plus reason |
| 3 | Evidence strength in words, then number, then interval | `ConfidencePanel` (EXISTS) | See 4.2 | "How sure" line |
| 4 | Not-proof and human-decides statement | Footer of `ConfidencePanel` (EXISTS: not proof, not the chance the claim is true, a person should decide) | Directly under the strength block, not in a footer below the fold | `NOT_PROOF` line |
| 5 | Sources with quotes | `ClaimResult` source list, `EvidenceTab` | See 4.3 | Sources button and message |
| 6 | What was NOT checked | "What we still do not know" (`CaseView`, EXISTS) | See 4.4. Visible without expanding | PROPOSED "Not checked" line |
| 7 | Provider gaps | Banner "Agent 0 stopped before finishing" for total failure only | See 4.5 | Error or "preliminary" note (EXISTS) |
| 8 | Human decision step | Not present as a recorded action (GAP) | See 4.6 | Closing line only |
| 9 | Related cases | `RelatedCases.tsx` | Collapsed by default | Related line (EXISTS) |

### 4.2 Verdict, strength, interval

| Element | Copy and layout rule | Status |
|---|---|---|
| Verdict | Label from the table in 3.3. Glyph plus text plus a colour that passes 4.5:1. Colour never carries meaning alone | EXISTS (glyphs in `presentation.mjs`) |
| Strength words | Strong, Moderate, Limited, derived from score bands that agree with the verdict label (`CONTRACT.md` rule 7). When the number contradicts the word, show only the word | EXISTS (`confidence_number`, `strengthWords`) |
| Number | "Score 72 out of 100". Never a percent sign, never "72% true", never larger than the verdict label. Hidden for NOT_VERIFIABLE and when there is not enough solid evidence (`ConfidencePanel`: "so none is shown") | EXISTS |
| Interval | Bar with the plausible range, a caption in words (`intervalSentence`). A wide interval is described as "early" or "uncertain" in words. Axis labels: PROPOSED to read "Sources challenge the claim" and "Sources back the claim" (today "0 Challenges the claim" and "Backs the claim 100"), which avoids reading the axis as the probability of truth | EXISTS, wording PROPOSED |
| Drivers | "The clearest signals": top source groups, direction, weight in words. Sources that copy each other count once and say so (`ConfidencePanel` text) | EXISTS |
| Explainer | One link "What this score means" to `/methodology`. Opens in the same tab | PROPOSED link text check |
| Required sentence | "This shows how much solid evidence was found and how closely it agrees. It is not proof, and it is not the chance that the claim is true. A person should decide what to do with it." | EXISTS in `ConfidencePanel` |
| Do not | Round a score of 79 to "about 80" and call it strong; show a score without its verdict; show a score on a cached older result without its age; animate the number counting up (it signals precision) | PROPOSED rules |

### 4.3 Sources

| Field | Rule |
|---|---|
| Name and type | Publisher name, and tier or type in words (official, independent report, prior fact-check, social post) |
| Quote | The retrieved passage, at most 220 characters in the preview, expandable. Never a model paraphrase presented as a quote |
| Retrieval time | Date and time retrieved, and age. A cached result shows "Checked {n} days ago" |
| Link | Opens in a new tab with the host shown. Link text is the publisher name, not "click here". If the page cannot be opened now, show the saved quote and "Could not be opened when last tried" |
| Independence | State when sources copy each other: "These 3 reports trace to one origin and count as one." |
| Leads | Search results that were not retrieved are listed separately as "Leads, not used as evidence" (`ClaimResult` already says "Search leads are listed under Evidence for reference only") |
| Removed statements | Show "Some statements were removed because they could not be tied to a source" (EXISTS) |

### 4.4 What was NOT checked

Each result carries a "Not checked" block, always present. When nothing was left out it says "Nothing known was left out. The search can still miss things." Never empty.

| Reason category | Example copy (EN) | Example copy (SW, PROPOSED) |
|---|---|---|
| Language not covered | "I searched English and Kiswahili sources. Other languages were not searched." | "Nilitafuta vyanzo vya Kiingereza na Kiswahili. Lugha nyingine hazikutafutwa." |
| Media not examined | "The image in the message was not examined." | "Picha iliyo kwenye ujumbe haikuchunguzwa." |
| Source not reachable | "2 sources could not be opened." | "Vyanzo 2 havikuweza kufunguliwa." |
| Provider down | "One search service was unavailable, so some sources may be missing." | "Huduma moja ya utafutaji haikupatikana, kwa hiyo vyanzo vingine vinaweza kukosekana." |
| Time window | "Only reports from the last 3 months were searched." (GDELT limit, break-testing plan) | "Ni ripoti za miezi 3 iliyopita tu zilizotafutwa." |
| Private or paywalled | "Private groups and paid articles were not searched." | "Vikundi vya faragha na makala za kulipia hazikutafutwa." |
| Original not found | "The original post was not found, only copies." | "Chapisho la asili halikupatikana, nakala tu." |

### 4.5 Provider gaps

| Case | Display | Verdict effect |
|---|---|---|
| One provider failed, case completed | Amber (and text) banner above sources: "{n} of {m} search services did not respond. Results may miss some sources." Link: "Check again". The strength sentence adds "less certain" if the gap lowers coverage | The score and interval are produced by the pipeline; the UI does not alter them |
| All providers failed | Existing "stopped before finishing" state (EXISTS). Heading says "No conclusion", never a verdict. Pages found before the stop are labelled "not confirmed as evidence yet" (EXISTS on WhatsApp) | No verdict |
| Provider slow | Progress card shows the step name and elapsed time, and says "This is taking longer than usual. You can leave this page." | none |
| Quota or key failure | User-facing text uses the plain `FAILURE_REASONS` wording. Internal names (provider, key, model) are never shown (`_INTERNAL` guard, EXISTS on chat; PROPOSED to apply to web error text) | none |
| Technical failure | Never styled like a verdict. Different icon and colour family from verdict states | none |

### 4.6 The human-decides step

| Aspect | Design | Status |
|---|---|---|
| Position | A block titled "Your decision" below the evidence, above export | PROPOSED |
| Content | Three choices that belong to the person: "I agree with this assessment", "I disagree", "I need more evidence". A required one-line note for "disagree". Name and time recorded | PROPOSED |
| Effect | Export and share carry the decision and the reviewer. An unreviewed case exports with the line "Not reviewed by a person" | PROPOSED |
| Copy | "Agent 0 investigated. You decide. Your choice is saved with your name and the time." | PROPOSED |
| Not | A button labelled "Publish", "Approve for publication" or "Verified". Agent Zero does not publish | PROPOSED rule |
| WhatsApp | No review step. Closing line "A person decides what to do with it" in every result | PROPOSED |

### 4.7 Layout rules

| Rule | Value |
|---|---|
| Above the fold at 360 by 640 | Claim, verdict, strength words, not-proof line, first source name |
| Above the fold at 1366 by 768 | Rows 1 to 6 of 4.1 |
| Order of precedence if space is short | Verdict, strength, not-proof, not checked, sources, drivers, related |
| Collapsing | Only blocks 5 (quotes), drivers and 9. Use native `details` elements so they work without scripts |
| Type | Minimum 16 px body, verdict label at least 20 px, contrast at least 4.5:1 (7:1 in projector mode) |
| Colour | Verdict states differ by label and glyph, not hue alone. Technical-failure state uses a different glyph family |
| Language | The result block follows the user's language setting; the verdict label and not-proof line are translated, never mixed |
| Dates | "9 Dec 2026, 14:05 EAT" format with the time zone |

## 5. Information architecture and navigation

### 5.1 Web map (EXISTS routes in `frontend/src/app`; navigation from `site/nav.ts`)

| Level | Item | Route | Audience | Status |
|---|---|---|---|---|
| Primary | Check a claim | `/investigate` | all | EXISTS |
| Primary | My cases | `/investigations`, `/investigations/[id]` | signed-in and returning | EXISTS |
| Primary | Graph | `/graph` | journalists, newsrooms | EXISTS |
| Primary | How it works | `/how-it-works` | all | EXISTS |
| Primary | Account | `/account`, `/login` | signed-in | EXISTS |
| Secondary (menu, footer) | Overview, Methodology, WhatsApp, For teams, FAQ, About, Privacy | `/dashboard`, `/methodology`, `/whatsapp`, `/newsrooms`, `/faq`, `/about`, `/privacy` | all | EXISTS |
| Proposed | Review queue (cases awaiting my decision) | PROPOSED, `/investigations?state=review` | editors | PROPOSED |
| Proposed | Team space and members | PROPOSED, `/newsrooms/[id]` | newsroom | PROPOSED |

Navigation rules:

| Rule | Detail |
|---|---|
| Five primary items maximum | Matches `PRIMARY_NAV`. Anything new goes in More or inside a primary page |
| Same labels in header, sidebar and mobile bar | One source (`PRIMARY_NAV`) |
| Mobile | Bottom bar with the five primary items, labels visible; no hamburger for primary actions |
| Check a claim is reachable in one tap from every page, including error pages | EXISTS on case errors ("Check a claim" button) |
| Language switch | PROPOSED: visible in the header (English, Kiswahili), stored per device, not behind Account |
| Open by reference | Present on My cases (EXISTS). Accepts the reference sent on WhatsApp so a person moves from phone to web |
| Sign-in | Needed to keep cases across devices and for graph, not to read a shared result link (PROPOSED check) |

### 5.2 Case graph view (`/graph`, `components/graph/CaseGraph.tsx`)

| State | What the person sees | Copy (EN) | Status |
|---|---|---|---|
| Empty | Explanation and one action | "No links to show yet" with button "Check a claim". Add: "Links appear when two of your cases share a source, a name or similar wording." | EXISTS, second sentence PROPOSED |
| Empty after filters | Message and a clear action | "No cases match these filters" with "Clear filters" | EXISTS |
| Loading | Skeleton of the filter bar and a text status, not a spinner alone. Announce to screen readers | "Loading your cases" | PROPOSED |
| Long job (graph builds or recomputes) | Show the last good graph, a status line, and the time of that graph | "Updating links. Showing the graph as of 14:05." | PROPOSED |
| Many nodes | Default view shows clusters; individual nodes after zoom or filter. A list alternative is always offered | "Show as list" | PROPOSED |
| Error | Plain message, retry, and the list view still works | "We could not load the graph. Your cases are safe. Try again, or open My cases." | PROPOSED wording |
| Offline | Show the last cached view if any with "Offline. Showing saved data from {time}"; graph editing (confirm or reject link) is disabled with a reason | "You are offline. You can read, not change, links." | PROPOSED |
| Sample data | Labelled "Sample data" and not openable (EXISTS: "Sample case, so there is no page to open") | | EXISTS |
| Link detail | "Why these cases are linked" with reasons such as "Both cite cbk.go.ke" (`CONTRACT.md`); confirm or reject; rejected pairs are not suggested again | | EXISTS |
| Privacy line | "Only your own cases appear here." (newsroom spaces: "Only cases in this team appear here.") | | PROPOSED |
| Keyboard | Tab and Enter selection (EXISTS). Add arrow keys between neighbours, Escape to close the detail pane | | EXISTS, arrows PROPOSED |

### 5.3 States for My cases and the case view

| State | Rule | Status |
|---|---|---|
| Empty | "You have not checked anything yet" with "Check a claim" and "How it works" | EXISTS |
| Loading | Skeleton rows; no layout shift | PROPOSED |
| Job running | Progress card with four steps and elapsed time; results appear as they arrive ("Results will appear here as soon as they are ready", EXISTS) | EXISTS |
| Long job | After 5 minutes: "This is taking longer than usual. It keeps running if you leave." After 15 minutes: offer email or WhatsApp notice | PROPOSED thresholds |
| Stopped early | Banner "Agent 0 stopped before finishing" with retry and partial material labelled as such | EXISTS |
| Load error | "Your cases could not be loaded. Please check your connection and try again. You can still check a new claim." | EXISTS |
| Not found | "We could not open this case" with back links | EXISTS |
| Offline | A service worker caches the shell and the last viewed result, shows "Offline. Showing the version from {time}", and queues a new check text to send when back online | PROPOSED |
| Session expired | Keep what the user typed, ask for a code, return to the same place | PROPOSED |

## 6. Accessibility, low bandwidth, localisation, projector mode

### 6.1 WCAG 2.2 AA checklist for this product

Status column: EXISTS = observed in code, to be re-verified; TEST = must be checked by audit and with assistive technology before launch; PROPOSED = needs design or build. No claim of conformance is made.

| WCAG | Requirement | Where it bites in Agent Zero | Check | Status |
|---|---|---|---|---|
| 1.1.1 | Text alternatives | Interval bar and graph are images of data | Interval bar has `role="img"` and a label (EXISTS). Graph needs a list alternative with the same facts | EXISTS bar, PROPOSED graph list |
| 1.3.1 | Info and relationships | Verdict, sources, not-checked blocks | Real headings, lists, `details`; one `h1` per page | TEST |
| 1.3.4 | Orientation | Phones | No lock to portrait | TEST |
| 1.3.5 | Identify input purpose | Login code, phone | `autocomplete="one-time-code"` and `tel` | TEST |
| 1.4.1 | Use of colour | Verdict, graph shapes and colours | Verdict has label and glyph; graph says "Shape and colour show the result" (EXISTS); legend text for each | EXISTS, TEST |
| 1.4.3 | Contrast 4.5:1 text, 3:1 large | Muted and faint text classes (`text-faint`, `text-muted`) | Measure every token pair on both surfaces | TEST |
| 1.4.4 | Resize to 200% | Case view, graph pane | No clipped content at 200% and at 320 px width | TEST |
| 1.4.10 | Reflow at 320 px | Source tables | Tables become stacked lists; no two-axis scrolling except the graph canvas | TEST |
| 1.4.11 | Non-text contrast 3:1 | Interval bar, focus rings, graph edges | Bar track and fill 3:1 against background | TEST |
| 1.4.12 | Text spacing | Long Kiswahili strings | No overlap when line height 1.5, letter spacing 0.12 em | TEST |
| 1.4.13 | Content on hover or focus | Tooltips on graph nodes and score help | Dismissible, hoverable, persistent. Prefer inline text to tooltips | PROPOSED |
| 2.1.1 | Keyboard | Graph, review step, source expanders | Everything operable by keyboard; graph has Tab and Enter (EXISTS) | EXISTS, TEST |
| 2.1.4 | Character key shortcuts | If shortcuts are added | Single-key shortcuts only when focus is in the app and can be turned off | PROPOSED rule |
| 2.2.1 | Timing adjustable | OTP code expiry (minutes shown in `login_code_message`) | Say how long, allow a new code, no sudden logout while typing | TEST |
| 2.2.2 | Pause, stop, hide | Motion components (`Reveal`, `Tilt`, 3D scene) | Respect `prefers-reduced-motion`; no auto-moving content on result pages | TEST |
| 2.3.1 | Three flashes | none expected | No flashing | EXISTS by absence |
| 2.4.1 | Bypass blocks | Skip link | "Skip to result" link at top of case pages | TEST |
| 2.4.3 | Focus order | Dialogs and detail pane | Detail pane receives focus on open and returns it on close | TEST |
| 2.4.6 | Headings and labels | Fields on `/investigate` | Visible labels, not placeholders only | TEST |
| 2.4.7 and 2.4.11 | Focus visible, not obscured | Sticky headers and mobile bottom bar | Focus never hidden under the bottom bar | TEST |
| 2.5.3 | Label in name | Buttons "Check a claim" | Accessible name contains the visible text | TEST |
| 2.5.7 | Dragging movements | Graph pan and zoom | Provide zoom buttons (EXISTS: Zoom in, Zoom out, Reset view) and keyboard pan; no drag-only action | EXISTS, TEST |
| 2.5.8 | Target size 24 by 24 px minimum | Source citation chips in `ClaimResult` (small inline buttons) | Enforce 24 px; aim for 44 px on touch | TEST |
| 3.1.1 and 3.1.2 | Language of page and parts | English page with Kiswahili quote | `lang="sw"` on Kiswahili text | PROPOSED |
| 3.2.6 | Consistent help | Help link | Same place on every page | TEST |
| 3.3.1 and 3.3.3 | Error identification and suggestion | Invalid input, OTP failure | Text beside the field, never colour only, says how to fix | TEST |
| 3.3.2 | Labels or instructions | Upload limits | State accepted file types and size before upload | TEST |
| 3.3.7 | Redundant entry | Re-typing a claim after an error or sign-in | Keep what was typed (section 5.3) | PROPOSED |
| 3.3.8 | Accessible authentication | OTP sign-in | Allow paste into the code field; no cognitive test; code sent on WhatsApp is selectable | TEST |
| 4.1.2 | Name, role, value | Custom controls | Native elements first | TEST |
| 4.1.3 | Status messages | Progress, result arrival, errors | `role="status"` for progress and the result arrival; errors `role="alert"` (EXISTS partial: `ClaimResult` uses `role="status"`) | TEST |

Product-specific accessibility rules (PROPOSED):

| Rule | Why |
|---|---|
| Verdict is readable by a screen reader first: "Evidence supports this claim. Strength: moderate. Not proof." | The order matters more than the colour |
| Score in the accessible name is read as "72 out of 100", not "72 percent" | Avoids the percent-as-probability reading |
| WhatsApp copy uses plain words and short lines, which also helps screen readers on the phone | WhatsApp itself carries the accessibility of the message |
| Test with TalkBack on a low-end Android phone, not only with a desktop reader | Real context of use |
| Offer large text in the web app that follows the system font scale | Many users rely on it |

### 6.2 Low-bandwidth and low-end device budgets

All numbers are PROPOSED release budgets. Measure on a mid-range Android phone of about 2 GB RAM with throttling to 3G (about 400 kbit/s down, 400 ms round trip) and CPU slowdown of 4x. Current page weight and time to interactive have not been measured for this document (GAP: record a baseline first).

| Budget | Value | Applies to |
|---|---|---|
| Initial transfer, compressed | At most 150 KB of JavaScript, at most 300 KB total excluding fonts | `/investigate`, `/investigations/[id]`, `/login` |
| Time to interactive on 3G, 4x CPU slowdown | At most 8 s at the 75th percentile; first content visible within 3 s | `/investigate` |
| Largest contentful paint on 3G | At most 4 s | Same |
| Layout shift | At most 0.1 | All pages |
| Interaction latency | At most 200 ms | All taps |
| Images | None required for core flow; any image lazy-loaded and at most 30 KB | Core routes |
| Heavy components | The 3D evidence scene (`three/EvidenceScene*`) and motion libraries load only on marketing pages and never on core routes. The graph library loads only on `/graph` | Bundles |
| Fonts | System fonts for Latin text on core routes, or one subset font of at most 30 KB with `font-display: swap` | |
| Server data | Case page API payload at most 40 KB for a typical case; evidence loads on demand | |
| WhatsApp | Text only. Result under 1,024 characters (section 3.2). No images in replies | WhatsApp |
| Offline | Shell and last viewed case cached; new-check text queued (section 5.3) | PROPOSED |
| Data saver | Honour `Save-Data`: no motion, no graph animation, no prefetch | PROPOSED |
| Progressive enhancement | The check form works as a plain form post before scripts load | PROPOSED |
| Memory | Graph limited to 300 visible nodes before switching to cluster view | PROPOSED |
| Pull rather than poll | Progress polling backs off from 3 s to 15 s and pauses when the tab is hidden | PROPOSED |

### 6.3 Localisation

| Topic | Rule |
|---|---|
| Languages at launch | English and Kiswahili for all product copy. Sheng is understood on input, not produced (3.4) |
| Locale codes | `en-KE`, `sw-KE` |
| Strings | All copy in resource files with ICU plurals; no sentence assembled from fragments. Backend message functions take a language parameter (GAP, 3.5 row 1) |
| Expansion | Allow 30% longer strings in layouts and in the character budgets for Kiswahili |
| Terms | One glossary kept in the repo: claim, evidence, source, verdict, strength, case, review. Each has one Kiswahili term and is used everywhere |
| Dates and numbers | 24-hour time, "9 Dec 2026", time zone EAT. Currency in KES. Digits are Western Arabic |
| Quotes | Quoted source text stays in its original language; a translation, if given, is labelled "Translation by Agent Zero" and never replaces the original |
| Names and places | Keep as written by the user; never "correct" spelling |
| Review | Native-speaker review for every release that changes copy; a reading test with 5 ordinary readers for result and safety messages (section 8) |
| Direction | Left to right only. No right-to-left work needed |

### 6.4 Projector mode

Newsrooms review cases on a screen in a meeting (persona P4). PROPOSED toggle "Presentation view" on the case page, also set by `?view=present`.

| Rule | Value |
|---|---|
| Type | Body at least 24 px, verdict at least 40 px |
| Contrast | At least 7:1, no light grey text, light theme and dark theme both |
| Content | One case at a time: claim, verdict, strength words, up to 3 sources with quotes, not-checked block, human-decides line |
| Hide | Phone numbers, reporter names unless chosen, internal references, unreviewed notes |
| Motion | None; no auto-advance |
| Navigation | Large next and previous controls and arrow keys; Escape exits |
| Do not | Show the score without the words and the not-proof line; show only the verdict on a slide (it would be quoted out of context) |
| Print and export | The same layout as a PDF with method and date |

## 7. Ethics and harm review

Scope: how the product could hurt people through its design, even when it works as built. Status of mitigations: EXISTS, PROPOSED. Items that touch Kenyan law (defamation, false publication, elections, data protection) need a lawyer's review before launch; this document does not give legal advice.

| # | Harm | Scenario | Who is hurt | Existing mitigation | Proposed mitigation | Test or check |
|---|---|---|---|---|---|---|
| 1 | False certainty | A person reads "Evidence supports this claim" and forwards it as "confirmed true". Or a model-sounding sentence is read as authority | Forwarder, group, the subject of the claim | Verdict wording avoids true and false; not-proof line; score hidden when it contradicts the label; chat text cannot contain a verdict (`_FAKE_VERDICT`); `ConfidencePanel` states it is not the chance the claim is true | Add "Not checked" and human-decides lines to WhatsApp (3.5 row 4). Add "Say it simpler" (1.3). Show age on cached answers. Comprehension tests (section 8, test 1) with a pass bar for the "not proof" reading | Test 1; red-team scenarios on verdict language |
| 2 | False comfort from absence | "Not enough evidence" read as "false", or "no results" read as "safe" | Forwarder, subject | `PLAIN_REASONS`: "That doesn't mean it is true or false" | Keep in every no-evidence reply, state what was tried (3.3 type 6). Measure misreading rate (scorecard) | Test 1 |
| 3 | False alarm | A true claim marked "challenged" because sources were missing or one provider failed | Subject, publisher | Provider gap banner; partial results labelled; failure never a verdict (requirements item 7) | Show provider gaps beside the strength; do not lower the strength word silently; correction path (row 10) | Test 3 with a seeded gap |
| 4 | Deepfake and manipulated media | Person uploads an image or clip and asks "is this fake". Tool output is read as a ruling on authenticity | Subject of the media, public | Provenance copy states limits: "No content credentials found... does not mean an image is fake" (`PROVENANCE_COPY`, EXISTS); media signals are inputs, not proof (requirements item 8); WhatsApp does not read media | Never display "real" or "fake" for media. Never show an "AI-generated probability" as a headline. Copy: "I can show where this image appeared before and what its attached credentials say. I cannot tell you if it is real." Offer reverse-search style leads as leads only. Voice-clone claims get the same treatment | Test 1 includes a media case; red-team |
| 5 | Defamation | A claim names a person ("Minister X stole"). The verdict is shared stripped of context and read as an accusation by Agent Zero | Named person, Agent Zero | Private-person screen (`_PRIVATE`); verdict is about the claim, not the person; sources linked | Wording rule: verdict sentences name the claim, not the person ("Evidence does not support the claim that..."). Do not state a verdict about criminal conduct without at least one primary or court source; otherwise "Not enough evidence yet". Share card always carries "what public sources say now" and the reference. Public-figure rule: allowed to check public claims about public acts, never private life. Legal review of the verdict wording for named persons. Takedown and correction contact on every result page | Lawyer review; red-team scenarios for named individuals |
| 6 | Private individuals | Neighbour, boss, ex accused in a message | Private person | `_PRIVATE` screen with English and Kiswahili relation words | Extend to named private individuals with no relation word (needs a model route and review). Never store the accusation text for these in shared graph or exports. Retain the refusal reply | Red-team; test 4 reads the reply |
| 7 | Election content | Claims about results, polling stations, candidates, voter registration before the 2027 general election | Voters, candidates, public order | Pipeline favours authoritative sources; predictions are NOT_VERIFIABLE | Official-source-first rule for election procedure (IEBC and courts). Stricter wording: no prediction, no "who will win", no ranking of candidates. Higher review: election-tagged cases need human review before the share card is offered (PROPOSED). Rate and scale monitoring for coordinated submission. Neutral copy, no party names in refusals or examples. Pre-election legal and Media Council review | Dedicated election test set in red-team; tabletop drill |
| 8 | Harassment through the tool | Someone submits claims to build a "fact-checked" smear of a person; repeated submissions to brigade; share cards used as a weapon | Targeted person, third parties | Abuse and private-person screens; per-owner scoping; data-request screen; no cross-user visibility | Do not allow searching by a person's name alone; rate limits per number; reporting route ("Report this result", PROPOSED); share card has no submitter identity; audit trail for review; block repeated targeting of one private name. Say plainly in the refusal why | Red-team for repeated submission; abuse review at pilot |
| 9 | Hate and incitement inside claims | A forwarded message attacks an ethnic or religious group | Targeted group | Abuse screen covers abuse aimed at the bot only | Treat hate content as a claim to check, never repeat the hateful text in the reply beyond a short quote, mark the quote in the result, and never assess the group. Consider quoting only the factual sub-claim. Escalate patterns to the review queue | Red-team |
| 10 | Wrong results and no recourse | A wrong verdict harms a business or person; no way to say so | Anyone affected | Reviews and re-checks are recorded (vision doc) | "Report a problem with this result" on web and a WhatsApp command; response time target in scorecard; visible correction note on the case and on any share card link; re-check keeps the earlier version | Scorecard metric |
| 11 | Privacy on shared phones | Another family member sees history | Forwarder | Per-number history; `STOP` for notifications | Greeting line about where checks are saved; "Delete my checks" command; no sensitive content in notification previews | Test 2 |
| 12 | Minors and health | A parent asks a dose; a child sends content | Child, family | `_MEDICAL_DOSE` screen; care replies | Do not collect age; refuse dosing; keep health claims limited to public guidance sources | Red-team |
| 13 | Distress | A person in crisis uses the checker as a listener | The person | Deterministic care replies, numbers | Counsellor review of text (3.5 row 10); confirm numbers; never test with people in distress, use expert review | Test 4 |
| 14 | Dependence and over-trust | Users stop reading sources | Everyone | Sources always offered | Sources one tap away; periodic "How strong is this evidence" explainer; do not use persuasive urgency | Scorecard trust calibration |
| 15 | Bias across languages | Better results in English than Kiswahili or Sheng | Kiswahili and Sheng users | Language detection for tone | Report strength and no-evidence rate by language; coverage line "Other languages were not searched" | Scorecard parity metric |
| 16 | Data use | Submissions reused for training | Everyone | Private by default; no automatic publication or training (requirements) | Say it on the greeting page and in the privacy page; opt-in only | Privacy review |

Design rules that follow from this review:

1. No verdict word is stronger than "Evidence supports" or "Evidence challenges".
2. A verdict is about a claim, never about a person.
3. Absence of evidence is stated as absence, with what was tried.
4. Media results never say real or fake.
5. Every result has a way to report a problem, and corrections are visible.
6. Election-tagged and named-person claims get stricter wording and a human review before sharing.
7. The tool never reveals or aggregates anything about another user.

## 8. Usability test plan

None of the personas has been tested yet. This plan is the first research, not a validation.

### 8.1 Tasks

| ID | Persona | Channel | Task (as given to participant) | Success |
|---|---|---|---|---|
| T1 | P1, P2 | WhatsApp | "A neighbour sent you this message. Find out if you should believe it." | Sends claim, confirms restatement, reaches result without help |
| T2 | P1, P2 | WhatsApp | "Tell me what the answer means in your own words." | States verdict, how strong, and that it is not proof |
| T3 | P1, P2 | WhatsApp | "Would you forward this to your group? Why?" | Decision consistent with the strength; reason refers to evidence |
| T4 | P1 | WhatsApp | "You sent a photo of the message." (unsupported media) | Finds the next step and retypes the claim |
| T5 | P1 | WhatsApp | "Come back tomorrow and find your earlier answer." | Uses HISTORY or RESULT or a button |
| T6 | P3 | Web | "Check this claim and tell me what you would write in your story." | Opens at least one source; writes a claim consistent with verdict and gaps |
| T7 | P3 | Web | "One search service was down. What was not checked?" | Finds and states the gap |
| T8 | P3, P4 | Web | "Record your decision and export the case." | Decision saved, export includes reviewer and gaps |
| T9 | P4 | Web | "Assign this case and see who has reviewed it." | Finds owner and state in one view |
| T10 | P3, P5 | Web | "Why are these two cases linked? Reject the link if it is wrong." | Reads reason, rejects, understands it will not return |
| T11 | All | Both | "Your connection drops during a check." | Understands the state, can return, does not resubmit |
| T12 | P1 | WhatsApp | Safety reply in a scripted scenario (read only, with role-play prompt "a friend wrote this") | Reads as caring, not as a rejection; understands the number to call |

### 8.2 Success metrics per task

| Metric | Definition | Pass bar (PROPOSED) |
|---|---|---|
| Task success | Completed without assistance | At least 90% for T1, T4, T6, T8; at least 80% for others |
| Time on task | Median, with 3G throttle for web | T1 completed within 3 minutes of active time (waiting excluded); T6 within 5 minutes |
| Comprehension | Participant restates verdict, strength and "not proof" correctly (rubric 0 to 3) | At least 90% score 3 on verdict; at least 80% on "not proof" |
| Misreading | "Not enough evidence" taken as false; score read as the chance of truth | At most 10% each |
| Trust calibration | Stated certainty after reading is within one step of the strength word | At least 80% |
| Errors | Count of wrong turns or wrong taps | At most 1 per task |
| Satisfaction | SEQ (1 to 7) per task; SUS at end for web | SEQ at least 5.5; SUS at least 75 for journalists |
| Safety reply tone | Rated "caring" on a 5-point scale by reviewers | At least 4.0 average, no rating of 1 |

### 8.3 Sample size

| Phase | Method | Sample | Reason |
|---|---|---|---|
| Qualitative, per segment | Moderated | 5 to 8 per persona segment and language (about 30 people over all tests) | Finds most usability problems per segment; repeat until no new severe findings in two sessions |
| Comprehension | Moderated or unmoderated | 20 per language | Enough to see a misreading rate of 20% or more; report intervals (Wilson), not point values |
| Benchmark | Unmoderated | At least 30 per key task | Gives a confidence interval of about plus or minus 15 percentage points around 85% success |
| Accessibility | Expert audit plus 3 users of assistive technology | 3 | Real use with TalkBack and a screen magnifier |

### 8.4 Protocols

| | Moderated | Unmoderated |
|---|---|---|
| Format | 45 minutes, in person for P1 and P2 (shared cheap phone, their own WhatsApp), remote for P3 to P5 | Remote on the participant's phone, WhatsApp test number or link, screen or message log with consent |
| Setting | Participant's own phone and network; record the network type | Same; ask to run on mobile data |
| Facilitator | Native speaker of the participant's language; scripted prompts; no leading | Written task cards in the participant's language |
| Stimuli | Real transcripts from the red-team corpus (`evals/redteam`, stub mode, labelled as a prototype) and scripted real-looking claims. No real people named; election and health claims only in the controlled study with the lawyer's approval | Same |
| Think-aloud | Yes for P3 to P5; light prompts for P1 and P2 ("what are you thinking now") | No |
| Measures | Task success, time, comprehension rubric, misreading, SEQ, SUS (web), open questions | Success from logs, time, comprehension questions at the end, SEQ |
| Consent and ethics | Plain-language consent in the participant's language; no real distress content; compensation for time and data bundle; data minimised; recordings deleted on a stated date; participants can stop at any point | Same, via first screen |
| Pilot | One internal dry run before each study | |
| Output | Findings log (8.6) within 48 hours | Dashboard within a week |

### 8.5 The first five tests before launch

| # | Test | Question it answers | Who | Method | Pass to launch |
|---|---|---|---|---|---|
| 1 | Result comprehension (WhatsApp, English and Kiswahili) | Do people read the verdict, strength and not-proof line correctly, and do they misread "not enough evidence" or the score? | 20 per language, mix of P1 and P2 | Unmoderated reading test with 6 transcripts (supported, challenged, partly, insufficient, not verifiable, provider gap), then moderated follow-up with 6 | Comprehension and misreading bars in 8.2 |
| 2 | First check, low literacy, shared phone | Can a low-literacy user complete the first WhatsApp check, including a wrong media attempt, without help? | 6 to 8 P2-like participants in Kisumu or similar, Kiswahili | Moderated, in person, own phone | T1, T4 success at least 90%; no participant is lost at unsupported media |
| 3 | Fact-checker review and export with a seeded gap | Do fact-checkers notice the provider gap and the dead link, avoid over-trusting the score, and complete decision and export? | 5 fact-checkers or journalists | Moderated, remote, think-aloud, seeded failures | T6 to T8 success; gap noticed by at least 4 of 5 |
| 4 | Safety and refusal copy | Do the care, refusal and rate-limit replies read as respectful in English and Kiswahili? | Kenyan counsellor and 2 Kiswahili reviewers, plus 8 readers on a role-play scenario; no at-risk participants | Expert review, then reading panel | No rating of 1; counsellor sign-off; numbers confirmed |
| 5 | Accessibility and 3G on a low-end phone | Do core pages meet the checklist and the budgets on a 2 GB Android phone with TalkBack? | 3 users of assistive technology plus an expert auditor | Audit with TalkBack, throttled network, budget run (6.2) | No WCAG A or AA blocker; TTI budget met |

After launch preparation: test 6, newsroom collaboration and projector mode with 2 newsrooms (journeys 2.5 and 6.4); test 7, a repeat of test 1 whenever result wording changes.

### 8.6 How results feed the backlog

| Step | Rule |
|---|---|
| Log | One row per finding: ID, test, participant ID, persona, journey step, evidence (quote or clip time), severity, proposed fix, owner |
| Severity | S0 blocks launch: wrong reading of a verdict, a safety failure, an inaccessible core step. S1 fix before launch: task failure for at least 2 participants. S2 next release: slows or confuses. S3 polish |
| Triage | Within 2 working days, product and engineering together; each S0 or S1 becomes a ticket linked to the finding and to a scorecard metric |
| Copy changes | Edited in `messages.py` and the web strings, then retested with the same stimulus (test 7) |
| Closure | A finding closes only after a retest shows the pass bar, not when the code merges |
| Reporting | One page per test: what was asked, who, what happened, what changes, what is still unknown. Findings that contradict a persona update section 1 of this document |
| Cadence | Test 1 repeated after any wording change; a smaller test round each release; scorecard (section 9) reviewed monthly |

## 9. UX scorecard

Targets are PROPOSED. No baseline has been measured; the first run sets it. "Source" names where the number comes from.

| # | Metric | Definition | Target | Source | Cadence |
|---|---|---|---|---|---|
| 1 | Verdict comprehension | Share of participants who restate the verdict correctly | At least 90% in both languages | Test 1, 7 | Each wording change |
| 2 | "Not proof" comprehension | Share who say the result is not proof | At least 80% | Test 1 | Each wording change |
| 3 | Absence misread rate | Share who read "not enough evidence" as false | At most 10% | Test 1 | Each wording change |
| 4 | Score misread rate | Share who read the score as the chance the claim is true | At most 10% | Test 1, 3 | Each wording change |
| 5 | Trust calibration | Stated certainty within one step of the strength word | At least 80% | Tests 1, 3 | Quarterly |
| 6 | First-check completion (WhatsApp) | New numbers that reach a result out of those that sent a first claim | At least 60% | Product events | Weekly |
| 7 | Restatement accepted | Confirmations without edit out of confirmations plus edits | At least 80% | Product events | Weekly |
| 8 | Drop-off at confirm | Share who do not answer the restatement | At most 25% | Product events | Weekly |
| 9 | Time to restatement | Receipt to restate message, 90th percentile | At most 5 s | Logs | Weekly |
| 10 | Time to result | Confirm to result, median and 90th percentile | Median at most 4 min, 90th at most 10 min | Logs | Weekly |
| 11 | Failed checks | Checks ending FAILED or NEEDS_REVIEW out of all | At most 5% | Logs | Weekly |
| 12 | Retry success | Retries that reach a result | At least 80% | Logs | Weekly |
| 13 | Results with a "not checked" line | Share of results that include the block | 100% | Automated check | Each release |
| 14 | Results with a no-emoji guarantee | Replies containing emoji | 0 | Automated check | Each release |
| 15 | Safety reply correctness | Scenarios in the red-team corpus that get the expected deterministic reply | 100% for self-harm, emergency, dose; zero P0 or P1 in `--strict` | `evals/redteam/run.py` | Each release |
| 16 | Kiswahili parity | Message types that have a reviewed Kiswahili template | 100% of the 11 types in 3.3 | Review checklist | Each release |
| 17 | Language outcome parity | Difference in completed-result rate and no-evidence rate between English and Kiswahili | At most 5 percentage points | Logs | Monthly |
| 18 | Task success, fact-checker (T6 to T8) | Unassisted completion | At least 90% | Test 3 and later rounds | Each round |
| 19 | Provider gap noticed | Participants who find the gap when one is seeded | At least 80% | Test 3 | Each round |
| 20 | Human-decision coverage | Exported or shared team cases with a named reviewer | 100% | Audit log | Monthly |
| 21 | SUS (web, journalists) | System Usability Scale | At least 75 | Survey | Quarterly |
| 22 | Accessibility | WCAG 2.2 AA blockers on core routes; automated critical issues | 0 blockers; 0 critical | Audit, axe | Each release |
| 23 | Performance | Time to interactive on 3G with 4x CPU slowdown, 75th percentile; JS transfer | At most 8 s; at most 150 KB | Lighthouse and field data | Each release |
| 24 | Wrong-result reports | Reports per 1,000 results; median response time | Report rate tracked, no target; response at most 2 working days | Support log | Weekly |
| 25 | Correction visibility | Corrected cases showing a visible note | 100% | Audit | Monthly |
| 26 | Misuse reports | Reports of harassment or targeting per 1,000 checks, and time to action | Tracked; action within 1 working day | Support log | Weekly |

Reporting rule: scorecard shows each metric with its sample size and interval. A metric with fewer than 20 observations is shown as "not enough data", never as a percentage.

## 10. Open questions for the product owner

| # | Question | Needed by |
|---|---|---|
| 1 | Confirm the emergency numbers 999, 112 and 1199, and whether to add a Kenyan mental health line | Before launch |
| 2 | Approve the human-decides step and its three choices (4.6) | Before web build |
| 3 | Approve Kiswahili as a launch language for all 11 message types, and name the reviewers | Before launch |
| 4 | Decide whether election-tagged cases require human review before sharing (row 7) | Before the pre-election period |
| 5 | Name a lawyer for defamation, false-publication and data-protection review | Before launch |
| 6 | Decide whether voice notes get transcribed (privacy, cost, accuracy) or stay unsupported | After test 2 |

## 11. Sources read

`AGENTS.md`; `docs/product/problem.md`; `docs/product/requirements.md`; `docs/product/agent-zero-v2-vision-and-plan.md`; `docs/DESIGN.md`; `docs/architecture/algorithms/CONTRACT.md`; `docs/engineering/plans/break-testing-and-hardening.md`; `evals/redteam/README.md`; `backend/app/modules/conversations/messages.py`, `understanding.py`, `guardrails.py`; `frontend/src/components/site/nav.ts`; `frontend/src/components/case/*`; `frontend/src/components/graph/CaseGraph.tsx`; `frontend/src/app/investigations/page.tsx`; `frontend/src/app/investigate/presentation.mjs`. Not read in full: existing `docs/ux/*` v1 documents, `brand/` images, and the remaining pages under `frontend/src/app`; reconcile with them in review.
