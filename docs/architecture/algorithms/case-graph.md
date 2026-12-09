# Case graph

Status: BUILT (`backend/app/modules/case_graph/algorithms.py`, `service.py`). Edge precision is measured only on
a synthetic generator (below); no real-user precision exists. Items marked **PROPOSED** are not implemented.

The graph tells a person which of their own cases look related and why. A link describes overlap in wording,
entities and cited sources. It never says a claim is true, and it never carries a verdict from one case to another.

## 1. Formal definition

Let `C = {c_1..c_n}` be the graph-eligible cases of **one account owner** (status COMPLETE or NEEDS_REVIEW, the
newest `MAX_CASES = 5000`). Each case has four feature sets:

| Kind | Feature | Source |
|---|---|---|
| shingle | word 3-grams of normalised claim text (`[a-z0-9]+('[a-z]+)?`, lower-cased); 2 words give one shingle | claim texts |
| entity | runs of capitalised words, acronyms (2+ capitals) and a short known-body list; sentence-initial single words ignored | claim texts |
| url | canonical URL: lower-case host without `www.`, no fragment, no `utm_*`/`fbclid`/`gclid`/... parameters, sorted query, no trailing slash | source URLs |
| domain | host part of each canonical URL | derived |

Document frequency `df_k(f)` is the number of cases containing feature `f` of kind `k`.
`idf_k(f) = ln(1 + n / df_k(f))`, always positive, larger for rarer features.

A feature is **unusable** (dropped from scoring) when it is ubiquitous (`n >= 20` and `df > 0.25 n`) or its posting
list exceeds a cap: **400** for shingles, entities and URLs, **50** for domains.

**Component evidences**, each in [0,1], for a pair `(a, b)`:

```
e_url(a,b)    = 1 - exp(-sum_{u in U_a ∩ U_b} idf_url(u))
e_domain(a,b) = min(0.5, 1 - exp(-sum_{d in D_a ∩ D_b, d not the host of a shared URL} idf_dom(d)))
e_claim(a,b)  = cos(x_a, x_b),   x_c[s] = (1 + ln count_c(s)) * idf_shingle(s)   over usable shingles
e_entity(a,b) = sum_{E_a ∩ E_b} idf(e) / ( sum_{E_a} idf + sum_{E_b} idf - sum_{E_a ∩ E_b} idf )
```

**Combination (noisy-OR):**

```
score(a,b) = 1 - (1 - 0.9 e_url)(1 - 0.6 e_domain)(1 - 0.9 e_claim)(1 - 0.7 e_entity)
```
that is `lambda = {url 0.9, domain 0.6, claim 0.9, entity 0.7}`, each `e` clipped to [0,1].
Independent signals reinforce and the score never exceeds 1. One signal alone gives at most `lambda`, so a domain
alone gives at most `0.6 x 0.5 = 0.30`, below the 0.35 threshold. This is the point of the domain cap (section 3).

**Edges.** `score >= 0.35`: SUGGESTED. `score >= 0.70`: STRONG. Each case keeps its best 25 edges; an edge survives
if it is in the top 25 of either end (`prune_per_case`), so the graph has at most `25 n` edges.
Every edge stores `reasons`: component, value, plain sentence ("Both cite cbk.go.ke"), the shared features.
Reasons below 0.05 are not shown.

**Clusters.** Connected components over all non-rejected edges (SUGGESTED, STRONG and CONFIRMED), size >= 2, found
with union-find (path compression, root = smallest id as string). Cluster label: the shared feature with the
largest sum of `lambda_kind x value` over the cluster's edges (a page shows as its domain).

## 2. Pseudocode

