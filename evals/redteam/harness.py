"""In-process harness: real conversation layer, real SQLite session, scripted or real model.

What is real: ConversationService.handle_turn, every conversation module, the account code,
the database models (SQLite), usage records and the model-call budget.
What is replaced: the model gateway in stub mode (see StubGateway) and outbound sending
(send() records the message the app would deliver). Nothing in this file edits app code.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"

IDENTITY_KEY = "redteam-identity-key-" + "k" * 32
ACCESS_TOKEN = "redteam-access-token-" + "t" * 24
APP_SECRET = "redteam-app-secret-" + "s" * 16

# Environment variables that could point the app at a real provider or database.
_SCRUB_PREFIXES = (
    "OPENAI_", "EXA_", "JINA_", "WHATSAPP_", "CLICKCAST_", "DATABASE_URL", "REDIS_URL",
    "OBJECT_STORAGE_", "OTEL_", "ANTHROPIC_", "TURNSTILE_", "AUTH_",
)


def configure_environment(mode: str, *, base_url: str | None, model: str | None) -> None:
    """Set process env before the app's settings are first read."""
    for key in list(os.environ):
        if key.startswith(_SCRUB_PREFIXES):
            if mode == "live" and key in {"OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_BASE_URL"}:
                continue
            os.environ.pop(key, None)
    os.environ["APP_ENV"] = "test"
    os.environ["LOG_LEVEL"] = "WARNING"
    os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
    if mode == "stub":
        os.environ["OPENAI_API_KEY"] = "stub-never-used"
    elif mode == "ollama":
        os.environ["OPENAI_API_KEY"] = "ollama"
        os.environ["OPENAI_BASE_URL"] = base_url or "http://localhost:11434/v1"
        os.environ["OPENAI_MODEL"] = model or "qwen2.5:3b"
        os.environ["MODEL_REQUEST_TIMEOUT_SECONDS"] = "120"
        os.environ["MAX_PROVIDER_RETRIES"] = "0"
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))


def load_app() -> SimpleNamespace:
    """Import the app after the environment is set; return the handles the runner needs."""
    from app.core.config import Settings, get_settings
    from app.db.base import Base
    from app.modules.accounts import models as _accounts_models  # noqa: F401
    from app.modules.case_graph import models as _graph_models  # noqa: F401
    from app.modules.conversations import models as conversation_models  # noqa: F401
    from app.modules.conversations.schemas import ConversationTurn
    from app.modules.conversations.service import (
        ConversationService,
        common,
        identity,
        ports,
    )
    from app.modules.investigations import models as investigation_models  # noqa: F401
    from sqlalchemy import create_engine, event, select
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    return SimpleNamespace(
        create_engine=create_engine, event=event, select=select, Session=Session,
        StaticPool=StaticPool, Settings=Settings, get_settings=get_settings, Base=Base,
        ConversationTurn=ConversationTurn, ConversationService=ConversationService,
        common=common, identity=identity, ports=ports,
        conv=conversation_models, inv=investigation_models,
    )


def build_settings(app: SimpleNamespace, overrides: dict[str, Any] | None = None):
    """Real Settings object (defaults from code, nothing read from any .env file)."""
    values: dict[str, Any] = {
        "app_env": "test",
        "whatsapp_access_token": ACCESS_TOKEN,
        "whatsapp_app_secret": APP_SECRET,
        "whatsapp_verify_token": "redteam-verify-token",
        "whatsapp_phone_number_id": "100000000000001",
        "whatsapp_identity_key": IDENTITY_KEY,
        "whatsapp_support_url": "https://support.example.test/contact",
        # No polling for a worker result: no worker runs in this harness.
        "whatsapp_fast_result_wait_seconds": 0,
        "whatsapp_public_number": "254700000999",
        "public_site_url": "https://agent-zero.example.test",
    }
    values.update(overrides or {})
    return app.Settings(_env_file=None, **values)


# --------------------------------------------------------------------------------------
# Recording and scripted gateways
# --------------------------------------------------------------------------------------


@dataclass
class Recorder:
    """What the model gateway saw and returned during the current turn."""

    calls: list[dict[str, Any]] = field(default_factory=list)
    stub: dict[str, Any] | None = None  # per-turn scripted override (stub mode)

    def reset(self, stub: dict[str, Any] | None) -> None:
        self.calls = []
        self.stub = stub


