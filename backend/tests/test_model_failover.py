"""Model backends: failover to a fallback, per-task limits and the circuit breaker."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import SecretStr

from app.modules.investigations import investigator as inv
from app.modules.investigations.provider_errors import FailureCategory


def settings(**kw):
    base = dict(
        openai_api_key=SecretStr("sk-test"),
        openai_model="primary-model",
        openai_base_url=None,
        model_fallback_model=None,
        model_fallback_base_url=None,
        model_fallback_api_key=None,
        model_fallback_name="local",
        model_fallback_purposes="WHATSAPP_CONVERSATION,CLAIM_EXTRACTION",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def gateway(**kw):
    with patch.object(inv, "get_settings", return_value=settings(**kw)):
        return inv.ModelGateway()


FALLBACK = dict(
    model_fallback_model="qwen3:4b", model_fallback_base_url="http://localhost:11434/v1"
)


def failing(category):
    return inv.ModelInvocationFailed(provider="openai", model="primary-model", category=category)


class Recorder:
    """Stands in for _structured_call_on: records which backend ran and what it returns."""

    def __init__(self, outcomes):
        self.outcomes = outcomes  # backend name -> exception or value
        self.calls = []

    async def __call__(self, backend, *, purpose, **_):
        self.calls.append(backend.name)
        outcome = self.outcomes[backend.name]
        if isinstance(outcome, Exception):
            raise outcome
        return inv.ModelRun(output=outcome, provider=backend.provider, model=backend.model)


def run(g, rec, purpose="WHATSAPP_CONVERSATION"):
    g._structured_call_on = rec
    return asyncio.run(g._structured_call(purpose=purpose))


def test_with_no_fallback_it_is_a_plain_call_and_errors_propagate():
    g = gateway()
    rec = Recorder({"PRIMARY": failing(FailureCategory.PROVIDER_UNAVAILABLE)})
    with pytest.raises(inv.ModelInvocationFailed):
        run(g, rec)
    assert rec.calls == ["PRIMARY"]


def test_primary_failure_moves_the_task_to_the_fallback_and_records_who_answered():
    g = gateway(**FALLBACK)
    rec = Recorder({"PRIMARY": failing(FailureCategory.RATE_LIMITED), "FALLBACK": "ok"})
    result = run(g, rec)
    assert rec.calls == ["PRIMARY", "FALLBACK"]
    assert (result.provider, result.model, result.output) == ("local", "qwen3:4b", "ok")


def test_a_fallback_only_serves_the_purposes_it_is_trusted_with():
    g = gateway(**FALLBACK)
    rec = Recorder({"PRIMARY": failing(FailureCategory.TIMEOUT), "FALLBACK": "weak answer"})
    with pytest.raises(inv.ModelInvocationFailed):
        run(g, rec, purpose="EVIDENCE_REASONING")
    assert rec.calls == ["PRIMARY"]


def test_errors_that_are_not_about_the_backend_are_not_swallowed():
    g = gateway(**FALLBACK)
    rec = Recorder({"PRIMARY": failing(FailureCategory.PIPELINE_ERROR), "FALLBACK": "ok"})
    with pytest.raises(inv.ModelInvocationFailed):
        run(g, rec)
    assert rec.calls == ["PRIMARY"]


def test_a_backend_that_keeps_failing_is_skipped_until_it_recovers():
    g = gateway(**FALLBACK)
    rec = Recorder({"PRIMARY": failing(FailureCategory.PROVIDER_UNAVAILABLE), "FALLBACK": "ok"})
    for _ in range(3):
        run(g, rec)
    rec.calls.clear()
    run(g, rec)
    assert rec.calls == ["FALLBACK"]  # primary skipped, not retried while its breaker is open


def test_the_last_backend_is_always_tried_even_if_its_breaker_is_open():
    g = gateway(**FALLBACK)
    from app.modules.providers.health import breaker_for

    for _ in range(3):
        breaker_for("model:FALLBACK").record_failure("unavailable")
    rec = Recorder({"PRIMARY": failing(FailureCategory.TIMEOUT), "FALLBACK": "last resort"})
    assert run(g, rec).output == "last resort"


def test_when_every_backend_fails_the_last_error_is_raised():
    g = gateway(**FALLBACK)
    rec = Recorder(
        {
            "PRIMARY": failing(FailureCategory.RATE_LIMITED),
            "FALLBACK": failing(FailureCategory.PROVIDER_UNAVAILABLE),
        }
    )
    with pytest.raises(inv.ModelInvocationFailed) as raised:
        run(g, rec)
    assert raised.value.category == FailureCategory.PROVIDER_UNAVAILABLE


def test_the_local_backend_needs_no_real_api_key():
    g = gateway(**FALLBACK)
    backends = g._backends("WHATSAPP_CONVERSATION")
    assert [b.name for b in backends] == ["PRIMARY", "FALLBACK"]
    assert backends[1].api_key == "local" and backends[1].base_url.startswith("http://localhost")
