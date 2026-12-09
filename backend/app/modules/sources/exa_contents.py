"""Third-line page reader: Exa's `/contents` endpoint.

Used only after the local reader and Jina have failed. It reads pages that block automated
readers (for example a corporate site behind bot protection) or whose TLS chain we cannot
verify, using Exa's own crawler. Cost is about USD 0.001 a page, so it is the last resort.

Same contract as the other readers: `(url, *, timeout_seconds) -> RetrievedPage`, raising
`SourceRetrievalError` with a `category`. The URL gets the same public-address checks as every
other reader before it is sent to a third party.
"""

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.core.config import get_settings
from app.modules.sources.retrieval import (
    MAX_PAGE_CHARS,
    RetrievedPage,
    SourceRetrievalError,
    validate_public_http_url,
)

PROVIDER = "exa_contents"
ENDPOINT = "https://api.exa.ai/contents"
MAX_RESPONSE_BYTES = 400_000


class ExaReaderError(SourceRetrievalError):
    def __init__(self, message: str, *, category: str) -> None:
        super().__init__(message)
        self.category = category


def _clean(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned[:limit] or None


def read_public_page_exa(url: str, *, timeout_seconds: float = 20.0) -> RetrievedPage:
    try:
        target = validate_public_http_url(url)
    except SourceRetrievalError as exc:
        raise ExaReaderError(str(exc), category="UNSAFE_URL") from exc
    settings = get_settings()
    key = settings.exa_api_key.get_secret_value().strip() if settings.exa_api_key else ""
    if not key:
        raise ExaReaderError("Exa is not configured", category="not_configured")
    body = json.dumps({"urls": [target], "text": {"maxCharacters": MAX_PAGE_CHARS}}).encode()
    request = Request(
        ENDPOINT,
        data=body,
        headers={"Content-Type": "application/json", "x-api-key": key},
        method="POST",
    )
    try:
        with urlopen(request, timeout=max(0.5, min(25.0, timeout_seconds))) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        category = {
            401: "authentication_failed",
            403: "authentication_failed",
            402: "quota_exhausted",
            429: "rate_limited",
        }.get(exc.code, "unavailable")
        raise ExaReaderError(f"Exa returned status {exc.code}", category=category) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ExaReaderError("Exa request failed", category="timeout") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ExaReaderError("Exa response was too large", category="unexpected_response")
    try:
        payload = json.loads(raw)
        item = payload["results"][0]
        text = item["text"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        statuses = []
        try:
            statuses = [s.get("status") for s in json.loads(raw).get("statuses", [])]
        except (ValueError, AttributeError, TypeError):
            pass
        category = "NOT_FOUND" if any("NOT_FOUND" in str(s) for s in statuses) else "EMPTY"
        raise ExaReaderError("Exa could not read the page", category=category) from exc
    text = " ".join(str(text).split()) if isinstance(text, str) else ""
    if len(text) < 80:
        raise ExaReaderError("Exa returned no usable text", category="EMPTY")
    return RetrievedPage(
        requested_url=target,
        text=text[:MAX_PAGE_CHARS],
        provider=PROVIDER,
        title=_clean(item.get("title"), 300),
        author=_clean(item.get("author"), 200),
        published_at=_clean(item.get("publishedDate"), 40),
    )
