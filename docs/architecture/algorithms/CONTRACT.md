# Algorithm and product contract (lead engineer, shared by all agents)

Principle: AI investigates, humans decide. Scores describe the evidence, they never declare truth.
Everything here is additive. The deterministic verdict in `verdict_policy.py` stays the authority
for the verdict label; the numeric score must never contradict it.

## Ownership (no agent edits another agent's files; need a change? append to `## Change requests` below)

| Agent | Owns |
|---|---|
| design | `docs/architecture/algorithms/*.md` (except this file's contract sections), `evals/calibration/` |
| confidence | `backend/app/modules/investigations/confidence.py`, its tests, minimal wiring in `findings_stage.py` and `schemas.py` |
| graph | `backend/app/modules/case_graph/**`, migration `0023_case_graph.py`, its tests, router registration in `main.py` |
| web | `frontend/src/**` (navigation, case page, graph view, confidence display) |
| chat | `backend/app/modules/conversations/**` (messages, intent handling, clarity) |

Rules: no git commit/push, no deploy, no touching the persistent local DB (use a throwaway DB or the
test fixtures), no secrets in output. Run only your own tests plus `ruff check` on your files.
Migration numbers: graph = 0023, confidence = 0024 (only if a column is truly needed; prefer existing JSON).

## 1. Confidence score (owner: confidence)

Per claim, over evidence items that are retrieved, not context-only, stance SUPPORTS/CONTRADICTS.

1. Item reliability r (probability a source of that tier is right when it takes a side):
   PRIMARY + authority_fits_claim 0.95, PRIMARY not fitting 0.80, AUTHORITATIVE_REFERENCE 0.90,
   REPUTABLE_REPORTING 0.80, UNKNOWN 0.60. Stale statistic: multiply log-odds weight by 0.5.
2. Independence: collapse items by `independence_group_id`; a group contributes only its strongest item.
   Never sum correlated sources.
3. Weight of a group: `w = ln(r / (1 - r))` (log-likelihood ratio).
4. Log-odds `L = sum(w over supporting groups) - sum(w over contradicting groups)`; prior 0 (neutral).
   `P(claim true) = 1 / (1 + e^-L)`.
5. Reported `confidence_score` (0-100) = how settled the evidence is, `100 * max(P, 1-P)`, scaled by a
   coverage factor `min(1, groups_total / 2)` so one lone source cannot exceed 100*max(P,1-P)*0.5+50 style
   overconfidence (design agent finalises the exact shrinkage and documents it).
6. Uncertainty: Beta posterior with alpha = 1 + sum(support group weights normalised), beta = 1 + sum(contradict),
   report an 80% credible interval `[low, high]` for P(true). Wide interval means thin evidence.
7. Consistency rule: score band must agree with the label. SUPPORTED/CONTRADICTED with HIGH label => score >= 80;
   INSUFFICIENT_EVIDENCE or NOT_VERIFIABLE => score is reported as `null` (do not fake a number).
8. Output also lists `drivers`: the top groups with direction and weight, in plain words, so a human can audit.

Result shape (finding gets optional `confidence_detail`, old fields unchanged):
```json
{"score": 87, "interval": [0.71, 0.96], "p_true": 0.93, "groups_for": 2, "groups_against": 0,
 "drivers": [{"group": "cbk.go.ke", "direction": "SUPPORTS", "weight": 2.94, "tier": "PRIMARY"}],
 "method": "logodds-v1"}
```

## 2. Case graph (owner: graph)

Scope: strictly one owner's cases (never link across users; privacy). Pure algorithm module `algorithms.py`
with no DB imports so it is unit-testable and benchmarkable.

Features per case: claim shingles (word 3-grams of normalized claim text), entities (capitalised
phrases/known orgs, v1 deterministic), source URLs (canonical), source domains (excluding ubiquitous ones
by IDF), claim type.

Candidate generation (avoid O(n^2)): inverted index feature -> cases; only pairs sharing at least one
feature are scored. Cost O(sum of posting-list sizes). Optional MinHash+LSH for shingles if n is large.

Component evidences between cases a, b, each in [0,1]:
- `shared_url`: 1 - exp(-sum idf(u)) over shared canonical URLs
- `shared_domain`: same with domain idf, capped at 0.6 (a domain alone is weak)
- `claim_sim`: cosine of TF-IDF shingle vectors
- `entity_overlap`: IDF-weighted Jaccard

Combined by noisy-OR so independent signals reinforce without exceeding 1:
`score(a,b) = 1 - prod(1 - lambda_k * e_k)` with lambda = {url 0.9, domain 0.6, claim 0.9, entity 0.7}.
Edge kept if score >= 0.35 (SUGGESTED); >= 0.7 labelled STRONG. Each edge stores `reasons` (component,
value, human text such as "Both cite cbk.go.ke"). Humans can CONFIRM or REJECT; rejected pairs are never re-suggested.
Clusters: connected components over edges >= threshold (union-find), cluster label = top shared feature.
Also expose a per-case "related cases" ranked list and per-cluster summary (size, verdict mix).

API (owner: graph, consumed by web):
- `GET /api/v1/graph` -> `{nodes:[{id, reference, title, status, verdict, confidence_score, cluster_id, created_at}],
  edges:[{id, source, target, score, strength:"SUGGESTED|STRONG", status:"SUGGESTED|CONFIRMED|REJECTED",
  reasons:[{kind, value, text}]}], clusters:[{id, label, size, case_ids}]}`
- `GET /api/v1/investigations/{id}/related` -> `{items:[{id, reference, score, reasons}]}`
- `POST /api/v1/graph/edges/{edge_id}/review` body `{decision:"CONFIRMED|REJECTED"}`
- `POST /api/v1/graph/rebuild` (owner scope, idempotent)

## 3. Web (owner: web)
Consume the API above (mock with local fixtures until graph lands; real shape is fixed here).
Goals: one clear top-level navigation (Check a claim, My cases, Graph, How it works, Account), case page shows
verdict + confidence score with interval and drivers + related cases, graph view with filters and click-an-edge
"why linked", plain language, no jargon, never present a score as proof.

## 4. Chat (owner: chat)
Make the WhatsApp agent understand people clearly: restate the claim in one line before checking, ask at most
one clarifying question, handle Kiswahili/Sheng/mixed text, show confidence as plain words with the number
secondary, offer "related earlier cases" when the graph reports any (feature-flag, read via a small port).

## Change requests
(append below, with agent name and reason)
- chat: (1) `backend/app/core/config.py` needs `whatsapp_related_cases_enabled: bool = False` (chat reads it with `getattr(..., False)` until it exists). (2) graph: implement `app.modules.conversations.related.RelatedCasesPort` (`related_cases(*, owner_id, investigation_id, limit) -> Sequence[RelatedCase]`, owner-scoped) and register it at start-up with `set_related_cases_provider(...)`. (3) confidence: chat reads `finding.confidence_detail` (dict or object with `score` 0-100) via `getattr`; it shows the number only for SUPPORTED/CONTRADICTED/PARTLY_TRUE and only if consistent with the HIGH/LOW label.
