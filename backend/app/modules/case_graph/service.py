"""Case graph persistence and queries. Every query is scoped to one owner.

Scope rule: a caller sees cases they own, plus, when signed in, WhatsApp cases whose
linked sender reference belongs to their account (``readable_by_web_user``). The WhatsApp
channel shares one stored owner id across all senders, so those cases are never read by
owner id alone and the background refresh hook skips them.
"""

from __future__ import annotations

import logging
import os
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.modules.case_graph import algorithms as alg
from app.modules.case_graph.models import CaseEdge
from app.modules.investigations.models import Claim, Finding, Investigation, Source
from app.modules.investigations.routes import readable_by_web_user

logger = logging.getLogger(__name__)

GRAPH_STATUSES = (InvestigationStatus.COMPLETE, InvestigationStatus.NEEDS_REVIEW)
# Most recent cases per owner considered by one rebuild; keeps memory and time bounded.
MAX_CASES = 5000
_TITLES = {
    InputType.IMAGE: "Image investigation",
    InputType.VIDEO: "Video investigation",
    InputType.AUDIO: "Audio investigation",
    InputType.DOCUMENT: "Document investigation",
    InputType.URL: "Public source investigation",
    InputType.TEXT: "Claim investigation",
}


@dataclass
class CaseRow:
    investigation: Investigation
    title: str
    verdict: str | None
    features: alg.CaseFeatures
    confidence_score: int | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def case_scope(owner_id: UUID):
    """SQL condition for the cases this caller may see in the graph."""
    own = Investigation.owner_id == owner_id
    extra = readable_by_web_user()
    return or_(own, extra) if extra is not None else own


def load_cases(session: Session, owner_id: UUID, *, limit: int = MAX_CASES) -> list[CaseRow]:
    """The owner's graph-eligible cases with features, newest first."""
    investigations = list(
        session.scalars(
            select(Investigation)
            .where(case_scope(owner_id), Investigation.status.in_(GRAPH_STATUSES))
            .order_by(Investigation.created_at.desc(), Investigation.id)
            .limit(limit)
        )
    )
    if not investigations:
        return []
    ids = [i.id for i in investigations]
    claims: dict[UUID, list[Claim]] = defaultdict(list)
    for claim in session.scalars(
        select(Claim).where(Claim.investigation_id.in_(ids)).order_by(Claim.created_at, Claim.id)
    ):
        claims[claim.investigation_id].append(claim)
    urls: dict[UUID, list[str]] = defaultdict(list)
    for inv_id, url, canonical in session.execute(
        select(Source.investigation_id, Source.url, Source.canonical_url).where(
            Source.investigation_id.in_(ids)
        )
    ):
        urls[inv_id].append(canonical or url)
    verdicts: dict[UUID, str] = {}
    scores: dict[UUID, int] = {}
    for finding in session.scalars(
        select(Finding)
        .where(Finding.investigation_id.in_(ids))
        .order_by(Finding.created_at, Finding.id)
    ):
        verdicts.setdefault(finding.investigation_id, finding.status)
        detail = getattr(finding, "confidence_detail", None)
        score = detail.get("score") if isinstance(detail, dict) else None
        if isinstance(score, int) and not isinstance(score, bool):
            scores.setdefault(finding.investigation_id, score)
    rows = []
    for inv in investigations:
        cl = claims.get(inv.id, [])
        title = cl[0].text.strip()[:140] if cl and cl[0].text.strip() else _TITLES[inv.input_type]
        features = alg.extract_features(
            inv.id,
            [c.text for c in cl],
            urls.get(inv.id, []),
            cl[0].claim_type if cl else "",
        )
        rows.append(CaseRow(inv, title, verdicts.get(inv.id), features, scores.get(inv.id)))
    return rows


def _pair(a: UUID, b: UUID) -> tuple[UUID, UUID]:
    return (a, b) if str(a) < str(b) else (b, a)


def _reasons_json(edge: alg.Edge) -> list[dict[str, object]]:
    return [{"kind": r.kind, "value": round(r.value, 3), "text": r.text} for r in edge.reasons]


def _features_json(edge: alg.Edge) -> list[str]:
    return [f for r in edge.reasons for f in r.features][:20]


@dataclass
class SyncResult:
    cases: int = 0
    created: int = 0
    updated: int = 0
    removed: int = 0
    skipped_rejected: int = 0


