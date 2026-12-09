"""Port for "related earlier cases" shown on a WhatsApp result.

The conversations module only defines this interface. A provider (for example the case
graph module) registers itself at start-up with `set_related_cases_provider`; nothing here
imports it. The line is shown only when the setting `whatsapp_related_cases_enabled` is
true (default off) and a provider is registered. Providers must stay within one owner's
cases: the owner id is passed so they can enforce that.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

logger = logging.getLogger(__name__)

MAX_RELATED = 3


@dataclass(frozen=True)
class RelatedCase:
    reference: str
    title: str = ""
    verdict: str | None = None


@runtime_checkable
class RelatedCasesPort(Protocol):
    def related_cases(
        self, *, owner_id: UUID, investigation_id: UUID, limit: int = MAX_RELATED
    ) -> Sequence[RelatedCase]:
        """Earlier cases of the same owner linked to this one, most relevant first."""
        ...


_provider: RelatedCasesPort | None = None


def set_related_cases_provider(provider: RelatedCasesPort | None) -> None:
    global _provider
    _provider = provider


def get_related_cases_provider() -> RelatedCasesPort | None:
    return _provider


def related_for(
    settings, *, owner_id: UUID, investigation_id: UUID, provider: RelatedCasesPort | None = None
) -> list[RelatedCase]:
    """Related cases when the flag is on and a provider exists; otherwise an empty list.

    Never raises: a failing provider must not break a result message.
    """
    if not getattr(settings, "whatsapp_related_cases_enabled", False):
        return []
    provider = provider or _provider
    if provider is None:
        return []
    try:
        items = provider.related_cases(
            owner_id=owner_id, investigation_id=investigation_id, limit=MAX_RELATED
        )
        return [
            item
            for item in list(items or [])[:MAX_RELATED]
            if isinstance(getattr(item, "reference", None), str) and item.reference
        ]
    except Exception:
        logger.warning("related cases provider failed", exc_info=True)
        return []
