"""Why pages could not be read, and the fixes (measured on 32 real URLs, 2026-12-09)."""

import io
import json
import ssl
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from app.modules.providers import reader
from app.modules.sources import exa_contents as exa
from app.modules.sources import trafilatura_reader as local
from app.modules.sources.retrieval import RetrievedPage, SourceRetrievalError

PORTS = "app.modules.investigations.orchestrator.ports"


def make_pdf(text: str) -> bytes:
    """A small, valid one-page PDF with a real cross-reference table."""
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 144]/Contents 4 0 R"
        b"/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length " + str(len(stream)).encode() + b">>\nstream\n" + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


# ---- PDFs: a quarter of the real sources ------------------------------------------------


def test_a_pdf_with_text_is_read():
    page = local.extract_pdf(
        make_pdf("The 2019 census counted 47.6 million people"), target="https://x.go.ke/a.pdf"
    )
    assert "47.6 million" in page.text and page.provider == "trafilatura"


def test_a_pdf_without_text_is_reported_as_unreadable_not_empty_garbage():
    with pytest.raises(local.LocalReaderError) as raised:
        local.extract_pdf(make_pdf(""), target="https://x.go.ke/scan.pdf")
    assert raised.value.category == local.PDF_UNREADABLE


def test_damaged_pdf_data_does_not_crash():
    with pytest.raises(local.LocalReaderError) as raised:
        local.extract_pdf(b"%PDF-1.4 this is not a pdf", target="https://x.go.ke/bad.pdf")
    assert raised.value.category == local.PDF_UNREADABLE


# ---- status codes are told apart ----------------------------------------------------------


@pytest.mark.parametrize(
    "code,category",
    [
        (403, local.BLOCKED),
        (401, local.BLOCKED),
        (404, local.NOT_FOUND),
        (410, local.NOT_FOUND),
        (429, local.RATE_LIMITED),
        (418, local.HTTP_STATUS),
    ],
)
def test_status_codes_map_to_specific_categories(code, category):
    assert local._status_error(code).category == category


class FakeResponse:
    def __init__(self, status=200, body=b"", ctype="text/html", charset="utf-8"):
        self.status = status
        self._body = io.BytesIO(body)
        self.headers = SimpleNamespace(
            get_content_type=lambda: ctype, get_content_charset=lambda: charset
        )

    def read(self, n=-1):
        return self._body.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_returning(response):
    return SimpleNamespace(open=lambda request, timeout=None: response)


def fetch_with(response):
    with patch.object(local, "build_opener", return_value=opener_returning(response)):
        return local._fetch("https://example.org/", timeout_seconds=5)


def test_any_2xx_response_counts_not_only_200():
    body, _charset, kind = fetch_with(FakeResponse(status=202, body=b"<html>ok</html>"))
    assert body == b"<html>ok</html>" and kind == "text/html"


def test_an_oversized_html_page_is_read_from_its_start_instead_of_failing():
    big = b"<html>" + b"a" * (local.MAX_HTML_BYTES + 5000)
    body, _c, _k = fetch_with(FakeResponse(body=big))
    assert body.startswith(b"<html>") and len(body) == local.MAX_HTML_BYTES


def test_an_oversized_pdf_is_refused_because_a_cut_pdf_cannot_be_parsed():
    big = b"%PDF" + b"a" * (local.MAX_PDF_BYTES + 5000)
    with pytest.raises(local.LocalReaderError) as raised:
        fetch_with(FakeResponse(body=big, ctype="application/pdf"))
    assert raised.value.category == local.TOO_LARGE


def test_other_content_types_are_not_read():
    with pytest.raises(local.LocalReaderError) as raised:
        fetch_with(FakeResponse(body=b"x", ctype="application/zip"))
    assert raised.value.category == local.UNSUPPORTED_CONTENT


# ---- transient failures are retried once -----------------------------------------------


def test_a_timeout_is_retried_once_and_then_succeeds():
    calls = []

    def flaky(target, *, timeout_seconds, context=None):
        calls.append(1)
        if len(calls) == 1:
            raise local.LocalReaderError("slow", category=local.TIMEOUT)
        return b"<html>fine</html>", "utf-8", "text/html"

    with patch.object(local, "_fetch", side_effect=flaky), patch.object(local.time, "sleep"):
        body, _c, _k = local._fetch_with_recovery("https://example.org/", timeout_seconds=12)
    assert body == b"<html>fine</html>" and len(calls) == 2


def test_a_blocked_site_is_not_retried():
    with (
        patch.object(local, "_fetch", side_effect=local._status_error(403)) as fetch,
        pytest.raises(local.LocalReaderError) as raised,
    ):
        local._fetch_with_recovery("https://example.org/", timeout_seconds=12)
    assert raised.value.category == local.BLOCKED and fetch.call_count == 1


# ---- certificate chains --------------------------------------------------------------------


def tls_error(code):
    error = ssl.SSLCertVerificationError(code, "x")
    error.verify_code = code
    return local.URLError(error)


def test_a_missing_intermediate_is_recognised_so_it_can_be_repaired():
    class Opener:
        def open(self, request, timeout=None):
            raise tls_error(20)

    with (
        patch.object(local, "build_opener", return_value=Opener()),
        pytest.raises(local._TlsChainError) as raised,
    ):
        local._fetch("https://example.org/", timeout_seconds=5)
    assert raised.value.missing_issuer is True