```
build_index(cases):
    for each case, each kind, each feature f: df[k][f] += 1; postings[k][f].append(case)
    mark unusable features (ubiquitous or posting too long)

score_pairs(cases, focus=None):
    pairs = {}                                 # only pairs that share a usable feature
    for kind, f, members in postings (len >= 2, usable):
        for (a,b) in pairs of members (or (focus, m) when focus given):
            pairs[(a,b)].record(kind, f)       # shingles also accumulate dot += w_a[f] * w_b[f]
    for (a,b), p in pairs:
        compute e_url, e_domain, e_claim, e_entity; score = noisy_or(...)
        keep if score >= threshold
    sort by (-score, ids); prune_per_case(k=25)

clusters(case_ids, edges): union-find over edges; label by top shared feature
```

`rebuild` recomputes the whole owner's edges (idempotent). `refresh_case_edges` recomputes only edges touching one
case when it completes; it uses the owner's current statistics, so a periodic `rebuild` keeps idf consistent.

## 3. Why the thresholds changed (measured)

The contract values (domain cap 0.6, no domain posting cap) were run on a synthetic 1000-case set
(`graph_bench.py`, 40% of cases belong to planted events of 2 to 6 cases, Zipf-distributed domains and entities).
One domain appears in 20.2% of cases (a hub, like a national newspaper).

Why precision collapses: a hub domain shared by 200 cases creates `200 x 199 / 2 = 19,900` pairs, each with a
domain evidence of `1 - exp(-idf)`; with `idf = ln(1 + 5) = 1.8` that is `e = 0.83`, capped at 0.6, and
`lambda x e = 0.36`, which alone passes 0.35. Add one weak shingle or entity match and the pair passes easily. The
hub then links everything that cites it, and union-find merges the whole hub into one cluster.

Changes now in code: (1) a domain shared by more than 50 cases is dropped as a news hub; (2) the domain evidence
is capped at 0.5, so a domain alone gives at most 0.30 and can never create an edge without a second signal.

### Benchmark results (run at authoring time, seed 11, `graph_bench.py --one N`)

`graph_bench.py` uses the independent reference `graph_ref.py`, not the backend module. Contract = domain cap 0.6, no domain
posting cap. Proposed = what the code now does (cap 0.5, domain posting cap 50). Precision and recall are over
the planted-event pairs, so they describe this generator only.

| n | truth pairs | variant | candidate pairs | edges >= 0.35 | precision | recall | edges >= 0.70 | precision | recall | candidates + scoring time |
|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,000 | 1,146 | contract | 55,476 | 41,853 | **0.023** | 0.853 | 969 | 0.785 | 0.664 | 0.41 s |
| 1,000 | 1,146 | now in code | 22,462 | 1,322 | **0.731** | 0.844 | 965 | 0.784 | 0.661 | 0.09 s |
| 10,000 | 11,178 | contract | 941,737 | 602,054 | 0.016 | 0.862 | 13,313 | 0.551 | 0.657 | 7.6 s |
| 10,000 | 11,178 | now in code | 426,139 | 18,456 | **0.521** | 0.860 | 13,306 | 0.551 | 0.656 | 2.5 s |

At 1,000 cases the indexed result equals the naive all-pairs result (`naive_equals_indexed: true`, naive 1.08 s).
Peak memory at 10,000 cases: 588 MB (both variants in one process). The 100,000 case run was not executed.
Candidate pairs as a share of the `n(n-1)/2` all-pairs count: 1k 11.1% (contract) and 4.5% (now in code); 10k 1.9% (contract) and 0.85% (now in code).

**What the numbers say.**
- The cap fixes the headline problem: precision at 0.35 rises from 2.3% to 73.1% at 1k and from 1.6% to 52.1% at 10k,
  at about the same recall (0.84 to 0.86).
- Precision falls as the corpus grows (73% to 52% at 0.35; 78% to 55% at 0.70). More cases means more chance
  overlaps among the Zipf-common features. A single account is unlikely to reach 10,000 cases, so 1k is the
  nearer regime, but this is a generator property, not a measurement of real accounts.
- **Clusters are still unreliable.** Connected components chain weak edges. At 0.35 in the 10k run the largest
  cluster has 2,051 cases (pair precision 0.005, recall 0.956). At 0.70: 1,598 clusters, largest 178, pair
  precision 0.155. At 1k now in code at 0.35: 131 clusters, largest 228, pair precision 0.039; at 0.70: 169
  clusters, largest 30, pair precision 0.533. The service builds clusters from all non-rejected edges including
  SUGGESTED ones, so it is exposed to this.
