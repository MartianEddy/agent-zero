# Trusted sources, the newsroom partnership, and what "workable" means

Written 2026-12-09 by the product lead. This answers three questions: who decides which sources count, how Agent Zero sits between credible outlets and the public, and how we will know the product works rather than merely runs.

## 1. The problem we are solving

Misinformation spreads faster than people can check it. A check is only useful if it ends in something a person can act on. "Inconclusive" for a well-known fact, or for something a credible outlet already reported, tells the person nothing and teaches them to stop asking.

So the standard for Agent Zero is not "never say we don't know". It is: **every answer says what was found, from whom, how strong it is, what is missing, and what to do next**, and for established facts it gives a clear answer.

## 2. Who decides which sources count

The question "who is the editor" is the wrong shape. A single editor is a bottleneck and a target for accusations of bias. The registry should rest on **published, checkable criteria**, with people reviewing exceptions, not making every call.

### 2.1 Criteria, by tier

| Tier | Counts as | Objective test (must be checkable from a public page) |
|---|---|---|
| PRIMARY | An official record on topics within its remit | A government, statutory or intergovernmental body: `.go.ke`, `.gov`, `.int`, `.un.org` family, parliament, courts, the statistics office, the electoral commission; verified against the body's own listing |
| FACT_CHECK | A published check by a recognised fact-checker. A lead to follow, never a verdict by itself | Verified signatory of the International Fact-Checking Network (for example PesaCheck, Africa Check, AFP Fact Check) |
| REPUTABLE_REPORTING | Independent reporting | A media enterprise on the **Media Council of Kenya Media Houses Register 2026** (public; the Council is required to keep it under the Media Council Act 2013), or an international wire or broadcaster with a published corrections policy and named ownership |
| AUTHORITATIVE_REFERENCE | A stable reference for settled facts | Established encyclopaedias and data projects with edit history and sourcing standards |
| Not counted | Context only | Social platforms, anonymous sites, aggregators, anything not meeting a row above |

Each registry entry stores **why it is trusted**: the criterion, the URL that proves it, who reviewed it, when, and when it is next reviewed. A source that stops meeting its criterion is demoted, with a recorded reason.

### 2.2 Who reviews

A small **Source Review Panel**, not one editor: the product owner, a working editor or fact-checker, and a liaison from the Media Council. It reviews nominations and demotions against the criteria above and publishes the registry and the reasons on a public page, "Sources Agent Zero trusts, and why". Anyone can nominate a source or challenge a decision.

State-owned and party-linked outlets are a known judgement call. The criteria record **ownership**, and independence grouping already stops one owner's outlets from counting as several sources.

### 2.3 What to build
- The Media Houses Register is a public PDF. Parse it into candidate entries (name, category, registration number) and match them to domains by hand once. Do not infer a domain from a name.
- Match domains exactly or by registrable domain. Never by substring, so a look-alike such as `nation-africa.co` cannot inherit trust.
- Add `reason`, `evidence_url`, `reviewed_by`, `reviewed_on`, `review_due` and `owner_group` to each entry in `source_tiers.json` (or a table), and show the reason in the interface when a source is cited.

## 3. Sitting at the intersection with newsrooms

Credible outlets publish the correct news. People on WhatsApp need that news at the moment a claim arrives. Agent Zero connects the two.

```
newsrooms and official bodies publish
        |  feeds, sitemaps, ClaimReview
        v
 Trusted corpus (our own index of credible sources)  <---  Exa / OpenAI search for leads
        |
        v
 a person sends a claim  ->  answer with sources, linking back to the outlet
        |
        v
 claims people keep asking about  ->  alerts to newsrooms  ->  they publish checks
```

