"""Deliver a login code over WhatsApp.

Uses the approved authentication template when `WHATSAPP_LOGIN_TEMPLATE` is set. Without
one, falls back to a plain message, which Meta only delivers to people who wrote to the
business in the last 24 hours. The fallback keeps local testing and the "send LOGIN"
path working before the template is approved.
"""

from __future__ import annotations

import logging

from app.modules.channels import whatsapp
from app.modules.conversations import messages as copy

logger = logging.getLogger(__name__)


def send_phone_code(settings, *, digits: str, code: str) -> bool:
    """Return True if Meta accepted a message. Never raises, never logs the number or code.

    The approved template is tried first. If Meta rejects it (for example the template is
    paused, or its parameters differ from what we send), a plain message is tried, which
    still reaches anyone who wrote to the business in the last 24 hours.
    """
    template = getattr(settings, "whatsapp_login_template", None)
    if template:
        try:
            whatsapp.send_login_code_template(
                digits,
                code,
                template=template,
                language=getattr(settings, "whatsapp_login_template_language", "en"),
            )
            return True
        except (whatsapp.WhatsAppSendError, whatsapp.WhatsAppConfigurationError) as exc:
            logger.warning("login template was not accepted: %s", exc)
    try:
        minutes = int(getattr(settings, "login_code_ttl_seconds", 300)) // 60
        whatsapp.send_text_message(digits, copy.login_code_message(code, minutes))
    except (whatsapp.WhatsAppSendError, whatsapp.WhatsAppConfigurationError) as exc:
        logger.warning("login code was not delivered: %s", exc)
        return False
    return True
