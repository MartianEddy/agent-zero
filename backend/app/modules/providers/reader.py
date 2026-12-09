"""Page readers: an ordered chain, each behind its own circuit breaker.

``SOURCE_READER_PROVIDER`` picks the chain:
- ``jina_reader``            Jina only (the original behaviour)
- ``trafilatura``            local extraction only (no third party sees the URL)
- ``trafilatura_then_jina``  local first, Jina when the local reader cannot read the page

An unsafe URL stops the chain at once: another reader would not make it safe.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable

from app.modules.providers.health import BREAKER_CATEGORIES, breaker_for
from app.modules.sources.retrieval import RetrievedPage, SourceRetrievalError

UNSAFE_URL = "UNSAFE_URL"
# Problems with one page or one site. They say nothing about whether the reader works.
PAGE_LEVEL = frozenset(
    {
        "NEEDS_JAVASCRIPT",
        "EMPTY",
        "TOO_LARGE",
        "UNSUPPORTED_CONTENT",
        "HTTP_STATUS",
        "TLS_UNTRUSTED",
        "BLOCKED",
        "NOT_FOUND",
        "PDF_UNREADABLE",
        "OCR_UNAVAILABLE",
        "OCR_BUSY",
        "OCR_FAILED",
        "FETCH_FAILED",
        "TIMEOUT",
    }
)
# What opens a reader's circuit breaker. The local reader runs in this process, so a slow or
# broken site must never switch it off for everyone; only a missing package does. A hosted
# reader (Jina, Exa) is a service that can really be down, rate limited or out of quota.
OUTAGE_BY_READER = {
    "LOCAL": {"NOT_INSTALLED": "unavailable"},
    "JINA": {"RATE_LIMITED": "rate_limited", "TIMEOUT": "timeout", "FETCH_FAILED": "network_error"},
    "EXA": {"RATE_LIMITED": "rate_limited"},
}


def _jina(url: str, timeout: float) -> RetrievedPage:
    from app.modules.investigations.orchestrator import ports

    return ports.read_public_page(url, timeout_seconds=timeout)


def _local(url: str, timeout: float) -> RetrievedPage:
    from app.modules.investigations.orchestrator import ports

    return ports.read_public_page_local(url, timeout_seconds=timeout)


def _exa(url: str, timeout: float) -> RetrievedPage:
    from app.modules.investigations.orchestrator import ports

    return ports.read_public_page_exa(url, timeout_seconds=timeout)


_READERS: dict[str, Callable[[str, float], RetrievedPage]] = {
    "JINA": _jina,
    "LOCAL": _local,
    "EXA": _exa,
}
_CHAINS = {
    "jina_reader": ("JINA",),
    "trafilatura": ("LOCAL",),
    "trafilatura_then_jina": ("LOCAL", "JINA"),
    # Local first (free, private), Jina second, Exa last (about USD 0.001 a page).
    "trafilatura_jina_exa": ("LOCAL", "JINA", "EXA"),
}


def chain_for(settings: object) -> tuple[str, ...]:
    return _CHAINS.get(getattr(settings, "source_reader_provider", "jina_reader"), ("JINA",))


# When every reader fails, report the most telling reason, not simply the last reader's.
# The local reader fetches the page itself, so "too large" or "blocked" from it is the real
# cause; a hosted reader's "empty" is usually just its echo of the same problem.
_REASON_RANK = {
    "TOO_LARGE": 0,
    "NOT_FOUND": 1,
    "BLOCKED": 2,
    "HTTP_STATUS": 3,
    "TLS_UNTRUSTED": 4,
    "NEEDS_JAVASCRIPT": 5,
    "PDF_UNREADABLE": 6,
    "OCR_FAILED": 6,
    "OCR_BUSY": 6,
    "OCR_UNAVAILABLE": 6,
    "UNSUPPORTED_CONTENT": 7,
    "TIMEOUT": 8,
}


def _rank(exc: Exception) -> int:
    return _REASON_RANK.get(category_of(exc) or "", 99)


def _more_telling(
    old: SourceRetrievalError | None, new: SourceRetrievalError
) -> SourceRetrievalError:
    if old is None:
        return new
    return new if _rank(new) < _rank(old) else old


def category_of(exc: Exception) -> str | None:
    category = getattr(exc, "category", None)
    if isinstance(category, str):
        return category
    text = str(exc)
    for marker, name in (
        ("HTTP 429", "rate_limited"),
        ("HTTP 402", "quota_exhausted"),
        ("HTTP 401", "authentication_failed"),
        ("HTTP 403", "authentication_failed"),
    ):
        if marker in text:
            return name
    return None


def read_page(settings: object, url: str, timeout: float) -> RetrievedPage:
    """Read a page with the first reader that can. Raises the last error if none can."""
    last: SourceRetrievalError | None = None
    notes: list[str] = []
    for name in chain_for(settings):
        breaker = breaker_for(f"reader:{name}")
        if not breaker.allow():
            continue
        try:
            page = _READERS[name](url, timeout)
        except SourceRetrievalError as exc:
            category = category_of(exc)
            if category == UNSAFE_URL:
                breaker.record_success()  # the reader is fine; the URL is the problem
                raise
            # A problem with the page (needs JavaScript, empty, too large, a 404) is not a
            # reader outage. Only timeouts, network trouble and refusals count against it.
            outage = OUTAGE_BY_READER.get(name, {}).get(category or "")
            if outage:
                breaker.record_failure(outage)
            elif name == "LOCAL" or category in PAGE_LEVEL:
                breaker.record_success()  # a problem with the page, not with the reader
            else:
                breaker.record_failure(
                    (category or "unavailable").lower()
                    if (category or "").lower() in BREAKER_CATEGORIES
                    else "unavailable"
                )
            last = _more_telling(last, exc)
            if category == "TLS_UNTRUSTED":
                notes.append(f"{name}_TLS_UNTRUSTED")
            continue
        breaker.record_success()
        if notes:
            page = dataclasses.replace(page, notes=(*page.notes, *notes))
        return page
    raise last or SourceRetrievalError("No page reader is available right now")
