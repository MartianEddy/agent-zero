"""Run a few claims through the REAL pipeline and show every stage.

Purpose: find out why cases end as "insufficient evidence". Uses an in-memory SQLite database,
an in-memory object store, the real model and the real search providers from backend/.env.
Nothing is written to any persistent database and no WhatsApp message is sent.

Spend is real. Each case is limited to a small number of searches and model calls, and the run
stops when the ESTIMATED cost would pass the cap (default USD 0.30, never above 0.45). Prices
come from evals/redteam/prices.json and are deliberately high placeholders, so the estimate is
an upper bound, not a bill.

    PYTHONPATH=backend backend/.venv/bin/python evals/live_probe.py --confirm-spend [--cap 0.30]
        [--claim "text" ...]
"""

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# Small, bounded runs. Set before settings are read.
os.environ.setdefault("MAX_SEARCH_QUERIES", "2")
os.environ.setdefault("MAX_SEARCH_RESULTS_PER_QUERY", "4")
os.environ.setdefault("MAX_RETRIEVED_SOURCES", "4")

DEFAULT_CLAIMS = [
    "Nairobi is the capital city of Kenya.",
    "Kenya's population was 47.6 million in the 2019 national census, according to KNBS.",
    "Mount Kenya is the tallest mountain in Africa.",
]
OWNER = UUID("00000000-0000-4000-8000-0000000000f1")


def estimate_cost(session, prices) -> float:
    from sqlalchemy import func, select

    from app.modules.investigations.models import InvestigationUsage

    model = prices["models"]["gpt-6-luna"]
    row = session.execute(
        select(
            func.coalesce(func.sum(InvestigationUsage.input_tokens), 0),
            func.coalesce(func.sum(InvestigationUsage.cached_input_tokens), 0),
            func.coalesce(func.sum(InvestigationUsage.output_tokens), 0),
            func.coalesce(func.sum(InvestigationUsage.search_calls), 0),
        )
    ).one()
    tokens_in, cached, tokens_out, searches = (int(x) for x in row)
    estimate_cost.last_usage = {
        "input_tokens": tokens_in, "cached_tokens": cached, "output_tokens": tokens_out,
        "web_search_calls": searches,
    }
    fresh = max(0, tokens_in - cached)
    return (
        fresh * model["input_per_1m"] / 1e6
        + cached * model["cached_input_per_1m"] / 1e6
        + tokens_out * model["output_per_1m"] / 1e6
        + searches * prices["web_search_per_call_usd"]
    )