def test_a_self_signed_chain_is_never_repaired_or_trusted():
    class Opener:
        def open(self, request, timeout=None):
            raise tls_error(19)  # self-signed certificate in chain

    with (
        patch.object(local, "build_opener", return_value=Opener()),
        patch.object(local, "_context_with_intermediates") as repair,
        pytest.raises(local.LocalReaderError) as raised,
    ):
        local._fetch_with_recovery("https://example.org/", timeout_seconds=12)
    assert raised.value.category == local.TLS_UNTRUSTED
    repair.assert_not_called()


def test_after_repair_the_fetch_is_retried_with_the_verifying_context():
    context = object()
    calls = []

    def fetch(target, *, timeout_seconds, context=None):
        calls.append(context)
        if len(calls) == 1:
            raise local._TlsChainError(True)
        return b"<html>ok</html>", "utf-8", "text/html"

    with (
        patch.object(local, "_fetch", side_effect=fetch),
        patch.object(local, "_context_with_intermediates", return_value=context),
    ):
        body, _c, _k = local._fetch_with_recovery("https://knbs.or.ke/", timeout_seconds=12)
    assert body and calls == [None, context]


def test_a_repair_that_still_fails_verification_is_reported_untrusted():
    def fetch(target, *, timeout_seconds, context=None):
        raise local._TlsChainError(True)

    with (
        patch.object(local, "_fetch", side_effect=fetch),
        patch.object(local, "_context_with_intermediates", return_value=object()),
        pytest.raises(local.LocalReaderError) as raised,
    ):
        local._fetch_with_recovery("https://knbs.or.ke/", timeout_seconds=12)
    assert raised.value.category == local.TLS_UNTRUSTED


# ---- the Exa reader --------------------------------------------------------------------


class UrlopenResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode()

    def read(self, n=-1):
        return self._raw[:n] if n >= 0 else self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def exa_with(payload=None, error=None):
    settings = SimpleNamespace(exa_api_key=SimpleNamespace(get_secret_value=lambda: "k"))
    patches = [patch.object(exa, "get_settings", return_value=settings)]
    if error is not None:
        patches.append(patch.object(exa, "urlopen", side_effect=error))
    else:
        patches.append(patch.object(exa, "urlopen", return_value=UrlopenResponse(payload)))
    return patches


def test_exa_reader_returns_text_and_metadata():
    payload = {
        "results": [{"text": "word " * 60, "title": "Tariff notice", "publishedDate": "2026-05-01"}]
    }
    p1, p2 = exa_with(payload)
    with p1, p2:
        page = exa.read_public_page_exa("https://example.org/a")
    assert page.title == "Tariff notice" and page.provider == "exa_contents"


def test_exa_reader_maps_http_errors_to_health_categories():
    p1, p2 = exa_with(error=HTTPError("u", 429, "x", {}, None))
    with p1, p2, pytest.raises(exa.ExaReaderError) as raised:
        exa.read_public_page_exa("https://example.org/a")
    assert raised.value.category == "rate_limited"


def test_exa_reader_refuses_private_addresses_before_sending_anything():
    with pytest.raises(exa.ExaReaderError) as raised:
        exa.read_public_page_exa("http://127.0.0.1/admin")
    assert raised.value.category == "UNSAFE_URL"


def test_exa_reader_rejects_empty_text():
    p1, p2 = exa_with({"results": [{"text": "tiny"}]})
    with p1, p2, pytest.raises(exa.ExaReaderError):
        exa.read_public_page_exa("https://example.org/a")


# ---- the chain and the breaker ----------------------------------------------------------


def page(text="body " * 50):
    return RetrievedPage(requested_url="https://a.example/", text=text)


def chain(setting="trafilatura_jina_exa"):
    return SimpleNamespace(source_reader_provider=setting)


def test_exa_is_the_last_resort_after_local_and_jina_fail():
    with (
        patch(f"{PORTS}.read_public_page_local", side_effect=local._status_error(403)),
        patch(f"{PORTS}.read_public_page", side_effect=SourceRetrievalError("Reader failed")),
        patch(f"{PORTS}.read_public_page_exa", return_value=page("from exa " * 30)) as via_exa,
    ):
        result = reader.read_page(chain(), "https://www.safaricom.co.ke/x", 10)
    assert "from exa" in result.text and via_exa.call_count == 1


def test_a_cheaper_reader_that_works_means_exa_is_never_called():
    with (
        patch(f"{PORTS}.read_public_page_local", return_value=page()),
        patch(f"{PORTS}.read_public_page_exa") as via_exa,
    ):
        reader.read_page(chain(), "https://example.org/", 10)
    via_exa.assert_not_called()


def test_sites_with_bad_certificates_never_switch_the_local_reader_off_for_everyone():
    err = local.LocalReaderError("untrusted", category=local.TLS_UNTRUSTED)
    with (
        patch(f"{PORTS}.read_public_page_local", side_effect=err) as via_local,
        patch(f"{PORTS}.read_public_page", return_value=page("jina " * 60)),
    ):
        for _ in range(6):
            reader.read_page(chain("trafilatura_then_jina"), "https://energy.go.ke/x", 10)
    assert via_local.call_count == 6  # still tried every time


def test_a_hosted_reader_that_is_rate_limited_is_paused_after_repeated_failures():
    err = SourceRetrievalError("Reader returned HTTP 429")
    with patch(f"{PORTS}.read_public_page", side_effect=err) as via_jina:
        for _ in range(6):
            with pytest.raises(SourceRetrievalError):
                reader.read_page(chain("jina_reader"), "https://example.org/", 10)
    assert via_jina.call_count == 3
