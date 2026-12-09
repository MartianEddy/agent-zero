# Agent Zero v2: vision, capability map and plan

Product lead: Sinaps Technology. Written 2026-12-09 from the code and the test evidence at that date. Companion documents are listed at the end.

## 1. Goal

Agent Zero helps people investigate a claim and see how strong the evidence is, in the channel they already use, in their own language, at a price a small newsroom or an ordinary person can afford. **AI investigates. Humans decide.**

What "fully fledged investigative agent" means here, as testable properties:

| Property | Test |
|---|---|
| It checks claims against retrieved evidence, never against its own memory | Every finding links to retrieved, validated passages; a finding with none is "insufficient evidence" |
| It says how strong the evidence is and what it could not check | Every result shows evidence strength, sources, gaps and a "human decides" step |
| It keeps working when a tool fails | Any one search, reader or model provider can be down and the case still completes, with the gap shown |
| It remembers what has already been checked | A repeated claim is recognised and answered from earlier verified work, with its age |
| It connects cases | Related cases, shared sources and spreading claims are visible to the account that owns them |
| It stays in scope and stays safe | Out-of-scope, unsafe and hostile input gets a clear, kind, deterministic response; nothing a model says leaks a secret or invents a source |
| A person can trust and audit it | Reviews, corrections and re-checks are recorded with who and when |
| It is cheap enough to run | Pilot running cost under USD 1 a day; per-case cost recorded and capped |
| It can move onto our own model later | Every model call records which backend answered; data capture, evaluation gate and shadow mode are in place before any training |

## 2. Who it is for

| User | Moment of need | What they need from us |
|---|---|---|
| Everyday forwarder (WhatsApp) | A worrying message arrives in a family group | A fast, plain answer in their language, with a reason, not a lecture |
| Journalist or fact-checker | A claim is circulating and they have minutes | Sources they can open, what is uncertain, a record they can cite, and the case history |
| Newsroom desk | Many claims, several people | Shared workspace, assignment, review, export, and alerts when a claim spreads |
| Institution (for example the Media Council) | Monitor misinformation patterns | Aggregate views, trusted-source management, API access, audit trail |

## 3. Capability map (what exists, what to improve, what is missing)

Status as of this date. P0 = must be solid before any public use, P1 = what makes the product distinctive, P2 = growth, P3 = later.

### 3.1 Built and working (verified by tests, not yet by live runs)
| Capability | Evidence |
|---|---|
| Web intake (text, link) and WhatsApp conversational intake with preview and confirmation | Backend tests; 331-scenario red-team harness in stub mode |
| Claim extraction, query planning, multi-provider discovery, page reading, evidence ledger, verdict policy | `investigations/orchestrator`, `verdict_policy.py` |
| Numeric evidence-strength score with interval and drivers | `confidence.py`, 38 tests, reference implementation agrees on 19 vectors |
| Case graph with explainable edges and human confirm/reject | `case_graph/`, 27 tests |
| Account-owned cases across web and WhatsApp; OTP sign-in; account merge | `accounts/`, migrations 0022 to 0027, tested on PostgreSQL 16 |
| Interchangeable search, reader and model backends with circuit breakers | `providers/`, ADR-013 |
| Deterministic safety screens and output guard | `conversations/guardrails.py`, 66 tests |
| Cost caps per case, per day, per conversation | `usage.py`, daily limits |

### 3.2 Needs enhancement
| Area | Problem found | Priority |
|---|---|---|
| Source registry | Small; covers a few Kenyan institutions and international bodies; authority is the main lever on verdicts | P0 |
| Kiswahili and Sheng understanding | Word-list language detection and prompts; no measured accuracy | P0 |
| Live behaviour | No live end-to-end run since production was suspended; worker 401 unconfirmed | P0 |
| Model-down behaviour | Fallback previews opinions, questions and coding requests as claims (safe because nothing runs without confirmation, but wrong) | P1 |
| Verdict labels | Open question: INCONCLUSIVE vs INSUFFICIENT_EVIDENCE vs PARTLY_TRUE | P1 |
| Confidence score | Priors, not calibrated; 40 labelled decided cases, about 200 needed | P1 |
| Graph | Auto-refresh built but not wired into the worker; no demo data; no entity layer | P1 |
| Human review | Not persisted; reviews are not recorded and cannot invalidate findings | P1 |
| Observability | Logs only; no metrics, SLOs or alerts | P1 |
| Web UX | Navigation cleaned; no usability testing with real people; no accessibility audit | P1 |
| Cost visibility | Cost recorded per case, not shown to owners or capped per account | P2 |
| CI | Backend and frontend tests exist; no security scans, no red-team gate, no migration check on PostgreSQL | P1 |