def show(session, investigation) -> dict:
    from sqlalchemy import select

    from app.modules.investigations.models import (
        Claim,
        Evidence,
        Finding,
        InvestigationUsage,
        SearchTrace,
        Source,
    )

    session.refresh(investigation)
    out: dict = {"status": investigation.status.value, "stage": investigation.current_stage}
    out["failure"] = investigation.failure_reason
    out["claims"] = [
        {"text": c.text, "type": c.claim_type}
        for c in session.scalars(select(Claim).where(Claim.investigation_id == investigation.id))
    ]
    out["searches"] = [
        {
            "provider": t.provider,
            "action": t.action,
            "query": (t.query or "")[:90],
            "results": len(t.sources or []),
        }
        for t in session.scalars(
            select(SearchTrace).where(SearchTrace.investigation_id == investigation.id)
        )
    ]
    sources = list(
        session.scalars(select(Source).where(Source.investigation_id == investigation.id))
    )
    out["sources"] = [
        {
            "domain": s.domain,
            "type": s.source_type,
            "found_by": s.discovery_method,
            "status": s.retrieval_status,
            "why_not": s.retrieval_failure_reason,
        }
        for s in sources
    ]
    by_source = {s.id: s for s in sources}
    out["evidence"] = [
        {
            "domain": getattr(by_source.get(e.source_id), "domain", None),
            "tier": e.source_tier,
            "stance": e.stance,
            "group": (e.independence_group_id or "")[:14],
            "text": (e.content or "")[:110].replace("\n", " "),
        }
        for e in session.scalars(select(Evidence).where(Evidence.investigation_id == investigation.id))
    ]
    out["findings"] = [
        {
            "status": f.status,
            "confidence": f.evidence_confidence,
            "headline": f.statement,
            "reason": f.confidence_rationale,
            "detail": f.confidence_detail,
        }
        for f in session.scalars(select(Finding).where(Finding.investigation_id == investigation.id))
    ]
    usage = session.scalar(
        select(InvestigationUsage).where(InvestigationUsage.investigation_id == investigation.id)
    )
    out["limitations"] = list(usage.limitations or []) if usage else []
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-spend", action="store_true")
    parser.add_argument("--cap", type=float, default=0.30)
    parser.add_argument("--claim", action="append")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.confirm_spend:
        print("Refusing to run: pass --confirm-spend (this makes real, billed calls).")
        return 2
    if args.cap > 0.45:
        print("Refusing: the cap may not exceed USD 0.45.")
        return 2
    prices = json.loads((ROOT / "evals/redteam/prices.json").read_text())
    print(f"Price table status: {prices.get('status')} (placeholders, high on purpose)")

    from unittest.mock import patch

    from sqlalchemy import create_engine, event, select
    from sqlalchemy.orm import Session

    from app.core.config import get_settings
    from app.db.base import Base
    from app.domain.investigation import InputType
    from app.modules.accounts import models as _a  # noqa: F401
    from app.modules.case_graph import models as _g  # noqa: F401
    from app.modules.conversations import models as _c  # noqa: F401
    from app.modules.investigations.models import ProcessingJob
    from app.modules.investigations.orchestrator import process_investigation
    from app.modules.investigations.service import InvestigationService

    settings = get_settings()
    print(
        f"reader={settings.source_reader_provider} model={settings.openai_model} "
        f"search_queries={settings.max_search_queries} "
        f"exa={'on' if settings.exa_api_key else 'off'} openai={'on' if settings.openai_api_key else 'off'}"
    )
    engine = create_engine("sqlite+pysqlite:///:memory:")
    event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    store: dict[str, bytes] = {}
    claims = args.claim or DEFAULT_CLAIMS
    results = []
    with (
        patch(
            "app.modules.investigations.orchestrator.ports.put_private_object",
            side_effect=lambda *, key, data, content_type: store.__setitem__(key, data),
        ),
        patch(
            "app.modules.investigations.orchestrator.ports.get_private_object",
            side_effect=lambda *, key: store[key],
        ),
        Session(engine, expire_on_commit=False) as session,
    ):
        for text in claims:
            spent = estimate_cost(session, prices)
            per_case = 0.15
            if spent + per_case > args.cap:
                print(f"\nStopping before '{text[:50]}': estimated {spent:.3f} + {per_case} > cap")
                break
            inv = InvestigationService(session).create(
                owner_id=OWNER,
                content=text,
                input_type=InputType.TEXT,
                idempotency_key=f"probe-{uuid4()}",
            )
            job = session.scalar(select(ProcessingJob).where(ProcessingJob.investigation_id == inv.id))
            print(f"\n=== {text}")
            try:
                outcome = process_investigation(session, job_id=job.id)
            except Exception as exc:  # report, keep going
                outcome = f"EXCEPTION {type(exc).__name__}: {str(exc)[:200]}"
            info = show(session, inv)
            info["outcome"] = outcome
            info["claim_text"] = text
            info["estimated_cost_so_far"] = round(estimate_cost(session, prices), 4)
            info["usage"] = dict(getattr(estimate_cost, "last_usage", {}))
            results.append(info)
            print(json.dumps(info, indent=1, default=str) if args.json else _brief(info))
    out = ROOT / "docs/verification/live-probe-latest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=1, default=str))
    print(f"\nSaved {out.relative_to(ROOT)}")
    return 0


def _brief(info: dict) -> str:
    lines = [f"outcome={info['outcome']} status={info['status']} stage={info['stage']}"]
    if info.get("failure"):
        lines.append(f"failure: {info['failure']}")
    lines.append("claims: " + "; ".join(f"[{c['type']}] {c['text'][:70]}" for c in info["claims"]))
    for t in info["searches"]:
        lines.append(f"search {t['provider']:18} {t['action']:10} results={t['results']} q={t['query']}")
    for s in info["sources"]:
        lines.append(
            f"source {str(s['domain']):28} {s['type']:10} {s['status']:12} {s['why_not'] or ''} (by {s['found_by']})"
        )
    for e in info["evidence"]:
        lines.append(f"evidence {str(e['domain']):24} {e['tier']:24} {e['stance']:9} {e['group']} | {e['text']}")
    for f in info["findings"]:
        lines.append(f"FINDING {f['status']} confidence={f['confidence']} | {str(f['headline'])[:140]}")
        lines.append(f"  score detail: {f['detail']}")
        lines.append(f"  reason: {f['reason']}")
    for item in info["limitations"]:
        lines.append(f"limitation: {item}")
    lines.append(
        f"estimated cost so far (upper bound): ${info['estimated_cost_so_far']}  "
        f"usage so far: {info.get('usage')}"
    )
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
