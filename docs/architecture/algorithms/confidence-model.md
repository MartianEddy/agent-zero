# Confidence model (`logodds-v1`)

Status: BUILT (`backend/app/modules/investigations/confidence.py`), reliabilities are priors, not fitted.
Reference implementation and checks: `evals/calibration/` (`confidence_ref.py`, `crosscheck_backend.py`,
`properties.py`, `calibrate.py`, `confidence_vectors.json`).

The score describes how settled the retrieved evidence is. It is not the probability that the claim is true and it
never overrides the label from `verdict_policy.assess_verdict`. Items marked **PROPOSED** are not implemented.

## 1. Inputs

One `EvidenceSignal` per retrieved passage: `stance`, `source_tier`, `independence_group_id`, `retrieved`,
`authority_fits_claim`, `is_stale`. Plus the claim type, the policy verdict and the HIGH/MEDIUM/LOW label.

An item is **eligible** only if all hold: `retrieved`; tier not in `{UNVERIFIED_SOCIAL, FACT_CHECK}`; stance is
`SUPPORTS` or `CONTRADICTS` (`CONTEXT` and `UNRELATED` are dropped); `independence_group_id` is non-empty and not
`"unknown"`.

## 2. Reliability table (priors)

`r` is the assumed probability that a source of that tier is right when it takes a side.

| Tier / condition | r | weight `w = ln(r/(1-r))` |
|---|---:|---:|
| PRIMARY and `authority_fits_claim` | 0.95 | 2.944 |
| PRIMARY, authority does not fit the topic | 0.80 | 1.386 |
| AUTHORITATIVE_REFERENCE | 0.90 | 2.197 |
| REPUTABLE_REPORTING | 0.80 | 1.386 |
| UNKNOWN | 0.60 | 0.405 |
| any other eligible tier (SECONDARY_AGGREGATOR) | 0.60 | 0.405 |
| stale statistic (`is_stale is True`) | weight x 0.5 | e.g. fitting primary 1.472 |

These numbers come from the contract, not from data. They encode an ordering (official > reference > press >
unregistered) and a rough strength. **No labelled evidence has been used to fit them.**

## 3. Algorithm

```
collapse(items):                       # independence
    for each eligible item i:
        g = i.independence_group_id
        keep per g the item with the largest weight;
        tie-break: CONTRADICTS beats SUPPORTS, then smaller evidence_id   # order independent
S = sum of w over kept groups with stance SUPPORTS
C = sum of w over kept groups with stance CONTRADICTS
L = S - C                              # log-odds, prior 0
P = sigmoid(L)                         # numerically stable form for L < 0
n = number of kept groups (both sides)
agree = P (SUPPORTED) | 1-P (CONTRADICTED) | max(P,1-P) (other verdicts)
cover = min(1, n/2)
raw   = 50 + (100*max(agree, 0.5) - 50) * cover
score = clamp(round(raw), band(label))   # HIGH 80-100, MEDIUM 60-79, LOW 0-59 (Python round: half to even)
verdict in {INSUFFICIENT_EVIDENCE, NOT_VERIFIABLE} or n == 0  ->  score = null, interval = null, p_true = null
interval = [q0.10, q0.90] of Beta(1 + S/ln(19), 1 + C/ln(19))       # ln(0.95/0.05) = ln 19 = 2.944
```

### Derivations

**Why log-odds.** Treat each independent group as a binary witness that is correct with probability `r` and
points at "true" or "false". With a neutral prior and conditional independence between groups, Bayes gives
`posterior odds = prior odds x prod LR_g` with `LR_g = r/(1-r)` for a supporting group and the inverse for a
contradicting one. Taking logs turns the product into the sum `L`. So a fitting primary alone yields `P = 0.95`,
two agreeing fitting primaries `P = sigmoid(5.889) = 0.9972`, one primary against one reputable outlet
`L = 2.944 - 1.386 = 1.558`, `P = 0.826`.

**Why collapse.** Two articles that copy one wire story are one observation. Summing both would count the same
error twice. Keeping only the strongest item per group makes the result invariant to duplicates (verified by
`properties.py`: `duplicate_invariant`). The assumption left over is that distinct groups are independent, which
is false when two publishers cite the same hidden source. The independence grouping (`build_independence_groups`)
only joins same-owner domains and `CITES`/`DUPLICATES` edges.

**Why shrink with coverage.** `P` from one group can be 0.95. A lone source is the case the product is most wary
of, so the score is pulled towards 50: with `n = 1` the settled part is halved. A single fitting primary gives
`50 + (95-50) x 0.5 = 72.5`, which rounds to 72. With `n >= 2` there is no shrinkage and the score is
`100*max(agree, 0.5)`.

**Why clamp to the label.** The label is the deterministic authority. Score and label must agree
(CONTRACT item 7). The clamp moves the number into the label's band: a two-outlet SUPPORTED (`raw` 94.1) shows as
79 because the label is MEDIUM.

