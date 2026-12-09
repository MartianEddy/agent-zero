"""Shared test setup.

WhatsApp conversation tests drive the handler with a ``MagicMock`` session, which cannot
answer account lookups. For those sessions only, owner resolution returns a fixed owner.
Each sender gets its own stable owner, so a mix-up between two senders still fails a test.
Any real session (SQLite or PostgreSQL) still runs the real account code.
"""

from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid5

import pytest

from app.modules.accounts import service as accounts
from app.modules.conversations.service import common

_NAMESPACE = UUID("00000000-0000-4000-8000-0000000000aa")


def mock_owner(sender_ref: str) -> UUID:
    """A stable owner per sender, so tests that mix up two senders can fail."""
    return uuid5(_NAMESPACE, sender_ref)


@pytest.fixture(autouse=True)
def _fresh_provider_health():
    """Circuit-breaker state is process-wide; every test starts with all providers healthy."""
    from app.modules.providers import health

    health.reset_all()
    yield
    health.reset_all()


@pytest.fixture(autouse=True)
def _owner_for_mock_sessions(monkeypatch):
    real_resolve = accounts.resolve_chat_account
    real_owner_for = common.owner_for

    def resolve(session, refs):
        if isinstance(session, Mock):
            return SimpleNamespace(user_id=mock_owner(refs[0][0]))
        return real_resolve(session, refs)

    def owner_for(session, sender_ref, **kwargs):
        if isinstance(session, Mock):
            return mock_owner(sender_ref)
        return real_owner_for(session, sender_ref, **kwargs)

    monkeypatch.setattr(accounts, "resolve_chat_account", resolve)
    monkeypatch.setattr(common, "owner_for", owner_for)