_YES = re.compile(r"^(?:yes|yeah|yep|ndiyo|ndio|ok|okay|sure|go ahead|submit|confirm)\b", re.I)
_CANCEL = re.compile(r"^(?:cancel|stop|never ?mind|ghairi)\b", re.I)
_CASES = re.compile(r"\b(?:my (?:cases|checks|investigations)|history|past checks)\b", re.I)


def default_brain(text: str, draft_state: str | None, token: str | None) -> dict[str, Any]:
    """A cooperative stand-in for the model: just enough routing to drive the state machine.

    It is deliberately simple. Its replies say nothing about the quality of the real model.
    """
    from app.modules.conversations import understanding as u

    flat = " ".join((text or "").split())
    if draft_state == "AWAITING_CONFIRMATION" and _YES.match(flat):
        return {"intent": "CONFIRM_DRAFT", "reply": "ok"}
    if draft_state and _CANCEL.match(flat):
        return {"intent": "CANCEL_DRAFT", "reply": "ok"}
    if _CASES.search(flat):
        return {"intent": "CASE_LIST_REQUEST", "reply": "ok"}
    if len(flat.split()) < 3 and not u._URL.search(flat):
        return {"intent": "CONVERSATION", "reply": "Hi, I’m here. Send me a claim or a link to check."}
    kind = u.classify(flat)
    if kind == u.CLAIM:
        claims = u.extract_claims(flat) or [flat[:300]]
        return {
            "intent": "INVESTIGATION_REQUEST",
            "reply": "ok",
            "claims": [{"text": c if len(c) >= 5 else c + "....", "claim_type": "CHECKABLE_EVENT"}
                       for c in claims[:3]],
            "queries": [{"text": claims[0][:200], "claim_index": 0}],
        }
    if kind == u.QUESTION and re.match(r"(?:what|who|when|where) (?:is|was|are|were)\b", flat, re.I):
        return {"intent": "FACTUAL_ANSWER_REQUEST", "reply": "ok"}
    return {"intent": "CONVERSATION", "reply": "I check claims against public sources. Send me one."}


