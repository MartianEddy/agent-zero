"""Provider layer: circuit breaker, registry planning and the fact-check guard."""

from types import SimpleNamespace

from pydantic import SecretStr

from app.modules.providers import discovery
from app.modules.providers.health import CLOSED, HALF_OPEN, OPEN, CircuitBreaker
from app.modules.sources.tiers import effective_source_tier


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make(threshold=3, cooldown=60.0):
    clock = Clock()
    return CircuitBreaker(
        "X", failure_threshold=threshold, cooldown_seconds=cooldown, clock=clock
    ), clock


def test_breaker_opens_after_consecutive_failures_and_blocks_calls():
    breaker, _ = make()
    for _ in range(2):
        breaker.record_failure("unavailable")
    assert breaker.state == CLOSED and breaker.allow()
    breaker.record_failure("unavailable")
    assert breaker.state == OPEN and not breaker.allow()


def test_breaker_allows_one_probe_after_cooldown_then_closes_on_success():
    breaker, clock = make()
    for _ in range(3):
        breaker.record_failure("timeout")
    clock.now = 61
    assert breaker.state == HALF_OPEN
    assert breaker.allow() is True  # the probe
    assert breaker.allow() is False  # only one at a time
    breaker.record_success()
    assert breaker.state == CLOSED and breaker.allow()


def test_a_failed_probe_reopens_the_breaker_for_a_full_cooldown():
    breaker, clock = make()
    for _ in range(3):
        breaker.record_failure("rate_limited")
    clock.now = 61
    assert breaker.allow()
    breaker.record_failure("rate_limited")
    assert breaker.state == OPEN
    clock.now = 100
    assert breaker.state == OPEN  # cooldown restarted at 61


def test_a_success_resets_the_failure_count():
    breaker, _ = make()
    breaker.record_failure("timeout")
    breaker.record_failure("timeout")
    breaker.record_success()
    breaker.record_failure("timeout")
    assert breaker.state == CLOSED


def test_bad_requests_do_not_count_against_a_provider():
    breaker, _ = make(threshold=2)
    for _ in range(5):
        breaker.record_failure("bad_request")
    assert breaker.state == CLOSED


def test_snapshot_reports_state_and_wait():
    breaker, clock = make()
    for _ in range(3):
        breaker.record_failure("quota_exhausted")
    clock.now = 20
    snap = breaker.snapshot()
    assert snap.state == OPEN and snap.last_failure_category == "quota_exhausted"
    assert snap.seconds_until_retry == 40.0