**Interval.** Each group contributes `w / ln 19` pseudo-observations, so a top-tier group is one full count and a
reputable outlet 0.47. With a uniform Beta(1,1) start, the 10th and 90th percentiles give an 80% credible
interval. Thin evidence yields a wide interval: one fitting primary gives Beta(2,1) and `[0.32, 0.95]`.

## 4. Edge cases (as coded)

| Case | Result |
|---|---|
| No eligible group | `score/interval/p_true = null`, `groups_for = groups_against = 0` |
| Verdict INSUFFICIENT_EVIDENCE or NOT_VERIFIABLE | score, interval, p_true all `null` even when groups exist; drivers and group counts are still reported |
| Same group has both stances | only its strongest item counts; on equal weight the contradiction wins (V16) |
| Stronger supporting item hides a weaker contradiction in the same group | the contradiction vanishes from `L` and drivers |
| Label MEDIUM but net evidence contradicts a SUPPORTED verdict (V17) | `agree` < 0.5 is floored at 0.5, giving 50, then clamped up to 60. The number then overstates the evidence. |
| UNKNOWN-tier groups | counted in `L` at 0.405 each. `verdict_policy` instead requires an anchor group, so the policy can say INSUFFICIENT where `L` is positive (V13: p_true 0.69, score null) |
| PARTLY_TRUE | `agree = max(P, 1-P)`; the score measures settledness of the net direction, which is awkward for a mixed verdict |
| Same input in different order | identical output (V18) |
| Stale statistic | weight x 0.5, and `verdict_policy` refuses to let it settle a STATISTICAL claim |

## 5. Worked vectors

Source: `evals/calibration/confidence_vectors.json` (19 vectors). Notation: S/C stance, `*` fitting authority.

| Vector | Evidence | L | P(true) | Score | Interval | Note |
|---|---|---:|---:|---:|---|---|
| V01 | S primary* | 2.944 | 0.95 | 72 (MEDIUM) | [0.32, 0.95] | 72.5 shrunk by n=1 |
| V02 | S primary*, S primary* | 5.889 | 1.00 | 100 (HIGH) | [0.46, 0.97] | |
| V03 | V02 plus two duplicates in same groups | 5.889 | 1.00 | 100 | [0.46, 0.97] | identical to V02 |
| V04 | 3 independent primaries* | 8.833 | 1.00 | 100 | [0.56, 0.97] | |
| V05 | S reference work | 2.197 | 0.90 | 70 (MEDIUM) | [0.27, 0.94] | |
| V07 | S reputable x2 | 2.773 | 0.94 | 79 (MEDIUM) | [0.31, 0.95] | raw 94.1 clamped to 79 |
| V08 | S primary*, C reputable | 1.558 | 0.83 | 79 (MEDIUM) | [0.24, 0.88] | raw 82.6 clamped to 79 |
| V09 | C primary* x2 (CONTRADICTED) | -5.889 | 0.00 | 100 (HIGH) | [0.03, 0.54] | `P(true)` rounds to 0.0 but the interval upper bound is 0.54 |
| V10 | S primary*, C primary* | 0 | 0.50 | null | [0.20, 0.80] | INSUFFICIENT_EVIDENCE |
| V11 | S stale primary* | 1.472 | 0.81 | null | [0.22, 0.93] | INSUFFICIENT_EVIDENCE (stale cannot settle) |
| V13 | S unknown x2 | 0.811 | 0.69 | null | [0.16, 0.92] | INSUFFICIENT_EVIDENCE |
| V17 | S primary*, C reputable x3 (SUPPORTED, MEDIUM) | -1.214 | 0.23 | 60 | [0.17, 0.75] | floor then clamp, see section 4 |

All 19 are produced identically by the backend and the independent reference (section 7).

## 6. Honest limits

1. **Reliabilities are priors.** They are not estimated from outcomes. The score ranks evidence strength; it is not
   a calibrated probability.
2. **Too few labels.** `evals/calibration/REPORT-latest.md`: 40 labelled decided cases (SUPPORTED + CONTRADICTED)
   across `golden_claims.json` (42 cases) and `kenya_claims.json` (35 cases, all 35 labels still draft). About 200
   decided cases are needed (about 42 per bin for an 80% interval of +-10 points, over 5 bins). No live capture
   has been scored yet (the report records an OpenAI 401 blocking capture), so no accuracy figure exists.
3. **Interval inconsistency.** `P` comes from log-odds with prior 0, while the interval comes from a Beta with
   pseudo-counts. They disagree: V01 has `P = 0.95` sitting exactly on the upper edge of `[0.32, 0.95]`, and
   `properties.py` (3000 trials, seed 7) found `p_true` inside the reported interval in only 178 of 232 random
   non-empty cases (77%) for the coded interval.
   **PROPOSED v2 interval:** `[sigmoid(L - z s), sigmoid(L + z s)]`, `z = 1.2816`, `s = (pi/sqrt 3)/sqrt(1+n)`
   (the logistic prior has sd pi/sqrt 3). It contains `p_true` in 230 of 232 cases, and gives V01 `[0.79, 0.99]`,
   V02 `[0.99, 1.00]`, V17 `[0.10, 0.46]`. Containing `p_true` is a coherence property, not coverage of the
   truth. It must be checked against labels before use.
