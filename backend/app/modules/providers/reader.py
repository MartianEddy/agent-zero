"""Page readers: an ordered chain, each behind its own circuit breaker.

``SOURCE_READER_PROVIDER`` picks the chain:
- ``jina_reader``            Jina only (the original behaviour)
- ``trafilatura``            local extraction only (no third party sees the URL)
- ``trafilatura_then_jina``  local first, Jina when the local reader cannot read the page

An unsafe URL stops the chain at once: another reader would not make it safe.
"""

from __future__ import annotations

from collections.abc import Callable

from app.modules.providers.health import breaker_for
from app.modules.sources.retrieval import RetrievedPage, SourceRetrievalError

UNSAFE_URL = "UNSAFE_URL"
PAGE_LEVEL = frozenset(
    {"NEEDS_JAVASCRIPT", "EMPTY", "TOO_LARGE", "UNSUPPORTED_CONTENT", "HTTP_STATUS"}
)
OUTAGE = {
    "TIMEOUT": "timeout",
    "FETCH_FAILED": "network_error",
    "NOT_INSTALLED": "unavailable",
}


def _jina(url: str, timeout: float) -> RetrievedPage:
    from app.modules.investigations.orchestrator import ports

    return ports.read_public_page(url, timeout_seconds=timeout)


def _local(url: str, timeout: float) -> RetrievedPage:
    from app.modules.investigations.orchestrator import ports

    return ports.read_public_page_local(url, timeout_seconds=timeout)


_READERS: dict[str, Callable[[str, float], RetrievedPage]] = {"JINA": _jina, "LOCAL": _local}
_CHAINS = {
    "jina_reader": ("JINA",),
    "trafilatura": ("LOCAL",),
    "trafilatura_then_jina": ("LOCAL", "JINA"),
}


def chain_for(settings: object) -> tuple[str, ...]:
    return _CHAINS.get(getattr(settings, "source_reader_provider", "jina_reader"), ("JINA",))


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
            if category in PAGE_LEVEL:
                breaker.record_success()
            else:
                breaker.record_failure(OUTAGE.get(category or "", category or "unavailable"))
            last = exc
            continue
        breaker.record_success()
        return page
    raise last or SourceRetrievalError("No page reader is available right now")
