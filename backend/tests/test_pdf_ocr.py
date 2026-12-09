"""OCR for scanned and very large PDFs. No network: responses are faked, PDFs are built here."""

from __future__ import annotations

import io
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.modules.providers import health, reader
from app.modules.sources import pdf_ocr
from app.modules.sources import trafilatura_reader as local
from app.modules.sources.retrieval import SourceRetrievalError

URL = "https://example.org/report.pdf"


# ---- helpers -----------------------------------------------------------------------------


def _scan_pdf(lines: list[str], pages: int = 1) -> bytes:
    """An image-only PDF (no text layer), like a scanner produces."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=44)
    images = []
    for number in range(pages):
        image = Image.new("RGB", (1240, 700), "white")
        draw = ImageDraw.Draw(image)
        for row, line in enumerate(lines):
            draw.text((60, 80 + row * 90), f"{line} {number + 1}" if pages > 1 else line,
                      fill="black", font=font)
        images.append(image)
    out = io.BytesIO()
    images[0].save(out, "PDF", save_all=True, append_images=images[1:], resolution=150.0)
    return out.getvalue()


class _Headers:
    def __init__(self, content_type: str, length: int | None = None) -> None:
        self._type, self._length = content_type, length

    def get_content_type(self) -> str:
        return self._type

    def get_content_charset(self):  # noqa: ANN201
        return None

    def get(self, name: str, default: str = "") -> str:
        if name.lower() == "content-length" and self._length is not None:
            return str(self._length)
        return default


class _Response:
    status = 200

    def __init__(self, body: bytes, *, declare_length: bool = False) -> None:
        self._body = io.BytesIO(body)
        self.headers = _Headers("application/pdf", len(body) if declare_length else None)

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def __enter__(self):  # noqa: ANN204
        return self

    def __exit__(self, *_exc) -> bool:
        return False


def _opener(body: bytes, **kwargs):  # noqa: ANN202
    return SimpleNamespace(open=lambda *_a, **_k: _Response(body, **kwargs))


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.setattr(local, "validate_public_http_url", lambda u: u)
    health.reset_all()
    yield
    health.reset_all()


def _settings(monkeypatch, *, enabled=True, pages=6, budget=40.0, cap=125_000_000):
    monkeypatch.setattr(local, "_ocr_settings", lambda: (enabled, pages, budget, cap))


def _leftovers(tmp_path) -> list[str]:
    return [name for name in os.listdir(tmp_path) if name.startswith("az-pdf-")]


# ---- real OCR (skipped when the extra is not installed) -----------------------------------


@pytest.fixture
def real_ocr():
    pytest.importorskip("pypdfium2")
    pytest.importorskip("rapidocr_onnxruntime")
    pytest.importorskip("cv2")


def test_scanned_pdf_is_read_by_ocr_when_enabled(real_ocr, monkeypatch):
    data = _scan_pdf(["The Finance Act 2023 raised", "the housing levy to 1.5 percent"])
    _settings(monkeypatch, enabled=True)
    with patch.object(local, "build_opener", return_value=_opener(data)):
        page = local.read_public_page_local(URL)
    text = page.text.casefold()
    assert "finance" in text and "housing" in text
    assert "OCR" in page.notes and "OCR_PAGES:1" in page.notes


def test_scanned_pdf_keeps_the_old_failure_when_ocr_is_disabled(monkeypatch):
    pytest.importorskip("PIL")
    data = _scan_pdf(["The Finance Act 2023 raised"])
    _settings(monkeypatch, enabled=False)
    with patch.object(local, "build_opener", return_value=_opener(data)):
        with pytest.raises(local.LocalReaderError) as caught:
            local.read_public_page_local(URL)
    assert caught.value.category == "PDF_UNREADABLE"


def test_large_scanned_pdf_is_streamed_to_disk_ocred_and_deleted(real_ocr, monkeypatch, tmp_path):
    data = _scan_pdf(["Report of the Committee on Salaries"])
    monkeypatch.setattr(local, "MAX_PDF_BYTES", 1_000)  # force the on-disk path
    _settings(monkeypatch, enabled=True)
    with patch.object(local, "build_opener", return_value=_opener(data)):
        page = local.read_public_page_local(URL)
    assert "committee" in page.text.casefold()
    assert _leftovers(tmp_path) == []


# ---- streaming size cap and temp file cleanup (no OCR packages needed) --------------------


def test_cap_is_enforced_while_streaming_and_temp_file_removed(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "MAX_PDF_BYTES", 1_000)
    body = b"%PDF-1.4\n" + b"x" * 20_000  # no Content-Length: only streaming can catch it
    with patch.object(local, "build_opener", return_value=_opener(body)):
        with pytest.raises(local.LocalReaderError) as caught:
            local._fetch(URL, timeout_seconds=5, spool_cap=5_000)
    assert caught.value.category == "TOO_LARGE"
    assert _leftovers(tmp_path) == []


def test_declared_length_over_cap_is_refused_before_download(monkeypatch):
    monkeypatch.setattr(local, "MAX_PDF_BYTES", 1_000)
    response = _Response(b"%PDF" + b"x" * 9_000, declare_length=True)
    reads: list[int] = []
    original = response.read
    response.read = lambda n=-1: reads.append(n) or original(n)
    opener = SimpleNamespace(open=lambda *_a, **_k: response)
    with patch.object(local, "build_opener", return_value=opener):
        with pytest.raises(local.LocalReaderError) as caught:
            local._fetch(URL, timeout_seconds=5, spool_cap=5_000)
    assert caught.value.category == "TOO_LARGE" and reads == []


def test_oversized_pdf_without_ocr_is_still_too_large(monkeypatch):
    monkeypatch.setattr(local, "MAX_PDF_BYTES", 1_000)
    _settings(monkeypatch, enabled=False)
    with patch.object(local, "build_opener", return_value=_opener(b"%PDF" + b"x" * 5_000)):
        with pytest.raises(local.LocalReaderError) as caught:
            local.read_public_page_local(URL)
    assert caught.value.category == "TOO_LARGE"


def test_spooled_file_holds_the_whole_body_and_is_deleted_after_reading(monkeypatch, tmp_path):
    monkeypatch.setattr(local, "MAX_PDF_BYTES", 1_000)
    body = b"%PDF-1.4\n" + bytes(range(256)) * 20
    seen: dict[str, object] = {}

    def fake_extract(path, **_kw):  # noqa: ANN001, ANN202
        seen["exists"] = os.path.exists(path)
        seen["same"] = open(path, "rb").read() == body
        raise local.LocalReaderError("no text", category="PDF_UNREADABLE")

    _settings(monkeypatch, enabled=True)
    with (
        patch.object(local, "build_opener", return_value=_opener(body)),
        patch.object(local, "extract_pdf_with_ocr", fake_extract),
    ):
        with pytest.raises(local.LocalReaderError):
            local.read_public_page_local(URL)
    assert seen == {"exists": True, "same": True}
    assert _leftovers(tmp_path) == []  # removed even though extraction failed


# ---- page cap, budget, lock (a fake recogniser; needs only pypdfium2 and Pillow) ----------


@pytest.fixture
def fake_engine(monkeypatch):
    pytest.importorskip("pypdfium2")
    pytest.importorskip("PIL")
    monkeypatch.setattr(pdf_ocr, "_get_engine", lambda: None)
    calls: list[int] = []

    def recognise(_image) -> str:  # noqa: ANN001
        calls.append(1)
        return f"page text {len(calls)}"

    monkeypatch.setattr(pdf_ocr, "_recognise", recognise)
    return calls


def test_only_the_first_pages_are_read(fake_engine):
    data = _scan_pdf(["some scanned words"], pages=5)
    result = pdf_ocr.ocr_pdf(data, max_pages=2, budget_seconds=30, enough_chars=10**6)
    assert (result.pages_read, result.total_pages, result.partial) == (2, 5, True)
    assert len(fake_engine) == 2


def test_reading_stops_early_once_enough_text_is_collected(fake_engine):
    data = _scan_pdf(["some scanned words"], pages=5)
    result = pdf_ocr.ocr_pdf(data, max_pages=5, budget_seconds=30, enough_chars=5)
    assert result.pages_read == 1


def test_blank_pages_are_skipped_without_recognition(fake_engine):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(out, "PDF")
    result = pdf_ocr.ocr_pdf(out.getvalue(), max_pages=3, budget_seconds=30)
    assert result.text == "" and fake_engine == []


def test_budget_cuts_the_job_off_but_keeps_what_was_read(fake_engine, monkeypatch):
    def slow(_image) -> str:  # noqa: ANN001
        time.sleep(0.3)
        return "slow page text"

    monkeypatch.setattr(pdf_ocr, "_recognise", slow)
    data = _scan_pdf(["some scanned words"], pages=6)
    result = pdf_ocr.ocr_pdf(data, max_pages=6, budget_seconds=0.5, enough_chars=10**6)
    assert 1 <= result.pages_read < 6 and "slow page text" in result.text


def test_only_one_ocr_job_runs_at_a_time(fake_engine, monkeypatch):
    running = 0
    peak = 0
    guard = threading.Lock()

    def recognise(_image) -> str:  # noqa: ANN001
        nonlocal running, peak
        with guard:
            running += 1
            peak = max(peak, running)
        time.sleep(0.1)
        with guard:
            running -= 1
        return "text"

    monkeypatch.setattr(pdf_ocr, "_recognise", recognise)
    data = _scan_pdf(["some scanned words"], pages=2)
    results: list[object] = []
    threads = [
        threading.Thread(
            target=lambda: results.append(pdf_ocr.ocr_pdf(data, max_pages=2, budget_seconds=20))
        )
        for _ in range(3)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 3 and peak == 1


def test_a_waiting_job_gives_up_with_ocr_busy(fake_engine):
    data = _scan_pdf(["some scanned words"])
    with pdf_ocr._JOB_LOCK:
        with pytest.raises(local.LocalReaderError) as caught:
            pdf_ocr.ocr_pdf(data, max_pages=1, budget_seconds=0.2)
    assert caught.value.category == "OCR_BUSY"


# ---- missing packages and the circuit breaker ---------------------------------------------


def test_missing_ocr_packages_give_a_page_level_category(monkeypatch):
    def missing():  # noqa: ANN202
        raise local.LocalReaderError("not installed", category="OCR_UNAVAILABLE")

    monkeypatch.setattr(pdf_ocr, "_get_engine", missing)
    monkeypatch.setattr(pdf_ocr, "_import_pdfium", lambda: object())
    with pytest.raises(local.LocalReaderError) as caught:
        pdf_ocr.ocr_pdf(b"%PDF", max_pages=1, budget_seconds=1)
    assert caught.value.category == "OCR_UNAVAILABLE"


@pytest.mark.parametrize(
    "category", ["TOO_LARGE", "PDF_UNREADABLE", "OCR_UNAVAILABLE", "OCR_BUSY", "OCR_FAILED"]
)
def test_page_level_ocr_failures_never_open_the_local_breaker(category, monkeypatch):
    def fail(_url, _timeout):  # noqa: ANN001, ANN202
        raise local.LocalReaderError("x", category=category)

    monkeypatch.setitem(reader._READERS, "LOCAL", fail)
    settings = SimpleNamespace(source_reader_provider="trafilatura")
    for _ in range(12):
        with pytest.raises(SourceRetrievalError):
            reader.read_page(settings, URL, 5)
    assert health.breaker_for("reader:LOCAL").allow()