def _sync(
    session: Session,
    owner_id: UUID,
    edges: list[alg.Edge],
    *,
    focus: UUID | None,
    eligible: set[UUID],
) -> SyncResult:
    """Make stored edges match ``edges``. Rejected rows are never changed or re-created.

    SUGGESTED rows that no longer qualify are deleted. CONFIRMED rows stay (a person
    decided) but are refreshed when the pair still scores.
    """
    result = SyncResult(cases=len(eligible))
    query = select(CaseEdge).where(CaseEdge.owner_id == owner_id)
    if focus is not None:
        query = query.where((CaseEdge.case_a_id == focus) | (CaseEdge.case_b_id == focus))
    existing = {(e.case_a_id, e.case_b_id): e for e in session.scalars(query)}
    seen: set[tuple[UUID, UUID]] = set()
    for edge in edges:
        key = _pair(edge.a, edge.b)  # type: ignore[arg-type]
        if key[0] not in eligible or key[1] not in eligible:
            continue
        seen.add(key)
        row = existing.get(key)
        if row is None:
            session.add(
                CaseEdge(
                    owner_id=owner_id,
                    case_a_id=key[0],
                    case_b_id=key[1],
                    score=edge.score,
                    strength=edge.strength,
                    status="SUGGESTED",
                    reasons=_reasons_json(edge),
                    shared_features=_features_json(edge),
                )
            )
            result.created += 1
        elif row.status == "REJECTED":
            result.skipped_rejected += 1
        else:
            reasons, feats = _reasons_json(edge), _features_json(edge)
            if (row.score, row.strength, row.reasons) != (edge.score, edge.strength, reasons):
                row.score, row.strength = edge.score, edge.strength
                row.reasons, row.shared_features = reasons, feats
                result.updated += 1
    for key, row in existing.items():
        if key in seen or row.status != "SUGGESTED":
            continue
        session.delete(row)
        result.removed += 1
    session.flush()
    return result


def rebuild(session: Session, owner_id: UUID) -> SyncResult:
    """Recompute all of one owner's edges. Idempotent: a second call changes nothing."""
    rows = load_cases(session, owner_id)
    edges = alg.score_pairs([r.features for r in rows])
    result = _sync(
        session, owner_id, edges, focus=None, eligible={r.investigation.id for r in rows}
    )
    session.commit()
    return result


def refresh_case_edges(session: Session, owner_id: UUID, case_id: UUID) -> SyncResult:
    """Refresh the edges of one case against the owner's other cases.

    Call this once a case reaches COMPLETE. It only touches pairs that include ``case_id``.
    Scoring uses the owner's current corpus statistics, so a periodic ``rebuild`` keeps
    older edges consistent.
    """
    rows = load_cases(session, owner_id)
    eligible = {r.investigation.id for r in rows}
    if case_id not in eligible:
        return SyncResult(cases=len(eligible))
    edges = alg.score_pairs([r.features for r in rows], focus=case_id)
    result = _sync(session, owner_id, edges, focus=case_id, eligible=eligible)
    session.commit()
    return result


