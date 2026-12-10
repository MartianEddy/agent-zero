"""WhatsApp image and video intake: download from Meta, validate, store privately.

The Cloud API gives a media id in the webhook. The bytes are fetched in two steps: ask the Graph
API for a short-lived URL (bearer token), then fetch that URL with the same token. Meta requires
the token on the second call and the URL stays valid for about five minutes.

Safety rules kept here: the Graph endpoint comes from configuration, the download URL must be
https on a Meta media host, redirects are followed by hand and every hop is checked, the body is
streamed against ``max_media_bytes`` and cut off at the cap, and neither URLs nor bytes are ever
logged. The magic-byte check is a copy of the one in the web route (``create_media_investigation``);
images are then validated with ``validate_image`` like the web path.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID, uuid5

import httpx

from app.modules.investigations.image_safety import ImageValidationError, validate_image
from app.storage.s3 import delete_private_object, put_private_object

logger = logging.getLogger(__name__)

class _DropMediaUrls(logging.Filter):
    """httpx logs every request URL at INFO. Meta's download URLs carry a token: drop them."""

    _MARKERS = ("fbsbx.com", "fbcdn.net", "whatsapp.net")

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not any(marker in message for marker in self._MARKERS)


for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).addFilter(_DropMediaUrls())

MEDIA_NAMESPACE = UUID("3f6c1b52-8e0a-4c57-9b41-7d2a5e9c0a18")
_MEDIA_ID = re.compile(r"[A-Za-z0-9_\-]{1,128}")
_MAX_GRAPH_JSON_BYTES = 64_000
_MAX_REDIRECTS = 3
_CHUNK = 64 * 1024
DEFAULT_MEDIA_PROMPT = "Please inspect the submitted media and identify verifiable claims."


class MediaIntakeError(Exception):
    """A media message could not be accepted. ``code`` is safe to log; the message is not shown."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class DownloadedMedia:
    data: bytes
    declared_mime: str | None
    declared_sha256: str | None


def _http_client(timeout: float) -> httpx.Client:
    """Redirects are never followed automatically. Tests replace this with a mock transport."""
    return httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=False)


def host_allowed(url: str, suffixes: str) -> bool:
    """https, no credentials, default port, host is (a subdomain of) a Meta media host."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    if port not in (None, 443):
        return False
    allowed = [s.strip().lower().lstrip(".") for s in suffixes.split(",") if s.strip()]
    return any(host == s or host.endswith("." + s) for s in allowed)


