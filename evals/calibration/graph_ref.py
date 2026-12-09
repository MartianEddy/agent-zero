"""Reference implementation of case-graph candidate generation and scoring.

Standard library only. Written from docs/architecture/algorithms/case-graph.md so it can be
compared with backend/app/modules/case_graph/algorithms.py. Input cases are dicts:

    {"id": str, "shingles": set[str], "entities": set[str], "urls": set[str]}

``urls`` are already canonical ("host/path"); the domain is the part before the first "/".
"""

from __future__ import annotations

import math
from collections import defaultdict

LAMBDA = {"url": 0.9, "domain": 0.6, "claim": 0.9, "entity": 0.7}
DOMAIN_CAP = 0.6
SUGGEST, STRONG = 0.35, 0.70
UBIQUITOUS_SHARE, UBIQUITOUS_MIN_N = 0.25, 20


def domain_of(url: str) -> str:
    return url.split("/", 1)[0]


def noisy_or(e: dict[str, float]) -> float:
    rest = 1.0
    for k, v in e.items():
        rest *= 1.0 - LAMBDA[k] * min(1.0, max(0.0, v))
    return 1.0 - rest


def idf(n: int, df: int) -> float:
    return math.log(1.0 + n / max(1, df))


class Corpus:
    def __init__(self, cases: list[dict], max_posting: int = 400, max_posting_domain: int | None = None,
                 domain_cap: float = DOMAIN_CAP):
        self.cases = cases
        self.domain_cap = domain_cap
        n = self.n = len(cases)
        self.kinds = ("url", "domain", "shingle", "entity")
        self.df = {k: defaultdict(int) for k in self.kinds}
        self.post = {k: defaultdict(list) for k in self.kinds}
        self.domains = []
        for pos, c in enumerate(cases):
            doms = {domain_of(u) for u in c["urls"]}
            self.domains.append(doms)
            for kind, feats in (("url", c["urls"]), ("domain", doms), ("shingle", c["shingles"]),
                                ("entity", c["entities"])):
                for f in feats:
                    self.df[kind][f] += 1
                    self.post[kind][f].append(pos)
        cap_dom = max_posting if max_posting_domain is None else max_posting_domain
        self.dropped = {k: set() for k in self.kinds}
        for kind in self.kinds:
            cap = cap_dom if kind == "domain" else max_posting
            for f, d in self.df[kind].items():
                if (n >= UBIQUITOUS_MIN_N and d > UBIQUITOUS_SHARE * n) or d > cap:
                    self.dropped[kind].add(f)
        self.idf = {k: {f: idf(n, d) for f, d in self.df[kind].items()} for k, kind in zip(self.kinds, self.kinds)}
        # tf-idf vectors (set-valued claims: tf = 1) and their norms, usable shingles only
        self.norm = []
        for c in cases:
            self.norm.append(math.sqrt(sum(self.idf["shingle"][s] ** 2 for s in c["shingles"]
                                           if s not in self.dropped["shingle"])))
        self.ent_total = []
        for c in cases:
            self.ent_total.append(sum(self.idf["entity"][e] for e in c["entities"]
                                      if e not in self.dropped["entity"]))

    def candidate_pairs(self) -> dict[tuple[int, int], dict]:
        """Accumulator join over the inverted index: touches only pairs sharing a usable feature."""
        acc: dict[tuple[int, int], dict] = defaultdict(lambda: {"url": [], "domain": [], "dot": 0.0, "ent": 0.0, "ent_n": 0})
        for kind in self.kinds:
            for f, members in self.post[kind].items():
                if len(members) < 2 or f in self.dropped[kind]:
                    continue
                w = self.idf[kind][f]
                for i in range(len(members)):
                    a = members[i]
                    for j in range(i + 1, len(members)):
                        slot = acc[(a, members[j])]
                        if kind == "url":
                            slot["url"].append(f)
                        elif kind == "domain":
                            slot["domain"].append(f)
                        elif kind == "shingle":
                            slot["dot"] += w * w
                        else:
                            slot["ent"] += w
                            slot["ent_n"] += 1
        return acc

    def score(self, pair: tuple[int, int], slot: dict) -> tuple[float, dict[str, float]]:
        a, b = pair
        e: dict[str, float] = {}
        if slot["url"]:
            e["url"] = 1.0 - math.exp(-sum(self.idf["url"][u] for u in slot["url"]))
        covered = {domain_of(u) for u in slot["url"]}
        doms = [d for d in slot["domain"] if d not in covered]
        if doms:
            e["domain"] = min(self.domain_cap, 1.0 - math.exp(-sum(self.idf["domain"][d] for d in doms)))
        if slot["dot"] > 0 and self.norm[a] * self.norm[b] > 0:
            e["claim"] = min(1.0, slot["dot"] / (self.norm[a] * self.norm[b]))
        if slot["ent_n"]:
            union = self.ent_total[a] + self.ent_total[b] - slot["ent"]
            e["entity"] = slot["ent"] / union if union > 0 else 0.0
        return noisy_or(e), e

    def edges(self, threshold: float = SUGGEST) -> dict[tuple[str, str], float]:
        out = {}
        for pair, slot in self.candidate_pairs().items():
            s, _ = self.score(pair, slot)
            if s >= threshold:
                ia, ib = self.cases[pair[0]]["id"], self.cases[pair[1]]["id"]
                out[tuple(sorted((ia, ib)))] = s
        return out


def naive_edges(cases: list[dict], corpus: Corpus, threshold: float = SUGGEST) -> dict[tuple[str, str], float]:
    """O(n^2) baseline with the same scoring (set intersections). Used for equivalence and timing."""
    out = {}
    n = len(cases)
    for a in range(n):
        ca = cases[a]
        for b in range(a + 1, n):
            cb = cases[b]
            slot = {"url": [], "domain": [], "dot": 0.0, "ent": 0.0, "ent_n": 0}
            slot["url"] = [u for u in ca["urls"] & cb["urls"] if u not in corpus.dropped["url"]]
            slot["domain"] = [d for d in corpus.domains[a] & corpus.domains[b] if d not in corpus.dropped["domain"]]
            for s in ca["shingles"] & cb["shingles"]:
                if s not in corpus.dropped["shingle"]:
                    slot["dot"] += corpus.idf["shingle"][s] ** 2
            for e in ca["entities"] & cb["entities"]:
                if e not in corpus.dropped["entity"]:
                    slot["ent"] += corpus.idf["entity"][e]
                    slot["ent_n"] += 1
            if not (slot["url"] or slot["domain"] or slot["dot"] or slot["ent_n"]):
                continue
            s, _ = corpus.score((a, b), slot)
            if s >= threshold:
                out[tuple(sorted((ca["id"], cb["id"])))] = s
    return out


class UnionFind:
    def __init__(self):
        self.p: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        r = x
        while self.p[r] != r:
            r = self.p[r]
        while self.p[x] != r:
            self.p[x], x = r, self.p[x]
        return r

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def clusters(ids: list[str], edges: dict[tuple[str, str], float], min_score: float = SUGGEST) -> list[list[str]]:
    uf = UnionFind()
    for i in ids:
        uf.find(i)
    for (a, b), s in edges.items():
        if s >= min_score:
            uf.union(a, b)
    groups: dict[str, list[str]] = defaultdict(list)
    for i in ids:
        groups[uf.find(i)].append(i)
    return [sorted(g) for g in groups.values() if len(g) > 1]
