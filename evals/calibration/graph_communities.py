#!/usr/bin/env python3
"""Compare ways of turning case-graph edges into clusters on the synthetic benchmark.

Uses the same generator and reference scorer as graph_bench.py ("now in code" settings: domain cap
0.5, domain posting cap 50). Methods: connected components (what the service does today) at 0.35 and
0.70, connected components of STRONG edges only, Louvain and asynchronous label propagation
(networkx) over edges >= 0.35 weighted by score. Pair precision/recall are over planted-event pairs.
Synthetic data only: it says how the methods behave, not what real accounts will see.

    python3 evals/calibration/graph_communities.py --n 1000 [--seed 11]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import networkx as nx  # noqa: E402
from graph_bench import generate  # noqa: E402
from graph_ref import Corpus, clusters  # noqa: E402


def pair_quality(groups: list[list[str]], truth: set) -> dict:
    where = {cid: k for k, g in enumerate(groups) for cid in g}
    npred = sum(len(g) * (len(g) - 1) // 2 for g in groups)
    tp = sum(1 for a, b in truth if a in where and where[a] == where.get(b))
    sizes = sorted((len(g) for g in groups), reverse=True)
    return {"groups": len(groups), "largest": sizes[0] if sizes else 0,
            "pair_precision": round(tp / npred, 3) if npred else None,
            "pair_recall": round(tp / len(truth), 3) if truth else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()
    cases, truth = generate(args.n, args.seed)
    corpus = Corpus(cases, max_posting=400, max_posting_domain=50, domain_cap=0.5)
    edges = {}
    for pair, slot in corpus.candidate_pairs().items():
        s, _ = corpus.score(pair, slot)
        if s >= 0.35:
            edges[tuple(sorted((cases[pair[0]]["id"], cases[pair[1]]["id"])))] = s
    ids = [c["id"] for c in cases]
    out = {"n": args.n, "edges_ge_0.35": len(edges)}
    out["components_0.35"] = pair_quality(clusters(ids, edges, 0.35), truth)
    out["components_0.70"] = pair_quality(clusters(ids, edges, 0.70), truth)
    g = nx.Graph()
    g.add_nodes_from(ids)
    for (a, b), s in edges.items():
        g.add_edge(a, b, weight=s)
    t0 = time.perf_counter()
    lou = [sorted(c) for c in nx.community.louvain_communities(g, weight="weight", seed=1) if len(c) >= 2]
    out["louvain_0.35"] = {**pair_quality(lou, truth), "seconds": round(time.perf_counter() - t0, 2)}
    t0 = time.perf_counter()
    lpa = [sorted(c) for c in nx.community.asyn_lpa_communities(g, weight="weight", seed=1) if len(c) >= 2]
    out["label_propagation_0.35"] = {**pair_quality(lpa, truth), "seconds": round(time.perf_counter() - t0, 2)}
    # Louvain on strong edges only
    gs = nx.Graph()
    gs.add_nodes_from(ids)
    for (a, b), s in edges.items():
        if s >= 0.70:
            gs.add_edge(a, b, weight=s)
    lou_s = [sorted(c) for c in nx.community.louvain_communities(gs, weight="weight", seed=1) if len(c) >= 2]
    out["louvain_0.70"] = pair_quality(lou_s, truth)
    # The code the service runs (case_graph.algorithms.clusters), to confirm it matches the table.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.modules.case_graph import algorithms as alg  # noqa: E402

    t0 = time.perf_counter()
    mine = alg.clusters(ids, [alg.Edge(a, b, sc, "SUGGESTED", ()) for (a, b), sc in edges.items()])
    out["service_clusters"] = {
        **pair_quality([list(c.case_ids) for c in mine], truth),
        "seconds": round(time.perf_counter() - t0, 2),
    }
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
