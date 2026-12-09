"""Google Fact Check Tools adapter: published fact-checks as leads, never verdicts.

Endpoint: GET https://factchecktools.googleapis.com/v1alpha1/claims:search

Each ClaimReview becomes one candidate source shaped like an Exa result (`url`, `title`,
`author`, `publishedDate`, `highlights`) plus fact-check fields. Per the evidence policy a
fact-check is a lead to follow to the records it cites. It carries `lead_only=True` and
`tier_semantics="FACT_CHECK"`, so it can never count toward a threshold or decide a case.

Off by default: nothing is sent unless an API key is supplied. All text in a response is
untrusted data. It is cleaned and length-bounded, and never interpreted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from app.modules.sources.tiers import source_tier_for_domain
from app.modules.sources.urls import normalize_source_url

ENDPOINT = "https://factchecktools.googleapis.com/v1alpha1/claims:search"
PROVIDER = "FACT_CHECK_TOOLS"
MAX_RESPONSE_BYTES = 1_000_000
MAX_PAGE_SIZE = 20
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")
_LANGUAGE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
_SITE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


class FactCheckSearchError(RuntimeError):
    """Raised when the Fact Check Tools API cannot return a usable response."""

    def __init__(self, message: str, *, category: str = "request_failed") -> None:
        super().__init__(message)
        self.category = category


class FactCheckNotConfigured(FactCheckSearchError):
    """The API key is absent, so no request was made."""

    def __init__(self) -> None:
        super().__init__("Fact Check Tools search is not configured", category="not_configured")


@dataclass(frozen=True)
class FactCheckSearchResponse:
    request_id: str | None
    results: list[dict[str, object]]
    next_page_token: str | None = None


def factcheck_is_configured(settings: object) -> bool:
    """True only when `google_factcheck_api_key` holds a non-blank key."""
    key = getattr(settings, "google_factcheck_api_key", None)
    if key is None:
        return False
    value = key.get_secret_value() if hasattr(key, "get_secret_value") else str(key)
    return bool(value.strip())


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(_CONTROL.sub(" ", value).split())[:limit]


def _review_date(value: object) -> str | None:
    """Keep a date only if it looks like an ISO date or timestamp; otherwise drop it."""
    text = _clean(value, 40)
    return text if re.match(r"^\d{4}-\d{2}-\d{2}", text) else None


def parse_claims(payload: object, *, limit: int = 20) -> list[dict[str, object]]:
    """Map a `claims:search` JSON body to candidates, one per distinct review URL."""
    if not isinstance(payload, dict):
        raise FactCheckSearchError(
            "Fact Check Tools returned an unexpected body", category="malformed"
        )
    if "error" in payload:
        raise FactCheckSearchError("Fact Check Tools returned an error body", category="api_error")
    claims = payload.get("claims", [])  # an empty result set omits "claims"
    if not isinstance(claims, list):
        raise FactCheckSearchError(
            "Fact Check Tools returned an unexpected body", category="malformed"
        )
    results: list[dict[str, object]] = []
    seen: set[str] = set()
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        claim_text = _clean(claim.get("text"), 600)
        claimant = _clean(claim.get("claimant"), 200)
        reviews = claim.get("claimReview")
        for review in reviews if isinstance(reviews, list) else []:
            if not isinstance(review, dict) or not isinstance(review.get("url"), str):
                continue
            try:
                url = normalize_source_url(review["url"])
            except ValueError:
                continue
            if url in seen:
                continue
            seen.add(url)
            publisher = review.get("publisher") if isinstance(review.get("publisher"), dict) else {}
            publisher_name = _clean(publisher.get("name"), 200)
            publisher_site = _clean(publisher.get("site"), 200).casefold()
            domain = (urlsplit(url).hostname or "").removeprefix("www.")
            rating = _clean(review.get("textualRating"), 200)
            title = _clean(review.get("title"), 500)
            review_date = _review_date(review.get("reviewDate"))
            highlights = [
                text
                for text in (
                    f"Claim reviewed: {claim_text}" if claim_text else "",
                    f"Publisher rating: {rating}" if rating else "",
                )
                if text
            ]
            results.append(
                {
                    "url": url,
                    "title": title or claim_text[:200],
                    "author": publisher_name or publisher_site or domain,
                    "publishedDate": review_date,
                    "highlights": highlights,
                    # Fact-check fields. These are the publisher's own words, kept as data.
                    "tier_semantics": "FACT_CHECK",
                    "registry_tier": source_tier_for_domain(domain),
                    "lead_only": True,
                    "claim_text": claim_text,
                    "claimant": claimant,
                    "publisher_name": publisher_name,
                    "publisher_site": publisher_site,
                    "review_date": review_date,
                    "textual_rating": rating,
                    "language": _clean(review.get("languageCode"), 20),
                }
            )
            if len(results) >= limit:
                return results
    return results


def search_fact_checks(
    *,
    api_key: str | None,
    query: str,
    language_code: str | None = None,
    max_age_days: int | None = None,
    review_publisher_site_filter: str | None = None,
    page_size: int = 10,
    page_token: str | None = None,
    timeout_seconds: float = 15.0,
) -> FactCheckSearchResponse:
    """Search published fact-checks. Raises FactCheckNotConfigured without a key (no request)."""
    if not api_key or not api_key.strip():
        raise FactCheckNotConfigured()
    text = _clean(query, 500)
    if not text:
        raise FactCheckSearchError("A non-empty query is required", category="bad_request")
    params: dict[str, str | int] = {
        "query": text,
        "pageSize": max(1, min(int(page_size), MAX_PAGE_SIZE)),
    }
    if language_code:
        if not _LANGUAGE.match(language_code):
            raise FactCheckSearchError("Invalid language code", category="bad_request")
        params["languageCode"] = language_code
    if max_age_days is not None:
        params["maxAgeDays"] = max(1, min(int(max_age_days), 3650))
    if review_publisher_site_filter:
        site = review_publisher_site_filter.strip().casefold()
        if not _SITE.match(site):
            raise FactCheckSearchError("Invalid publisher site filter", category="bad_request")
        params["reviewPublisherSiteFilter"] = site
    if page_token:
        params["pageToken"] = _clean(page_token, 500)
    # The key travels in a header so it never appears in a URL, log line or exception text.
    request = Request(
        f"{ENDPOINT}?{urlencode(params)}",
        headers={"x-goog-api-key": api_key.strip(), "Accept": "application/json"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=max(0.1, min(20.0, timeout_seconds))) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        category = (
            "rate_limited"
            if exc.code == 429
            else "auth_failed"
            if exc.code in {400, 401, 403}
            else "http_error"
        )
        raise FactCheckSearchError(
            f"Fact Check Tools returned HTTP {exc.code}", category=category
        ) from exc
    except TimeoutError as exc:
        raise FactCheckSearchError(
            "Fact Check Tools request timed out", category="timeout"
        ) from exc
    except (URLError, OSError) as exc:
        category = "timeout" if "timed out" in str(exc).casefold() else "request_failed"
        raise FactCheckSearchError("Fact Check Tools request failed", category=category) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise FactCheckSearchError("Fact Check Tools response too large", category="too_large")
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise FactCheckSearchError(
            "Fact Check Tools returned non-JSON", category="malformed"
        ) from exc
    results = parse_claims(payload, limit=int(params["pageSize"]))
    token = payload.get("nextPageToken")
    return FactCheckSearchResponse(
        request_id=None,  # the API returns no request id
        results=results,
        next_page_token=_clean(token, 500) or None,
    )