4. **Conditional independence across groups** is assumed; shared hidden sources are not detected.
5. **Group strength is one item.** A group's best item stands for the group, so one strong passage in a group
   with several contrary passages hides them.
6. **Floor and clamp are cosmetic when label and net evidence disagree** (V17).
7. **Stance errors.** `L` is only as good as the stance classifier (see `algorithms-v2.md` section 8). A wrong
   stance flips a term of the sum. Stance accuracy is not measured yet.
8. **No claim-type or language effect.** The same table applies to a statistic and a rumour, in English and in
   Kiswahili.

## 7. Cross-check

Command: `PYTHONPATH=backend backend/.venv/bin/python evals/calibration/crosscheck_backend.py`
Result at authoring time: `19/19 vectors agree with the backend` (score, p_true, interval, group counts, drivers).
V10 additionally reports "policy label would be MEDIUM" because the policy label for a conflicting pair is
independent of the score.

Property checks, `python3 evals/calibration/properties.py --trials 3000 --seed 7`: all held (adding a supporting
group raises P: 3000 checks; adding a contradicting group lowers P: 3000; duplicate invariance: 11195;
settledness monotone when supported: 1088; score in [0,100]: 3000; effective group count non-decreasing: 3000).

## 8. Calibration plan (PROPOSED)

Goal: turn the score from an ordering into a statement a user can rely on, or learn that it cannot be.

1. **Labels.** Use reviewed labels only: the human review outcome on a finding (editor confirms or changes the
   verdict), or fully reviewed rows from `evals/*.json`. Drafts do not count. Target: 200 decided cases to begin,
   1000 before isotonic. Record language, claim type and tier mix per case. Keep a held-out split that is never
   used to fit (stratified by claim type and language, split by claim, never by evidence item).
2. **Target.** Binary `y = 1` when the reviewed verdict equals the system's decided direction (SUPPORTED or
   CONTRADICTED). Two predictions are tested: score/100 against `y`, and `p_true` against the direction
   (`SUPPORTED = 1`, `CONTRADICTED = 0`).
3. **Reliability table.** Bins by predicted value (`calibrate.py` uses 0.5 to 1.0 in 5 bins), with count, observed
   rate, and Wilson 80% interval per bin.
4. **Metrics.** Brier score, expected calibration error (ECE, count-weighted bin gap), and the reliability table.
   Compare to the baselines "always the base rate" and "label-only (HIGH = 0.9, MEDIUM = 0.7)".
5. **Recalibration.** Fit `p' = sigmoid(a L + b)` (Platt, two parameters, from scikit-learn `LogisticRegression`)
   on log-odds `L`. Cheaper to fit and safe with 200 cases. Move to isotonic regression only at about 1000
   decided cases or more, since it overfits small samples. Better still, fit the reliabilities themselves: one
   parameter per tier in `L = sum_t beta_t * (net groups of tier t)`, with L2 shrinkage towards the current
   priors, so the table above becomes the prior and the data moves it only when evidence is strong.
6. **Acceptance thresholds (PROPOSED).** On the held-out set, with n >= 200 decided cases:
   ECE <= 0.05; Brier lower than both baselines; every reliability bin's Wilson 80% interval contains the bin
   midpoint, or the table is shown to users as ranges; band check: the lower Wilson bound of "label correct" for
   HIGH >= 0.90, for MEDIUM >= 0.70; zero unsafe verdicts (decided in the wrong direction) on the held-out set
   before the HIGH band is described as reliable. If thresholds fail, keep the score as an ordinal "evidence
   strength" and do not show it as a percentage.
7. **Monitoring.** Re-run `calibrate.py` per release with the new reviewed labels; alert when ECE rises by 0.03 or
   a band's observed rate falls below its threshold. Treat tier reliability changes as a versioned method
   (`logodds-v2`), stored in `method`, so old findings remain interpretable.
8. **Selection bias.** Labelled cases come from the review queue, which over-samples hard cases
   (see active learning, `algorithms-v2.md` section 18). Weight by inverse sampling probability or keep a random
   audit sample (PROPOSED: 10% of reviewed cases drawn uniformly).

## 9. Reproduce

```
PYTHONPATH=backend backend/.venv/bin/python evals/calibration/crosscheck_backend.py
python3 evals/calibration/properties.py --trials 3000 --seed 7
python3 evals/calibration/calibrate.py --inventory
python3 evals/calibration/calibrate.py --selftest
```