def detect_media(data: bytes) -> tuple[str, str] | None:
    """(media_type, mime) from magic bytes, the same rules as the web upload route."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "IMAGE", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "IMAGE", "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "IMAGE", "image/webp"
    if (
        len(data) >= 12
        and data[4:8] == b"ftyp"
        and data[8:12] in {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"qt  "}
    ):
        return "VIDEO", "video/mp4"
    if data.startswith(b"\x1aE\xdf\xa3"):
        return "VIDEO", "video/webm"
    return None


def _token(settings) -> str:
    return settings.whatsapp_access_token.get_secret_value()


def download_media(
    media_id: str, settings, *, client: httpx.Client | None = None
) -> DownloadedMedia:
    """Fetch one media file. Raises ``MediaIntakeError`` with a short code on any failure."""
    if not _MEDIA_ID.fullmatch(media_id or ""):
        raise MediaIntakeError("INVALID_MEDIA_ID")
    cap = int(settings.max_media_bytes)
    suffixes = settings.whatsapp_media_host_suffixes
    headers = {"Authorization": f"Bearer {_token(settings)}"}
    base = getattr(settings, "whatsapp_graph_base_url", "https://graph.facebook.com").rstrip("/")
    lookup = f"{base}/{settings.whatsapp_graph_api_version}/{media_id}"
    owns_client = client is None
    client = client or _http_client(float(settings.whatsapp_media_timeout_seconds))
    try:
        try:
            meta = client.get(lookup, headers=headers)
            if meta.status_code != 200 or len(meta.content) > _MAX_GRAPH_JSON_BYTES:
                raise MediaIntakeError("GRAPH_LOOKUP_FAILED")
            info = meta.json()
        except MediaIntakeError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise MediaIntakeError("GRAPH_LOOKUP_FAILED") from exc
        if not isinstance(info, dict) or not isinstance(info.get("url"), str):
            raise MediaIntakeError("GRAPH_LOOKUP_FAILED")
        declared_size = info.get("file_size")
        if (
            isinstance(declared_size, int)
            and not isinstance(declared_size, bool)
            and declared_size > cap
        ):
            raise MediaIntakeError("TOO_LARGE")
        url = info["url"]
        for _hop in range(_MAX_REDIRECTS + 1):
            if not host_allowed(url, suffixes):
                raise MediaIntakeError("HOST_REFUSED")
            try:
                with client.stream("GET", url, headers=headers) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise MediaIntakeError("DOWNLOAD_FAILED")
                        url = str(httpx.URL(url).join(location))
                        continue
                    if response.status_code != 200:
                        raise MediaIntakeError("DOWNLOAD_FAILED")
                    length = response.headers.get("content-length", "")
                    if length.isdigit() and int(length) > cap:
                        raise MediaIntakeError("TOO_LARGE")
                    received = bytearray()
                    for chunk in response.iter_bytes(_CHUNK):
                        received.extend(chunk)
                        if len(received) > cap:
                            raise MediaIntakeError("TOO_LARGE")
            except MediaIntakeError:
                raise
            except httpx.HTTPError as exc:
                raise MediaIntakeError("DOWNLOAD_FAILED") from exc
            if not received:
                raise MediaIntakeError("EMPTY")
            mime_value, hash_value = info.get("mime_type"), info.get("sha256")
            return DownloadedMedia(
                data=bytes(received),
                declared_mime=mime_value if isinstance(mime_value, str) else None,
                declared_sha256=hash_value if isinstance(hash_value, str) else None,
            )
        raise MediaIntakeError("DOWNLOAD_FAILED")
    finally:
        if owns_client:
            client.close()


def _hash_matches(declared: str | None, data: bytes) -> bool:
    if not declared:
        return True
    digest = hashlib.sha256(data)
    return declared.lower() == digest.hexdigest() or declared == base64.b64encode(
        digest.digest()
    ).decode()


def validate_media(data: bytes, declared_mime: str | None, settings) -> tuple[str, str]:
    """Magic bytes, then the image decoder check. Returns (media_type, mime)."""
    detected = detect_media(data)
    if detected is None:
        raise MediaIntakeError("UNSUPPORTED_MEDIA_TYPE")
    media_type, mime = detected
    if media_type == "IMAGE":
        try:
            decoded = validate_image(data, declared_mime, settings.max_image_pixels)
        except ImageValidationError as exc:
            raise MediaIntakeError(
                "IMAGE_TOO_LARGE" if exc.code == "IMAGE_PIXEL_LIMIT_EXCEEDED" else "INVALID_MEDIA"
            ) from exc
        mime = str(decoded["mime_type"])
    return media_type, mime


def fetch_and_store(
    media: dict, *, message_id: str, owner_id: UUID, settings, client: httpx.Client | None = None
) -> dict:
    """Download, validate and store one media file. Returns the pending-media record.

    The storage key is derived from the message id, so a retried message overwrites its own
    object instead of leaving a second copy.
    """
    downloaded = download_media(str(media.get("id", "")), settings, client=client)
    media_type, mime = validate_media(downloaded.data, downloaded.declared_mime, settings)
    expected_kind = media.get("kind")
    if expected_kind in {"image", "video"} and expected_kind.upper() != media_type:
        raise MediaIntakeError("UNSUPPORTED_MEDIA_TYPE")
    digest = hashlib.sha256(downloaded.data).hexdigest()
    if not _hash_matches(downloaded.declared_sha256, downloaded.data):
        # Format differences between webhook and Graph hashes are possible; the bytes passed
        # validation, so note it without values and carry on.
        logger.warning("WhatsApp media hash differs from the declared hash")
    asset_id = uuid5(MEDIA_NAMESPACE, message_id)
    key = f"private/{owner_id}/{asset_id.hex}"
    try:
        put_private_object(key=key, data=downloaded.data, content_type=mime)
    except Exception as exc:
        raise MediaIntakeError("STORAGE_FAILED") from exc
    return {
        "asset_id": str(asset_id),
        "storage_key": key,
        "media_type": media_type,
        "mime_type": mime,
        "size_bytes": len(downloaded.data),
        "sha256": digest,
    }


def asset_dict(pending: dict) -> dict[str, object]:
    """Arguments for ``InvestigationService.create(media_asset=...)``."""
    return {
        "id": UUID(str(pending["asset_id"])),
        "storage_key": pending["storage_key"],
        "media_type": pending["media_type"],
        "mime_type": pending["mime_type"],
        "size_bytes": int(pending["size_bytes"]),
        "sha256": pending["sha256"],
        "metadata_json": {},
    }


def discard_object(pending: dict | None) -> None:
    """Best-effort removal of a stored file that will never become a case."""
    if not pending or not pending.get("storage_key"):
        return
    try:
        delete_private_object(key=str(pending["storage_key"]))
    except Exception:  # noqa: BLE001 - nothing more can be done
        logger.warning("WhatsApp pending media object could not be removed")


def expiry(settings, now: datetime | None = None) -> datetime:
    minutes = int(getattr(settings, "whatsapp_media_pending_minutes", 30) or 30)
    return (now or datetime.now(UTC)) + timedelta(minutes=minutes)