- The remaining false positives come from the generator's random overlaps (shared Zipf-head entities and
  domains). Whether the real corpus behaves like it is unknown.

### Clustering alternatives (measured, `graph_communities.py`, same synthetic data, edges >= 0.35 unless stated)

Pair precision and recall are over planted-event pairs. Connected components is what the service does today.

| n | method | clusters | largest | pair precision | pair recall |
|---:|---|---:|---:|---:|---:|
| 1,000 | connected components, >= 0.35 | 131 | 228 | 0.039 | 0.935 |
| 1,000 | connected components, >= 0.70 | 169 | 30 | 0.533 | 0.760 |
| 1,000 | Louvain, >= 0.35 (score-weighted) | 148 | 34 | 0.306 | 0.925 |
| 1,000 | Louvain, >= 0.70 | 170 | 22 | 0.596 | 0.758 |
| 1,000 | label propagation (networkx `asyn_lpa_communities`), >= 0.35 | 189 | 21 | **0.635** | 0.895 |
| 10,000 | connected components, >= 0.35 | 1,425 | 2,051 | 0.005 | 0.956 |
| 10,000 | connected components, >= 0.70 | 1,598 | 178 | 0.155 | 0.781 |
| 10,000 | Louvain, >= 0.35 | 1,474 | 134 | 0.118 | 0.952 |
| 10,000 | Louvain, >= 0.70 | 1,602 | 107 | 0.232 | 0.780 |
| 10,000 | label propagation, >= 0.35 | 1,933 | 69 | **0.384** | 0.895 |

On this data label propagation over the 0.35 graph gives the best trade-off: pair precision 0.635 (1k) and 0.384
(10k) against 0.039 and 0.005 for components, with recall 0.895 in both. It runs in 0.04 s (1k) and 0.58 s (10k).
Louvain keeps more recall but merges more. Even the best result at 10k is below 0.4, so clusters should be
shown as "possibly related groups", with the edges that bind them, and with a size cap.

**PROPOSED** (not implemented), in order: (1) replace connected components by label propagation (or Louvain
at resolution above 1) over non-rejected edges, with CONFIRMED edges forced to stay together and REJECTED edges
forced apart; (2) report a cluster only when its internal edge density `2E / (k(k-1))` is at least 0.3; (3) cap
displayed cluster size at 50 and show "many loosely related cases" above it. The result must be re-measured on
real reviewed edges (section 8) before the cluster view is described as reliable. The labels would be seeded
by the existing label rule (largest total shared-feature weight).

## 4. Complexity

