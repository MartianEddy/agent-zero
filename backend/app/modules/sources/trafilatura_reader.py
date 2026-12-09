"""Local page reader built on `trafilatura`: no third party sees the URL.

Same contract as `retrieval.read_public_page`: `(url, *, timeout_seconds) -> RetrievedPage`,
raising `SourceRetrievalError` on failure. Failures raise `LocalReaderError`, a subclass
that adds a `category` so callers need not parse messages.

Safety:
- Every URL, including each redirect target, passes `validate_public_http_url`
  (scheme, port 80/443, no credentials, no credential-like query keys, DNS must resolve to
  global addresses only).
- Validation resolves DNS separately from the connection, so a rebinding host could pass
  the check and then connect to a private address. The connection classes below check the
  address actually connected to and refuse anything non-global.
- No cookies (no cookie processor), no credentials, no automatic decompression
  (`Accept-Encoding: identity`), bounded bytes and a wall-clock deadline across redirects,
  connection, headers and body.
- Static HTML only. A page whose text only appears after JavaScript fails with category
  `NEEDS_JAVASCRIPT`; it is never returned as garbage text.

The `trafilatura` package is an optional extra; importing this module does not need it.
"""

from __future__ import annotations

import http.client
import ipaddress
import re
import time
from urllib.error import HTTPError, URLError
from urllib.request import (
    HTTPHandler,
    HTTPRedirectHandler,
    HTTPSHandler,
    Request,
    build_opener,
)

from app.modules.sources.retrieval import (
    MAX_PAGE_CHARS,
    READ_TIMEOUT_SECONDS,
    RetrievedPage,
    SourceRetrievalError,
    validate_public_http_url,
)

PROVIDER = "trafilatura"
MAX_HTML_BYTES = 2_000_000
MAX_REDIRECTS = 3
MIN_TEXT_CHARS = 200
_CHUNK = 64 * 1024
_HTML_TYPES = {"text/html", "application/xhtml+xml", "text/plain"}

# Categories carried by LocalReaderError.category.
NEEDS_JAVASCRIPT = "NEEDS_JAVASCRIPT"
UNSAFE_URL = "UNSAFE_URL"
TIMEOUT = "TIMEOUT"
TOO_LARGE = "TOO_LARGE"
UNSUPPORTED_CONTENT = "UNSUPPORTED_CONTENT"
HTTP_STATUS = "HTTP_STATUS"
EMPTY = "EMPTY"
FETCH_FAILED = "FETCH_FAILED"
NOT_INSTALLED = "NOT_INSTALLED"


class LocalReaderError(SourceRetrievalError):
    """A page could not be read locally. `category` is one of the constants above."""

    def __init__(self, message: str, *, category: str) -> None:
        super().__init__(message)
        self.category = category


def _ensure_global_peer(sock: object) -> None:
    try:
        host = sock.getpeername()[0]  # type: ignore[attr-defined]
        address = ipaddress.ip_address(host.split("%")[0])
    except (OSError, ValueError, AttributeError, IndexError) as exc:
        raise OSError("could not verify the connected address") from exc
    if not address.is_global:
        raise OSError("connected to a non-public address")


class _GuardedHTTPConnection(http.client.HTTPConnection):
    def connect(self) -> None:
        super().connect()
        try:
            _ensure_global_peer(self.sock)
        except OSError:
            self.close()
            raise


class _GuardedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        super().connect()
        try:
            _ensure_global_peer(self.sock)
        except OSError:
            self.close()
            raise


class _GuardedHTTPHandler(HTTPHandler):
    def http_open(self, req):  # noqa: ANN001
        return self.do_open(_GuardedHTTPConnection, req)


class _GuardedHTTPSHandler(HTTPSHandler):
    def https_open(self, req):  # noqa: ANN001
        return self.do_open(_GuardedHTTPSConnection, req, context=self._context)