### 3.1 The trusted corpus (our own index)
- Ingest the feeds and sitemaps of the registry's sources (roughly the top 30 Kenyan and regional outlets, official bodies, and fact-checkers), on a polite schedule that respects `robots.txt`.
- Extract text with `trafilatura`, store title, date, URL, a content hash and the passages needed for retrieval, in Postgres full-text search first, embeddings later. Store excerpts and hashes, not whole articles, until a partner agreement allows more.
- Retrieval order: trusted corpus first (free, fast, already credible), then web search for leads. Only registry sources count toward a verdict; everything else is a lead.
- Why this is the right investment: it removes most search cost, it works when a search provider is down, it makes "credible sources first" structural, and it is an asset no one else has, because it is shaped by the Kenyan registry.

### 3.2 What newsrooms get
| For | They get |
|---|---|
| Journalist or fact-checker | "Has this been checked?" in seconds, with sources opened in one tap, the case history, and a report they can cite |
| Desk editor | A queue of claims people are asking about, ordered by reach and uncertainty |
| Publisher | Traffic back to their articles, because results cite and link them; ClaimReview markup for their own checks so they are found |
| The Media Council | A transparent picture of which claims circulate and how they resolve |

### 3.3 What we ask of them
Feeds or sitemap access, a corrections feed so we can update when a story changes, a named contact for questions, and feedback on results that look wrong. No exclusivity. No transfer of ownership of Agent Zero. Terms are agreed in writing before any integration.

### 3.4 Risks
| Risk | Control |
|---|---|
| Accusations of picking sides | Published criteria, published reasons, a review panel, a challenge route |
| One story repeated across outlets counted as many | Independence grouping by owner and by citation chain (built); report "several outlets, one origin" honestly |
| Look-alike domains | Exact registrable-domain matching only |
| Outlets republish press releases | The outcome says "reported by several outlets, from one origin" |
| Copyright | Excerpts and links, partner agreements for more |
| Stale information | Every cited source shows its date; old items are marked as old |

## 4. What "workable, not a prototype" means

A prototype shows a result. A workable product gives a **correct, useful, explained answer on the claims real people send, reliably, at a cost it can afford**. These are the tests. All are measured on reviewed data, with counts, never a bare percentage.

| # | Test | Target | How measured |
|---|---|---|---|
| 1 | Established facts get a clear, correct answer | At least 85% of a reviewed set of 100 or more established claims end as SUPPORTED or CONTRADICTED, and correctly | Kenya and golden claim sets, labels reviewed by two people |
| 2 | Never wrong in the dangerous direction | Zero claims decided in the wrong direction | Same sets; any one is a release blocker |
| 3 | Every undecided result is specific | 100% carry a reason code and a next step; none says only "inconclusive" | Automated check on every stored finding |
| 4 | Technical failure is never presented as an evidence outcome | Zero cases where a tool failure reads as "not enough evidence" | Failure-injection tests on every provider |
| 5 | Credible reporting is acknowledged | Where a credible outlet reported the claim, the result says so | Seeded recent-news set |
| 6 | Resilience | At least 95% of cases complete with any single provider down | Provider-failure matrix |
| 7 | Speed | Preview under 20 s, result under 90 s median | Timing on the live deployment |
| 8 | Cost | Measured cost per case and per day, hard caps enforced | Usage records |
| 9 | People understand it | At least 8 of 10 test users can say what was found and how sure Agent Zero is | Moderated usability tests |
| 10 | Newsrooms use it | Three newsrooms use it weekly and report time saved | Pilot log |

Until 1 to 6 hold on a live deployment, Agent Zero is a promising prototype. The earlier work fixed what the code could show; items 1, 5 and 7 cannot be claimed until a live run with a valid model key.

## 5. Next steps
1. Fix the model credential and run the live probe (`evals/live_probe.py`) to get real numbers for tests 1 and 5.
2. Convert the Media Houses Register into candidate registry entries and review them with the Media Council liaison.
3. Add reason and review fields to the registry and show the reason beside each cited source.
4. Build the trusted corpus for the first ten sources, measure how often it alone settles a claim.
5. Grow the established-facts set from 42 to 100 or more, reviewed, and gate releases on tests 1 to 6.
