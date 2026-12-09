#!/usr/bin/env python3
"""Synthetic benchmark for case-graph candidate generation (runtime, memory, edge quality).

All data is synthetic with planted "events" (groups of cases about the same story), so precision
and recall here describe the algorithm on this generator only, not real users.

    python3 evals/calibration/graph_bench.py --sizes 1000 10000 100000 --out evals/calibration/graph_bench.json
    python3 evals/calibration/graph_bench.py --one 10000          # single size (used internally, own process)
"""
from __future__ import annotations

import argparse
import json
import random
import resource
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from graph_ref import Corpus, clusters, naive_edges  # noqa: E402


def zipf_pick(rng: random.Random, n: int, s: float = 1.1) -> int:
    # inverse-CDF approximation of a Zipf-like law on [0, n)
    u = rng.random()
    return min(n - 1, int(n ** (u ** s) - 1)) if n > 1 else 0


def generate(n: int, seed: int = 11) -> tuple[list[dict], set[tuple[str, str]]]:
    rng = random.Random(seed)
    cases: list[dict] = []
    event_of: dict[str, int] = {}
    vocab, domains, entities = 30000, 3000, 8000
    event_id = 0
    i = 0

    def base_words(k=10):
        return [f"w{rng.randrange(vocab)}" if rng.random() < 0.5 else f"w{zipf_pick(rng, vocab)}" for _ in range(k)]

    def make(cid: str, words: list[str], urls: set[str], ents: set[str]) -> dict:
        sh = {" ".join(words[j:j + 3]) for j in range(len(words) - 2)}
        return {"id": cid, "shingles": sh, "entities": ents, "urls": urls}

    while i < n:
        in_event = rng.random() < 0.4 and n - i >= 2
        k = min(n - i, rng.choice([2, 2, 3, 3, 4, 5, 6])) if in_event else 1
        ev_words = base_words()
        ev_urls = [f"d{zipf_pick(rng, domains)}.ke/story{event_id}-{t}" for t in range(2)]
        ev_ents = {f"e{rng.randrange(entities, entities * 4)}", f"e{rng.randrange(entities, entities * 4)}"}
        for _ in range(k):
            cid = f"c{i}"
            words = [w if rng.random() > 0.15 else f"w{rng.randrange(vocab)}" for w in ev_words] if in_event else base_words()
            urls = {u for u in ev_urls if in_event and rng.random() < 0.6}
            for _ in range(rng.randint(0, 3)):
                urls.add(f"d{zipf_pick(rng, domains)}.ke/p{rng.randrange(n * 5)}")
            ents = {f"e{zipf_pick(rng, entities)}" for _ in range(rng.randint(0, 3))}
            if in_event and rng.random() < 0.7:
                ents |= ev_ents
            cases.append(make(cid, words, urls, ents))
            if in_event:
                event_of[cid] = event_id
            i += 1
        event_id += 1
    truth = set()
    by_event: dict[int, list[str]] = {}
    for cid, ev in event_of.items():
        by_event.setdefault(ev, []).append(cid)
    for members in by_event.values():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                truth.add(tuple(sorted((members[a], members[b]))))
    return cases, truth


def prf(edges: dict, truth: set, thr: float) -> dict:
    kept = {p for p, s in edges.items() if s >= thr}
    tp = len(kept & truth)
    return {"threshold": thr, "edges": len(kept), "tp": tp,
            "precision": round(tp / len(kept), 3) if kept else None,
            "recall": round(tp / len(truth), 3) if truth else None}


def cluster_quality(cases, edges, truth, thr) -> dict:
    ids = [c["id"] for c in cases]
    cl = clusters(ids, edges, thr)
    sizes = sorted((len(c) for c in cl), reverse=True)
    # Count without materialising all pairs: a giant cluster at 10k cases has tens of millions.
    where = {cid: k for k, c in enumerate(cl) for cid in c}
    npred = sum(len(c) * (len(c) - 1) // 2 for c in cl)
    tp = sum(1 for a, b in truth if a in where and where.get(a) == where.get(b))
    return {"threshold": thr, "clusters": len(cl), "largest": sizes[0] if sizes else 0,
            "pair_precision": round(tp / npred, 3) if npred else None,
            "pair_recall": round(tp / len(truth), 3) if truth else None}


def evaluate(cases, truth, corpus) -> dict:
    t1 = time.perf_counter()
    cand = corpus.candidate_pairs()
    t2 = time.perf_counter()
    edges = {}
    for pair, slot in cand.items():
        s, _ = corpus.score(pair, slot)
        if s >= 0.35:
            edges[tuple(sorted((cases[pair[0]]["id"], cases[pair[1]]["id"])))] = s
    t3 = time.perf_counter()
    n = len(cases)
    return {"candidates_s": round(t2 - t1, 2), "score_s": round(t3 - t2, 2),
            "candidate_pairs": len(cand), "pairs_ratio_vs_naive": round(len(cand) / (n * (n - 1) / 2), 6),
            "edges_ge_0.35": prf(edges, truth, 0.35), "edges_ge_0.70": prf(edges, truth, 0.70),
            "clusters_at_0.35": cluster_quality(cases, edges, truth, 0.35),
            "clusters_at_0.70": cluster_quality(cases, edges, truth, 0.70)}, edges


def run_one(n: int, naive: bool) -> dict:
    cases, truth = generate(n)
    t0 = time.perf_counter()
    contract = Corpus(cases)  # contract values: domain cap 0.6, one posting cap 400
    build = round(time.perf_counter() - t0, 2)
    top_dom = max(contract.df["domain"].values()) / n
    res_c, edges_c = evaluate(cases, truth, contract)
    out = {"n": n, "truth_pairs": len(truth), "build_index_s": build, "top_domain_share": round(top_dom, 3),
           "peak_rss_mb_contract": None, "contract": res_c}
    out["peak_rss_mb_contract"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 0)
    if naive:
        t4 = time.perf_counter()
        ne = naive_edges(cases, contract)
        out["naive_s"] = round(time.perf_counter() - t4, 2)
        out["naive_equals_indexed"] = set(ne) == set(edges_c) and all(abs(ne[k] - edges_c[k]) < 1e-9 for k in ne)
    proposed = Corpus(cases, max_posting=400, max_posting_domain=50, domain_cap=0.5)
    res_p, _ = evaluate(cases, truth, proposed)
    out["proposed"] = res_p
    out["peak_rss_mb_total"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 0)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", type=int, nargs="*", default=[1000, 10000, 100000])
    ap.add_argument("--one", type=int)
    ap.add_argument("--naive-up-to", type=int, default=2000)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.one:
        print(json.dumps(run_one(args.one, args.one <= args.naive_up_to)))
        return 0
    results = []
    for n in args.sizes:
        proc = subprocess.run([sys.executable, __file__, "--one", str(n), "--naive-up-to", str(args.naive_up_to)],
                              capture_output=True, text=True, check=True)
        r = json.loads(proc.stdout)
        results.append(r)
        print(json.dumps(r), flush=True)
    if args.out:
        args.out.write_text(json.dumps(results, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
