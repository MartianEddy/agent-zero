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
- Static HTML and PDF. A page whose text only appears after JavaScript fails with category
  `NEEDS_JAVASCRIPT`; it is never returned as garbage text.

Robustness (measured on 32 real URLs, 2026-12-09, see docs/verification/reader-probe-latest.json):
- PDFs are read with pypdf (about a quarter of official sources are PDFs).
- Any 2xx response counts; an oversized page is read from its start instead of failing.
- A transient failure (timeout, 502/503/504, dropped connection) is retried once.
- Several Kenyan government sites do not send their intermediate certificate. Browsers fetch it
  from the certificate's AIA link; so do we, but the chain must still verify against the system
  trust roots, so a self-signed or otherwise untrusted chain is never accepted (TLS_UNTRUSTED).
- Failures are categorised so a caller can tell a blocked site from a broken one.

The `trafilatura` and `pypdf` packages are dependencies; importing this module does not need them.
"""

from __future__ import annotations

import http.client
import io
import ipaddress
import re
import socket
import ssl
import threading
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
MAX_PDF_BYTES = 8_000_000
MAX_PDF_PAGES = 40
MAX_REDIRECTS = 3
MIN_TEXT_CHARS = 200
_CHUNK = 64 * 1024
_HTML_TYPES = {"text/html", "application/xhtml+xml", "text/plain"}
_PDF_TYPES = {"application/pdf", "application/x-pdf"}
RETRY_STATUS = {500, 502, 503, 504}
_MIN_SECONDS_TO_RETRY = 3.0
# Intermediate certificates fetched from AIA links (small, capped, and verified later).
MAX_CERT_BYTES = 100_000
MAX_CHAIN_DEPTH = 3
_AIA_TTL_SECONDS = 24 * 3600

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
TLS_UNTRUSTED = "TLS_UNTRUSTED"  # the site's certificate chain cannot be verified
BLOCKED = "BLOCKED"  # the site refuses automated readers (401, 403, 406, 451)
NOT_FOUND = "NOT_FOUND"  # 404 or 410
RATE_LIMITED = "RATE_LIMITED"  # 429
PDF_UNREADABLE = "PDF_UNREADABLE"  # encrypted, damaged, or a scan with no text layer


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


class _TlsChainError(Exception):
    """Certificate verification failed. ``missing_issuer`` means the server did not send an
    intermediate certificate (fixable by fetching it); anything else is not trusted."""

    def __init__(self, missing_issuer: bool) -> None:
        super().__init__("certificate verification failed")
        self.missing_issuer = missing_issuer


_TLS_MISSING_ISSUER_CODES = {20, 21}  # unable to get local issuer, unable to verify leaf


def _status_error(code: int) -> LocalReaderError:
    if code in (401, 403, 406, 451):
        return LocalReaderError(f"Site refused the request (status {code})", category=BLOCKED)
    if code in (404, 410):
        return LocalReaderError(f"Page not found (status {code})", category=NOT_FOUND)
    if code == 429:
        return LocalReaderError(
            "Site is rate limiting requests (status 429)", category=RATE_LIMITED
        )
    return LocalReaderError(f"Page returned status {code}", category=HTTP_STATUS)


def _fetch(
    target: str, *, timeout_seconds: float, context: ssl.SSLContext | None = None
) -> tuple[bytes, str | None, str]:
    """One fetch. Returns (body, charset, content type). Raises LocalReaderError."""
    deadline = time.monotonic() + timeout_seconds
    request = Request(
        target,
        headers={
            "User-Agent": "AgentZero/0.1 source-reader",
            "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,text/plain;q=0.5",
            "Accept-Encoding": "identity",
        },
    )
    https = _GuardedHTTPSHandler(context=context) if context is not None else _GuardedHTTPSHandler
    # build_opener without HTTPCookieProcessor: cookies are neither stored nor sent.
    opener = build_opener(_GuardedHTTPHandler, https, _ValidatingRedirect)
    try:
        with opener.open(request, timeout=max(0.1, timeout_seconds)) as response:
            if not 200 <= response.status < 300:
                raise _status_error(response.status)
            content_type = response.headers.get_content_type()
            is_pdf = content_type in _PDF_TYPES
            if content_type not in _HTML_TYPES and not is_pdf:
                raise LocalReaderError(
                    "Page is not an HTML, PDF or text document", category=UNSUPPORTED_CONTENT
                )
            limit = MAX_PDF_BYTES if is_pdf else MAX_HTML_BYTES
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
                if total > limit:
                    if is_pdf:  # a cut-off PDF cannot be parsed
                        raise LocalReaderError(
                            "PDF exceeds the configured size limit", category=TOO_LARGE
                        )
                    # HTML: the article is almost always in the first part. Read that.
                    chunks.append(chunk[: max(0, len(chunk) - (total - limit))])
                    break
                chunks.append(chunk)
    except LocalReaderError:
        raise
    except HTTPError as exc:
        raise _status_error(exc.code) from exc
    except TimeoutError as exc:
        raise LocalReaderError("Page request timed out", category=TIMEOUT) from exc
    except URLError as exc:
        reason = exc.reason
        if isinstance(reason, ssl.SSLCertVerificationError):
            raise _TlsChainError(
                getattr(reason, "verify_code", None) in _TLS_MISSING_ISSUER_CODES
            ) from exc
        if "timed out" in str(reason).casefold():
            raise LocalReaderError("Page request timed out", category=TIMEOUT) from exc
        raise LocalReaderError("Page request failed", category=FETCH_FAILED) from exc
    except (OSError, http.client.HTTPException) as exc:
        if "timed out" in str(exc).casefold():
            raise LocalReaderError("Page request timed out", category=TIMEOUT) from exc
        raise LocalReaderError("Page request failed", category=FETCH_FAILED) from exc
    return b"".join(chunks), charset, content_type


# ---- servers that do not send their intermediate certificate ----------------------------

_aia_cache: dict[str, tuple[float, str]] = {}
_aia_lock = threading.Lock()


def _cert_pem_from_bytes(data: bytes) -> tuple[str, object]:
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    try:
        cert = x509.load_der_x509_certificate(data)
    except ValueError:
        cert = x509.load_pem_x509_certificate(data)
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii"), cert


def _ca_issuer_urls(cert: object) -> list[str]:
    from cryptography import x509
    from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

    try:
        ext = cert.extensions.get_extension_for_oid(  # type: ignore[attr-defined]
            ExtensionOID.AUTHORITY_INFORMATION_ACCESS
        )
    except x509.ExtensionNotFound:
        return []
    return [
        d.access_location.value
        for d in ext.value
        if d.access_method == AuthorityInformationAccessOID.CA_ISSUERS
        and d.access_location.value.lower().startswith(("http://", "https://"))
    ]


def _download_certificate(url: str, *, timeout_seconds: float) -> bytes:
    """Fetch an issuer certificate. The URL comes from an UNTRUSTED certificate, so it gets the
    same public-address checks as any page, a small size cap, and no redirects to private
    addresses. Whatever is returned is only ever used to BUILD a chain that must still verify."""
    target = validate_public_http_url(url)
    opener = build_opener(_GuardedHTTPHandler, _GuardedHTTPSHandler, _ValidatingRedirect)
    deadline = time.monotonic() + timeout_seconds
    with opener.open(
        Request(target, headers={"User-Agent": "AgentZero/0.1 source-reader"}),
        timeout=max(0.1, timeout_seconds),
    ) as response:
        data = b""
        while len(data) <= MAX_CERT_BYTES:
            if time.monotonic() > deadline:
                raise TimeoutError("certificate download timed out")
            chunk = response.read(8192)
            if not chunk:
                return data
            data += chunk
    raise ValueError("certificate is too large")


def _context_with_intermediates(host: str, port: int, *, timeout_seconds: float) -> ssl.SSLContext:
    """A verifying TLS context that also knows the intermediates the server forgot to send.

    The leaf certificate is read in an unverified handshake only to learn where its issuer is
    published. Verification is then done normally against the system roots plus the downloaded
    intermediates, so an untrusted or self-signed chain still fails."""
    key = f"{host}:{port}"
    now = time.monotonic()
    with _aia_lock:
        cached = _aia_cache.get(key)
    if cached and now - cached[0] < _AIA_TTL_SECONDS:
        bundle = cached[1]
    else:
        probe = ssl.create_default_context()
        probe.check_hostname = False
        probe.verify_mode = ssl.CERT_NONE
        try:
            with socket.create_connection((host, port), timeout=timeout_seconds) as raw:
                _ensure_global_peer(raw)
                with probe.wrap_socket(raw, server_hostname=host) as tls:
                    leaf_der = tls.getpeercert(binary_form=True)
            _pem, cert = _cert_pem_from_bytes(leaf_der)
            pems: list[str] = []
            for _ in range(MAX_CHAIN_DEPTH):
                urls = _ca_issuer_urls(cert)
                if not urls:
                    break
                issuer_pem, issuer = _cert_pem_from_bytes(
                    _download_certificate(urls[0], timeout_seconds=timeout_seconds)
                )
                pems.append(issuer_pem)
                cert = issuer
        except (
            OSError,
            ValueError,
            SourceRetrievalError,
            http.client.HTTPException,
            URLError,
        ) as exc:
            raise LocalReaderError(
                "The site's certificate chain is incomplete and could not be completed",
                category=TLS_UNTRUSTED,
            ) from exc
        bundle = "".join(pems)
        with _aia_lock:
            _aia_cache[key] = (now, bundle)
    context = ssl.create_default_context()
    if bundle:
        context.load_verify_locations(cadata=bundle)
    return context


def _fetch_html(target: str, *, timeout_seconds: float) -> tuple[bytes, str | None]:
    """Kept for callers of the earlier API: HTML or PDF bytes plus the charset."""
    body, charset, _kind = _fetch_with_recovery(target, timeout_seconds=timeout_seconds)
    return body, charset


def _fetch_with_recovery(target: str, *, timeout_seconds: float) -> tuple[bytes, str | None, str]:
    """Fetch with one retry for transient trouble and one repair for a missing intermediate."""
    started = time.monotonic()

    def left() -> float:
        return timeout_seconds - (time.monotonic() - started)

    parts = re.match(r"^(https?)://([^/:?#]+)(?::(\d+))?", target)
    host = parts.group(2) if parts else ""
    port = int(parts.group(3) or 443) if parts and parts.group(1) == "https" else 443
    context: ssl.SSLContext | None = None
    tls_repaired = False
    attempts = 0
    while True:
        attempts += 1
        try:
            return _fetch(target, timeout_seconds=max(0.5, left()), context=context)
        except _TlsChainError as exc:
            if exc.missing_issuer and not tls_repaired and host and left() > 2.0:
                tls_repaired = True
                context = _context_with_intermediates(host, port, timeout_seconds=min(6.0, left()))
                continue
            raise LocalReaderError(
                "The site's certificate cannot be verified", category=TLS_UNTRUSTED
            ) from exc
        except LocalReaderError as exc:
            transient = exc.category in {TIMEOUT, FETCH_FAILED} or (
                exc.category == HTTP_STATUS
                and any(f"status {code}" in str(exc) for code in RETRY_STATUS)
            )
            if transient and attempts < 2 and left() > _MIN_SECONDS_TO_RETRY:
                time.sleep(min(1.0, left() / 4))
                continue
            raise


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


def extract_pdf(data: bytes, *, target: str) -> RetrievedPage:
    """Text from a PDF with a text layer. Raises LocalReaderError when there is none."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise LocalReaderError(
            "The pypdf package is not installed", category=NOT_INSTALLED
        ) from exc
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            raise LocalReaderError("The PDF is password protected", category=PDF_UNREADABLE)
        pieces: list[str] = []
        total = 0
        for page in list(reader.pages)[:MAX_PDF_PAGES]:
            text = (page.extract_text() or "").strip()
            if text:
                pieces.append(text)
                total += len(text)
            if total >= MAX_PAGE_CHARS:
                break
        meta = reader.metadata
        title = (getattr(meta, "title", None) or "").strip() or None
    except LocalReaderError:
        raise
    except Exception as exc:  # noqa: BLE001 - pypdf raises many types on damaged files
        raise LocalReaderError("The PDF could not be read", category=PDF_UNREADABLE) from exc
    text = "\n\n".join(pieces).strip()
    if not text:
        raise LocalReaderError(
            "The PDF has no text layer (it may be a scan)", category=PDF_UNREADABLE
        )
    return RetrievedPage(
        requested_url=target,
        text=text[:MAX_PAGE_CHARS],
        provider=PROVIDER,
        title=title[:300] if title else None,
    )


def read_public_page_local(
    url: str, *, timeout_seconds: float = READ_TIMEOUT_SECONDS
) -> RetrievedPage:
    """Read a public page or PDF locally. Same contract as `read_public_page`."""
    try:
        target = validate_public_http_url(url)
    except LocalReaderError:
        raise
    except SourceRetrievalError as exc:
        raise LocalReaderError(str(exc), category=UNSAFE_URL) from exc
    body, _charset, content_type = _fetch_with_recovery(
        target, timeout_seconds=max(0.1, min(READ_TIMEOUT_SECONDS, timeout_seconds))
    )
    if not body.strip():
        raise LocalReaderError("Page returned no content", category=EMPTY)
    if content_type in _PDF_TYPES:
        return extract_pdf(body, target=target)
    return extract_page(body, target=target)