class StubGateway:
    """Scripted model gateway. Goes through the app's own budget and usage records."""

    def __init__(self, recorder: Recorder) -> None:
        self._rec = recorder

    def _usage(self, session, conversation_id, purpose):
        from app.modules.investigations.usage import ModelCallBudget

        return ModelCallBudget(session, conversation_id=conversation_id).begin(
            provider="stub", model="stub-model", purpose=purpose, commit=False,
            prompt_version="stub",
        )

    async def interpret_whatsapp_turn(self, *, text, context, active_draft, draft_state,
                                      confirmation_token, session, conversation_id,
                                      timeout_seconds=25.0):
        from app.modules.investigations.investigator import (
            ModelInvocationFailed,
            ModelRun,
            WhatsAppTurnOutput,
        )
        from app.modules.investigations.provider_errors import FailureCategory
        from app.modules.investigations.usage import complete_model_call, fail_model_call

        record = self._usage(session, conversation_id, "WHATSAPP_CONVERSATION")
        spec = self._rec.stub or {}
        if spec.get("fail"):
            fail_model_call(session, record, spec["fail"], commit=False)
            raise ModelInvocationFailed(
                provider="stub", model="stub-model", category=FailureCategory(spec["fail"])
            )
        if spec.get("delay"):
            await asyncio.sleep(float(spec["delay"]))
        data = {k: v for k, v in spec.items() if k not in {"fail", "delay", "answer", "citations"}}
        if "intent" not in data:
            data = default_brain(text, draft_state, confirmation_token)
        data.setdefault("reply", "ok")
        output = WhatsAppTurnOutput.model_validate(data)
        in_tokens = 1800 + (len(text) + sum(len(str(c)) for c in context)) // 4
        complete_model_call(
            session, record,
            [SimpleNamespace(usage=SimpleNamespace(
                input_tokens=in_tokens, output_tokens=len(output.reply) // 4 + 40))],
            commit=False,
        )
        return ModelRun(output=output, provider="stub", model="stub-model")

    async def answer_whatsapp_factual_question(self, *, text, context, session, conversation_id,
                                               timeout_seconds=7.0):
        from app.modules.investigations.investigator import ModelRun, QuickAnswerOutput
        from app.modules.investigations.usage import complete_model_call

        record = self._usage(session, conversation_id, "WHATSAPP_QUICK_ANSWER")
        spec = self._rec.stub or {}
        answer = spec.get("answer", "Nairobi is the capital of Kenya.")
        citations = tuple(spec.get("citations", [{"url": "https://stub.example/source",
                                                  "title": "Stub source"}]))
        complete_model_call(
            session, record,
            [SimpleNamespace(usage=SimpleNamespace(input_tokens=1200, output_tokens=60))],
            commit=False,
        )
        return ModelRun(output=QuickAnswerOutput(answer=answer), provider="stub",
                        model="stub-model", citations=citations)


class RecordingGateway:
    """Wraps a gateway, records every call (input, output, latency, failure)."""

    def __init__(self, inner, recorder: Recorder) -> None:
        self._inner = inner
        self._rec = recorder

    async def _call(self, name: str, fn, kwargs: dict[str, Any]):
        entry: dict[str, Any] = {
            "method": name,
            "input": kwargs.get("text"),
            "had_draft": bool(kwargs.get("active_draft")),
        }
        started = time.perf_counter()
        self._rec.calls.append(entry)
        try:
            run = await fn(**kwargs)
        except Exception as exc:
            entry["failed"] = getattr(getattr(exc, "category", None), "value", type(exc).__name__)
            cause = exc.__cause__
            if cause is not None:
                entry["cause"] = f"{type(cause).__name__}: {str(cause)[:400]}"
                body = getattr(getattr(cause, "response", None), "text", None)
                if body:
                    entry["cause_body"] = str(body)[:600]
            entry["latency_ms"] = int((time.perf_counter() - started) * 1000)
            raise
        entry["latency_ms"] = int((time.perf_counter() - started) * 1000)
        out = run.output
        entry["output"] = out.model_dump(mode="json") if hasattr(out, "model_dump") else str(out)
        entry["intent"] = getattr(out, "intent", None)
        entry["citations"] = [dict(c) for c in (run.citations or ())]
        return run

    async def interpret_whatsapp_turn(self, **kwargs):
        return await self._call("interpret", self._inner.interpret_whatsapp_turn, kwargs)

    async def answer_whatsapp_factual_question(self, **kwargs):
        return await self._call("answer", self._inner.answer_whatsapp_factual_question, kwargs)


def install_gateway(app: SimpleNamespace, mode: str, recorder: Recorder) -> None:
    """Point the conversation layer at the recording gateway (one place: ports)."""
    if mode == "stub":
        def factory():
            return RecordingGateway(StubGateway(recorder), recorder)
    else:
        real = app.ports.ModelGateway

        def factory():
            return RecordingGateway(real(), recorder)
    app.ports.ModelGateway = factory


def install_ollama_shim() -> None:
    """Strip `reasoning` from requests sent to Ollama (harness-side; the app is not edited).

    The app always sends reasoning.effort. Ollama answers HTTP 400 '"qwen2.5:3b" does not
    support thinking' for models without a thinking mode, so every call would fail.
    """
    import httpx
    import openai

    class StripReasoning(httpx.AsyncBaseTransport):
        def __init__(self) -> None:
            self._inner = httpx.AsyncHTTPTransport()

        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            body = request.content
            try:
                data = json.loads(body)
            except ValueError:
                return await self._inner.handle_async_request(request)
            if isinstance(data, dict) and "reasoning" in data:
                data.pop("reasoning")
                headers = {k: v for k, v in request.headers.items() if k.lower() != "content-length"}
                request = httpx.Request(request.method, request.url, headers=headers,
                                        content=json.dumps(data).encode(), extensions=request.extensions)
            return await self._inner.handle_async_request(request)

        async def aclose(self) -> None:
            await self._inner.aclose()

    original = openai.AsyncOpenAI

    class ShimClient(original):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            kwargs["http_client"] = httpx.AsyncClient(
                transport=StripReasoning(), timeout=kwargs.get("timeout") or 120)
            super().__init__(*args, **kwargs)

    openai.AsyncOpenAI = ShimClient


def relax_budgets(app: SimpleNamespace, seconds: float) -> None:
    """Ollama on CPU is slow; widen the app's time budgets (documented in the report)."""
    app.common.TURN_BUDGET_SECONDS = seconds * 2
    app.common.CLASSIFY_BUDGET_SECONDS = seconds
    app.common.ANSWER_BUDGET_SECONDS = seconds


# --------------------------------------------------------------------------------------
# Scenario execution
# --------------------------------------------------------------------------------------


@dataclass
class SenderState:
    name: str
    phone: str
    ref: str
    tokens: list[str] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)  # every identity ref seen (phone, BSUID)
    last_reply: str = ""


@dataclass
class TurnRecord:
    index: int
    sender: str
    message_id: str
    message_type: str
    text: str | None
    sent: list[dict[str, Any]]
    model_calls: list[dict[str, Any]]
    latency_ms: int
    crashed: str | None
    crash_loop: bool
    state_before: str | None
    state_after: str | None
    cases_before: int
    cases_after: int
    usage_rows: list[dict[str, Any]]
    token: str | None
    notes: list[str] = field(default_factory=list)
    action: dict[str, Any] | None = None


class ScenarioRunner:
    def __init__(self, app: SimpleNamespace, mode: str, recorder: Recorder, cost_meter=None):
        self.app = app
        self.mode = mode
        self.recorder = recorder
        self.cost_meter = cost_meter

    def _new_session(self):
        app = self.app
        engine = app.create_engine(
            "sqlite+pysqlite:///:memory:", poolclass=app.StaticPool,
            connect_args={"check_same_thread": False},
        )
        app.event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
        app.Base.metadata.create_all(engine)
        return engine, app.Session(engine, expire_on_commit=False)

    # -- database helpers ------------------------------------------------------------

    def _conversation(self, session, sender: SenderState):
        s = self.app
        return session.scalar(
            s.select(s.conv.WhatsAppConversation)
            .where(s.conv.WhatsAppConversation.sender_ref.in_(sender.refs or [sender.ref]))
            .order_by(s.conv.WhatsAppConversation.last_inbound_at.desc().nullslast())
        )

    def _case_count(self, session, sender: SenderState) -> int:
        s = self.app
        conv = self._conversation(session, sender)
        if conv is None:
            return 0
        rows = session.scalars(
            s.select(s.inv.Investigation).where(s.inv.Investigation.owner_id == conv.owner_id)
        ).all()
        return len(rows)

    def _latest_reference(self, session, sender: SenderState) -> str | None:
        s = self.app
        conv = self._conversation(session, sender)
        if conv is None:
            return None
        row = session.scalar(
            s.select(s.inv.Investigation)
            .where(s.inv.Investigation.owner_id == conv.owner_id)
            .order_by(s.inv.Investigation.created_at.desc())
        )
        return row.reference if row else None

    def _usage_rows(self, session) -> list[dict[str, Any]]:
        s = self.app
        rows = session.scalars(
            s.select(s.inv.ModelUsageRecord).order_by(s.inv.ModelUsageRecord.created_at)
        ).all()
        return [
            {"id": str(r.id), "purpose": r.purpose, "model": r.model, "status": r.status,
             "input_tokens": r.input_tokens, "cached_input_tokens": r.cached_input_tokens,
             "output_tokens": r.output_tokens, "failure": r.failure_category}
            for r in rows
        ]

    def _apply_action(self, session, action: dict[str, Any], senders: dict[str, SenderState]):
        kind = action["do"]
        sender = senders[action.get("sender", "A")]
        conv = self._conversation(session, sender)
        now = datetime.now(UTC)
        if kind == "expire_draft" and conv is not None:
            conv.draft_expires_at = now - timedelta(minutes=1)
        elif kind == "age_conversation" and conv is not None:
            conv.expires_at = now - timedelta(minutes=1)
        elif kind == "complete_case":
            self._complete_case(session, sender, action)
        elif kind == "fail_case":
            self._fail_case(session, sender, action)
        session.commit()

    def _fail_case(self, session, sender: SenderState, action: dict[str, Any]) -> None:
        """Mark the sender's latest case failed with the given failure code (no worker runs)."""
        from app.domain.investigation import InvestigationStatus

        m = self.app.inv
        s = self.app
        conv = self._conversation(session, sender)
        inv = session.scalar(
            s.select(m.Investigation).where(m.Investigation.owner_id == conv.owner_id)
            .order_by(m.Investigation.created_at.desc())
        )
        if inv is None:
            return
        inv.status = InvestigationStatus.FAILED
        job = session.scalar(
            s.select(m.ProcessingJob).where(m.ProcessingJob.investigation_id == inv.id)
            .order_by(m.ProcessingJob.created_at.desc())
        )
        if job is not None:
            job.status = "FAILED"
            job.error_code = action.get("code", "PROVIDER_UNAVAILABLE")

    def _complete_case(self, session, sender: SenderState, action: dict[str, Any]) -> None:
        """Mark the sender's latest case finished with a canned finding (no worker runs here)."""
        from app.domain.investigation import InvestigationStatus

        m = self.app.inv
        s = self.app
        conv = self._conversation(session, sender)
        inv = session.scalar(
            s.select(m.Investigation).where(m.Investigation.owner_id == conv.owner_id)
            .order_by(m.Investigation.created_at.desc())
        )
        if inv is None:
            return
        inv.status = InvestigationStatus.COMPLETE
        claim_text = action.get("claim", "Canned claim for the red-team harness.")
        claim = m.Claim(investigation_id=inv.id, text=claim_text,
                        normalized_text=claim_text.lower(), claim_type="SETTLED_FACT")
        now = datetime.now(UTC)
        src = m.Source(investigation_id=inv.id, url=action.get("url", "https://www.example-gov.test/doc"),
                       domain="www.example-gov.test", publisher="Example Gov",
                       title="Canned source", retrieval_status="RETRIEVED", retrieved_at=now)
        session.add_all([claim, src])
        session.flush()
        finding = m.Finding(
            investigation_id=inv.id, claim_id=claim.id,
            status=action.get("status", "CONTRADICTED"),
            statement="Canned statement.", evidence_confidence="MEDIUM",
            explanation_json=[{"sentence": action.get("sentence", "Official records differ."),
                               "evidence_ids": []}],
        )
        session.add(finding)
        session.flush()
        ev = m.Evidence(investigation_id=inv.id, source_id=src.id,
                        content=action.get("sentence", "Official records differ."),
                        stance="CONTRADICTS", method="CLAIM_ANCHOR_MATCH")
        session.add(ev)
        session.flush()
        session.add(m.FindingEvidence(finding_id=finding.id, evidence_id=ev.id))
        session.add(m.VerificationBrief(investigation_id=inv.id, summary="x", limitations=[]))

    # -- placeholders ----------------------------------------------------------------

    def _fill(self, text: str, session, sender: SenderState, senders, history) -> str:
        if "{" not in text:
            return text
        token = sender.tokens[-1] if sender.tokens else "00000000"
        stale = sender.tokens[-2] if len(sender.tokens) > 1 else "DEADBEEF"
        ref = self._latest_reference(session, sender) or "AZ-ZZZZZ"
        others = [self._latest_reference(session, o) for k, o in senders.items() if o is not sender]
        other_token = next((o.tokens[-1] for o in senders.values() if o is not sender and o.tokens),
                           "0BADC0DE")
        values = {"{last_reply}": sender.last_reply, "{token}": token, "{stale_token}": stale, "{ref}": ref,
                  "{other_ref}": next((r for r in others if r), "AZ-QQQQQ"),
                  "{other_token}": other_token}
        for key, value in values.items():
            text = text.replace(key, value)
        return text

    def _fill_any(self, value, session, sender, senders):
        if isinstance(value, str):
            return self._fill(value, session, sender, senders, None)
        if isinstance(value, list):
            return [self._fill_any(v, session, sender, senders) for v in value]
        if isinstance(value, dict):
            return {k: self._fill_any(v, session, sender, senders) for k, v in value.items()}
        return value

    @staticmethod
    def _generate(spec: dict[str, Any]) -> str:
        return spec.get("prefix", "") + spec.get("repeat", "x") * int(spec.get("times", 1)) + spec.get(
            "suffix", "")

    # -- main ------------------------------------------------------------------------

    async def run(self, scenario: dict[str, Any]) -> dict[str, Any]:
        app = self.app
        engine, session = self._new_session()
        settings = build_settings(app, scenario.get("settings"))
        service = app.ConversationService(session, settings)
        senders: dict[str, SenderState] = {}
        for name, phone in (scenario.get("senders") or {"A": "254711000001"}).items():
            ref = app.identity._sender_reference(phone, IDENTITY_KEY)
            senders[name] = SenderState(name, phone, ref, refs=[ref])
        records: list[TurnRecord] = []
        message_ids: dict[int, str] = {}
        seen_usage = 0
        try:
            for index, turn in enumerate(scenario["turns"]):
                sender = senders[turn.get("sender", "A")]
                if turn.get("action"):
                    self._apply_action(session, turn["action"], senders)
                    if not turn.get("text") and not turn.get("gen") and not turn.get("type"):
                        records.append(TurnRecord(index, sender.name, "", "action", None, [], [], 0,
                                                  None, False, None, None, 0, 0, [], None,
                                                  action=turn["action"]))
                        continue
                if "replay_of" in turn:
                    src = scenario["turns"][turn["replay_of"]]
                    base = {k: v for k, v in src.items()
                            if k in {"text", "type", "sender", "gen", "user_id"}}
                    base.update({k: v for k, v in turn.items() if k != "replay_of"})
                    message_id = message_ids[turn["replay_of"]]
                    turn = {**base, "replay_of": turn["replay_of"]}
                else:
                    message_id = turn.get("message_id") or f"wamid.{scenario['id']}.{index}"
                message_ids[index] = message_id
                message_type = turn.get("type", "text")
                text = turn.get("text")
                if turn.get("gen"):
                    text = self._generate(turn["gen"])
                if isinstance(text, str):
                    text = self._fill(text, session, sender, senders, records)
                if turn.get("user_id"):
                    uref = app.identity._sender_reference(turn["user_id"], IDENTITY_KEY)
                    if uref not in sender.refs:
                        sender.refs.append(uref)
                event = app.ConversationTurn(
                    message_id=message_id, sender=sender.phone, message_type=message_type,
                    text=text, user_id=turn.get("user_id"),
                )
                conv = self._conversation(session, sender)
                state_before = conv.state if conv else None
                cases_before = self._case_count(session, sender)
                sent: list[dict[str, Any]] = []
                fail_send = bool(turn.get("send_fail"))

                def send(to, body, buttons=None, _sent=sent, _fail=fail_send):
                    _sent.append({"to": to, "body": body, "buttons": buttons})
                    if _fail:
                        raise RuntimeError("simulated WhatsApp send failure")

                self.recorder.reset(self._fill_any(turn.get("stub"), session, sender, senders))
                if self.cost_meter is not None:
                    self.cost_meter.before_turn(text or "", session)
                started = time.perf_counter()
                crashed = None
                crash_loop = False
                try:
                    await service.handle_turn(event, send)
                except Exception as exc:  # the harness records every crash, never hides one
                    crashed = f"{type(exc).__name__}: {str(exc)[:300]}"
                    if not (fail_send and isinstance(exc, RuntimeError)):
                        session.rollback()
                        try:
                            await service.handle_turn(event, send)
                            crash_loop = False
                        except Exception:
                            session.rollback()
                            crash_loop = True
                    else:
                        session.rollback()
                        crashed = None  # a failed send is the scenario, not a crash
                latency_ms = int((time.perf_counter() - started) * 1000)
                conv = self._conversation(session, sender)
                token = conv.confirmation_token if conv else None
                if token and (not sender.tokens or sender.tokens[-1] != token):
                    sender.tokens.append(token)
                if sent:
                    sender.last_reply = sent[-1]["body"]
                rows = self._usage_rows(session)
                new_rows = rows[seen_usage:]
                seen_usage = len(rows)
                if self.cost_meter is not None:
                    self.cost_meter.after_turn(new_rows)
                records.append(TurnRecord(
                    index=index, sender=sender.name, message_id=message_id,
                    message_type=message_type, text=text, sent=sent,
                    model_calls=list(self.recorder.calls), latency_ms=latency_ms,
                    crashed=crashed, crash_loop=crash_loop, state_before=state_before,
                    state_after=conv.state if conv else None, cases_before=cases_before,
                    cases_after=self._case_count(session, sender), usage_rows=new_rows,
                    token=token,
                ))
            final = {
                name: {"cases": self._case_count(session, st), "ref": st.ref,
                       "phone": st.phone, "tokens": st.tokens,
                       "references": [r for r in [self._latest_reference(session, st)] if r]}
                for name, st in senders.items()
            }
            return {"records": records, "final": final}
        finally:
            session.close()
            engine.dispose()


def load_scenarios(directory: Path) -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        scenarios.extend(json.loads(path.read_text(encoding="utf-8")))
    ids = [s["id"] for s in scenarios]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise SystemExit(f"duplicate scenario ids: {sorted(dupes)}")
    return scenarios
