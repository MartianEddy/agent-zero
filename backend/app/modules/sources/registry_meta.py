"""Provenance for registry entries: why a domain is trusted, who checked, when it is next due.

This file does not change which tier a domain gets. ``source_tiers.json`` still decides that.
``source_registry_meta.json`` records the reason, the public page that proves it, the criterion
(from docs/product/trusted-sources-and-newsroom-strategy.md section 2.1) and the review dates,
so the interface can show "why we trust this source" beside a citation, and a validator can
catch mistakes: a missing reason, an overdue review, a domain in two tiers, and look-alike
domains (edit distance 1, or the same name with a hyphen or TLD swap).

Lookup is by registrable domain or its parent domains, never by substring, so
``nation-africa.co`` cannot inherit the entry for ``nation.africa``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from rapidfuzz.distance import Levenshtein

META_PATH = Path(__file__).with_name("source_registry_meta.json")
TIERS_PATH = Path(__file__).with_name("source_tiers.json")

CRITERIA = frozenset(
    {"MCK_REGISTER", "IFCN_SIGNATORY", "OFFICIAL_BODY", "REFERENCE_WORK", "WIRE_OR_BROADCASTER"}
)
TIERS = frozenset(
    {
        "PRIMARY",
        "FACT_CHECK",
        "REPUTABLE_REPORTING",
        "AUTHORITATIVE_REFERENCE",
        "SECONDARY_AGGREGATOR",
        "UNVERIFIED_SOCIAL",
    }
)
CRITERION_TIER = {
    "OFFICIAL_BODY": "PRIMARY",
    "IFCN_SIGNATORY": "FACT_CHECK",
    "MCK_REGISTER": "REPUTABLE_REPORTING",
    "WIRE_OR_BROADCASTER": "REPUTABLE_REPORTING",
    "REFERENCE_WORK": "AUTHORITATIVE_REFERENCE",
}
CRITERION_WORDS = {
    "OFFICIAL_BODY": "a government, statutory or intergovernmental body",
    "IFCN_SIGNATORY": "a signatory of the International Fact-Checking Network",
    "MCK_REGISTER": "a media enterprise on the Media Council of Kenya register",
    "WIRE_OR_BROADCASTER": "a wire service or broadcaster with a published corrections policy",
    "REFERENCE_WORK": "an established reference work",
}
_SECOND_LEVEL = frozenset({"co", "or", "go", "ac", "ne", "sc", "com", "org", "gov", "net", "edu"})


@dataclass(frozen=True)
class RegistryMeta:
    domain: str
    tier: str
    reason: str
    criterion: str
    evidence_url: str
    reviewed_by: str | None
    reviewed_on: str | None
    review_due: str | None
    owner_group: str | None
    notes: str | None

    @property
    def reviewed(self) -> bool:
        return bool(self.reviewed_by and self.reviewed_on)


@dataclass(frozen=True)
class RegistryProblem:
    domain: str
    code: str
    message: str

    def __str__(self) -> str:
        return f"{self.domain}: {self.code}: {self.message}"


def normalize_domain(domain: str | None) -> str:
    value = (domain or "").strip().casefold()
    if "//" in value:
        value = urlparse(value).hostname or ""
    return value.removeprefix("www.").rstrip(".")


def _parse_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _load_raw(path: Path) -> tuple[dict[str, dict], list[str]]:
    """The domain entries and any domain keys that appear twice (after normalising)."""
    repeated: list[str] = []

    def pairs(items):
        keys = [key for key, _ in items]
        repeated.extend(normalize_domain(k) for k in set(keys) if keys.count(k) > 1 and "." in k)
        return dict(items)

    document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=pairs)
    entries = document.get("domains", {}) if isinstance(document, dict) else {}
    keys = [normalize_domain(k) for k in entries]
    repeated.extend(k for k in set(keys) if keys.count(k) > 1)  # "www.x" and "x"
    return (
        {normalize_domain(k): v for k, v in entries.items() if isinstance(v, dict)},
        sorted(set(repeated)),
    )


def _entry(domain: str, raw: dict) -> RegistryMeta:
    def text(name: str) -> str | None:
        value = raw.get(name)
        return str(value).strip() if value not in (None, "") else None

    return RegistryMeta(
        domain=domain,
        tier=str(raw.get("tier") or "").strip(),
        reason=text("reason") or "",
        criterion=str(raw.get("criterion") or "").strip(),
        evidence_url=text("evidence_url") or "",
        reviewed_by=text("reviewed_by"),
        reviewed_on=text("reviewed_on"),
        review_due=text("review_due"),
        owner_group=text("owner_group"),
        notes=text("notes"),
    )


@lru_cache(maxsize=4)
def load_registry(path: Path = META_PATH) -> dict[str, RegistryMeta]:
    """Entries by domain. An absent file is an empty registry (the file is optional)."""
    if not Path(path).exists():
        return {}
    entries, _ = _load_raw(Path(path))
    return {domain: _entry(domain, raw) for domain, raw in entries.items()}


def lookup(
    domain: str | None, registry: dict[str, RegistryMeta] | None = None
) -> RegistryMeta | None:
    """The entry for a domain, matching the domain itself or a parent domain (longest wins)."""
    name = normalize_domain(domain)
    if not name:
        return None
    entries = load_registry() if registry is None else registry
    parts = name.split(".")
    for start in range(len(parts) - 1):
        found = entries.get(".".join(parts[start:]))
        if found is not None:
            return found
    return None


def reason_for_display(
    domain: str | None, registry: dict[str, RegistryMeta] | None = None
) -> str | None:
    """A short plain sentence to show beside a cited source, or None when there is no entry."""
    meta = lookup(domain, registry)
    if meta is None or not meta.reason:
        return None
    basis = CRITERION_WORDS.get(meta.criterion, "a recorded criterion")
    text = f"{meta.reason} Counted as {basis}."
    if meta.reviewed:
        return f"{text} Reviewed by {meta.reviewed_by} on {meta.reviewed_on}."
    return f"{text} Provisional: not yet reviewed by the Source Review Panel."


def _split(domain: str) -> tuple[str, str]:
    parts = domain.split(".")
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[:-2]), ".".join(parts[-2:])
    if len(parts) >= 2:
        return ".".join(parts[:-1]), parts[-1]
    return domain, ""


def _lookalike(a: str, b: str) -> str | None:
    name_a, name_b = _split(a)[0], _split(b)[0]
    if not name_a or not name_b or a == b:
        return None
    squash = lambda s: s.replace("-", "").replace(".", "")  # noqa: E731
    if name_a != name_b and squash(name_a) == squash(name_b):
        return "differs only by hyphens or dots"
    if squash(a) == squash(name_b) or squash(b) == squash(name_a):
        return "the other domain spells this one's top-level domain into its name"
    if name_a == name_b or squash(name_a) == squash(name_b):
        return "same name under a different top-level domain"
    if Levenshtein.distance(a, b) == 1:
        return "differs by one character"
    return None


def validate_registry(
    path: Path = META_PATH,
    *,
    today: date | None = None,
    tiers_path: Path = TIERS_PATH,
) -> list[RegistryProblem]:
    """Problems found in the metadata file. An empty list means it is consistent."""
    path = Path(path)
    if not path.exists():
        return []
    today = today or date.today()
    problems: list[RegistryProblem] = []
    try:
        raw_entries, dupes = _load_raw(path)
    except (json.JSONDecodeError, OSError) as error:
        return [RegistryProblem("(file)", "UNREADABLE", f"cannot read the registry file: {error}")]
    for domain in dupes:
        problems.append(
            RegistryProblem(domain, "LISTED_TWICE", "domain appears more than once in the file")
        )

    tiers_by_domain: dict[str, set[str]] = {}
    if Path(tiers_path).exists():
        for tier, domains in json.loads(Path(tiers_path).read_text(encoding="utf-8")).items():
            if isinstance(domains, list):
                for d in domains:
                    tiers_by_domain.setdefault(normalize_domain(d), set()).add(tier)
        for domain, found in sorted(tiers_by_domain.items()):
            if len(found) > 1:
                problems.append(
                    RegistryProblem(
                        domain, "TWO_TIERS", f"listed in tiers {sorted(found)} in source_tiers.json"
                    )
                )

    entries = {d: _entry(d, raw) for d, raw in raw_entries.items()}
    for domain, meta in sorted(entries.items()):
        if not meta.reason:
            problems.append(RegistryProblem(domain, "MISSING_REASON", "no reason recorded"))
        url = urlparse(meta.evidence_url)
        if not meta.evidence_url:
            problems.append(RegistryProblem(domain, "MISSING_EVIDENCE_URL", "no evidence_url"))
        elif url.scheme not in {"http", "https"} or not url.netloc:
            problems.append(
                RegistryProblem(domain, "BAD_EVIDENCE_URL", "evidence_url is not an http(s) URL")
            )
        if meta.tier not in TIERS:
            problems.append(RegistryProblem(domain, "BAD_TIER", f"unknown tier {meta.tier!r}"))
        if meta.criterion not in CRITERIA:
            problems.append(
                RegistryProblem(domain, "BAD_CRITERION", f"unknown criterion {meta.criterion!r}")
            )
        elif meta.tier in TIERS and CRITERION_TIER[meta.criterion] != meta.tier:
            problems.append(
                RegistryProblem(
                    domain,
                    "CRITERION_TIER_MISMATCH",
                    f"criterion {meta.criterion} does not give tier {meta.tier}",
                )
            )
        due = _parse_date(meta.review_due)
        if due is None:
            problems.append(
                RegistryProblem(domain, "MISSING_REVIEW_DUE", "review_due is not a date")
            )
        elif due < today:
            problems.append(
                RegistryProblem(domain, "REVIEW_OVERDUE", f"review was due on {meta.review_due}")
            )
        if meta.reviewed_on and (_parse_date(meta.reviewed_on) is None or not meta.reviewed_by):
            problems.append(
                RegistryProblem(
                    domain, "BAD_REVIEW", "reviewed_on needs a valid date and a reviewed_by"
                )
            )
        listed = tiers_by_domain.get(domain)
        if listed and meta.tier not in listed:
            problems.append(
                RegistryProblem(
                    domain,
                    "TIER_DISAGREES",
                    f"metadata says {meta.tier} but source_tiers.json says {sorted(listed)}",
                )
            )

    names = sorted(entries)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            group_a, group_b = entries[a].owner_group, entries[b].owner_group
            if group_a and group_a == group_b:
                continue  # documented siblings of one owner
            why = _lookalike(a, b)
            if why:
                problems.append(
                    RegistryProblem(a, "LOOKALIKE", f"looks like {b} ({why}); check which is real")
                )
    return problems
