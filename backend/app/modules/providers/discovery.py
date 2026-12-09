"""Search providers: one registry, one result shape, one way to fail.

A provider only has to say whether it is configured and how to run a query. The pipeline
asks the registry, calls through the circuit breaker, and keeps going when one provider is
down. Adding a provider means adding one entry here, not editing the pipeline.

Providers return leads. A search result is never evidence; only retrieved, validated page
text can affect a finding.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.modules.providers.health import CircuitBreaker, breaker_for


@dataclass(frozen=True)
class DiscoveryResult:
    results: list[dict[str, object]]
    citations: list[dict[str, object]] = field(default_factory=list)
    request_id: str | None = None


class ProviderCallError(RuntimeError):
    """A provider could not answer. ``category`` says why, for health and for people."""

    def __init__(self, provider: str, category: str) -> None:
        super().__init__(f"{provider}: {category}")
        self.provider = provider
        self.category = category


@dataclass(frozen=True)
class DiscoveryProvider:
    name: str
    label: str
    configured: Callable[[object], bool]
    search: Callable[..., DiscoveryResult]
    error_types: tuple[type[Exception], ...]
    # Providers that only make sense for some lanes (for example fact-check databases).
    lanes: frozenset[str] | None = None
    # Extra providers are planned only when explicitly enabled.
    optional: bool = False

    def serves(self, lane: str) -> bool:
        return self.lanes is None or lane in self.lanes

    def breaker(self) -> CircuitBreaker:
        return breaker_for(self.name)


def _secret(settings: object, attr: str) -> str:
    value = getattr(settings, attr, None)
    if value is None:
        return ""
    return (value.get_secret_value() if hasattr(value, "get_secret_value") else str(value)).strip()


# The adapters import the pipeline's ``ports`` at call time, so tests that replace a port
# (``ports.search_exa``) keep working and nothing here imports the pipeline at load time.


def _exa(settings, query: str, timeout: float, filters: dict[str, str]) -> DiscoveryResult:
    from app.modules.investigations.orchestrator import ports

    response = ports.search_exa(
        api_key=_secret(settings, "exa_api_key"),
        query=query,
        num_results=settings.max_search_results_per_query,
        timeout_seconds=timeout,
        **filters,
    )
    return DiscoveryResult(response.results, [], response.request_id)


def _openai(settings, query: str, timeout: float, filters: dict[str, str]) -> DiscoveryResult:
    from app.modules.investigations.orchestrator import ports

    response = ports.search_openai_web(
        api_key=_secret(settings, "openai_api_key"),
        model=settings.openai_model,
        query=query,
        timeout_seconds=timeout,
    )
    return DiscoveryResult(response.results, response.citations, response.request_id)


def _factcheck(settings, query: str, timeout: float, filters: dict[str, str]) -> DiscoveryResult:
    from app.modules.sources.factcheck_search import search_fact_checks

    response = search_fact_checks(
        api_key=_secret(settings, "google_factcheck_api_key"),
        query=query,
        max_age_days=365 * 3,
        timeout_seconds=min(timeout, 15.0),
    )
    return DiscoveryResult(response.results, [], response.request_id)


def _gdelt(settings, query: str, timeout: float, filters: dict[str, str]) -> DiscoveryResult:
    from app.modules.sources.gdelt_search import search_gdelt

    response = search_gdelt(
        enabled=getattr(settings, "gdelt_search_enabled", False) is True,
        query=query,
        source_country="KE",
        timespan="3m",
        max_records=settings.max_search_results_per_query,
        timeout_seconds=min(timeout, 20.0),
    )
    return DiscoveryResult(response.results, [], response.request_id)


def _error_types() -> dict[str, tuple[type[Exception], ...]]:
    from app.modules.sources.exa_search import ExaSearchError
    from app.modules.sources.factcheck_search import FactCheckSearchError
    from app.modules.sources.gdelt_search import GdeltSearchError
    from app.modules.sources.openai_web_search import OpenAIWebSearchError

    return {
        "EXA": (ExaSearchError,),
        "OPENAI_WEB_SEARCH": (OpenAIWebSearchError,),
        "FACT_CHECK_TOOLS": (FactCheckSearchError,),
        "GDELT": (GdeltSearchError,),
    }


def build_registry() -> dict[str, DiscoveryProvider]:
    errors = _error_types()
    return {
        "EXA": DiscoveryProvider(
            "EXA",
            "Exa",
            lambda s: bool(_secret(s, "exa_api_key")),
            _exa,
            errors["EXA"],
        ),
        "OPENAI_WEB_SEARCH": DiscoveryProvider(
            "OPENAI_WEB_SEARCH",
            "OpenAI web search",
            lambda s: bool(_secret(s, "openai_api_key")),
            _openai,
            errors["OPENAI_WEB_SEARCH"],
        ),
        "FACT_CHECK_TOOLS": DiscoveryProvider(
            "FACT_CHECK_TOOLS",
            "Google Fact Check search",
            lambda s: bool(_secret(s, "google_factcheck_api_key")),
            _factcheck,
            errors["FACT_CHECK_TOOLS"],
            lanes=frozenset({"PRIMARY", "REFERENCE_REPORTING", "FACT_CHECK"}),
            optional=True,
        ),
        "GDELT": DiscoveryProvider(
            "GDELT",
            "GDELT news search",
            lambda s: getattr(s, "gdelt_search_enabled", False) is True,
            _gdelt,
            errors["GDELT"],
            lanes=frozenset({"REFERENCE_REPORTING"}),
            optional=True,
        ),
    }


_REGISTRY: dict[str, DiscoveryProvider] | None = None


def registry() -> dict[str, DiscoveryProvider]:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = build_registry()
    return _REGISTRY


def get(name: str) -> DiscoveryProvider | None:
    return registry().get(name)


def planned_providers(settings: object, lane: str = "PRIMARY") -> list[str]:
    """Providers to plan for a query in this lane.

    The two core providers are always planned (an unconfigured one is recorded as
    unavailable, so the gap is visible). Optional providers are planned only when they are
    configured and serve the lane.
    """
    names = []
    for name, provider in registry().items():
        if not provider.optional:
            names.append(name)
        elif provider.configured(settings) and provider.serves(lane):
            names.append(name)
    return names


def failure_category(provider: DiscoveryProvider, exc: Exception) -> str:
    """Normalise an adapter's error into a health category."""
    category = getattr(exc, "category", None)
    if isinstance(category, str) and category:
        return {"not_configured": "not_configured", "bad_request": "bad_request"}.get(
            category, category
        )
    return "unavailable"
