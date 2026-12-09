"""Adapter that gives the chat module "related earlier cases" from the case graph.

Registered once at start-up in ``main.py``. Owner scoping is enforced by ``service.related``,
which returns nothing unless the case belongs to ``owner_id``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.conversations.related import RelatedCase


class CaseGraphRelatedCases:
    def __init__(self, session_factory: Callable[[], Session] | None = None) -> None:
        self._session_factory = session_factory

    def _factory(self) -> Callable[[], Session]:
        if self._session_factory is None:
            from app.db.session import SessionLocal

            return SessionLocal
        return self._session_factory

    def related_cases(
        self, *, owner_id: UUID, investigation_id: UUID, limit: int = 3
    ) -> Sequence[RelatedCase]:
        from app.modules.case_graph import service

        with self._factory()() as session:
            found = service.related(session, owner_id, investigation_id)
        items = (found or {}).get("items", [])
        return [
            RelatedCase(
                reference=i["reference"], title=i.get("title", ""), verdict=i.get("verdict")
            )
            for i in items[:limit]
        ]
