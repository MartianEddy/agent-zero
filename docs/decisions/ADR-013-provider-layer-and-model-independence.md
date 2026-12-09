# ADR-013: Interchangeable providers, failure isolation, and a path to our own model

**Status:** Accepted by the product owner on 2026-12-09 (direction). Search and reader layers and model failover implemented the same day.
**Supersedes in part:** ADR-004 ("no provider failover"). Search providers are still additive, and now each one is isolated by a circuit breaker.

## Context

Agent Zero depended on named vendors: Exa and OpenAI web search hard-coded in the search stage, Jina Reader for pages, and one OpenAI model class for every model task. A vendor outage, a revoked key or an exhausted quota stopped or degraded every case, and the pipeline had to be edited to add a provider. The owner wants a system that keeps working when one tool fails, that can use several tools at once, and that can later run on a model we train ourselves on a dedicated GPU server.

## Decision

Each capability has several providers behind one small interface, a registry, and a circuit breaker. The pipeline asks for a capability, not a vendor.

| Capability | Providers today | How they combine | Where |
|---|---|---|---|
| Discovery (search) | Exa, OpenAI web search (core, always planned). Google Fact Check, GDELT (optional, off unless configured) | All planned providers run for a query. Any one failing is recorded as a limitation and the rest carry on. | `providers/discovery.py` |
| Page reading | Local `trafilatura`, Jina Reader | An ordered chain chosen by `SOURCE_READER_PROVIDER`. The first reader that can read the page wins. | `providers/reader.py` |
| Model tasks | Primary (hosted OpenAI), optional fallback (any OpenAI-compatible server: local Ollama, another vendor, or our own model) | Primary first. On unavailable, rate limit, quota, auth, timeout or unusable output, the next backend tries. | `ModelGateway._structured_call` |

### Rules that apply to all three
1. **Failures are isolated.** A provider that fails three times in a row is skipped for 60 seconds (circuit breaker), then given one probe call. Failures that describe the request, not the provider (bad request, a page that needs JavaScript, a 404), never count against a provider. A provider with a breaker open is recorded as "paused", not silently dropped, so the result shows what was and was not used.
2. **A single provider behaves exactly as before.** The breaker only matters when there is an alternative. With one model backend, errors propagate unchanged.
3. **Leads are not evidence.** Every discovery provider returns candidates. Only retrieved, validated page text can affect a finding. Sources found through the fact-check database always count as `FACT_CHECK` (context only), whatever their domain.
4. **Weaker models do not silently do critical work.** A fallback model serves only the purposes listed in `MODEL_FALLBACK_PURPOSES` (default: WhatsApp conversation and claim extraction). Evidence reasoning, hosted web search and image analysis stay on the primary until a fallback has passed the evaluation gate below.
5. **Everything records who answered.** Usage records, search traces and results carry the provider and model, so any output can be traced and any dataset can be filtered by source.
6. **Unsafe input never moves between providers.** An unsafe URL stops the reader chain.
7. **Adding a provider is one registry entry.** No stage is edited.

### Configuration
- Search: `EXA_API_KEY`, `OPENAI_API_KEY` (core); `GOOGLE_FACTCHECK_API_KEY`, `GDELT_SEARCH_ENABLED` (optional).
- Reading: `SOURCE_READER_PROVIDER` = `jina_reader` | `trafilatura` | `trafilatura_then_jina`.
- Models: `OPENAI_BASE_URL` (move the primary to another OpenAI-compatible server), and the fallback: `MODEL_FALLBACK_MODEL`, `MODEL_FALLBACK_BASE_URL`, `MODEL_FALLBACK_API_KEY`, `MODEL_FALLBACK_NAME`, `MODEL_FALLBACK_PURPOSES`.

### Limits of this version
- Breaker state is per process. Each API and worker process learns on its own. A shared view (Redis) is a later change inside `providers/health.py` only.
- The fallback must speak the OpenAI Responses API through the Agents SDK. Whether a given local server does must be checked per server; a chat-completions adapter is the next step if not.
- Search results are not yet ranked or merged across providers beyond URL de-duplication.

## Path to our own model

We do not train anything now: there is no GPU and, more importantly, not enough labelled data. The layer above makes the later step cheap, because the product already routes by purpose and records who answered. The steps, in order:

1. **Collect the right data now, with consent.** `CAPTURE_STAGE_SAMPLES` already stores redacted prompts and outputs per stage. Turn it on only after the consent and retention decision (open question). Add reviewer corrections once the human-review action is persisted: a person correcting a verdict is the highest-value label.
2. **Build evaluation before training.** The Kenya and golden claim sets (77 claims, labels still draft) plus the red-team scenarios become the gate. Targets are stated in advance, and "decided in the wrong direction" must be zero.
3. **Shadow mode.** When a candidate model exists, run it beside the primary on a sample of real tasks, store both outputs, and show nothing to users. Compare against reviewed labels.
4. **Promote by purpose, not all at once.** Start with the lowest-risk purpose (claim extraction, conversation routing), move it to the fallback list, then to primary only after it beats the gate. Evidence reasoning is last.
5. **Train.** Fine-tune an open-weight multilingual model (Qwen or Gemma class, both list Swahili support at some level) on reviewed data, with Kiswahili and Sheng examples added deliberately.

Cautions to settle before step 5:
- **Hosted-model outputs as training data.** Provider terms may restrict using outputs to build competing models. Read the current OpenAI terms before distilling from them. Human-reviewed labels and outputs from open-weight models carry no such question.
- **Source text.** Store excerpts and hashes, not whole articles, and check licences before including page text in a training set.
- **Personal data.** Messages come from real people. Redaction, consent and a deletion path come first.

## Consequences
- One failing vendor no longer stops a case. The result says what was unavailable.
- Cost can be reduced by moving cheap tasks to a local model, without touching pipeline code.
- More configuration surface, and more states to test. Tests cover the breaker, the registry, reader chain, and model failover; each failure mode is a test.
- Exa and OpenAI search stay in place. Replacing either needs a side-by-side evaluation first.

## Rollback
Every new setting is optional and off by default. Remove the optional keys and the system behaves as before. The breaker can be neutralised by setting its threshold high in `providers/health.py`.
