"""Circuit breaker and health snapshot for providers.

State lives in the process (each API or worker process tracks what it has seen). That is
enough to stop a failing provider from burning budget and time inside one process. If a
shared view is needed later, only this module changes.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

CLOSED = "closed"  # healthy, calls allowed
OPEN = "open"  # failing, calls skipped until the cooldown ends
HALF_OPEN = "half_open"  # cooldown over, one probe call allowed

# Failure categories that mean the provider is down or refusing us, as opposed to a bad
# request. Only these count toward opening the breaker.
BREAKER_CATEGORIES = frozenset(
    {
        "authentication_failed",
        "quota_exhausted",
        "rate_limited",
        "timeout",
        "unavailable",
        "network_error",
        "server_error",
        "unexpected_response",
    }
)


@dataclass(frozen=True)
class HealthSnapshot:
    name: str
    state: str
    consecutive_failures: int
    last_failure_category: str | None
    seconds_until_retry: float


class CircuitBreaker:
    """Opens after ``failure_threshold`` consecutive failures, retries after ``cooldown``."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._opened_at: float | None = None
        self._probing = False
        self._last_category: str | None = None

    def _state(self) -> str:
        if self._opened_at is None:
            return CLOSED
        if self._clock() - self._opened_at >= self.cooldown_seconds:
            return HALF_OPEN
        return OPEN

    @property
    def state(self) -> str:
        with self._lock:
            return self._state()

    def allow(self) -> bool:
        """True if a call may go ahead. In half-open state exactly one probe is allowed."""
        with self._lock:
            state = self._state()
            if state == CLOSED:
                return True
            if state == HALF_OPEN and not self._probing:
                self._probing = True
                return True
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._probing = False
            self._last_category = None

    def record_failure(self, category: str | None = None) -> None:
        """Count a failure. Categories outside ``BREAKER_CATEGORIES`` (a bad request, for
        example) do not mean the provider is unhealthy and are ignored."""
        with self._lock:
            self._probing = False
            if category is not None and category not in BREAKER_CATEGORIES:
                return
            self._failures += 1
            self._last_category = category
            if self._failures >= self.failure_threshold or self._opened_at is not None:
                self._opened_at = self._clock()

    def snapshot(self) -> HealthSnapshot:
        with self._lock:
            state = self._state()
            wait = 0.0
            if self._opened_at is not None and state == OPEN:
                wait = max(0.0, self.cooldown_seconds - (self._clock() - self._opened_at))
            return HealthSnapshot(
                name=self.name,
                state=state,
                consecutive_failures=self._failures,
                last_failure_category=self._last_category,
                seconds_until_retry=round(wait, 1),
            )


_breakers: dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()


def breaker_for(name: str) -> CircuitBreaker:
    with _registry_lock:
        if name not in _breakers:
            _breakers[name] = CircuitBreaker(name)
        return _breakers[name]


def health_report() -> list[HealthSnapshot]:
    with _registry_lock:
        return [b.snapshot() for b in sorted(_breakers.values(), key=lambda b: b.name)]


def reset_all() -> None:
    """For tests."""
    with _registry_lock:
        _breakers.clear()
