"""A deployed API must never run open (no proxy secret, shared development owner)."""

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings


def make(**kw):
    return Settings(_env_file=None, **kw)


def test_a_laptop_may_run_without_a_proxy_secret(monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    assert make().is_deployed is False


def test_a_service_on_render_must_have_a_proxy_secret(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    with pytest.raises(ValidationError, match="WEB_PROXY_SECRET"):
        make()


def test_a_service_on_render_with_the_secret_starts(monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    settings = make(web_proxy_secret=SecretStr("s" * 32))
    assert settings.is_deployed is True


def test_the_route_refuses_to_serve_when_deployed_without_a_secret():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch

    from fastapi import HTTPException

    from app.modules.investigations import routes

    deployed_open = SimpleNamespace(web_proxy_secret=None, is_deployed=True)
    with patch.object(routes, "get_settings", return_value=deployed_open):
        with pytest.raises(HTTPException) as raised:
            asyncio.run(routes.bind_web_client(request=SimpleNamespace(headers={}), session=None))
    assert raised.value.status_code == 503
