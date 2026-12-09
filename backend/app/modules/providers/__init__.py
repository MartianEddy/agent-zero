"""Interchangeable providers (search, page reading, models) behind one resilient layer.

Agent Zero never depends on one vendor. Each capability has several providers that are
registered here, health-tracked, and called through a circuit breaker, so one failing
provider is skipped and the others carry on. See ADR-013.
"""
