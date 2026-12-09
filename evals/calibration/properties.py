#!/usr/bin/env python3
"""Randomised checks of the monotonicity / duplicate-invariance claims in confidence-model.md.

    python3 evals/calibration/properties.py [--trials 20000] [--seed 7]
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from confidence_ref import assess  # noqa: E402

TIERS = ["PRIMARY", "AUTHORITATIVE_REFERENCE", "REPUTABLE_REPORTING", "UNKNOWN", "SECONDARY_AGGREGATOR"]


def rand_item(rng: random.Random, i: int, groups: list[str], stance: str | None = None) -> dict:
    return {
        "id": f"e{i}", "stance": stance or rng.choice(["SUPPORTS", "CONTRADICTS"]),
        "tier": rng.choice(TIERS), "group": rng.choice(groups), "fits": rng.random() < 0.5,
        "stale": rng.choice([None, False, True]),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    counts = {"new_group_support_raises_p": 0, "new_group_contradict_lowers_p": 0,
              "duplicate_invariant": 0, "settled_monotone_when_supported": 0,
              "score_in_range": 0, "n_eff_nondecreasing": 0}
    tally = {"n": 0, "v1_contains_p": 0, "v2_contains_p": 0}
    for t in range(args.trials):
        base_groups = [f"g{k}" for k in range(rng.randint(0, 6))]
        items = [rand_item(rng, i, base_groups) for i in range(rng.randint(0, 8))] if base_groups else []
        before = assess(items, intervals=False)
        sample = t % 10 == 0
        # 1. a new independent supporting group never lowers p_true; contradicting never raises it
        new_sup = rand_item(rng, 99, ["NEW"], "SUPPORTS")
        after = assess(items + [new_sup], intervals=False)
        assert after.p_true > before.p_true, ("support", items, new_sup)
        counts["new_group_support_raises_p"] += 1
        new_con = dict(new_sup, stance="CONTRADICTS")
        assert assess(items + [new_con], intervals=False).p_true < before.p_true
        counts["new_group_contradict_lowers_p"] += 1
        assert after.n_eff >= before.n_eff - 1e-12
        counts["n_eff_nondecreasing"] += 1
        # 2. settledness never falls when support is added to an already supported-leaning case
        if before.L >= 0 and after.L >= 0 and (before.groups_for + before.groups_against) > 0:
            assert after.settled_raw >= before.settled_raw - 1e-9, ("settled", items, new_sup)
            counts["settled_monotone_when_supported"] += 1
        # 3. a correlated duplicate (same group, weight <= group winner; strictly < if opposite stance)
        if items:
            tgt = rng.choice(items)
            for _ in range(5):
                dup = dict(tgt, id="dup")
                # same group, same tier, same stance, maybe a weaker stale flag: weight <= winner
                if rng.random() < 0.5:
                    dup["stale"] = True if tgt["stale"] is not True else True
                    dup["fits"] = False if tgt["tier"] == "PRIMARY" and tgt["fits"] else tgt["fits"]
                cand = assess(items + [dup], intervals=sample)
                ref = assess(items, intervals=sample)
                # a weaker-or-equal same-stance item can never change anything
                from confidence_ref import item_weight
                wd, wt = item_weight(dup), item_weight(tgt)
                if wd is not None and wt is not None and wd <= wt:
                    same_stance_ok = dup["stance"] == tgt["stance"]
                    if same_stance_ok:
                        assert (cand.L, cand.n_eff, cand.score, cand.interval if sample else 0, cand.interval_v2 if sample else 0) == \
                               (ref.L, ref.n_eff, ref.score, ref.interval if sample else 0, ref.interval_v2 if sample else 0), ("dup", items, dup)
                        counts["duplicate_invariant"] += 1
        r = assess(items, intervals=sample)
        assert r.score is None or 50 <= r.score <= 100
        if sample:
            if r.groups_for + r.groups_against:
                tally["n"] += 1
                tally["v1_contains_p"] += r.interval[0] <= r.p_true <= r.interval[1]
                tally["v2_contains_p"] += r.interval_v2[0] <= r.p_true <= r.interval_v2[1]
            assert 0.0 <= r.interval[0] <= r.interval[1] <= 1.0 and 0.0 <= r.interval_v2[0] <= r.interval_v2[1] <= 1.0
        counts["score_in_range"] += 1
    print(f"all properties held; trials={args.trials} seed={args.seed}")
    for k, v in counts.items():
        print(f"  {k}: {v} checks")
    print(f"  p_true inside the reported interval, random non-empty cases (n={tally['n']}): "
          f"v1 as coded {tally['v1_contains_p']}, v2 proposed {tally['v2_contains_p']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
