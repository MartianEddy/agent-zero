"""A citable evidence report for one case.

``build_report`` reads what the pipeline already stored and presents it for a person who
will cite it (a journalist, a fact-checker, a clerk). It never decides anything: the reviewer
decision block is always blank, and the report says that a result is evidence, not proof.
Only passages that passed excerpt validation are quoted.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.elections import detect_election_topic, election_policy
from app.modules.investigations.models import (
    Claim,
    Evidence,
    Finding,
    FindingEvidence,
    Investigation,
    InvestigationUsage,
    MediaAnalysisRun,
    MediaAsset,
    ModelUsageRecord,
    SearchTrace,
    Source,
    Submission,
)

REPORT_VERSION = 1
MAX_PASSAGE_CHARS = 1500
EVIDENCE_NOT_PROOF = (
    "This result is evidence, not proof. It describes what the sources found at the time of "
    "the check, and a person must decide what to do with it."
)

RESULT_WORDS = {
    "SUPPORTED": "Supported by the evidence found",
    "CONTRADICTED": "Contradicted by the evidence found",
    "PARTLY_TRUE": "Partly true",
    "INSUFFICIENT_EVIDENCE": "Not decided: not enough evidence",
    "NOT_VERIFIABLE": "Not checkable as a fact (opinion or prediction)",
}
STRENGTH_WORDS = {
    "HIGH": "Strong",
    "MEDIUM": "Moderate",
    "LOW": "Weak",
}
UNDECIDED = {"INSUFFICIENT_EVIDENCE", "NOT_VERIFIABLE"}
STATUS_WORDS = {
    "COMPLETE": "The check is complete.",
    "FAILED": "The check could not be completed.",
}


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat(timespec="seconds")


def _strength(finding: Finding) -> dict[str, object]:
    detail = finding.confidence_detail if isinstance(finding.confidence_detail, dict) else {}
    if finding.status in UNDECIDED:
        return {
            "label": "Not rated: the evidence does not decide the claim",
            "level": None,
            "score": None,
        }
    level = (finding.evidence_confidence or "LOW").upper()
    word = STRENGTH_WORDS.get(level, "Weak")
    score = detail.get("score") if isinstance(detail.get("score"), int) else None
    label = f"{word} evidence"
    if score is not None:
        label += f" ({score} out of 100, a description of the evidence, not a chance of being true)"
    return {"label": label, "level": level, "score": score}


def _outcome(finding: Finding) -> dict[str, object] | None:
    detail = finding.confidence_detail if isinstance(finding.confidence_detail, dict) else {}
    outcome = detail.get("outcome")
    if not isinstance(outcome, dict):
        return None
    return {key: outcome.get(key) for key in ("code", "headline", "why", "next_step", "technical")}


def _source_entry(evidence: Evidence, source: Source | None) -> dict[str, object]:
    validated = bool(evidence.excerpt_validated)
    passage = (evidence.content or "")[:MAX_PASSAGE_CHARS] if validated else None
    return {
        "title": (source.title if source else None) or None,
        "publisher": (source.publisher or source.domain) if source else None,
        "date": (source.published_at if source else None) or evidence.published_date,
        "url": (source.url if source else None),
        "stance": evidence.stance,
        "source_tier": evidence.source_tier,
        "passage": passage,
        "passage_validated": validated,
        "retrieved_at": _iso(evidence.retrieval_timestamp),
    }


def _claim_entry(
    claim: Claim,
    finding: Finding | None,
    evidence_rows: list[tuple[Evidence, Source | None]],
) -> dict[str, object]:
    election = election_policy(claim.text)
    limitations: list[str] = []
    if finding is None:
        entry: dict[str, object] = {
            "text": claim.text,
            "claim_type": claim.claim_type,
            "result": "NOT_CHECKED",
            "result_words": "No result: this claim was not assessed.",
            "outcome": None,
            "why_undecided": None,
            "evidence_strength": {"label": "Not rated", "level": None, "score": None},
            "statement": None,
            "sources": [],
        }
    else:
        outcome = _outcome(finding)
        why = None
        if finding.status in UNDECIDED:
            if outcome:
                why = {"why": outcome.get("why"), "next_step": outcome.get("next_step")}
            else:
                why = {
                    "why": finding.confidence_rationale
                    or "No specific reason was recorded for this older case.",
                    "next_step": None,
                }
        entry = {
            "text": claim.text,
            "claim_type": claim.claim_type,
            "result": finding.status,
            "result_words": RESULT_WORDS.get(finding.status, finding.status),
            "outcome": outcome,
            "why_undecided": why,
            "evidence_strength": _strength(finding),
            "statement": finding.statement,
            "sources": [_source_entry(ev, src) for ev, src in evidence_rows],
        }
        if finding.limitations:
            limitations.append(finding.limitations)
        if finding.unsupported_statements_removed:
            limitations.append(
                "Some statements the system drafted were removed because no source passage "
                "supported them."
            )
        if any(not s["passage_validated"] for s in entry["sources"]):  # type: ignore[union-attr]
            limitations.append(
                "At least one source is listed without a quoted passage because the passage "
                "could not be checked against the page."
            )
    if election.is_election:
        limitations.append(election.caution_en)
    entry["limitations"] = limitations
    return entry


def _method(session: Session, investigation_id: UUID, sources: list[Source]) -> dict[str, object]:
    usage = session.scalar(
        select(InvestigationUsage).where(InvestigationUsage.investigation_id == investigation_id)
    )
    search_providers = sorted(
        {
            p
            for p in session.scalars(
                select(SearchTrace.provider).where(SearchTrace.investigation_id == investigation_id)
            )
            if p
        }
    )
    models = sorted(
        {
            f"{r.provider}:{r.model}"
            for r in session.scalars(
                select(ModelUsageRecord).where(
                    ModelUsageRecord.investigation_id == investigation_id
                )
            )
        }
    )
    readers = sorted({s.retrieval_provider for s in sources if s.retrieval_provider})
    return {
        "search_providers": search_providers,
        "readers": readers,
        "models": models,
        "model_calls": usage.model_calls if usage else None,
        "search_calls": usage.search_calls if usage else None,
        "sources_discovered": usage.sources_discovered if usage else len(sources),
        "sources_read": usage.sources_retrieved
        if usage
        else sum(1 for s in sources if s.retrieval_status == "RETRIEVED"),
        "note": "Names the tools used. The system does not publish the text of its prompts here.",
    }


def build_report(session: Session, owner_id: UUID, investigation_id: UUID) -> dict[str, Any] | None:
    """The report for one of the owner's cases, or None when it is not theirs or not found."""
    investigation = session.scalar(
        select(Investigation).where(
            Investigation.id == investigation_id, Investigation.owner_id == owner_id
        )
    )
    if investigation is None:
        return None

    claims = list(
        session.scalars(
            select(Claim)
            .where(Claim.investigation_id == investigation.id)
            .order_by(Claim.created_at, Claim.id)
        )
    )
    findings_by_claim: dict[UUID, Finding] = {}
    for finding in session.scalars(
        select(Finding)
        .where(Finding.investigation_id == investigation.id)
        .order_by(Finding.created_at, Finding.id)
    ):
        findings_by_claim[finding.claim_id] = finding  # latest wins

    links = list(
        session.execute(
            select(FindingEvidence.finding_id, Evidence, Source)
            .join(Evidence, Evidence.id == FindingEvidence.evidence_id)
            .join(Source, Source.id == Evidence.source_id, isouter=True)
            .where(Evidence.investigation_id == investigation.id)
            .order_by(Evidence.created_at, Evidence.id)
        )
    )
    rows_by_finding: dict[UUID, list[tuple[Evidence, Source | None]]] = {}
    for finding_id, evidence, source in links:
        rows_by_finding.setdefault(finding_id, []).append((evidence, source))

    claim_entries = []
    for claim in claims:
        finding = findings_by_claim.get(claim.id)
        rows = rows_by_finding.get(finding.id, []) if finding else []
        claim_entries.append(_claim_entry(claim, finding, rows))

    sources = list(
        session.scalars(select(Source).where(Source.investigation_id == investigation.id))
    )
    unread = [s for s in sources if s.retrieval_status == "FAILED"]
    not_checked: list[str] = []
    for entry in claim_entries:
        if entry["result"] == "NOT_CHECKED":
            not_checked.append(f"Claim not assessed: {entry['text']}")
        elif entry["result"] == "NOT_VERIFIABLE":
            not_checked.append(f"Opinion or prediction, not checked as a fact: {entry['text']}")
    if unread:
        not_checked.append(
            f"{len(unread)} page(s) that might be relevant could not be read, so they were "
            "not checked."
        )
    media = session.scalar(
        select(MediaAsset.id).where(MediaAsset.investigation_id == investigation.id).limit(1)
    )
    if media is not None:
        ran = session.scalar(
            select(MediaAnalysisRun.id)
            .where(
                MediaAnalysisRun.investigation_id == investigation.id,
                MediaAnalysisRun.status == "COMPLETED",
            )
            .limit(1)
        )
        if ran is None:
            not_checked.append("An attached image or video was not analysed.")
    not_checked.append(
        "Only the sources listed above were used. Other places the claim may have been "
        "reported or answered were not searched."
    )

    usage = session.scalar(
        select(InvestigationUsage).where(InvestigationUsage.investigation_id == investigation.id)
    )
    limitations: list[str] = [
        "The result reflects the sources available on the date of the check and may change.",
        "Automated reading of web pages can miss or misread content.",
    ]
    if usage and usage.limitations:
        limitations.extend(str(item) for item in usage.limitations if item)

    submission_text = session.scalar(
        select(Submission.original_text).where(Submission.investigation_id == investigation.id)
    )
    election_topic = detect_election_topic(
        " ".join([submission_text or ""] + [c.text for c in claims])
    )

    case_status = (
        investigation.status.value
        if hasattr(investigation.status, "value")
        else str(investigation.status)
    )
    has_findings = bool(findings_by_claim)
    summary: str | None = None
    if not has_findings:
        summary = STATUS_WORDS.get(case_status, "The check has not produced a result yet.") + (
            " There are no findings to report."
        )

    return {
        "report_version": REPORT_VERSION,
        "reference": investigation.reference,
        "date": _iso(investigation.created_at),
        "generated_at": _iso(datetime.now(UTC)),
        "case_status": case_status,
        "summary": summary,
        "is_election_related": election_topic.is_election,
        "claims": claim_entries,
        "not_checked": not_checked,
        "limitations": limitations,
        "method": _method(session, investigation.id, sources),
        "reviewer_decision": {
            "filled_in": False,
            "note": "To be completed by a person. Nothing here is filled in automatically.",
            "reviewed_by": None,
            "reviewed_on": None,
            "decision": None,
        },
        "evidence_not_proof": EVIDENCE_NOT_PROOF,
    }


__all__ = ["EVIDENCE_NOT_PROOF", "build_report"]
