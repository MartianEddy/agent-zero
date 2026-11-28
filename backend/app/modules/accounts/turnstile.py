"""Cloudflare Turnstile check, so a script cannot request codes for many numbers.

Without it, the code-request endpoint would let anyone make Agent Zero message strangers
and spend money on each message.
"""

from __future__ import annotations

import json
import logging
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


class TurnstileNotConfigured(RuntimeError):
    pass


def verify(settings, *, token: str | None, client_ip: str | None) -> bool:
    secret = getattr(settings, "turnstile_secret_key", None)
    if secret is None:
        if getattr(settings, "app_env", "production") in {"development", "test"}:
            return True
        raise TurnstileNotConfigured
    if not token or len(token) > 2048:
        return False
    fields = {"secret": secret.get_secret_value(), "response": token}
    if client_ip:
        fields["remoteip"] = client_ip
    request = Request(VERIFY_URL, data=urlencode(fields).encode(), method="POST")
    try:
        with urlopen(request, timeout=5) as response:  # noqa: S310 - fixed https URL
            payload = json.loads(response.read(16_000))
    except (URLError, TimeoutError, OSError, ValueError):
        logger.warning("turnstile verification could not be completed")
        return False
    return bool(isinstance(payload, dict) and payload.get("success") is True)
