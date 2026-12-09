"""GDELT DOC 2.0 adapter: free global news discovery. Results are candidates only.

Endpoint: GET https://api.gdeltproject.org/api/v2/doc/doc  (mode=artlist, format=json)

GDELT asks for at most one request per 5 seconds and can fail silently (an empty or
plain-text reply) when that is ignored. This module enforces the interval itself, process
wide, and treats an empty or non-JSON reply as an error, never as "no coverage".

GDELT returns metadata and links only (about the last 3 months). `seendate` is when GDELT
first saw the page, not the publication date, so it is kept as `seenDate` and is not
reported as `publishedDate`.

Off by default: callers must check `gdelt_is_enabled(settings)`; `search_gdelt` refuses to
run unless `enabled=True` is passed.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from app.modules.sources.tiers import source_tier_for_domain
from app.modules.sources.urls import normalize_source_url

ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
PROVIDER = "GDELT"
MIN_INTERVAL_SECONDS = 5.0
MAX_RESPONSE_BYTES = 2_000_000
MAX_RECORDS = 50
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")
_TIMESPAN = re.compile(r"^\d{1,3}(min|h|hours|d|days|w|weeks|m|months)$")
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{2,30}$")
_DOMAIN = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")

# Process-wide limiter state. The lock is held while waiting, so concurrent callers queue.
_lock = threading.Lock()
_next_allowed = 0.0
_monotonic = time.monotonic
_sleep = time.sleep


class GdeltSearchError(RuntimeError):
    """Raised when GDELT cannot return a usable response. `category` says why."""

    def __init__(self, message: str, *, category: str = "request_failed") -> None:
        super().__init__(message)
        self.category = category


@dataclass(frozen=True)
class GdeltSearchResponse:
    request_id: str | None
    results: list[dict[str, object]]


def gdelt_is_enabled(settings: object) -> bool:
    """True only when `gdelt_search_enabled` is explicitly true."""
    return getattr(settings, "gdelt_search_enabled", False) is True


def _reset_limiter() -> None:
    """Test helper: forget the last request time."""
    global _next_allowed
    with _lock:
        _next_allowed = 0.0


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(_CONTROL.sub(" ", value).split())[:limit]


def build_query(
    query: str,
    *,
    source_country: str | None = None,
    source_lang: str | None = None,
    domains: list[str] | None = None,
) -> str:
    """Compose a GDELT query: free text plus validated operators."""
    # Quotes and parentheses in free text are GDELT operators; drop them so text stays text.
    text = _clean(query, 300).translate({ord(c): " " for c in '"()'})
    text = " ".join(text.split())
    if len(text) < 3:
        raise GdeltSearchError(
            "A query of at least 3 characters is required", category="bad_request"
        )
    parts = [text]
    if source_country:
        if not _TOKEN.match(source_country):
            raise GdeltSearchError("Invalid sourcecountry", category="bad_request")
        parts.append(f"sourcecountry:{source_country}")
    if source_lang:
        if not _TOKEN.match(source_lang):
            raise GdeltSearchError("Invalid sourcelang", category="bad_request")
        parts.append(f"sourcelang:{source_lang}")
    if domains:
        cleaned = []
        for domain in domains[:10]:
            value = domain.strip().casefold().removeprefix("www.")
            if not _DOMAIN.match(value):
                raise GdeltSearchError("Invalid domain filter", category="bad_request")
            cleaned.append(f"domain:{value}")
        parts.append(cleaned[0] if len(cleaned) == 1 else "(" + " OR ".join(cleaned) + ")")
    return " ".join(parts)


def _seen_iso(value: object) -> str | None:
    text = _clean(value, 20)
    try:
        return datetime.strptime(text, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).isoformat()
    except ValueError:
        return None


def parse_articles(payload: object, *, limit: int = MAX_RECORDS) -> list[dict[str, object]]:
    """Map a DOC 2.0 artlist body to candidates. `{}` and `{"articles": []}` mean no matches."""
    if not isinstance(payload, dict):
        raise GdeltSearchError("GDELT returned an unexpected body", category="malformed")
    articles = payload.get("articles", [])
    if not isinstance(articles, list):
        raise GdeltSearchError("GDELT returned an unexpected body", category="malformed")
    results: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in articles:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        try:
            url = normalize_source_url(item["url"])
        except ValueError:
            continue
        if url in seen:
            continue
        seen.add(url)
        domain = (urlsplit(url).hostname or "").removeprefix("www.")
        results.append(
            {
                "url": url,
                "title": _clean(item.get("title"), 500),
                "author": domain,
                "seenDate": _seen_iso(item.get("seendate")),
                "language": _clean(item.get("language"), 40),
                "source_country": _clean(item.get("sourcecountry"), 60),
                # Tier from the reviewed registry only. GDELT's own claims confer nothing.
                "registry_tier": source_tier_for_domain(domain),
                "lead_only": True,
            }
        )
        if len(results) >= limit:
            break
    return results


def _wait_for_slot(budget_seconds: float) -> None:
    """Block until 5 s have passed since the previous request, or fail if that exceeds budget."""
    global _next_allowed
    with _lock:
        wait = max(0.0, _next_allowed - _monotonic())
        if wait > budget_seconds:
            raise GdeltSearchError(
                "GDELT rate limit: next request is not allowed within the time budget",
                category="rate_limited_locally",
            )
        if wait > 0:
            _sleep(wait)
        _next_allowed = _monotonic() + MIN_INTERVAL_SECONDS


def search_gdelt(
    *,
    enabled: bool,
    query: str,
    source_country: str | None = None,
    source_lang: str | None = None,
    domains: list[str] | None = None,
    timespan: str = "7d",
    max_records: int = 10,
    timeout_seconds: float = 20.0,
) -> GdeltSearchResponse:
    """Search GDELT DOC 2.0. Makes no request unless `enabled` is True."""
    if enabled is not True:
        raise GdeltSearchError("GDELT search is not enabled", category="not_configured")
    if not _TIMESPAN.match(timespan):
        raise GdeltSearchError("Invalid timespan", category="bad_request")
    full_query = build_query(
        query, source_country=source_country, source_lang=source_lang, domains=domains
    )
    records = max(1, min(int(max_records), MAX_RECORDS))
    params = {
        "query": full_query,
        "mode": "artlist",
        "format": "json",
        "maxrecords": records,
        "timespan": timespan,
        "sort": "datedesc",
    }
    request = Request(
        f"{ENDPOINT}?{urlencode(params)}",
        headers={"Accept": "application/json", "User-Agent": "AgentZero/0.1 news-discovery"},
        method="GET",
    )
    timeout = max(0.1, min(30.0, timeout_seconds))
    # The wait counts against the caller's time budget, not on top of it.
    started = _monotonic()
    _wait_for_slot(timeout)
    remaining = max(0.1, timeout - (_monotonic() - started))
    try:
        with urlopen(request, timeout=remaining) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        category = "rate_limited" if exc.code == 429 else "http_error"
        raise GdeltSearchError(f"GDELT returned HTTP {exc.code}", category=category) from exc
    except TimeoutError as exc:
        raise GdeltSearchError("GDELT request timed out", category="timeout") from exc
    except (URLError, OSError) as exc:
        category = "timeout" if "timed out" in str(exc).casefold() else "request_failed"
        raise GdeltSearchError("GDELT request failed", category=category) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise GdeltSearchError("GDELT response too large", category="too_large")
    if not raw.strip():
        # GDELT can answer a throttled request with an empty body. Do not read it as "no news".
        raise GdeltSearchError("GDELT returned an empty reply", category="empty_reply")
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        # Plain-text replies such as "Please limit requests to one every 5 seconds".
        raise GdeltSearchError("GDELT returned non-JSON", category="non_json") from exc
    return GdeltSearchResponse(request_id=None, results=parse_articles(payload, limit=records))