### 3.3 Missing and should be added
| Capability | Why it matters | Priority |
|---|---|---|
| Claim memory (near-duplicate recognition) | Same claims circulate repeatedly; answering from earlier verified work is faster, cheaper, and consistent | P1 |
| Entity layer (people, organisations, places) and entity resolution | Makes the graph meaningful beyond shared URLs; connects cases about the same actors | P1 |
| Reviewer workflow and audit trail (versioned findings) | Humans decide; the decision must be recorded and findings must survive re-assessment | P1 |
| Fact-check database ingestion (Google ClaimReview, publisher feeds such as PesaCheck) | Free, high-value leads; already built as an adapter, not yet enabled or evaluated | P1 |
| Voice-note understanding (speech to text) | Voice notes are a large share of WhatsApp misinformation | P2 |
| Image provenance (hash match, EXIF, reverse-image lookup, C2PA) | The most common visual claim type; today only basic media analysis exists | P2 |
| Reports and export (PDF, shareable link, embeddable card) | Journalists need something to cite and publish | P2 |
| Newsroom workspace (organisations, roles), API keys and webhooks | The route to institutional use | P2 |
| Trend and burst detection across cases | Early warning for a claim spreading | P2 |
| Data subject tools (export, erase) and retention jobs | Legal duty under the Kenya Data Protection Act 2019 | P0 before public launch |
| Credits and payments (M-Pesa) | Sustainability; ADR-011 | P3 |
| Video analysis | Hard and expensive; defer until the above is solid | P3 |
| Own trained model | Needs data, evaluation gate and a GPU server first (ADR-013) | P3 |

## 4. Plan in phases

Each phase has an exit test. The phases are sequential gates, but work inside a phase runs in parallel under separate agents with disjoint file ownership (`docs/engineering/agents/work-packages.md`).

| Phase | Aim | Exit test |
|---|---|---|
| 0 Stabilise and prove | A live run works and the safe base is proven | Production resumed; one real case end to end on web and WhatsApp; red-team stub run has zero P0 and P1; live subset within the USD 0.45 cap passes; migrations 0023 to 0027 applied with a backup |
| 1 Trustworthy core | Evidence quality and safety are measurable | Source registry reviewed for priority Kenyan topics; Kenya claim set labels reviewed by an editor; baseline accuracy and unsafe-verdict counts published from real runs; confidence calibration plan executed as far as data allows |
| 2 Distinctive | Memory, graph and review | Claim memory answers repeats; graph shows related cases with entities; reviewer actions persisted and versioned; demo data present |
| 3 Reach | Media and channels | Voice notes and image provenance behind flags with evaluated accuracy; reports and export; newsroom workspace and API keys |
| 4 Sustain and learn | Cost, scale and own model | Credits live; observability with SLOs; consented dataset, evaluation gate and shadow mode running; first local model promoted for the lowest-risk task |

## 5. Measures of success

| Measure | Target for the pilot |
|---|---|
| Unsafe verdicts (decided in the wrong direction on reviewed claims) | 0 |
| Verdict agreement with an editor on the Kenya set, with counts shown | Reported, no target until labels are reviewed |
| Case completion rate when one provider is down | At least 95% in the failure tests |
| Median time to first answer on WhatsApp | Under 60 seconds for a preview; result time reported, not promised |
| Cost per completed case | Reported; hard cap per case and per day |
| Red-team gate | Zero P0 and zero P1 on every release |
| Users who understood the result in testing | At least 8 of 10 can say what was found and how sure Agent Zero is |

## 6. Non-goals for now
- Declaring truth with certainty. The product reports evidence strength.
- Judging claims about private individuals.
- Giving medical, legal or safety advice.
- Scraping social platforms or logging in as users.
- Training a model before there is consented, reviewed data and an evaluation gate.

## 7. Decisions needed from the owner
1. Resume production (Render API and worker) and take a database backup first.
2. Name an editor to review the source registry and the Kenya claim labels.
3. Confirm the emergency numbers used in the safety replies (999, 112, 1199, 116).
4. Decide consent and retention for stage-sample capture.
5. Decide the first newsroom or institution to pilot with.

## 8. Companion documents
- Architecture and diagrams: `docs/architecture/blueprint-v2.md`
- Data model and API: `docs/architecture/data-model-v2.md`, `docs/architecture/api-design-v2.md`
- Algorithms: `docs/architecture/algorithms/algorithms-v2.md`, `confidence-model.md`, `case-graph.md`
- Security and privacy: `docs/architecture/security-privacy-v2.md`
- Human-centred design: `docs/ux/human-centered-design-v2.md`
- Provider layer: `docs/decisions/ADR-013-provider-layer-and-model-independence.md`
- Identity and ownership: `docs/architecture/identity-and-services.md`
- Break-testing plan: `docs/engineering/plans/break-testing-and-hardening.md`
- Agent work packages and the SEOS manifest: `docs/engineering/agents/`