def _settings(**kw):
    base = dict(
        exa_api_key=SecretStr("k"),
        openai_api_key=SecretStr("k"),
        google_factcheck_api_key=None,
        gdelt_search_enabled=False,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def test_core_providers_are_always_planned_even_when_unconfigured():
    assert discovery.planned_providers(_settings(exa_api_key=None)) == [
        "EXA",
        "OPENAI_WEB_SEARCH",
    ]


def test_optional_providers_are_off_unless_configured_and_serve_the_lane():
    assert "FACT_CHECK_TOOLS" not in discovery.planned_providers(_settings())
    on = _settings(google_factcheck_api_key=SecretStr("k"), gdelt_search_enabled=True)
    assert "FACT_CHECK_TOOLS" in discovery.planned_providers(on, "PRIMARY")
    assert "GDELT" not in discovery.planned_providers(on, "PRIMARY")  # news lane only
    assert "GDELT" in discovery.planned_providers(on, "REFERENCE_REPORTING")


def test_every_registered_provider_has_a_label_and_error_types():
    for name, provider in discovery.registry().items():
        assert provider.name == name and provider.label and provider.error_types


def test_failure_category_uses_the_adapters_own_category_or_falls_back():
    provider = discovery.get("EXA")

    class WithCategory(Exception):
        category = "rate_limited"

    assert discovery.failure_category(provider, WithCategory()) == "rate_limited"
    assert discovery.failure_category(provider, RuntimeError("x")) == "unavailable"


def test_a_source_found_through_the_fact_check_database_is_only_a_lead():
    found = SimpleNamespace(discovery_method="FACT_CHECK_TOOLS", domain="cbk.go.ke")
    other = SimpleNamespace(discovery_method="EXA", domain="cbk.go.ke")
    assert effective_source_tier(found) == "FACT_CHECK"
    assert effective_source_tier(other) != "FACT_CHECK"


# ---- page readers ---------------------------------------------------------------------

from unittest.mock import patch  # noqa: E402

import pytest  # noqa: E402

from app.modules.providers import reader  # noqa: E402
from app.modules.sources.retrieval import RetrievedPage, SourceRetrievalError  # noqa: E402
from app.modules.sources.trafilatura_reader import LocalReaderError  # noqa: E402

PORTS = "app.modules.investigations.orchestrator.ports"


def _page(text="body"):
    return RetrievedPage(requested_url="https://a.example/", text=text)


def test_local_reader_is_tried_first_and_jina_is_not_called_when_it_works():
    s = SimpleNamespace(source_reader_provider="trafilatura_then_jina")
    with (
        patch(f"{PORTS}.read_public_page_local", return_value=_page("local")) as local,
        patch(f"{PORTS}.read_public_page") as jina,
    ):
        assert reader.read_page(s, "https://a.example/", 5).text == "local"
    local.assert_called_once()
    jina.assert_not_called()


def test_jina_takes_over_when_the_local_reader_cannot_read_the_page():
    s = SimpleNamespace(source_reader_provider="trafilatura_then_jina")
    with (
        patch(
            f"{PORTS}.read_public_page_local",
            side_effect=LocalReaderError("needs js", category="NEEDS_JAVASCRIPT"),
        ),
        patch(f"{PORTS}.read_public_page", return_value=_page("jina")),
    ):
        assert reader.read_page(s, "https://a.example/", 5).text == "jina"


def test_an_unsafe_url_stops_the_chain_and_no_other_reader_sees_it():
    s = SimpleNamespace(source_reader_provider="trafilatura_then_jina")
    with (
        patch(
            f"{PORTS}.read_public_page_local",
            side_effect=LocalReaderError("private address", category="UNSAFE_URL"),
        ),
        patch(f"{PORTS}.read_public_page") as jina,
        pytest.raises(LocalReaderError),
    ):
        reader.read_page(s, "http://10.0.0.1/", 5)
    jina.assert_not_called()


def test_a_reader_that_is_truly_unavailable_is_skipped_and_the_other_still_works():
    """The local reader only counts as down when its package is missing; a flaky site never
    switches it off (see test_reader_robustness)."""
    s = SimpleNamespace(source_reader_provider="trafilatura_then_jina")
    with (
        patch(
            f"{PORTS}.read_public_page_local",
            side_effect=LocalReaderError("missing", category="NOT_INSTALLED"),
        ) as local,
        patch(f"{PORTS}.read_public_page", return_value=_page("jina")),
    ):
        for _ in range(5):
            assert reader.read_page(s, "https://a.example/", 5).text == "jina"
    assert local.call_count == 3  # opened after three failures, then skipped


def test_when_every_reader_fails_the_last_error_is_raised():
    s = SimpleNamespace(source_reader_provider="jina_reader")
    with (
        patch(f"{PORTS}.read_public_page", side_effect=SourceRetrievalError("HTTP 429")),
        pytest.raises(SourceRetrievalError),
    ):
        reader.read_page(s, "https://a.example/", 5)


def test_http_errors_from_jina_are_categorised():
    assert reader.category_of(SourceRetrievalError("Reader returned HTTP 429")) == "rate_limited"
    assert reader.category_of(SourceRetrievalError("HTTP 402")) == "quota_exhausted"
    assert reader.category_of(SourceRetrievalError("HTTP 403")) == "authentication_failed"
    assert reader.category_of(SourceRetrievalError("other")) is None


def test_when_every_reader_fails_the_most_telling_reason_is_reported():
    """An 84 MB scanned PDF: local says TOO_LARGE, the hosted readers only say EMPTY. The
    person should hear "too large", not the last reader's vague answer."""
    s = SimpleNamespace(source_reader_provider="trafilatura_jina_exa")
    with (
        patch(
            f"{PORTS}.read_public_page_local",
            side_effect=LocalReaderError("PDF exceeds the size limit", category="TOO_LARGE"),
        ),
        patch(
            f"{PORTS}.read_public_page",
            side_effect=LocalReaderError("empty", category="EMPTY"),
        ),
        patch(
            f"{PORTS}.read_public_page_exa",
            side_effect=LocalReaderError("empty", category="EMPTY"),
        ),
        pytest.raises(SourceRetrievalError) as caught,
    ):
        reader.read_page(s, "https://a.example/big.pdf", 5)
    assert reader.category_of(caught.value) == "TOO_LARGE"


def test_pages_are_fetched_in_parallel_and_a_slow_batch_is_cut_off():
    import time
    from types import SimpleNamespace as NS

    from app.modules.investigations.orchestrator import search_stage

    settings = NS(
        source_reader_provider="trafilatura", max_retrieved_sources=8, source_read_parallelism=4
    )
    sources = [NS(id=i, url=f"https://s{i}.example/", retrieval_status="CANDIDATE",
                  discovery_trace_id=None) for i in range(4)]

    def slow(_settings, url, _timeout):
        time.sleep(0.5)
        return _page(url)

    start = time.monotonic()
    with (
        patch.object(search_stage.ports, "monotonic", return_value=0.0),
        patch("app.modules.providers.reader.read_page", side_effect=slow),
    ):
        results = search_stage._prefetch_pages(sources, settings, 100.0, None, {})
    assert time.monotonic() - start < 1.5  # four 0.5 s reads at once, not 2 s in a row
    assert set(results) == {0, 1, 2, 3}

    def stuck(_settings, url, _timeout):
        time.sleep(1.0)
        return _page(url)

    with (
        patch.object(search_stage.ports, "monotonic", return_value=0.0),
        patch.object(search_stage, "PREFETCH_BATCH_SECONDS", 0.2),
        patch("app.modules.providers.reader.read_page", side_effect=stuck),
    ):
        results = search_stage._prefetch_pages(sources, settings, 100.0, None, {})
    assert all(reader.category_of(v) == "TIMEOUT" for v in results.values())