class _ValidatingRedirect(HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        try:
            validate_public_http_url(newurl)
        except SourceRetrievalError as exc:
            raise LocalReaderError("Redirect target is not allowed", category=UNSAFE_URL) from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_html(target: str, *, timeout_seconds: float) -> tuple[bytes, str | None]:
    deadline = time.monotonic() + timeout_seconds
    request = Request(
        target,
        headers={
            "User-Agent": "AgentZero/0.1 source-reader",
            "Accept": "text/html,application/xhtml+xml;q=0.9,text/plain;q=0.5",
            "Accept-Encoding": "identity",
        },
    )
    # build_opener without HTTPCookieProcessor: cookies are neither stored nor sent.
    opener = build_opener(_GuardedHTTPHandler, _GuardedHTTPSHandler, _ValidatingRedirect)
    try:
        with opener.open(request, timeout=max(0.1, timeout_seconds)) as response:
            if response.status != 200:
                raise LocalReaderError(
                    f"Page returned status {response.status}", category=HTTP_STATUS
                )
            content_type = response.headers.get_content_type()
            if content_type not in _HTML_TYPES:
                raise LocalReaderError(
                    "Page is not an HTML or text document", category=UNSUPPORTED_CONTENT
                )
            charset = response.headers.get_content_charset()
            chunks: list[bytes] = []
            total = 0
            while True:
                if time.monotonic() > deadline:
                    raise LocalReaderError("Page read timed out", category=TIMEOUT)
                chunk = response.read(_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_HTML_BYTES:
                    raise LocalReaderError(
                        "Retrieved page exceeds the configured size limit", category=TOO_LARGE
                    )
                chunks.append(chunk)
    except LocalReaderError:
        raise
    except HTTPError as exc:
        raise LocalReaderError(f"Page returned status {exc.code}", category=HTTP_STATUS) from exc
    except TimeoutError as exc:
        raise LocalReaderError("Page request timed out", category=TIMEOUT) from exc
    except (URLError, OSError, http.client.HTTPException) as exc:
        if "timed out" in str(getattr(exc, "reason", exc)).casefold():
            raise LocalReaderError("Page request timed out", category=TIMEOUT) from exc
        raise LocalReaderError("Page request failed", category=FETCH_FAILED) from exc
    return b"".join(chunks), charset


_SPA_MARKERS = re.compile(
    r"""id=["'](root|app|__next|__nuxt)["']|__NEXT_DATA__|data-reactroot|ng-app|ng-version"""
    r"""|enable\s+javascript|javascript\s+(is\s+)?(required|disabled)|requires?\s+javascript""",
    re.IGNORECASE,
)


def looks_javascript_rendered(html: str) -> bool:
    """Heuristic for a page whose visible text is produced by scripts."""
    scripts = len(re.findall(r"<script\b", html, re.IGNORECASE))
    return bool(_SPA_MARKERS.search(html)) or scripts >= 5


def extract_page(html: bytes | str, *, target: str) -> RetrievedPage:
    """Extract article text and metadata from HTML. Raises LocalReaderError when unusable."""
    try:
        import trafilatura
    except ImportError as exc:
        raise LocalReaderError(
            "The trafilatura package is not installed", category=NOT_INSTALLED
        ) from exc
    text = trafilatura.extract(
        html,
        url=target,
        include_comments=False,
        include_tables=True,
        favor_precision=True,
        output_format="txt",
    )
    text = (text or "").strip()
    if len(text) < MIN_TEXT_CHARS:
        raw = html.decode("utf-8", errors="replace") if isinstance(html, bytes) else html
        if looks_javascript_rendered(raw):
            raise LocalReaderError(
                "Page needs JavaScript to show its content", category=NEEDS_JAVASCRIPT
            )
        if not text:
            raise LocalReaderError("No article text could be extracted", category=EMPTY)
        # Short but real static text (a brief notice, a short statement) is returned as is.
    metadata = trafilatura.extract_metadata(html, default_url=target)
    canonical = getattr(metadata, "url", None) if metadata else None
    # The canonical URL is only stored for display, never fetched.
    if not (isinstance(canonical, str) and re.match(r"^https?://[^\s/]+", canonical)):
        canonical = None

    def meta(name: str) -> str | None:
        value = getattr(metadata, name, None) if metadata else None
        return value.strip() if isinstance(value, str) and value.strip() else None

    return RetrievedPage(
        requested_url=target,
        text=text[:MAX_PAGE_CHARS],
        provider=PROVIDER,
        title=meta("title"),
        canonical_url=canonical,
        author=meta("author"),
        published_at=meta("date"),
        modified_at=None,
    )


def read_public_page_local(
    url: str, *, timeout_seconds: float = READ_TIMEOUT_SECONDS
) -> RetrievedPage:
    """Read a public page locally with trafilatura. Same contract as `read_public_page`."""
    try:
        target = validate_public_http_url(url)
    except LocalReaderError:
        raise
    except SourceRetrievalError as exc:
        raise LocalReaderError(str(exc), category=UNSAFE_URL) from exc
    html, _charset = _fetch_html(
        target, timeout_seconds=max(0.1, min(READ_TIMEOUT_SECONDS, timeout_seconds))
    )
    if not html.strip():
        raise LocalReaderError("Page returned no content", category=EMPTY)
    return extract_page(html, target=target)
