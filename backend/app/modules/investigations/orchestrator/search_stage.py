"""Run planned searches and read the most relevant candidate pages."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.investigations.models import (
    Claim,
    Investigation,
    SearchTrace,
    Source,
    utcnow,
)
from app.modules.investigations.orchestrator import common, ports, sourcing
from app.modules.providers import discovery
from app.modules.sources.source_prioritization import prioritize_sources
from app.modules.sources.urls import normalize_source_url


def _relevance_terms(value: str) -> set[str]:
    import re

    stop = {"this", "that", "with", "from", "image", "claim", "media", "the", "and", "for"}
    terms = {word for word in re.findall(r"[a-z0-9]{4,}", value.casefold()) if word not in stop}
    if re.search(r"\bai\b", value.casefold()):
        terms.add("ai")
    return terms


def _execute_searches(
    session: Session,
    investigation: Investigation,
    *,
    source_lanes: set[str] | None = None,
    claim_indices: set[int] | None = None,
    case_deadline: float | None = None,
) -> None:
    settings = ports.get_settings()
    traces = list(
        session.scalars(
            select(SearchTrace)
            .where(
                SearchTrace.investigation_id == investigation.id,
                SearchTrace.action.in_(["planned", "unavailable"]),
            )
            .order_by(SearchTrace.created_at, SearchTrace.id)
        )
    )
    lane_order = {"PRIMARY": 0, "REFERENCE_REPORTING": 1, "FACT_CHECK": 2, "SOCIAL": 3}
    if source_lanes is not None:
        traces = [
            trace
            for trace in traces
            if str((trace.route_metadata or {}).get("source_lane", "PRIMARY")) in source_lanes
            and (
                claim_indices is None
                or int((trace.route_metadata or {}).get("claim_index", 0)) in claim_indices
            )
        ]
    traces.sort(
        key=lambda trace: lane_order.get(
            str((trace.route_metadata or {}).get("source_lane", "PRIMARY")), 0
        )
    )
    max_calls = settings.max_search_queries * max(2, len(discovery.planned_providers(settings)))
    for trace in traces[:max_calls]:
        remaining_seconds = case_deadline - ports.monotonic() if case_deadline is not None else 30.0
        if remaining_seconds <= 0:
            trace.action = "deadline_exceeded"
            session.commit()
            ports.add_limitation(
                session, investigation.id, "Case deadline reached; remaining search steps were cut."
            )
            continue
        provider = trace.provider or "EXA"
        lane = str((trace.route_metadata or {}).get("source_lane", "PRIMARY"))
        if lane == "SOCIAL":
            trace.action = "unavailable"
            session.commit()
            ports.add_limitation(
                session,
                investigation.id,
                "Direct social-platform search is not configured for this investigation.",
            )
            continue
        adapter = discovery.get(provider)
        if adapter is None or not adapter.configured(settings):
            trace.action = "unavailable"
            trace.created_at = utcnow()
            session.commit()
            ports.add_limitation(
                session,
                investigation.id,
                f"{adapter.label if adapter else provider.replace('_', ' ').title()} "
                "search is not configured.",
            )
            continue
        breaker = adapter.breaker()
        if not breaker.allow():
            trace.action = "unavailable"
            trace.created_at = utcnow()
            session.commit()
            ports.add_limitation(
                session,
                investigation.id,
                f"{adapter.label} search was paused after repeated failures; other sources "
                "were used.",
            )
            continue
        query_context = (
            f"Topic: {(trace.route_metadata or {}).get('topic', 'general')}. "
            f"Jurisdiction: {', '.join((trace.route_metadata or {}).get('jurisdiction', []))}. "
            f"Source lane: {lane}. "
            f"Why this lane: {(trace.route_metadata or {}).get('widening_reason', '')}. "
            f"Query: {trace.query or ''}"
        )
        usage = common._usage(session, investigation.id)
        if usage.search_calls >= max_calls:
            trace.action = "budget_exceeded"
            session.commit()
            ports.add_limitation(session, investigation.id, "Search-query budget reached.")
            continue
        usage.search_calls += 1
        trace.created_at = utcnow()
        session.commit()
        try:
            current_lane = common.CURRENT_QUERY_MARKER in (trace.query or "").casefold()
            search_now = utcnow()
            date_filters: dict[str, str] = {}
            if current_lane:
                date_filters = {
                    "start_published_date": (search_now - timedelta(days=30)).date().isoformat(),
                    "end_published_date": search_now.date().isoformat(),
                }
            found = adapter.search(settings, query_context, remaining_seconds, date_filters)
            breaker.record_success()
            provider_results = found.results
            provider_citations = found.citations
            request_id = found.request_id
        except adapter.error_types as exc:
            breaker.record_failure(discovery.failure_category(adapter, exc))
            trace.action = "error"
            trace.created_at = utcnow()
            session.commit()
            ports.add_limitation(
                session,
                investigation.id,
                f"{adapter.label} search could not be completed.",
            )
            continue
        normalized_results: list[dict[str, object]] = []
        for item in provider_results[: settings.max_search_results_per_query]:
            raw_url = item.get("url")
            if not isinstance(raw_url, str):
                continue
            try:
                url = normalize_source_url(raw_url)
            except ValueError:
                continue
            normalized_item = {**item, "url": url}
            if not any(existing["url"] == url for existing in normalized_results):
                normalized_results.append(normalized_item)
        trace.action = "search" if normalized_results else "empty"
        trace.call_reference = request_id
        trace.sources = normalized_results
        trace.citations = provider_citations
        trace.created_at = utcnow()
        for item in normalized_results:
            sourcing._create_source_candidate(
                session,
                investigation,
                url=str(item["url"]),
                title=str(item.get("title") or ""),
                publisher=str(item.get("author") or common._source_domain(str(item["url"])) or ""),
                published_at=common._valid_publication_date(item.get("publishedDate")),
                discovery_method=provider,
                trace_id=trace.id,
            )
        common._audit(
            session,
            investigation.id,
            "SEARCH_COMPLETED",
            {
                "provider": provider,
                "query": trace.query,
                "route": trace.route_metadata,
                "result_count": len(normalized_results),
            },
        )
        session.commit()


def _retrieve_candidates(
    session: Session,
    investigation: Investigation,
    *,
    source_lanes: set[str] | None = None,
    retrieval_cap: int | None = None,
    case_deadline: float | None = None,
) -> dict[UUID, str]:
    settings = ports.get_settings()
    sources = list(
        session.scalars(
            select(Source).where(Source.investigation_id == investigation.id).order_by(Source.id)
        )
    )
    claims = [
        claim.text
        for claim in session.scalars(
            select(Claim).where(Claim.investigation_id == investigation.id)
        )
    ]
    traces = list(
        session.scalars(select(SearchTrace).where(SearchTrace.investigation_id == investigation.id))
    )
    lane_by_trace = {
        trace.id: str((trace.route_metadata or {}).get("source_lane", "PRIMARY"))
        for trace in traces
    }
    context_by_source: dict[UUID, str] = {}
    for source in sources:
        matching_traces = [
            trace
            for trace in traces
            if trace.id == source.discovery_trace_id
            or any(
                isinstance(item, dict) and item.get("url") == source.url for item in trace.sources
            )
        ]
        context_parts: list[str] = []
        for trace in matching_traces:
            if trace.query:
                context_parts.append(trace.query)
            for item in trace.sources:
                if not isinstance(item, dict) or item.get("url") != source.url:
                    continue
                for key in ("title", "highlights", "author"):
                    value = item.get(key)
                    if isinstance(value, str):
                        context_parts.append(value)
                    elif isinstance(value, list):
                        context_parts.extend(str(part) for part in value if part)
        context_by_source[source.id] = " ".join(context_parts)
    sources = _diversify(prioritize_sources(sources, claims, context_by_source=context_by_source))
    retrieved: dict[UUID, str] = {}
    already = common._usage(session, investigation.id).sources_retrieved
    cap = min(
        settings.max_retrieved_sources,
        retrieval_cap if retrieval_cap is not None else settings.max_retrieved_sources,
    )
    prefetched = _prefetch_pages(
        sources, settings, case_deadline, source_lanes, lane_by_trace, slots=cap - already
    )
    for source in sources:
        remaining_seconds = case_deadline - ports.monotonic() if case_deadline is not None else 12.0
        if source_lanes is not None and source.discovery_trace_id:
            if lane_by_trace.get(source.discovery_trace_id, "PRIMARY") not in source_lanes:
                continue
        if source.retrieval_status == "RETRIEVED" and source.content_storage_key:
            try:
                text = ports.get_private_object(key=source.content_storage_key).decode(
                    "utf-8", errors="replace"
                )
                retrieved[source.id] = text[
                    : getattr(settings, "max_retrieved_document_chars", 60_000)
                ]
            except Exception:
                source.retrieval_status = "FAILED"
                session.commit()
            continue
        if source.retrieval_status not in {"CANDIDATE", "SUBMITTED", "NOT_ENABLED"}:
            continue
        if remaining_seconds <= 0:
            # Only a page that was never tried is "not attempted". A page already read keeps
            # its RETRIEVED status: a later pass must never erase evidence that was gathered.
            source.retrieval_status = "NOT_ATTEMPTED_DEADLINE"
            session.commit()
            ports.add_limitation(
                session,
                investigation.id,
                "Case deadline reached; remaining source retrieval steps were cut.",
            )
            continue
        current_count = common._usage(session, investigation.id).sources_retrieved
        effective_retrieval_cap = min(
            settings.max_retrieved_sources,
            retrieval_cap if retrieval_cap is not None else settings.max_retrieved_sources,
        )
        if current_count >= effective_retrieval_cap:
            if current_count >= settings.max_retrieved_sources:
                source.retrieval_status = "NOT_ATTEMPTED_LIMIT"
                session.commit()
                ports.add_limitation(session, investigation.id, "Source retrieval limit reached.")
            # Otherwise only this pass's share is used up; later passes may still read it.
            continue
        text = (
            sourcing._save_retrieved_source(
                session,
                investigation,
                source,
                timeout_seconds=min(remaining_seconds, PAGE_READ_SECONDS),
                prefetched=prefetched.get(source.id),
            )
            if case_deadline is not None
            else sourcing._save_retrieved_source(session, investigation, source)
        )
        if text is not None:
            retrieved[source.id] = text[: getattr(settings, "max_retrieved_document_chars", 60_000)]
    return retrieved


PAGES_PER_SITE_PER_ROUND = 2
# One slow site must never use the whole case's time. A page that has not answered in this
# long is given up on, and the next one is tried.
PAGE_READ_SECONDS = 20.0
# Pages are fetched in parallel (SOURCE_READ_PARALLELISM, at most this many).
PREFETCH_WORKERS = 4
PREFETCH_BATCH_SECONDS = 40.0


def _prefetch_pages(
    sources, settings, case_deadline, source_lanes, lane_by_trace, slots: int | None = None
) -> dict:
    """Fetch the next pages at the same time. Only the network read runs in threads; the
    database is still written one source at a time by the caller. Returns page or error."""
    from concurrent.futures import ThreadPoolExecutor

    from app.modules.providers import reader

    reader_off = getattr(settings, "source_reader_provider", "disabled") == "disabled"
    if case_deadline is None or reader_off:
        return {}
    # Read exactly the pages the loop below would read, never more: extra reads cost money
    # (hosted readers) and time.
    slots = settings.max_retrieved_sources if slots is None else slots
    if slots < 2:
        return {}
    budget = (case_deadline - ports.monotonic()) if case_deadline is not None else 12.0
    if budget <= 1:
        return {}
    timeout = min(budget, PAGE_READ_SECONDS)
    todo = []
    seen_urls: set[str] = set()
    for source in sources:
        if source.retrieval_status not in {"CANDIDATE", "SUBMITTED", "NOT_ENABLED"}:
            continue
        keys = {source.url, getattr(source, "canonical_url", None) or source.url}
        if keys & seen_urls:
            continue  # a copy of a page already in this batch; the loop handles it
        seen_urls |= keys
        if source_lanes is not None and source.discovery_trace_id:
            if lane_by_trace.get(source.discovery_trace_id, "PRIMARY") not in source_lanes:
                continue
        todo.append(source)
        if len(todo) >= slots:
            break
    if len(todo) < 2:
        return {}

    def fetch(item):
        try:
            return item.id, reader.read_page(settings, item.url, timeout)
        except Exception as exc:  # the caller turns this into the usual failure handling
            return item.id, exc

    from concurrent.futures import wait

    from app.modules.sources.retrieval import SourceRetrievalError

    workers = max(1, min(int(getattr(settings, "source_read_parallelism", 2)), PREFETCH_WORKERS))
    if workers == 1:
        return {}  # one at a time: the loop below reads each page itself
    pool = ThreadPoolExecutor(max_workers=workers)
    futures = [pool.submit(fetch, item) for item in todo]
    # The whole batch is bounded, not just each page: three readers per page could otherwise
    # add up to more than the case has left.
    done, late = wait(futures, timeout=min(budget, PREFETCH_BATCH_SECONDS))
    pool.shutdown(wait=False, cancel_futures=True)
    results: dict = {}
    for future in done:
        source_id, outcome = future.result()
        results[source_id] = outcome
    for item, future in zip(todo, futures, strict=True):
        if future in late:
            error = SourceRetrievalError("The page did not answer in time")
            error.category = "TIMEOUT"  # type: ignore[attr-defined]
            results[item.id] = error
    return results


def _diversify(sources: list) -> list:
    """Read at most two pages per site per round before moving to other sites.

    Keeps relevance order within each round, so corroboration from independent sites is
    found before the read budget is spent on one site.
    """
    from app.modules.investigations.evidence_ledger import owner_key

    rounds: list[list] = []
    seen: dict[str, int] = {}
    for source in sources:
        site = owner_key(getattr(source, "domain", None)) or str(getattr(source, "id", ""))
        index = seen.get(site, 0) // PAGES_PER_SITE_PER_ROUND
        seen[site] = seen.get(site, 0) + 1
        while len(rounds) <= index:
            rounds.append([])
        rounds[index].append(source)
    retrieved_first = [
        item for item in sources if getattr(item, "retrieval_status", "") == "RETRIEVED"
    ]
    ordered = [item for group in rounds for item in group]
    return retrieved_first + [item for item in ordered if item not in retrieved_first]
