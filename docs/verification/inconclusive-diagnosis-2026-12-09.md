# Why almost every check ended as "inconclusive": diagnosis

Date: 2026-12-09. Method: read the decision rules, ran real search for three well-known claims, fed the real results through the real verdict rules, and attempted a live end-to-end run. What was measured is separated from what is inferred.

## Summary

| # | Finding | Evidence | Effect | Status |
|---|---|---|---|---|
| 1 | The OpenAI key in `backend/.env` is rejected (HTTP 401, "Incorrect API key") | A read-only model listing call returned 401. The pipeline's first model call (claim extraction) failed with `AUTHENTICATION_FAILED` for all three probe claims | Every case stops before claims are extracted. The person sees a paused case or no result, which reads as "inconclusive". Cost: none, the call is rejected | **Measured. Not fixed: needs a valid key.** Whether the production key is the same is unknown |
| 2 | The verdict rules do not block good evidence | Real Exa results for three claims, with the stances and the proposed verdict assigned by hand as a competent model would label them, run through the real rules: capital of Kenya and the 2019 census reached SUPPORTED, "Mount Kenya is the tallest mountain" reached CONTRADICTED | If the model labels the evidence correctly, the rules give a decision. They are probably not the main cause for well-known facts | Measured for the rules only. Stance labelling by the real model is NOT measured |
| 3 | An extra, unregistered site that agrees lowered confidence | Capital-of-Kenya case: HIGH became MEDIUM when one unregistered site agreed | Penalised agreement | **Fixed**, with tests |
| 4 | All undecided results looked the same | A single credible report, one origin repeated by several outlets, credible sources disagreeing, only unregistered sites, nothing found, and unreadable pages all produced "Not enough evidence yet" | A credible outlet's report was shown as no answer; tool failure looked like an evidence outcome | **Fixed**: every result now has a specific headline, reason and next step (`outcome.py`) |
| 5 | Registry gaps | Real results from `capitalfm.africa`, `whc.unesco.org`, `kenya.unfpa.org` were UNKNOWN | Reputable and official sources not counted | **Partly fixed** (UN agencies, Africa CDC, Capital FM's new domain added). A review process is proposed in the strategy document |
| 6 | Local `.env` still sets `SOURCE_READER_PROVIDER=jina_reader` | Probe output | The new default (`trafilatura_then_jina`) is overridden locally | Owner to update `.env` |

## What was measured

**Search is not the problem.** For the three claims, Exa returned well-matched sources, including official ones.

| Claim | Best sources returned | Tier |
|---|---|---|
| Nairobi is the capital of Kenya | nairobi.go.ke, mfa.go.ke, Wikipedia | PRIMARY, PRIMARY, AUTHORITATIVE_REFERENCE |
| Population 47.6 million, 2019 census | knbs.or.ke (twice), nation.africa, capitalfm.africa | PRIMARY, PRIMARY, REPUTABLE_REPORTING, UNKNOWN |
| Mount Kenya is the tallest mountain in Africa | esa.int, whc.unesco.org, worldatlas.com | PRIMARY, UNKNOWN, UNKNOWN |

**The verdict rules decide correctly on that evidence** when the model's proposed verdict and the evidence stances are right (SUPPORTED, SUPPORTED, CONTRADICTED respectively). In this test the stances and verdicts were set by hand, so it shows the rules allow a decision. It does not show the model would label the evidence that way. They hold a verdict back, correctly, when only one reputable outlet or only unregistered sites support a claim. That is where the gap in explanation was.

## What is NOT measured (needs a valid key)

These could still be causes. None can be confirmed without a live run, and none should be guessed at.
1. **Stance labelling by the model.** The policy only counts passages the model labels as supporting or challenging.
2. **The passage filter.** A passage that does not mention the claim's subject is demoted to context. Over-strictness here would turn good pages into "nothing countable".
3. **Reading pages.** Jina quota or authentication failures, or pages that need JavaScript, leave sources unread. The local reader (`trafilatura`) is now first and records a "needs JavaScript" reason; its real-world hit rate on Kenyan sites is unmeasured.
4. **Time and call budgets.** A case deadline or the four-call model budget can cut the reasoning step short.
5. **Claim typing.** Whether the model labels "Nairobi is the capital" as a settled fact (one authoritative source suffices) or an event (two independent sources needed).

## How to settle it

1. Provide a valid OpenAI key (`backend/.env`), or any OpenAI-compatible endpoint via `OPENAI_BASE_URL` and a model name.
2. Run `cd backend && PYTHONPATH=. .venv/bin/python ../evals/live_probe.py --confirm-spend --cap 0.30`. It runs three well-known claims on an in-memory database, prints every stage (claims and types, searches, sources and why any were not read, evidence with tier and stance, the finding with its reason), stops when the estimated cost reaches the cap, and saves `docs/verification/live-probe-latest.json`. Prices in `evals/redteam/prices.json` are deliberately high placeholders, so the estimate is an upper bound.
3. Read which stage loses the evidence, then fix that stage.

## What changed in the product

- `verdict_policy.py`: corroboration by an unregistered site no longer lowers confidence.
- `outcome.py` (new): fourteen specific outcomes, each with a headline, a reason and a next step. Technical failures are flagged `technical` and never described as evidence outcomes.
- `findings_stage.py`: stores the outcome with every finding (`confidence_detail.outcome`), exposed by the API.
- WhatsApp results lead with the specific reason for an undecided result. The web result card shows the reason and next step, and a "What supports it / What challenges it" panel with the claim's words highlighted in each passage.
- Registry: UN agencies, Africa CDC and Capital FM's new domain added.
- Tests: 22 backend tests for outcomes and the confidence fix, 7 frontend tests for highlighting and outcome reading.