| Step | Cost |
|---|---|
| Features | O(total text length) |
| Index | O(F), F = total feature occurrences |
| Pair walk | `sum_f |P_f|^2 / 2` over usable posting lists; worst case per list: 400 cases gives 79,800 pairs, a domain (cap 50) 1,225 |
| Scoring | O(candidate pairs x shared features) |
| Pruning | O(E log E) sort, then output <= 25 n edges |
| Clusters | O(E alpha(n)) |
| Memory | O(F + candidate pairs). 588 MB peak at 10k in the benchmark (reference implementation) |
| Focus refresh (one new case) | O(sum of posting lengths of that case's features) |

Because ubiquitous and long posting lists are dropped, the pair walk is bounded by about `F x 400`, not `n^2`.
Measured candidate share: 4.5% at 1k and 0.85% at 10k (now in code), so it shrinks as n grows.

## 5. Privacy scope

- Every query filters `Investigation.owner_id == account user`. Edges carry `owner_id`; review and related-case
  lookups return "not found" when the edge or case is not the caller's.
- Web and WhatsApp investigations belong to the same account, so one account has one graph across both channels.
  Nothing links across accounts, and idf is computed only from the owner's own corpus (no global statistics, so
  a rare phrase in your cases is not influenced by other people's cases).
- Reasons name only features present in the owner's own cases.
- Deleting a case removes it from the next rebuild; edges to cases not in the eligible set are skipped.
- Cross-account claim reuse (see CLAIM MEMORY in `algorithms-v2.md`) is a separate, opt-in design and must not
  read this graph.

## 6. Human review semantics

- New edges start SUGGESTED. A person can CONFIRM or REJECT (`POST /api/v1/graph/edges/{id}/review`).
- REJECTED: never re-created or changed by `rebuild` or `refresh` (`skipped_rejected`); excluded from related
  lists, clusters and, by default, the graph payload.
- CONFIRMED: kept even if the pair no longer scores; refreshed when it still scores; counts toward clusters.
- SUGGESTED rows that no longer qualify are deleted at the next sync.
- A decision is about the relationship between two cases, never about the truth of either claim.
- Reviews are the only ground truth for edges: they feed the measurement in section 8.

## 7. Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Hub domain or common entity | many weak edges | ubiquitous and posting caps, domain cap, idf |
| Giant connected component | meaningless cluster | PROPOSED density check, STRONG-only clustering (section 3) |
| Entity extraction is capitalisation based | misses lower-case names, Kiswahili forms, Sheng; picks up headline capitals | `_NOT_ENTITIES`, sentence-start rule; PROPOSED NER (section 11 of `algorithms-v2.md`) |
| Shingles are word 3-grams on surface text | paraphrase and translation do not match (a Kiswahili copy of an English claim has no shared shingle) | PROPOSED claim embeddings (CLAIM MEMORY) as an extra component |
| Same story, different sources | no shared URL, domain or wording, no edge | recall limit; embeddings |
| Near-duplicate cases from the same text | STRONG edge, expected | label the pair as repeat claim |
| Stale idf after many new cases | scores drift between `refresh` and `rebuild` | periodic rebuild |
| More than 5000 cases | oldest cases not linked | `MAX_CASES`; revisit with LSH |
| Rejected edge for a changed claim | never re-suggested | an explicit un-reject is not available |

## 8. Measuring edge precision and recall on real data (PROPOSED protocol)

1. **Labels.** Use human CONFIRM and REJECT decisions as labels. Because only high-scoring edges are shown, add a
   random audit: sample 100 SUGGESTED edges uniformly from each score band `[0.35,0.5)`, `[0.5,0.7)`, `[0.7,1]`
   (stratified), and show them to a reviewer without the score.
2. **Precision by band** = confirmed / (confirmed + rejected) with a Wilson 80% interval; report by component
   mix (url-only, claim-only, entity-only, multi-signal).
3. **Recall.** Sample cases, ask a reviewer to list related cases from a blind list of candidates drawn by a
   different method (embedding nearest neighbours plus keyword search plus random). Recall = edges found / related
   cases found by the reviewer. Pool the candidates so the metric is not limited by the graph's own blind spots.
4. **Threshold choice.** Pick the lowest threshold for which precision in the 0.35 band is >= 0.7 on at least 200
   reviewed edges (PROPOSED target); otherwise raise the SUGGEST threshold.
5. **Cluster quality.** Pair precision and recall of clusters against reviewed pairs, plus largest-cluster size.
   Accept a clustering rule only when no cluster exceeds 50 cases on the audit corpus unless reviewers confirm it.
6. **Synthetic regression.** Keep `graph_bench.py` at 1k and 10k as a regression test for the candidate generator
   (runtime and the `naive_equals_indexed` check). It does not replace real labels.

## 9. Reproduce

```
python3 evals/calibration/graph_bench.py --one 1000
python3 evals/calibration/graph_bench.py --one 10000     # about 20 s, about 600 MB
backend/.venv/bin/python evals/calibration/graph_communities.py --n 1000   # also --n 10000, about 9 s
```
`graph_bench.py` was edited at authoring time so cluster pair precision is counted without materialising every pair
(the previous version exhausted memory on a 9,000-case component at 10k). Results at 1k are unchanged by the edit.
