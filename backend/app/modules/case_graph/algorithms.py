"""Case graph algorithms. Pure functions: no database, no network, no clock.

Given the features of one owner's cases, find which cases are related and say why.

Pipeline (contract section 2):
1. ``extract_features``: claim shingles, entities, canonical URLs, domains, claim type.
2. ``build_index``: document frequency per feature, idf, and an inverted index
   feature -> cases. Features that appear in a large share of cases carry no information
   and are dropped (``is_ubiquitous``).
3. ``score_pairs``: walks the posting lists once. Only pairs that share at least one
   feature are ever touched, so cost is the sum of posting-list sizes (squared per list),
   not n^2 over all cases. Each posting list is capped at ``MAX_POSTING``.
4. Component evidences in [0, 1] are combined by noisy-OR.
5. ``clusters``: label-propagation communities over kept edges (connected components
   chain into one giant cluster). ``centrality`` and ``detect_bursts`` add per-case hints.

Scores describe overlap in evidence. They never say a claim is true.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

import networkx as nx

# Contract constants.
LAMBDA = {"shared_url": 0.9, "shared_domain": 0.6, "claim_sim": 0.9, "entity_overlap": 0.7}
# Lowered from the contract's 0.6 after the 1k-case benchmark (evals/calibration/graph_bench.py):
# a domain alone must stay a weak signal.
DOMAIN_CAP = 0.5
SUGGEST_THRESHOLD = 0.35
STRONG_THRESHOLD = 0.7
SHINGLE_SIZE = 3

# A feature present in more than this share of cases (once the corpus is big enough to
# judge) tells us nothing about two cases being related.
UBIQUITOUS_SHARE = 0.25
UBIQUITOUS_MIN_CASES = 20
# Hard bound on one posting list so a single common feature cannot make the walk quadratic.
MAX_POSTING = 400
# A domain shared by more cases than this is a news hub, not evidence of a relationship.
MAX_POSTING_DOMAIN = 50
# Components below this are not worth showing a person.
MIN_REASON_VALUE = 0.05
# Each case keeps its best links; an edge survives if it is in the top K of either end.
MAX_EDGES_PER_CASE = 25

CaseId = Hashable

_TRACKING_PARAMS = {"fbclid", "gclid", "igshid", "mc_cid", "mc_eid", "ref", "ref_src", "s", "si"}
_WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’&.-]*")
_KNOWN_ORGS = {
    "cbk",
    "kra",
    "iebc",
    "who",
    "imf",
    "un",
    "unicef",
    "nhif",
    "sha",
    "knbs",
    "dci",
    "ntsa",
    "safaricom",
    "kplc",
    "kenya power",
    "world bank",
    "central bank of kenya",
    "nairobi",
    "kenya",
}
_CONNECTORS = {"of", "for", "wa", "ya", "la", "za", "de"}
_NOT_ENTITIES = {
    "the",
    "this",
    "that",
    "these",
    "those",
    "a",
    "an",
    "it",
    "is",
    "are",
    "was",
    "were",
    "he",
    "she",
    "they",
    "we",
    "i",
    "you",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "and",
    "or",
    "but",
    "if",
    "as",
    "by",
    "with",
    "from",
    "has",
    "have",
    "had",
    "will",
    "new",
    "breaking",
    "viral",
    "share",
    "please",
    "fake",
    "true",
    "false",
    "yes",
    "no",
    "not",
    "all",
    "some",
    "every",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
}


# ---------------------------------------------------------------- features


@dataclass(frozen=True)
class CaseFeatures:
    case_id: CaseId
    shingles: Mapping[str, int] = field(default_factory=dict)  # shingle -> count
    entities: frozenset[str] = frozenset()
    urls: frozenset[str] = frozenset()  # canonical
    domains: frozenset[str] = frozenset()
    claim_type: str = ""


@dataclass(frozen=True)
class Reason:
    kind: str  # shared_url | shared_domain | claim_sim | entity_overlap
    value: float
    text: str
    features: tuple[str, ...] = ()  # the shared items behind it, used to label clusters


@dataclass(frozen=True)
class Edge:
    a: CaseId
    b: CaseId
    score: float
    strength: str  # SUGGESTED | STRONG
    reasons: tuple[Reason, ...]


def normalize_words(text: str) -> list[str]:
    return _WORD.findall(text.lower().replace("’", "'"))


def shingles_of(text: str, size: int = SHINGLE_SIZE) -> Counter[str]:
    """Word n-grams. Text shorter than ``size`` words but at least two gives one shingle."""
    words = normalize_words(text)
    if len(words) >= size:
        return Counter(" ".join(words[i : i + size]) for i in range(len(words) - size + 1))
    if len(words) >= 2:
        return Counter([" ".join(words)])
    return Counter()


def canonical_url(url: str) -> str | None:
    """Lowercase host without ``www.``, no fragment, no tracking parameters, no trailing slash."""
    raw = (url or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    host = (parts.hostname or "").lower().removeprefix("www.")
    if not host or "." not in host:
        return None
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    )
    path = parts.path.rstrip("/")
    return f"{host}{path}" + (f"?{urlencode(query)}" if query else "")


def domain_of(canonical: str) -> str:
    return canonical.split("/", 1)[0].split("?", 1)[0]


def extract_entities(text: str) -> frozenset[str]:
    """Deterministic v1: runs of capitalised words, acronyms and a short list of known bodies.

    A lone capitalised word at the start of a sentence is ignored (it is capitalised
    because of grammar), unless it is an acronym or a known body.
    """
    tokens = _TOKEN.findall(text.replace("’", "'"))
    found: set[str] = set()
    run: list[str] = []
    run_at_sentence_start = False
    prev_ends_sentence = True

    def flush() -> None:
        nonlocal run, run_at_sentence_start
        while run and run[-1].lower() in _CONNECTORS:
            run.pop()
        if run:
            phrase = " ".join(run).lower()
            single = len(run) == 1
            acronym = single and run[0].isupper() and len(run[0]) >= 2
            if single and run[0].lower() in _NOT_ENTITIES:
                pass
            elif single and run_at_sentence_start and not acronym and phrase not in _KNOWN_ORGS:
                pass
            else:
                found.add(phrase)
        run = []
        run_at_sentence_start = False

    for raw in tokens:
        token = raw.rstrip(".-&")
        ends_sentence = raw.endswith(".") and len(token) > 3
        is_cap = token[:1].isupper() and token.lower() not in _NOT_ENTITIES
        if is_cap:
            if not run:
                run_at_sentence_start = prev_ends_sentence
            run.append(token)
        elif run and token.lower() in _CONNECTORS and token.islower():
            run.append(token)
        else:
            flush()
        prev_ends_sentence = ends_sentence
    flush()
    for org in _KNOWN_ORGS:
        if " " in org and org in text.lower():
            found.add(org)
    return frozenset(found)


def extract_features(
    case_id: CaseId,
    claim_texts: Iterable[str],
    source_urls: Iterable[str] = (),
    claim_type: str = "",
) -> CaseFeatures:
    claim_texts = [t for t in claim_texts if t and t.strip()]
    shingles: Counter[str] = Counter()
    entities: set[str] = set()
    for text in claim_texts:
        shingles.update(shingles_of(text))
        entities |= extract_entities(text)
    urls: set[str] = set()
    for raw in source_urls:
        canon = canonical_url(raw)
        if canon:
            urls.add(canon)
    return CaseFeatures(
        case_id=case_id,
        shingles=dict(shingles),
        entities=frozenset(entities),
        urls=frozenset(urls),
        domains=frozenset(domain_of(u) for u in urls),
        claim_type=claim_type or "",
    )


# ---------------------------------------------------------------- index


_KINDS = ("url", "domain", "shingle", "entity")


@dataclass
class Index:
    n: int
    df: dict[str, Counter[str]]  # kind -> feature -> document frequency
    postings: dict[str, dict[str, list[int]]]  # kind -> feature -> case positions
    dropped: dict[str, set[str]]  # kind -> ubiquitous or over-long features
    cases: Sequence[CaseFeatures]

    def idf(self, kind: str, feature: str) -> float:
        """ln(1 + n/df): always positive, larger for rarer features."""
        return math.log(1.0 + self.n / max(1, self.df[kind][feature]))

    def usable(self, kind: str, feature: str) -> bool:
        return feature not in self.dropped[kind]


def is_ubiquitous(df: int, n: int) -> bool:
    return n >= UBIQUITOUS_MIN_CASES and df > UBIQUITOUS_SHARE * n


def _features_of(case: CaseFeatures, kind: str) -> Iterable[str]:
    if kind == "url":
        return case.urls
    if kind == "domain":
        return case.domains
    if kind == "shingle":
        return case.shingles.keys()
    return case.entities


def build_index(cases: Sequence[CaseFeatures]) -> Index:
    n = len(cases)
    df: dict[str, Counter[str]] = {k: Counter() for k in _KINDS}
    postings: dict[str, dict[str, list[int]]] = {k: defaultdict(list) for k in _KINDS}
    for pos, case in enumerate(cases):
        for kind in _KINDS:
            for feature in _features_of(case, kind):
                df[kind][feature] += 1
                postings[kind][feature].append(pos)
    dropped: dict[str, set[str]] = {k: set() for k in _KINDS}
    for kind in _KINDS:
        for feature, count in df[kind].items():
            cap = MAX_POSTING_DOMAIN if kind == "domain" else MAX_POSTING
            if is_ubiquitous(count, n) or count > cap:
                dropped[kind].add(feature)
    return Index(n=n, df=df, postings=postings, dropped=dropped, cases=cases)


# ---------------------------------------------------------------- scoring


def noisy_or(values: Mapping[str, float]) -> float:
    """1 - prod(1 - lambda_k * e_k). Independent signals reinforce, never exceed 1."""
    remaining = 1.0
    for kind, value in values.items():
        remaining *= 1.0 - LAMBDA[kind] * min(1.0, max(0.0, value))
    return 1.0 - remaining


def strength_of(score: float) -> str | None:
    if score >= STRONG_THRESHOLD:
        return "STRONG"
    if score >= SUGGEST_THRESHOLD:
        return "SUGGESTED"
    return None


@dataclass
class _Pair:
    urls: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    dot: float = 0.0  # sum of tfidf_a * tfidf_b over shared shingles
    shared_shingles: int = 0


def _tfidf(index: Index, case: CaseFeatures) -> tuple[dict[str, float], float]:
    weights = {
        s: (1.0 + math.log(c)) * index.idf("shingle", s)
        for s, c in case.shingles.items()
        if index.usable("shingle", s)
    }
    return weights, math.sqrt(sum(w * w for w in weights.values()))


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _list_text(items: Sequence[str], limit: int = 3) -> str:
    shown = list(items[:limit])
    more = len(items) - len(shown)
    return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def score_pairs(
    cases: Sequence[CaseFeatures],
    *,
    focus: CaseId | None = None,
    threshold: float = SUGGEST_THRESHOLD,
    index: Index | None = None,
    max_per_case: int | None = MAX_EDGES_PER_CASE,
) -> list[Edge]:
    """Edges at or above ``threshold``. With ``focus``, only pairs that include that case."""
    index = index or build_index(cases)
    n = len(cases)
    if n < 2:
        return []
    focus_pos = None
    if focus is not None:
        focus_pos = next((i for i, c in enumerate(cases) if c.case_id == focus), None)
        if focus_pos is None:
            return []
    weights = [_tfidf(index, c) for c in cases]
    pairs: dict[tuple[int, int], _Pair] = defaultdict(_Pair)

    for kind in _KINDS:
        for feature, members in index.postings[kind].items():
            if len(members) < 2 or not index.usable(kind, feature):
                continue
            if focus_pos is not None:
                if focus_pos not in members:
                    continue
                combos: Iterable[tuple[int, int]] = (
                    (min(focus_pos, m), max(focus_pos, m)) for m in members if m != focus_pos
                )
            else:
                combos = (
                    (members[i], members[j])
                    for i in range(len(members))
                    for j in range(i + 1, len(members))
                )
            for pair_key in combos:
                pair = pairs[pair_key]
                if kind == "url":
                    pair.urls.append(feature)
                elif kind == "domain":
                    pair.domains.append(feature)
                elif kind == "entity":
                    pair.entities.append(feature)
                else:
                    a, b = pair_key
                    pair.dot += weights[a][0][feature] * weights[b][0][feature]
                    pair.shared_shingles += 1

    edges: list[Edge] = []
    for (a, b), pair in pairs.items():
        edge = _edge_from_pair(index, cases[a], cases[b], weights[a], weights[b], pair)
        if edge is not None and edge.score >= threshold:
            edges.append(edge)
    edges.sort(key=lambda e: (-e.score, str(e.a), str(e.b)))
    return prune_per_case(edges, max_per_case)


def prune_per_case(edges: list[Edge], k: int | None) -> list[Edge]:
    """Keep an edge when it is among the best ``k`` of at least one of its two cases.

    ``edges`` must be sorted best first. Bounds the graph at about n*k edges.
    """
    if k is None:
        return edges
    taken: Counter[CaseId] = Counter()
    kept: list[Edge] = []
    for e in edges:
        if taken[e.a] < k or taken[e.b] < k:
            kept.append(e)
            taken[e.a] += 1
            taken[e.b] += 1
    return kept


def _edge_from_pair(
    index: Index,
    ca: CaseFeatures,
    cb: CaseFeatures,
    wa: tuple[dict[str, float], float],
    wb: tuple[dict[str, float], float],
    pair: _Pair,
) -> Edge | None:
    values: dict[str, float] = {}
    reasons: list[Reason] = []

    # shared_url
    if pair.urls:
        urls = sorted(pair.urls)
        value = 1.0 - math.exp(-sum(index.idf("url", u) for u in urls))
        values["shared_url"] = value
        names = _list_text([_short_url(u) for u in urls])
        reasons.append(
            Reason(
                "shared_url",
                value,
                f"Both cite the same {_plural(len(urls), 'page', 'pages')}: {names}",
                tuple(urls),
            )
        )

    # shared_domain: a domain whose shared pages already count as shared URLs is not
    # counted again, otherwise one link would be scored twice.
    covered = {domain_of(u) for u in pair.urls}
    domains = sorted(d for d in pair.domains if d not in covered)
    if domains:
        value = min(DOMAIN_CAP, 1.0 - math.exp(-sum(index.idf("domain", d) for d in domains)))
        values["shared_domain"] = value
        reasons.append(
            Reason("shared_domain", value, f"Both cite {_list_text(domains)}", tuple(domains))
        )

    # claim_sim: cosine of tf-idf shingle vectors
    norm = wa[1] * wb[1]
    if pair.dot > 0 and norm > 0:
        value = min(1.0, pair.dot / norm)
        values["claim_sim"] = value
        reasons.append(
            Reason(
                "claim_sim",
                value,
                f"The claims use much of the same wording ({round(value * 100)}% similar)",
                (),
            )
        )

    # entity_overlap: idf-weighted Jaccard
    if pair.entities:
        inter = sum(index.idf("entity", e) for e in pair.entities)
        total_a = sum(index.idf("entity", e) for e in ca.entities if index.usable("entity", e))
        total_b = sum(index.idf("entity", e) for e in cb.entities if index.usable("entity", e))
        union = total_a + total_b - inter
        value = inter / union if union > 0 else 0.0
        values["entity_overlap"] = value
        names = sorted(pair.entities)
        reasons.append(
            Reason(
                "entity_overlap",
                value,
                f"Both mention {_list_text([_title(e) for e in names])}",
                tuple(names),
            )
        )

    if not values:
        return None
    score = noisy_or(values)
    strength = strength_of(score)
    if strength is None:
        # still return so the caller can apply its own (lower) threshold
        strength = "SUGGESTED"
    ordered = sorted(
        (r for r in reasons if r.value >= MIN_REASON_VALUE),
        key=lambda r: -LAMBDA[r.kind] * r.value,
    )
    a, b = sorted((ca.case_id, cb.case_id), key=str)
    return Edge(a=a, b=b, score=round(score, 4), strength=strength, reasons=tuple(ordered))


def _short_url(canonical: str) -> str:
    return canonical if len(canonical) <= 60 else canonical[:57] + "..."


def _title(entity: str) -> str:
    if "." in entity and " " not in entity:
        return entity
    return entity.upper() if len(entity) <= 4 and " " not in entity else entity.title()


# ---------------------------------------------------------------- clusters


class UnionFind:
    def __init__(self, items: Iterable[CaseId] = ()) -> None:
        self.parent: dict[CaseId, CaseId] = {i: i for i in items}

    def find(self, x: CaseId) -> CaseId:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: CaseId, b: CaseId) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb, key=str)] = min(ra, rb, key=str)


@dataclass(frozen=True)
class Cluster:
    id: str
    label: str
    case_ids: tuple[CaseId, ...]  # every member, sorted; callers cap what they report
    cohesion: float = 0.0  # mean edge score over all member pairs, 0..1


# Fixed seed: label propagation is random, so a fixed seed over sorted input makes
# the same graph give the same clusters and the same ids on every rebuild.
COMMUNITY_SEED = 1
# Clusters report at most this many member ids; ``size`` always carries the true count.
MAX_CLUSTER_REPORT = 100


def clusters(
    case_ids: Iterable[CaseId], edges: Iterable[Edge], *, min_size: int = 2
) -> list[Cluster]:
    """Communities over ``edges`` (the caller passes only kept edges).

    Uses asynchronous label propagation weighted by edge score. Connected components
    chain: one weak link between two stories merges them, and on the synthetic benchmark
    that put 2,051 of 10,000 cases in one cluster (pair precision 0.005). Label propagation
    scored pair precision 0.635 at 1,000 cases and 0.502 at 2,000, recall about 0.9
    (``evals/calibration/graph_communities.py``). It beat Louvain on precision (0.306, 0.229).

    The label is the shared feature (URL, domain or entity) with the largest total weight
    across the edges inside the cluster, falling back to a plain description.
    """
    ids = sorted(set(case_ids), key=str)
    graph: nx.Graph = nx.Graph()
    graph.add_nodes_from(ids)
    edges = sorted(edges, key=lambda e: tuple(sorted((str(e.a), str(e.b)))))
    for e in edges:
        if e.a in graph and e.b in graph and e.a != e.b:
            graph.add_edge(e.a, e.b, weight=e.score)
    groups = [
        sorted(c, key=str)
        for c in nx.community.asyn_lpa_communities(graph, weight="weight", seed=COMMUNITY_SEED)
        if len(c) >= min_size
    ]
    where = {cid: k for k, g in enumerate(groups) for cid in g}
    tally: dict[int, Counter[str]] = defaultdict(Counter)
    inner: dict[int, float] = defaultdict(float)
    for e in edges:
        k = where.get(e.a)
        if k is None or k != where.get(e.b):
            continue
        inner[k] += e.score
        for r in e.reasons:
            for feat in r.features:
                tally[k][feat] += LAMBDA.get(r.kind, 0.5) * r.value
    out: list[Cluster] = []
    for k, members in enumerate(groups):
        top = tally[k].most_common(1)
        label = _title(domain_label(top[0][0])) if top else "Related claims"
        pairs = len(members) * (len(members) - 1) / 2
        out.append(
            Cluster(
                id=f"c-{str(members[0])[:8]}",
                label=label,
                case_ids=tuple(members),
                cohesion=round(min(1.0, inner[k] / pairs), 4) if pairs else 0.0,
            )
        )
    out.sort(key=lambda c: (-len(c.case_ids), c.id))
    return out


def centrality(case_ids: Iterable[CaseId], edges: Iterable[Edge]) -> dict[CaseId, float]:
    """PageRank over the score-weighted case graph, scaled so the top case is 1.0.

    A case with no kept edge scores 0.0. A high value means many strong links lead to
    the case, so it is a good "start here" for a story. Deterministic for a given graph.
    """
    graph: nx.Graph = nx.Graph()
    for e in sorted(edges, key=lambda e: tuple(sorted((str(e.a), str(e.b))))):
        if e.a != e.b:
            graph.add_edge(e.a, e.b, weight=e.score)
    out = {cid: 0.0 for cid in case_ids}
    if graph.number_of_edges() == 0:
        return out
    rank = nx.pagerank(graph, alpha=0.85, weight="weight")
    top = max(rank.values())
    for cid, value in rank.items():
        if cid in out:
            out[cid] = round(value / top, 4)
    return out


# ---------------------------------------------------------------- claim bursts

BURST_WINDOW = timedelta(hours=24)
BURST_MIN_CASES = 3
_FILLER_PREFIXES = (
    "is it true that",
    "is it true",
    "is this true",
    "true or false",
    "fact check",
    "please verify",
    "verify",
)


@dataclass(frozen=True)
class Burst:
    claim: str  # one example of the repeated claim
    case_ids: tuple[CaseId, ...]  # the cases inside the busiest window, oldest first
    started_at: datetime
    ended_at: datetime
    reason: str  # plain language


def claim_key(text: str) -> str:
    """Normalised claim text: lower case words, with question filler removed."""
    words = " ".join(normalize_words(text))
    for prefix in _FILLER_PREFIXES:
        if words.startswith(prefix + " "):
            words = words[len(prefix) :].strip()
            break
    return words


def _span_text(delta: timedelta) -> str:
    minutes = max(1, round(delta.total_seconds() / 60))
    if minutes < 90:
        return f"{minutes} minutes"
    hours = round(minutes / 60)
    return f"{hours} hours"


def detect_bursts(
    cases: Iterable[tuple[CaseId, datetime, Sequence[str]]],
    *,
    window: timedelta = BURST_WINDOW,
    min_cases: int = BURST_MIN_CASES,
) -> list[Burst]:
    """Claims that one account submitted in several cases inside a short window.

    ``cases`` must all belong to ONE account; this function does not know about owners.
    Two cases carry the same claim when their normalised claim text is equal. A burst is
    the busiest ``window`` for that claim, reported when it holds ``min_cases`` or more
    cases. This is a hint (the same person re-checking, or a story spreading), not proof.
    """
    by_claim: dict[str, list[tuple[datetime, str, CaseId, str]]] = defaultdict(list)
    for case_id, created_at, texts in cases:
        seen: set[str] = set()
        for text in texts:
            key = claim_key(text)
            if len(key.split()) < 3 or key in seen:  # one-word claims match too easily
                continue
            seen.add(key)
            by_claim[key].append((created_at, str(case_id), case_id, text.strip()))
    out: list[Burst] = []
    for key in sorted(by_claim):
        items = sorted(by_claim[key], key=lambda t: (t[0], t[1]))
        best: tuple[int, int] | None = None
        lo = 0
        for hi in range(len(items)):
            while items[hi][0] - items[lo][0] > window:
                lo += 1
            if hi - lo + 1 >= min_cases and (best is None or hi - lo > best[1] - best[0]):
                best = (lo, hi)
        if best is None:
            continue
        chosen = items[best[0] : best[1] + 1]
        span = chosen[-1][0] - chosen[0][0]
        n = len(chosen)
        out.append(
            Burst(
                claim=chosen[0][3][:200],
                case_ids=tuple(c[2] for c in chosen),
                started_at=chosen[0][0],
                ended_at=chosen[-1][0],
                reason=(
                    f"This claim was checked in {n} cases within {_span_text(span)}. "
                    "Repeated checks in a short time can mean it is spreading, "
                    "or that the same message keeps arriving."
                ),
            )
        )
    out.sort(key=lambda b: (-len(b.case_ids), str(b.case_ids[0])))
    return out


def domain_label(feature: str) -> str:
    """Make a feature readable as a cluster label: a page becomes its domain."""
    if "." in feature and " " not in feature:
        return domain_of(feature)
    return feature
