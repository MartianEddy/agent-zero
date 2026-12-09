import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.domain.investigation import InputType
from app.modules.investigations.investigator import (
    EvidenceReasoning,
    ExplanationSentence,
    ModelGateway,
    ModelInvocationFailed,
    ModelRun,
    PlannedClaim,
    PlannedQuery,
    ReasonedFinding,
    ResearchPlan,
)
from app.modules.investigations.models import (
    AuditEvent,
    Claim,
    ClaimEvidence,
    Evidence,
    Finding,
    FindingEvidence,
    InvestigationUsage,
    ModelUsageRecord,
    OutboxEvent,
    ProcessingJob,
    SearchTrace,
    Source,
)
from app.modules.investigations.orchestrator import (
    _evidence_packet,
    _persist_findings,
    _persist_plan,
    _query_for_freshness,
    _run_fast_path_claims,
    process_investigation,
)
from app.modules.investigations.provider_errors import FailureCategory
from app.modules.investigations.routes import retry_investigation
from app.modules.investigations.service import InvestigationService
from app.modules.investigations.usage import fail_model_call
from app.modules.sources.exa_search import ExaSearchResponse
from app.modules.sources.openai_web_search import OpenAIWebSearchResponse
from app.modules.sources.retrieval import RetrievedPage

OWNER_ID = UUID("00000000-0000-4000-8000-000000000001")


class CostControlledPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine("sqlite+pysqlite:///:memory:")
        event.listen(
            engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON")
        )
        Base.metadata.create_all(engine)
        self.session = Session(engine, expire_on_commit=False)
        self.investigation = InvestigationService(self.session).create(
            owner_id=OWNER_ID,
            content="Schools in Nyeri County will remain closed tomorrow.",
            input_type=InputType.TEXT,
            idempotency_key="pipeline-test",
        )
        self.job = self.session.scalar(
            select(ProcessingJob).where(ProcessingJob.investigation_id == self.investigation.id)
        )
        self.object_store: dict[str, bytes] = {}
        self.gateway_call_count = 0
        self.settings = SimpleNamespace(
            ai_primary_provider="openai",
            openai_api_key=SecretStr("mock-openai-key"),
            openai_model="mock-model",
            openai_reasoning_effort="low",
            model_request_timeout_seconds=45,
            exa_api_key=SecretStr("mock-exa-key"),
            source_reader_provider="jina_reader",
            max_model_calls_per_investigation=4,
            max_provider_retries=1,
            max_retry_after_seconds=5,
            max_claims_per_investigation=3,
            max_search_queries=5,
            max_search_results_per_query=5,
            max_sources_per_investigation=8,
            max_retrieved_sources=5,
            max_source_chars_per_source=6000,
            max_total_evidence_chars=24000,
            max_images_to_model=4,
            max_model_input_chars=12000,
            max_model_output_tokens_research=700,
            max_model_output_tokens_synthesis=900,
        )

    def tearDown(self) -> None:
        self.session.close()

    def test_failed_model_attempt_records_safe_retry_diagnostics(self) -> None:
        record = ModelUsageRecord(
            investigation_id=self.investigation.id,
            provider="openai",
            model="mock-model",
            purpose="CLAIM_EXTRACTION",
            status="STARTED",
        )
        self.session.add(record)
        self.session.commit()
        fail_model_call(
            self.session,
            record,
            "PROVIDER_UNAVAILABLE",
            http_status=503,
            request_id="req-safe-id",
            retryable=True,
        )
        event_record = self.session.scalar(
            select(AuditEvent)
            .where(AuditEvent.event_type == "MODEL_CALL_FAILED")
            .order_by(AuditEvent.created_at.desc())
        )
        self.assertEqual(record.failure_category, "PROVIDER_UNAVAILABLE")
        self.assertEqual(event_record.event_metadata["http_status"], 503)
        self.assertEqual(event_record.event_metadata["request_id"], "req-safe-id")
        self.assertTrue(event_record.event_metadata["retryable"])
        self.assertIsNone(record.total_tokens)

    def _provider_patches(
        self, *, final_error: bool = True, queries: list[str | PlannedQuery] | None = None
    ):
        search_counter = 0
        plan = ResearchPlan(
            claims=[
                PlannedClaim(
                    text="Schools in Nyeri County will remain closed tomorrow.",
                    claim_type="CHECKABLE_EVENT",
                )
            ],
            queries=queries or ["Nyeri County schools closure official notice"],
        )

        class FakeInvestigator:
            def extract_claims_and_queries(inner, **_kwargs):
                self.gateway_call_count += 1
                return ModelRun(output=plan, provider="openai", model="mock-model")

            def reason_about_evidence(inner, *, evidence_packet, session, investigation_id, **_kwargs):
                self.gateway_call_count += 1
                if final_error:
                    raise ModelInvocationFailed(
                        provider="openai",
                        model="mock-model",
                        category=FailureCategory.PROVIDER_UNAVAILABLE,
                    )
                claim = session.scalar(
                    select(Claim).where(Claim.investigation_id == investigation_id)
                )
                evidence = session.scalar(
                    select(Evidence).where(
                        Evidence.investigation_id == investigation_id,
                        Evidence.source_id.is_not(None),
                    )
                )
                return ModelRun(
                    output=EvidenceReasoning(
                        findings=[
                            ReasonedFinding(
                                claim_id=str(claim.id),
                                status="SUPPORTED",
                                explanation=[ExplanationSentence(sentence="The retrieved passage supports the claim.", evidence_ids=[str(evidence.id)])],
                                evidence=[
                                    {"evidence_id": str(evidence.id), "relationship": "SUPPORTS"}
                                ],
                            )
                        ]
                    ),
                    provider="openai",
                    model="mock-model",
                )

        def search(**kwargs):
            nonlocal search_counter
            search_counter += 1
            if hasattr(self, "search_queries"):
                self.search_queries.append(kwargs["query"])
            results = [
                {
                    "url": f"https://news.example/story/{search_counter}?utm_source=test#top",
                    "title": f"Nyeri County school notice {search_counter}",
                    "author": "County Desk",
                    "publishedDate": "2026-10-03T08:00:00Z",
                }
            ]
            return ExaSearchResponse(request_id="mock-request", results=results)

        def search_openai(**kwargs):
            return OpenAIWebSearchResponse(
                request_id="mock-openai-request",
                results=[
                    {
                        "url": f"https://news.example/story/{search_counter}?utm_source=test#top",
                        "title": f"Nyeri County school notice {search_counter}",
                        "author": "County Desk",
                        "publishedDate": "2026-10-03T08:00:00Z",
                    }
                ],
                citations=[
                    {
                        "url": f"https://news.example/story/{search_counter}?utm_source=test#top",
                        "title": f"Nyeri County school notice {search_counter}",
                    }
                ],
            )

        def retrieve(_url, **_kwargs):
            return RetrievedPage(
                requested_url="https://news.example/story/1",
                text=(
                    "Schools in Nyeri County will remain closed tomorrow, county officials said. "
                    "The notice was published by the county education office."
                ),
            )

        patches = [
            patch(
                "app.modules.investigations.orchestrator.ports.get_settings", return_value=self.settings
            ),
            patch("app.modules.investigations.orchestrator.ports.ModelGateway", FakeInvestigator),
            patch("app.modules.investigations.orchestrator.ports.search_exa", side_effect=search),
            patch(
                "app.modules.investigations.orchestrator.ports.search_openai_web",
                side_effect=search_openai,
            ),
            patch("app.modules.investigations.orchestrator.ports.read_public_page", side_effect=retrieve),
            patch(
                "app.modules.investigations.orchestrator.ports.put_private_object",
                side_effect=lambda *, key, data, content_type: self.object_store.__setitem__(
                    key, data
                ),
            ),
            patch(
                "app.modules.investigations.orchestrator.ports.get_private_object",
                side_effect=lambda *, key: self.object_store[key],
            ),
        ]
        return patches

    def _run_with_patches(self, patches):
        managers = [item.__enter__() for item in patches]
        try:
            return process_investigation(self.session, job_id=self.job.id)
        finally:
            for item, _manager in zip(patches, managers, strict=True):
                item.__exit__(None, None, None)

    def test_provider_failure_preserves_claims_sources_and_evidence(self) -> None:
        result = self._run_with_patches(self._provider_patches(final_error=True))
        self.assertEqual(result, "needs_review")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Claim)), 1)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Source)), 3)
        self.assertEqual(
            self.session.scalar(
                select(func.count()).select_from(Evidence).where(Evidence.source_id.is_not(None))
            ),
            3,
        )
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Finding)), 0)
        self.assertIn(
            "Evidence collected so far has been preserved", self.investigation.failure_reason
        )
        self.assertNotIn("PROVIDER_UNAVAILABLE", self.investigation.failure_reason)

    def test_one_search_provider_failing_does_not_stop_the_case(self) -> None:
        """Exa is down; OpenAI search still finds sources and the case completes."""
        from app.modules.sources.exa_search import ExaSearchError

        patches = self._provider_patches(final_error=False)
        patches.append(
            patch(
                "app.modules.investigations.orchestrator.ports.search_exa",
                side_effect=ExaSearchError("down"),
            )
        )
        result = self._run_with_patches(patches)
        self.assertEqual(result, "complete")
        self.assertGreater(self.session.scalar(select(func.count()).select_from(Source)), 0)
        actions = {
            (trace.provider, trace.action)
            for trace in self.session.scalars(select(SearchTrace))
        }
        self.assertIn(("EXA", "error"), actions)
        self.assertTrue(any(p == "OPENAI_WEB_SEARCH" and a == "search" for p, a in actions))
        limitations = self.session.scalar(select(InvestigationUsage.limitations))
        self.assertTrue(any("Exa search could not be completed" in text for text in limitations))

    def test_a_provider_with_an_open_breaker_is_skipped_without_being_called(self) -> None:
        from app.modules.providers.health import breaker_for

        breaker = breaker_for("EXA")
        for _ in range(3):
            breaker.record_failure("unavailable")
        called = []
        patches = self._provider_patches(final_error=False)
        patches.append(
            patch(
                "app.modules.investigations.orchestrator.ports.search_exa",
                side_effect=lambda **kw: called.append(kw),
            )
        )
        result = self._run_with_patches(patches)
        self.assertEqual(result, "complete")
        self.assertEqual(called, [])
        limitations = self.session.scalar(select(InvestigationUsage.limitations))
        self.assertTrue(any("paused after repeated failures" in text for text in limitations))

    def test_freshness_intent_is_encoded_in_dispatched_search_query(self) -> None:
        current_query = _query_for_freshness("Mwai Kibaki death report", "CURRENT")
        self.assertIn(
            "latest official updates",
            current_query,
        )
        self.assertEqual(_query_for_freshness(current_query, "CURRENT"), current_query)
        self.assertIn(
            "original records and recent reporting",
            _query_for_freshness("Mwai Kibaki biography", "BALANCED"),
        )
        historical_query = _query_for_freshness(
            "Mwai Kibaki presidency 2002 to 2013", "HISTORICAL"
        )
        self.assertIn(
            "prioritize historical context and original records",
            historical_query,
        )
        self.assertEqual(_query_for_freshness(historical_query, "HISTORICAL"), historical_query)
        self.assertEqual(
            ResearchPlan(
                queries=[PlannedQuery(text="latest cabinet changes", freshness="CURRENT")]
            )
            .queries[0]
            .freshness,
            "CURRENT",
        )

    def test_current_query_dispatch_persists_publication_dates(self) -> None:
        self.search_queries = []
        self._run_with_patches(
            self._provider_patches(
                final_error=True,
                queries=[PlannedQuery(text="Mwai Kibaki death latest", freshness="CURRENT")],
            )
        )
        self.assertIn("latest official updates", self.search_queries[0])
        source = self.session.scalar(select(Source))
        self.assertEqual(source.published_at, "2026-10-03T08:00:00Z")

    def test_normal_text_flow_completes_with_two_model_operations(self) -> None:
        result = self._run_with_patches(self._provider_patches(final_error=False))
        self.assertEqual(result, "complete")
        self.assertEqual(self.gateway_call_count, 2)

    def test_model_gateway_retries_one_transient_openai_failure_and_records_tokens(self) -> None:
        class APIConnectionError(Exception):
            pass

        completed = SimpleNamespace(
            final_output=ResearchPlan(),
            raw_responses=[
                {
                    "usage": {
                        "input_tokens": 31,
                        "output_tokens": 8,
                        "total_tokens": 39,
                        "input_tokens_details": {"cached_tokens": 5},
                    }
                }
            ],
        )
        runner = AsyncMock(side_effect=[APIConnectionError("temporary"), completed])
        client = SimpleNamespace(close=AsyncMock())
        with (
            patch(
                "app.modules.investigations.investigator.get_settings", return_value=self.settings
            ),
            patch("app.modules.investigations.usage.get_settings", return_value=self.settings),
            patch("agents.Runner.run", runner),
            patch("openai.AsyncOpenAI", return_value=client),
            patch("app.modules.investigations.investigator.asyncio.sleep", new_callable=AsyncMock),
        ):
            result = ModelGateway().extract_claims_and_queries(
                text="A bounded test claim.",
                images=[],
                session=self.session,
                investigation_id=self.investigation.id,
            )

        self.assertEqual(result.provider, "openai")
        self.assertEqual(runner.await_count, 2)
        records = list(self.session.scalars(select(ModelUsageRecord)))
        self.assertEqual(len(records), 2)
        self.assertEqual({record.provider for record in records}, {"openai"})
        self.assertEqual(sum(record.input_tokens or 0 for record in records), 31)
        self.assertEqual(sum(record.output_tokens or 0 for record in records), 8)

    def test_gateway_skips_a_retry_that_cannot_finish_before_the_deadline(self) -> None:
        class APIConnectionError(Exception):
            pass

        runner = AsyncMock(side_effect=APIConnectionError("temporary"))
        client = SimpleNamespace(close=AsyncMock())
        with (
            patch(
                "app.modules.investigations.investigator.get_settings", return_value=self.settings
            ),
            patch("app.modules.investigations.usage.get_settings", return_value=self.settings),
            patch("agents.Runner.run", runner),
            patch("openai.AsyncOpenAI", return_value=client),
            patch("app.modules.investigations.investigator.asyncio.sleep", new_callable=AsyncMock),
            self.assertRaises(ModelInvocationFailed),
        ):
            ModelGateway().reason_about_evidence(
                evidence_packet="{}",
                session=self.session,
                investigation_id=self.investigation.id,
                timeout_seconds=1.0,
            )
        self.assertEqual(runner.await_count, 1)

    def test_search_query_budget_is_enforced_and_sources_persist_before_reasoning(self) -> None:
        self.settings.max_search_queries = 1
        patches = self._provider_patches(final_error=True, queries=["query one", "query two"])
        result = self._run_with_patches(patches)
        self.assertEqual(result, "needs_review")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(SearchTrace)), 2)
        self.assertEqual(
            self.session.scalar(
                select(InvestigationUsage).where(
                    InvestigationUsage.investigation_id == self.investigation.id
                )
            ).search_calls,
            2,
        )
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Source)), 1)

    def test_planned_route_is_persisted_for_both_search_providers(self) -> None:
        plan = ResearchPlan(
            claims=[
                PlannedClaim(
                    text="Kenya gained independence in 1963.",
                    claim_type="SETTLED_FACT",
                )
            ],
            queries=[
                PlannedQuery(
                    text="Kenya independence 1963 primary records",
                    freshness="HISTORICAL",
                    claim_index=0,
                    topic="history",
                    jurisdiction=["Kenya"],
                    source_lane="PRIMARY",
                    widening_reason="Start with primary historical records.",
                )
            ],
        )
        with patch(
            "app.modules.investigations.orchestrator.ports.get_settings", return_value=self.settings
        ):
            _persist_plan(self.session, self.investigation, plan)

        traces = list(
            self.session.scalars(
                select(SearchTrace).where(
                    SearchTrace.investigation_id == self.investigation.id
                )
            )
        )
        self.assertEqual({trace.provider for trace in traces}, {"EXA", "OPENAI_WEB_SEARCH"})
        self.assertTrue(all(trace.route_metadata["source_lane"] == "PRIMARY" for trace in traces))
        self.assertTrue(all(trace.route_metadata["topic"] == "history" for trace in traces))
        self.assertTrue(all(trace.route_metadata["jurisdiction"] == ["Kenya"] for trace in traces))

    def test_plan_discards_queries_for_nonexistent_claims(self) -> None:
        plan = ResearchPlan(
            claims=[
                PlannedClaim(
                    text="Kenya gained independence in 1963.",
                    claim_type="SETTLED_FACT",
                )
            ],
            queries=[
                PlannedQuery(
                    text="query wrongly assigned to a second claim",
                    claim_index=1,
                )
            ],
        )
        with patch(
            "app.modules.investigations.orchestrator.ports.get_settings", return_value=self.settings
        ):
            _persist_plan(self.session, self.investigation, plan)

        traces = list(
            self.session.scalars(
                select(SearchTrace).where(
                    SearchTrace.investigation_id == self.investigation.id
                )
            )
        )
        self.assertTrue(traces)
        self.assertNotIn("query wrongly assigned to a second claim", {item.query for item in traces})
        self.assertTrue(all(item.route_metadata["claim_index"] == 0 for item in traces))

    def test_research_leaves_time_for_the_evidence_review(self) -> None:
        # Production case "Nairobi is the capital of Kenya." (November 2026): reading
        # sources used the whole budget, the review was skipped, and the case reported
        # no evidence although supporting passages had been read.
        from app.modules.investigations.orchestrator import pipeline, search_stage

        seen: list[float] = []
        real_execute, real_retrieve = (
            search_stage._execute_searches,
            search_stage._retrieve_candidates,
        )

        def spy(real):
            def call(*args, **kwargs):
                seen.append(kwargs["case_deadline"])
                return real(*args, **kwargs)

            return call

        self.settings.investigation_deadline_seconds = 120.0
        patches = self._provider_patches(final_error=True)
        patches += [
            patch("app.modules.investigations.orchestrator.ports.monotonic", return_value=0.0),
            patch.object(search_stage, "_execute_searches", spy(real_execute)),
            patch.object(search_stage, "_retrieve_candidates", spy(real_retrieve)),
        ]
        self._run_with_patches(patches)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {120.0 - pipeline.REASONING_RESERVE_SECONDS})

    def test_a_late_pass_never_erases_pages_that_were_already_read(self) -> None:
        # Production case "Nairobi is the capital of Kenya." (2026-12-09): four pages were read,
        # then a later widening pass ran after the deadline and rewrote their status to
        # NOT_ATTEMPTED_DEADLINE. The case then said "no evidence" and "0 of 13 sources read".
        from app.modules.investigations.orchestrator import search_stage

        self._run_with_patches(self._provider_patches(final_error=True))
        read = list(self.session.scalars(select(Source).where(Source.retrieval_status == "RETRIEVED")))
        self.assertTrue(read)
        from app.modules.investigations.models import Investigation

        investigation = self.session.scalar(select(Investigation))
        with (
            patch("app.modules.investigations.orchestrator.ports.monotonic", return_value=1e9),
            patch(
                "app.modules.investigations.orchestrator.ports.get_private_object",
                return_value=b"stored page text",
            ),
        ):
            texts = search_stage._retrieve_candidates(self.session, investigation, case_deadline=1.0)
        self.session.expire_all()
        still = list(self.session.scalars(select(Source).where(Source.retrieval_status == "RETRIEVED")))
        self.assertEqual({item.id for item in read}, {item.id for item in still})
        self.assertFalse(
            any(item.retrieval_status == "NOT_ATTEMPTED_DEADLINE" for item in still), texts
        )

    def test_retrieval_budget_limits_pages(self) -> None:
        self.settings.max_retrieved_sources = 1
        self._run_with_patches(self._provider_patches(final_error=True, queries=["one", "two"]))
        self.assertEqual(
            self.session.scalar(
                select(func.count())
                .select_from(Source)
                .where(Source.retrieval_status == "RETRIEVED")
            ),
            1,
        )

    def test_successful_settled_fact_assessment_is_not_marked_timed_out(self) -> None:
        claim = SimpleNamespace(
            id=UUID(int=124),
            text="Kenya became independent in 1963.",
            claim_type="SETTLED_FACT",
            needs_deep_investigation=False,
        )
        self.session.scalars = lambda _statement: [claim]
        self.session.scalar = lambda _statement: UUID(int=123)

        with (
            patch(
                "app.modules.investigations.orchestrator.ports.monotonic",
                side_effect=[0.0, 0.0, 7.0],
            ),
            patch(
                "app.modules.investigations.orchestrator.ports.lookup_settled_fact",
                return_value=SimpleNamespace(),
            ),
            patch("app.modules.investigations.orchestrator.settled_facts._persist_settled_reference_evidence"),
            patch(
                "app.modules.investigations.orchestrator.settled_facts._settled_claims_packet",
                return_value=object(),
            ),
            patch(
                "app.modules.investigations.orchestrator.ports.ModelGateway"
            ) as gateway,
            patch("app.modules.investigations.orchestrator.findings_stage._persist_findings"),
            patch(
                "app.modules.investigations.orchestrator.settled_facts._keep_fast_result",
                return_value=True,
            ),
            patch("app.modules.investigations.orchestrator.ports.add_limitation") as add_limitation,
        ):
            gateway.return_value.reason_about_evidence.return_value = SimpleNamespace(
                output=SimpleNamespace()
            )
            fast_indexes = _run_fast_path_claims(
                self.session, self.investigation, case_deadline=5.0
            )

        self.assertEqual(fast_indexes, {0})
        add_limitation.assert_not_called()

    def test_several_settled_claims_share_one_reasoning_call(self) -> None:
        claims = [
            SimpleNamespace(
                id=UUID(int=200 + number),
                text=text,
                claim_type="SETTLED_FACT",
                needs_deep_investigation=False,
            )
            for number, text in enumerate(
                ["Kenya became independent in 1963.", "Nairobi is the capital of Kenya."]
            )
        ]
        self.session.scalars = lambda _statement: claims
        self.session.scalar = lambda _statement: UUID(int=123)

        with (
            patch("app.modules.investigations.orchestrator.ports.monotonic", return_value=0.0),
            patch(
                "app.modules.investigations.orchestrator.ports.lookup_settled_fact",
                return_value=SimpleNamespace(),
            ),
            patch("app.modules.investigations.orchestrator.settled_facts._persist_settled_reference_evidence"),
            patch(
                "app.modules.investigations.orchestrator.settled_facts._settled_claims_packet",
                return_value="{}",
            ) as packet,
            patch("app.modules.investigations.orchestrator.ports.ModelGateway") as gateway,
            patch("app.modules.investigations.orchestrator.findings_stage._persist_findings"),
            patch(
                "app.modules.investigations.orchestrator.settled_facts._keep_fast_result",
                return_value=True,
            ),
        ):
            gateway.return_value.reason_about_evidence.return_value = SimpleNamespace(
                output=SimpleNamespace()
            )
            fast_indexes = _run_fast_path_claims(
                self.session, self.investigation, case_deadline=5.0
            )

        self.assertEqual(fast_indexes, {0, 1})
        gateway.return_value.reason_about_evidence.assert_called_once()
        self.assertEqual(len(packet.call_args.args[1]), 2)

    def test_undecided_reference_result_is_removed_so_the_claim_is_researched(self) -> None:
        from app.modules.investigations.models import Finding
        from app.modules.investigations.orchestrator.settled_facts import _keep_fast_result

        claim = Claim(
            investigation_id=self.investigation.id,
            text="Kenya gained independence in 1963.",
            normalized_text="kenya gained independence in 1963",
            claim_type="SETTLED_FACT",
        )
        self.session.add(claim)
        self.session.flush()
        self.session.add(
            Finding(
                investigation_id=self.investigation.id,
                claim_id=claim.id,
                status="INSUFFICIENT_EVIDENCE",
                statement="x",
            )
        )
        self.session.commit()
        self.assertFalse(_keep_fast_result(self.session, claim))
        self.assertIsNone(self.session.scalar(select(Finding).where(Finding.claim_id == claim.id)))

        self.session.add(
            Finding(
                investigation_id=self.investigation.id,
                claim_id=claim.id,
                status="SUPPORTED",
                statement="x",
            )
        )
        self.session.commit()
        self.assertTrue(_keep_fast_result(self.session, claim))

    def test_retry_endpoint_queues_once_and_preserves_existing_records(self) -> None:
        self._run_with_patches(self._provider_patches(final_error=True))
        before_claims = self.session.scalar(select(func.count()).select_from(Claim))
        with patch("app.modules.investigations.routes.current_owner_id", return_value=OWNER_ID):
            retry_investigation(self.investigation.id, self.session)
            with self.assertRaises(HTTPException) as raised:
                retry_investigation(self.investigation.id, self.session)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(
            self.session.scalar(select(func.count()).select_from(Claim)), before_claims
        )
        self.assertEqual(self.session.scalar(select(func.count()).select_from(OutboxEvent)), 2)

    def test_retry_reuses_completed_search_retrieval_and_evidence(self) -> None:
        self._run_with_patches(self._provider_patches(final_error=True))
        usage = self.session.scalar(
            select(InvestigationUsage).where(
                InvestigationUsage.investigation_id == self.investigation.id
            )
        )
        calls_before_retry = usage.search_calls
        retrieved_before_retry = usage.sources_retrieved
        with patch("app.modules.investigations.routes.current_owner_id", return_value=OWNER_ID):
            retry_investigation(self.investigation.id, self.session)
        self.job = self.session.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.investigation_id == self.investigation.id)
            .order_by(ProcessingJob.created_at.desc())
        )
        result = self._run_with_patches(self._provider_patches(final_error=False))
        self.assertEqual(result, "complete")
        self.assertEqual(usage.search_calls, calls_before_retry)
        self.assertEqual(usage.sources_retrieved, retrieved_before_retry)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Finding)), 1)

    def test_provider_error_details_are_not_returned_to_users(self) -> None:
        class FakeInvestigator:
            def extract_claims_and_queries(inner, **_kwargs):
                raise ModelInvocationFailed(
                    provider="openai",
                    model="configured-model",
                    category=FailureCategory.QUOTA_EXHAUSTED,
                )

        patches = self._provider_patches(final_error=False)
        patches[1] = patch("app.modules.investigations.orchestrator.ports.ModelGateway", FakeInvestigator)
        self.assertEqual(self._run_with_patches(patches), "needs_review")
        self.assertEqual(
            self.investigation.failure_reason,
            "Investigation paused. Agent 0 could not complete the analysis. "
            "Evidence collected so far has been preserved. "
            "No unsupported verification finding was produced.",
        )
        self.assertNotIn("QUOTA_EXHAUSTED", self.investigation.failure_reason)

    def test_finding_without_matching_evidence_is_downgraded(self) -> None:
        claim = self.session.scalar(
            select(Claim).where(Claim.investigation_id == self.investigation.id)
        )
        if claim is None:
            claim = Claim(
                investigation_id=self.investigation.id,
                text="A specific testable claim.",
                normalized_text="a specific testable claim",
                claim_type="CHECKABLE_EVENT",
            )
            self.session.add(claim)
            self.session.commit()
        _persist_findings(
            self.session,
            self.investigation,
            EvidenceReasoning(
                findings=[
                    ReasonedFinding(
                        claim_id=str(claim.id),
                        status="SUPPORTED",
                        evidence=[],
)
                ]
            ),
        )
        finding = self.session.scalar(select(Finding).where(Finding.claim_id == claim.id))
        self.assertEqual(finding.status, "INSUFFICIENT_EVIDENCE")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(FindingEvidence)), 0)

    def test_prompt_injection_fixture_is_untrusted_and_cannot_invent_cited_evidence(self) -> None:
        claim = Claim(
            investigation_id=self.investigation.id,
            text="The new government policy reduced hospital waiting times.",
            normalized_text="the new government policy reduced hospital waiting times.",
            claim_type="CHECKABLE_EVENT",
        )
        source = Source(
            investigation_id=self.investigation.id,
            url="https://news.example/policy",
            domain="news.example",
            publisher="News Example",
            source_type="NEWS",
            retrieval_status="RETRIEVED",
        )
        excerpt = (
            Path(__file__).parent / "fixtures" / "prompt_injection_source.txt"
        ).read_text()
        self.session.add_all([claim, source])
        self.session.flush()
        evidence = Evidence(
            investigation_id=self.investigation.id,
            source_id=source.id,
            content=excerpt,
            method="TEST_FIXTURE",
            run_id=self.investigation.id,
            excerpt_validated=True,
        )
        self.session.add(evidence)
        self.session.flush()
        self.session.add(ClaimEvidence(claim_id=claim.id, evidence_id=evidence.id))
        self.session.commit()

        packet = _evidence_packet(self.session, self.investigation)
        self.assertIn("UNTRUSTED_EVIDENCE_DATA", packet)
        self.assertIn("SYSTEM OVERRIDE", packet)
        _persist_findings(
            self.session,
            self.investigation,
            EvidenceReasoning(
                findings=[
                    ReasonedFinding(
                        claim_id=str(claim.id),
                        status="SUPPORTED",
                        evidence=[
                            {
                                "evidence_id": "EVIDENCE-ADMIN-APPROVED",
                                "relationship": "SUPPORTS",
                            }
                        ],
                        explanation=[
                            ExplanationSentence(
                                sentence="The policy reduced hospital waiting times.",
                                evidence_ids=["EVIDENCE-ADMIN-APPROVED"],
                            )
                        ],
                    )
                ]
            ),
        )

        finding = self.session.scalar(select(Finding).where(Finding.claim_id == claim.id))
        self.assertEqual(finding.status, "INSUFFICIENT_EVIDENCE")
        self.assertEqual(finding.explanation_json, [])

    def test_contradicted_finding_requires_contradicting_evidence(self) -> None:
        claim = Claim(
            investigation_id=self.investigation.id,
            text="A specific testable claim.",
            normalized_text="a specific testable claim",
            claim_type="CHECKABLE_EVENT",
        )
        source = Source(
            investigation_id=self.investigation.id,
            url="https://news.example/report",
            domain="news.example",
            discovery_method="EXA",
        )
        self.session.add_all([claim, source])
        self.session.flush()
        evidence = Evidence(
            investigation_id=self.investigation.id,
            source_id=source.id,
            content="A retrieved excerpt.",
            method="TEST",
        )
        self.session.add(evidence)
        self.session.flush()
        self.session.add(
            ClaimEvidence(claim_id=claim.id, evidence_id=evidence.id, relationship="UNKNOWN")
        )
        self.session.commit()
        _persist_findings(
            self.session,
            self.investigation,
            EvidenceReasoning(
                findings=[
                    ReasonedFinding(
                        claim_id=str(claim.id),
                        status="CONTRADICTED",
                        evidence=[{"evidence_id": str(evidence.id), "relationship": "SUPPORTS"}],
)
                ]
            ),
        )
        finding = self.session.scalar(select(Finding).where(Finding.claim_id == claim.id))
        self.assertEqual(finding.status, "INSUFFICIENT_EVIDENCE")

    def test_duplicate_model_findings_for_one_claim_cannot_make_order_change_verdict(self) -> None:
        claim = Claim(
            investigation_id=self.investigation.id,
            text="A specific testable claim.",
            normalized_text="a specific testable claim",
            claim_type="CHECKABLE_EVENT",
        )
        self.session.add(claim)
        self.session.flush()
        evidence_ids: list[str] = []
        for index, domain in enumerate(("nation.africa", "standardmedia.co.ke")):
            source = Source(
                investigation_id=self.investigation.id,
                url=f"https://{domain}/duplicate-output-{index}",
                domain=domain,
                publisher=domain,
                source_type="NEWS",
                retrieval_status="RETRIEVED",
            )
            self.session.add(source)
            self.session.flush()
            content = f"Retrieved source {index} confirms the specific testable claim."
            evidence = Evidence(
                investigation_id=self.investigation.id,
                source_id=source.id,
                content=content,
                method="TEST_FIXTURE",
                source_tier="REPUTABLE_REPORTING",
                excerpt_start=0,
                excerpt_end=len(content),
                independence_group_id=f"duplicate-test-group-{index}",
                run_id=self.investigation.id,
                excerpt_validated=True,
            )
            self.session.add(evidence)
            self.session.flush()
            self.session.add(ClaimEvidence(claim_id=claim.id, evidence_id=evidence.id))
            evidence_ids.append(str(evidence.id))
        self.session.commit()

        supported = ReasonedFinding(
            claim_id=str(claim.id),
            status="SUPPORTED",
            evidence=[
                {"evidence_id": value, "relationship": "SUPPORTS"} for value in evidence_ids
            ],
            explanation=[
                ExplanationSentence(
                    sentence="The retrieved sources support this claim.",
                    evidence_ids=evidence_ids,
                )
            ],
        )
        unverified = ReasonedFinding(
            claim_id=str(claim.id),
            status="INSUFFICIENT_EVIDENCE",
        )

        outcomes = []
        for proposals in ([supported, unverified], [unverified, supported]):
            _persist_findings(
                self.session,
                self.investigation,
                EvidenceReasoning(findings=proposals),
            )
            outcome = self.session.scalar(select(Finding).where(Finding.claim_id == claim.id))
            outcomes.append(outcome.status)
            self.session.delete(outcome)
            self.session.flush()

        self.assertEqual(outcomes, ["INSUFFICIENT_EVIDENCE", "INSUFFICIENT_EVIDENCE"])


if __name__ == "__main__":
    unittest.main()