def auto_refresh_enabled() -> bool:
    return os.environ.get("CASE_GRAPH_AUTO_REFRESH", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def refresh_after_completion(session: Session, investigation: Investigation) -> SyncResult | None:
    """Worker hook. Does nothing unless CASE_GRAPH_AUTO_REFRESH is on; never raises.

    Where to call: in ``orchestrator/pipeline.py`` right after the stage is set to COMPLETE
    and the session is committed (``common._stage(..., InvestigationStatus.COMPLETE)``).
    A failure here must not fail the investigation, hence the broad catch.
    """
    if not auto_refresh_enabled():
        return None
    if investigation.channel == Channel.WHATSAPP:
        # Shared WhatsApp owner id: edges are built per signed-in account on rebuild.
        return None
    try:
        return refresh_case_edges(session, investigation.owner_id, investigation.id)
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.warning("case graph refresh failed", exc_info=True)
        return None


# ---------------------------------------------------------------- reads


def _edge_json(edge: CaseEdge) -> dict[str, object]:
    return {
        "id": str(edge.id),
        "source": str(edge.case_a_id),
        "target": str(edge.case_b_id),
        "score": round(edge.score, 4),
        "strength": edge.strength,
        "status": edge.status,
        "reasons": edge.reasons,
    }


def _kept_edges(session: Session, owner_id: UUID) -> list[CaseEdge]:
    return list(
        session.scalars(
            select(CaseEdge).where(CaseEdge.owner_id == owner_id, CaseEdge.status != "REJECTED")
        )
    )


def graph(session: Session, owner_id: UUID, *, include_rejected: bool = False) -> dict[str, object]:
    rows = load_cases(session, owner_id)
    by_id = {r.investigation.id: r for r in rows}
    stored = list(session.scalars(select(CaseEdge).where(CaseEdge.owner_id == owner_id)))
    stored = [e for e in stored if e.case_a_id in by_id and e.case_b_id in by_id]
    kept = [e for e in stored if e.status != "REJECTED"]
    algo_edges = [
        alg.Edge(e.case_a_id, e.case_b_id, e.score, e.strength, _reasons_for_cluster(e))
        for e in kept
    ]
    groups = alg.clusters(by_id.keys(), algo_edges)
    cluster_of = {cid: g.id for g in groups for cid in g.case_ids}
    shown = stored if include_rejected else kept
    return {
        "nodes": [
            {
                "id": str(r.investigation.id),
                "reference": r.investigation.reference,
                "title": r.title,
                "status": r.investigation.status.value,
                "verdict": r.verdict,
                "confidence_score": r.confidence_score,
                "cluster_id": cluster_of.get(r.investigation.id),
                "created_at": r.investigation.created_at.isoformat(),
            }
            for r in rows
        ],
        "edges": [_edge_json(e) for e in sorted(shown, key=lambda e: (-e.score, str(e.id)))],
        "clusters": [
            {
                "id": g.id,
                "label": g.label,
                "size": len(g.case_ids),
                "case_ids": [str(c) for c in g.case_ids],
                "verdict_mix": dict(Counter(by_id[c].verdict or "UNKNOWN" for c in g.case_ids)),
            }
            for g in groups
        ],
    }


def _reasons_for_cluster(edge: CaseEdge) -> tuple[alg.Reason, ...]:
    """Just enough of a stored edge to label clusters: its shared features."""
    feats = tuple(edge.shared_features or ())
    return (alg.Reason("entity_overlap", 1.0, "", feats),) if feats else ()


def _titles(session: Session, investigations: list[Investigation]) -> dict[UUID, str]:
    """First claim text (140 characters at most), or a plain label for the input type."""
    first: dict[UUID, str] = {}
    ids = [i.id for i in investigations]
    if ids:
        for claim in session.scalars(
            select(Claim)
            .where(Claim.investigation_id.in_(ids))
            .order_by(Claim.created_at, Claim.id)
        ):
            if claim.text.strip():
                first.setdefault(claim.investigation_id, claim.text.strip()[:140])
    return {i.id: first.get(i.id) or _TITLES[i.input_type] for i in investigations}


def related(session: Session, owner_id: UUID, case_id: UUID) -> dict[str, object] | None:
    """Related cases for one case, best first. None when the case is not this owner's."""
    own = session.scalar(
        select(Investigation.id).where(Investigation.id == case_id, case_scope(owner_id))
    )
    if own is None:
        return None
    edges = list(
        session.scalars(
            select(CaseEdge).where(
                CaseEdge.owner_id == owner_id,
                CaseEdge.status != "REJECTED",
                (CaseEdge.case_a_id == case_id) | (CaseEdge.case_b_id == case_id),
            )
        )
    )
    edges.sort(key=lambda e: (-e.score, str(e.id)))
    other = {e.id: (e.case_b_id if e.case_a_id == case_id else e.case_a_id) for e in edges}
    ids = list(other.values())
    invs = {
        i.id: i
        for i in session.scalars(
            select(Investigation).where(Investigation.id.in_(ids), case_scope(owner_id))
        )
    }
    titles = _titles(session, list(invs.values()))
    verdicts: dict[UUID, str] = {}
    for finding in session.scalars(
        select(Finding)
        .where(Finding.investigation_id.in_(list(invs)))
        .order_by(Finding.created_at, Finding.id)
    ):
        verdicts.setdefault(finding.investigation_id, finding.status)
    items = [
        {
            "id": str(other[e.id]),
            "reference": invs[other[e.id]].reference,
            "title": titles[other[e.id]],
            "score": round(e.score, 4),
            "reasons": e.reasons,
            "edge_id": str(e.id),
            "strength": e.strength,
            "status": e.status,
            "verdict": verdicts.get(other[e.id]),
        }
        for e in edges
        if other[e.id] in invs
    ]
    return {"items": items}


def review(
    session: Session, owner_id: UUID, edge_id: UUID, decision: str
) -> dict[str, object] | None:
    """Record a person's decision. None when the edge is not this owner's."""
    edge = session.scalar(
        select(CaseEdge).where(CaseEdge.id == edge_id, CaseEdge.owner_id == owner_id)
    )
    if edge is None:
        return None
    edge.status = decision
    edge.reviewed_at = _now()
    session.commit()
    return _edge_json(edge)
