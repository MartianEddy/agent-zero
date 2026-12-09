"""OCR for scanned PDFs that have no text layer, or are too large to hold in memory.

Pure pip, no system packages:
- `pypdfium2` renders a page to a bitmap (pdfium ships inside the wheel; BSD-3/Apache-2.0).
- `rapidocr-onnxruntime` reads the bitmap with PP-OCRv4 ONNX models that ship inside the wheel
  (Apache-2.0), so nothing is downloaded at run time. It needs `opencv-python-headless`.
Both come from the optional `ocr` extra. Nothing here is imported until OCR is needed, so the
app runs without them; a missing package raises `LocalReaderError` with category
`OCR_UNAVAILABLE`, a page-level problem that never opens a reader's circuit breaker.

Language limits: the bundled recogniser is PP-OCRv4 (Chinese and English). It reads Latin
script well, which covers English and Kiswahili, but it has no accented-letter vocabulary and
no Arabic, Amharic or other scripts. Handwriting, stamps, tables and poor scans give errors, so
callers must tell the reader that the text came from OCR and may contain mistakes.

Cost control, because the production worker has 512 MB: one OCR job at a time per process,
pages are rendered one at a time at a bounded pixel size and freed at once, only the first
few pages are read, and a wall-clock budget stops the job (the page in progress finishes).
"""

from __future__ import annotations

import gc
import threading
import time
from dataclasses import dataclass

OCR_UNAVAILABLE = "OCR_UNAVAILABLE"  # the ocr extra is not installed
OCR_BUSY = "OCR_BUSY"  # another OCR job held the process-wide lock for too long
OCR_FAILED = "OCR_FAILED"  # rendering or recognition failed

RENDER_DPI = 150
MAX_RENDER_SIDE_PX = 2000  # longest side of a rendered page; bounds memory per page
MIN_CONFIDENCE = 0.5
BLANK_STD = 4.0  # a page whose pixels barely vary is blank
ENOUGH_CHARS = 4_000  # stop reading more pages once this much text is collected

_JOB_LOCK = threading.Lock()  # only one OCR job at a time in this process
_engine = None
_engine_lock = threading.Lock()


@dataclass(frozen=True)
class OcrResult:
    text: str
    pages_read: int
    total_pages: int

    @property
    def partial(self) -> bool:
        return self.pages_read < self.total_pages


def _error(message: str, category: str):  # noqa: ANN202
    from app.modules.sources.trafilatura_reader import LocalReaderError

    return LocalReaderError(message, category=category)


def _import_pdfium():  # noqa: ANN202
    try:
        import pypdfium2
    except ImportError as exc:
        raise _error("The pypdfium2 package is not installed", OCR_UNAVAILABLE) from exc
    return pypdfium2


def _get_engine():  # noqa: ANN202
    global _engine
    with _engine_lock:
        if _engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise _error(
                    "The rapidocr-onnxruntime package is not installed", OCR_UNAVAILABLE
                ) from exc
            _engine = RapidOCR()
        return _engine


def _recognise(image) -> str:  # noqa: ANN001
    """Text from one rendered page (a BGR numpy array)."""
    result, _elapsed = _get_engine()(image, use_cls=False)
    lines = [
        str(item[1]).strip()
        for item in (result or [])
        if len(item) >= 3 and float(item[2]) >= MIN_CONFIDENCE and str(item[1]).strip()
    ]
    return "\n".join(lines)


def _render_page(pdf, index: int):  # noqa: ANN001, ANN202
    """One page as a BGR array, or None when it is blank."""
    page = pdf[index]
    try:
        width, height = page.get_size()
        scale = min(RENDER_DPI / 72.0, MAX_RENDER_SIDE_PX / max(width, height, 1.0))
        bitmap = page.render(scale=max(scale, 0.1), may_draw_forms=False)
        try:
            array = bitmap.to_numpy()
            if array.ndim == 3 and array.shape[2] == 4:
                array = array[:, :, :3]
            if float(array.std()) < BLANK_STD:
                return None
            return array.copy()
        finally:
            bitmap.close()
    finally:
        page.close()


def ocr_pdf(
    source,  # noqa: ANN001 - a filesystem path (str or Path) or the PDF bytes
    *,
    max_pages: int,
    budget_seconds: float,
    enough_chars: int = ENOUGH_CHARS,
) -> OcrResult:
    """Read the first `max_pages` pages of a PDF by OCR within `budget_seconds`.

    Raises LocalReaderError: OCR_UNAVAILABLE (packages missing), OCR_BUSY (the process-wide
    lock was not free in time), OCR_FAILED (could not render or read).
    """
    pdfium = _import_pdfium()
    _get_engine()  # fail fast, before taking the lock, when the models are not installed
    if not _JOB_LOCK.acquire(timeout=max(0.0, budget_seconds / 2)):
        raise _error("Another OCR job is running", OCR_BUSY)
    try:
        deadline = time.monotonic() + max(0.0, budget_seconds)
        pieces: list[str] = []
        total_chars = 0
        pages_read = 0
        try:
            pdf = pdfium.PdfDocument(source)
        except Exception as exc:  # noqa: BLE001 - pdfium raises PdfiumError and others
            raise _error("The PDF could not be opened for OCR", OCR_FAILED) from exc
        try:
            total_pages = len(pdf)
            limit = min(total_pages, max(1, max_pages))
            for index in range(limit):
                if pages_read and time.monotonic() >= deadline:
                    break
                try:
                    image = _render_page(pdf, index)
                    text = _recognise(image) if image is not None else ""
                except Exception as exc:  # noqa: BLE001
                    if getattr(exc, "category", None):
                        raise
                    if pieces:
                        break  # keep what was read
                    raise _error("A PDF page could not be read by OCR", OCR_FAILED) from exc
                finally:
                    image = None  # noqa: F841 - free the bitmap before the next page
                    gc.collect()
                pages_read += 1
                if text:
                    pieces.append(text)
                    total_chars += len(text)
                if total_chars >= enough_chars:
                    break
        finally:
            pdf.close()
        return OcrResult(
            text="\n\n".join(pieces).strip(), pages_read=pages_read, total_pages=total_pages
        )
    finally:
        _JOB_LOCK.release()
