"""Replies about saved cases: results, status, history, retries and quick answers."""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.investigation import Channel, InvestigationStatus
from app.modules.conversations import messages as copy
from app.modules.conversations import related as related_port
from app.modules.conversations.service import common, ports
from app.modules.investigations.evidence_ledger import owner_key
from app.modules.investigations.models import (
    Claim,
    Evidence,
    Finding,
    FindingEvidence,
    Investigation,
    InvestigationUsage,
    ProcessingJob,
    Source,
    Submission,
    VerificationBrief,
)
from app.modules.investigations.service import (
    InvestigationRetryUnavailable,
    is_retryable_failure_code,
)
from app.modules.investigations.usage import ModelCallBudgetExceeded, limit_for_kind
from app.modules.sources.registry import SUFFIX_ENTRIES, lookup_source


def _retrieved_sources(session: Session, *, investigation_id: UUID, limit: int = 3) -> list[Source]:
    return list(
        session.scalars(
            select(Source)
            .where(
                Source.investigation_id == investigation_id,
                Source.retrieval_status == "RETRIEVED",
            )
            .order_by(Source.retrieved_at.desc().nullslast(), Source.id)
            .limit(limit)
        )
    )


def _source_pairs(sources: list[Source]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for source in sources:
        label = (source.title or source.publisher or source.domain or "Retrieved source").strip()
        label = " ".join(label.split())[:100]
        url = source.canonical_url or source.url
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            continue
        safe_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if len(safe_url) <= 350:
            pairs.append((label, safe_url))
    return pairs


def _source_bullets(sources: list[Source]) -> str:
    return "\n".join(f"• {label}: {url}" for label, url in _source_pairs(sources))


_TRACKING_PARAMS = re.compile(r"^(utm_|c_correlation_id|c_tenant_id|fbclid|gclid|mc_|ref$|ref_src)")
_INLINE_LINK = re.compile(r"\s*\(?\[[^\]]{1,120}\]\(https?://[^)\s]+\)\)?")


def _clean_url(url: str) -> str:
    """Drop tracking parameters such as utm_source from a citation link."""
    parts = urlsplit(url)
    query = "&".join(
        pair for pair in parts.query.split("&")
        if pair and not _TRACKING_PARAMS.match(pair.split("=", 1)[0])
    )
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def _factual_answer_message(
    answer: str, citations: tuple[dict[str, str], ...], language: str = "en"
) -> str:
    clean_citations: list[tuple[str, str]] = []
    seen: set[str] = set()
    for citation in citations:
        url = citation.get("url", "").strip()
        title = " ".join(citation.get("title", "").split())[:100]
        try:
            parsed = urlsplit(url)
        except ValueError:
            continue
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or url in seen
        ):
            continue
        url = _clean_url(url)
        if url in seen:
            continue
        seen.add(url)
        clean_citations.append((title or parsed.hostname, url))
        if len(clean_citations) >= 3:
            break

    # Sources are listed separately, so drop inline markdown links the model may add.
    text = _INLINE_LINK.sub("", " ".join(answer.split())).strip()[:1400]
    if not text or not clean_citations:
        return copy.t("quick_no_source", language)
    header = copy.t("quick_header", language)
    source_header = copy.t("quick_sources", language)
    footer = copy.t("quick_footer", language)
    source_lines: list[str] = []
    for title, url in clean_citations:
        line = f"• {title}: {url}"
        candidate = header + text + source_header + "\n".join([*source_lines, line]) + footer
        if len(candidate) <= 3900:
            source_lines.append(line)
    if not source_lines:
        return copy.t("quick_no_fit", language)
    return header + text + source_header + "\n".join(source_lines) + footer


def _with_reference(message: str, reference: str) -> str:
    suffix = f"\n\nReference: {reference}"
    return message[: 3900 - len(suffix)].rstrip() + suffix


def _retry_available(session: Session, investigation: Investigation) -> bool:
    job = session.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.investigation_id == investigation.id)
        .order_by(ProcessingJob.created_at.desc())
    )
    if (
        investigation.status not in {InvestigationStatus.NEEDS_REVIEW, InvestigationStatus.FAILED}
        or job is None
        or job.status in {"QUEUED", "RUNNING"}
        or not is_retryable_failure_code(job.error_code)
    ):
        return False
    usage = session.scalar(
        select(InvestigationUsage).where(InvestigationUsage.investigation_id == investigation.id)
    )
    return (
        usage is None
        or usage.model_calls < limit_for_kind(getattr(investigation, "input_type", None))
    )


def _model_unavailable_reply(error: Exception, language: str = "en") -> str:
    if isinstance(error, ModelCallBudgetExceeded):
        reset_label = None
        if error.reset_at is not None:
            local_reset = error.reset_at.astimezone(ZoneInfo("Africa/Nairobi"))
            reset_label = local_reset.strftime("%-I:%M %p EAT on %a, %b %-d")
        return copy.chat_limit_message(reset_label, language)
    return copy.trouble_message(language)


def _find_case(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    conversation_id: UUID | None = None,
) -> Investigation | None:
    """The sender's case with this reference, or their latest case; never anyone else's."""
    reference = reference.upper() if reference else None
    statement = (
        select(Investigation)
        .join(Submission, Submission.investigation_id == Investigation.id)
        .where(
            Investigation.owner_id == common.owner_for(session, sender_ref),
            Investigation.channel == Channel.WHATSAPP,
            Submission.channel == Channel.WHATSAPP,
            Submission.source_metadata["sender_ref"].as_string() == sender_ref,
        )
    )
    if reference is not None:
        statement = statement.where(Investigation.reference == reference)
    else:
        statement = statement.order_by(Investigation.created_at.desc()).limit(1)
    investigation = session.scalar(statement)
    if investigation is None and conversation_id is not None:
        # A persisted case is also bound to the conversation that approved it.
        # Use that durable relation if legacy or malformed submission metadata
        # omitted the sender HMAC; keep owner, channel, and exact reference scope.
        conversation_statement = (
            select(Investigation)
            .join(Submission, Submission.investigation_id == Investigation.id)
            .where(
                Investigation.owner_id == common.owner_for(session, sender_ref),
                Investigation.channel == Channel.WHATSAPP,
                Submission.channel == Channel.WHATSAPP,
                Submission.source_metadata["conversation_id"].as_string() == str(conversation_id),
            )
        )
        if reference is not None:
            conversation_statement = conversation_statement.where(
                Investigation.reference == reference
            )
        else:
            conversation_statement = conversation_statement.order_by(
                Investigation.created_at.desc()
            ).limit(1)
        investigation = session.scalar(conversation_statement)
    return investigation


def _result_message(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    conversation_id: UUID | None = None,
    language: str | None = None,
) -> str:
    # The worker sends results with no turn in progress: use the language saved for this
    # person's conversation so a result arrives in the language they wrote in.
    language = language or common.language_for_sender(session, sender_ref)
    investigation = _find_case(
        session,
        settings=settings,
        sender_ref=sender_ref,
        reference=reference,
        conversation_id=conversation_id,
    )
    if investigation is None:
        return copy.no_check_found(language)

    brief = session.scalar(
        select(VerificationBrief).where(VerificationBrief.investigation_id == investigation.id)
    )
    if brief is None:
        job = session.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.investigation_id == investigation.id)
            .order_by(ProcessingJob.created_at.desc())
        )
        in_progress = investigation.status not in {
            InvestigationStatus.FAILED,
            InvestigationStatus.CANCELLED,
            InvestigationStatus.NEEDS_REVIEW,
            InvestigationStatus.COMPLETE,
        }
        if in_progress:
            return copy.status_message(
                getattr(investigation, "current_stage", None),
                investigation.status.value,
                investigation.reference,
                queued_retry=False,
                language=language,
            )
        if investigation.status == InvestigationStatus.CANCELLED:
            return copy.fit(copy.t("cancelled_case", language), investigation.reference, language)
        if investigation.status == InvestigationStatus.COMPLETE:
            return copy.fit(copy.t("no_summary", language), investigation.reference, language)
        claims = list(
            session.scalars(
                select(Claim)
                .where(Claim.investigation_id == investigation.id)
                .order_by(Claim.created_at)
                .limit(3)
            )
        )
        category = job.error_code if job is not None else None
        retrieved = _retrieved_sources(session, investigation_id=investigation.id)
        if _retry_available(session, investigation):
            retry_line = copy.t("retry_line", language, ref=investigation.reference)
        else:
            retry_line = copy.t("retry_unavailable_line", language)
        return copy.fit(
            copy.failed_without_summary(
                claims=[claim.text for claim in claims],
                reason=copy.failure_reason(category, language),
                sources=_source_bullets(retrieved),
                retry_line=retry_line,
                language=language,
            ),
            investigation.reference,
            language,
        )

    findings = list(
        session.scalars(
            select(Finding)
            .where(Finding.investigation_id == investigation.id)
            .order_by(Finding.created_at)
            .limit(5)
        )
    )
    stopped_early = investigation.status in {
        InvestigationStatus.NEEDS_REVIEW,
        InvestigationStatus.FAILED,
    }
    stopped_reason = None
    retry_hint = None
    if stopped_early:
        latest_job = session.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.investigation_id == investigation.id)
            .order_by(ProcessingJob.created_at.desc())
        )
        stopped_reason = copy.failure_reason(
            latest_job.error_code if latest_job else None, language
        )
        if _retry_available(session, investigation):
            retry_hint = copy.t("retry_hint", language, ref=investigation.reference)
    claims_by_id = {
        claim.id: claim.text
        for claim in session.scalars(
            select(Claim).where(Claim.investigation_id == investigation.id)
        )
    }
    message = copy.result_message(
        [
            copy.FindingView(
                status=item.status,
                claim=claims_by_id.get(item.claim_id, ""),
                headline=_plain_why(item),
                confidence=item.evidence_confidence,
                confidence_reason=item.confidence_rationale or "",
                # Additive field from the confidence module: absent until it lands.
                confidence_detail=getattr(item, "confidence_detail", None),
            )
            for item in findings
        ],
        source_names=[name for name, _source, _passage in _decisive_sources(session, findings)],
        reference=investigation.reference,
        stopped_early=stopped_early,
        stopped_reason=stopped_reason,
        retry_hint=retry_hint,
        related=_related_pairs(settings, investigation) if not stopped_early else None,
        language=language,
        unopened_sources=_unopened_sources(session, investigation.id),
        search_limited=bool(brief.limitations),
    )
    return _with_media_line(session, investigation, message, language)


def _with_media_line(session: Session, investigation, message: str, language: str) -> str:
    """For image and video cases, say what was looked at (one line, before the closing step)."""
    from app.modules.conversations.service import media

    if not getattr(copy, "media_enabled", lambda: False)():
        return message
    line = media.media_line(session, investigation, language)
    if not line or line in message:
        return message
    paragraphs = message.split("\n\n")
    if len(paragraphs) < 2:
        return f"{message}\n\n{line}"
    return "\n\n".join([*paragraphs[:-1], line, paragraphs[-1]])


def _unopened_sources(session: Session, investigation_id: UUID) -> int:
    """How many sources were found but could not be opened (a limit on what was checked)."""
    return len(
        list(
            session.scalars(
                select(Source.id).where(
                    Source.investigation_id == investigation_id,
                    Source.retrieval_status == "FAILED",
                )
            )
        )
    )


def _related_pairs(settings, investigation) -> list[tuple[str, str]]:
    """Earlier related cases from the optional port (flag off by default)."""
    items = related_port.related_for(
        settings, owner_id=investigation.owner_id, investigation_id=investigation.id
    )
    return [(item.reference, item.title or "") for item in items]


# Words from the verdict rules that mean nothing to someone reading a result.
_INTERNAL_WORDING = re.compile(
    r"threshold|source group|independen\w* group|corroboration requirement|eligible|"
    r"finding|verdict|excerpt|retrieved evidence|sufficiency",
    re.IGNORECASE,
)


def _plain_why(finding: Finding) -> str:
    """One or two plain sentences on what the sources say, from the cited explanation."""
    sentences = [
        str(item.get("sentence") or "").strip()
        for item in (finding.explanation_json or [])
        if isinstance(item, dict)
    ]
    plain = [
        sentence
        for sentence in sentences
        if sentence and not _INTERNAL_WORDING.search(sentence)
    ]
    why = " ".join(plain[:2])
    fallback = copy.PLAIN_REASONS.get(finding.status, "")
    if finding.status == "INSUFFICIENT_EVIDENCE":
        return f"{why} {fallback}".strip() if why else fallback
    return why or fallback


def _source_name(source: Source) -> str:
    domain = (source.domain or "").removeprefix("www.")
    entry = lookup_source(domain) if domain else None
    if entry is not None and entry.domain not in SUFFIX_ENTRIES:
        return entry.name
    if (source.publisher or "") in {"Wikipedia", "Wikidata"}:
        return source.publisher
    return domain or "Source"


def _decisive_sources(
    session: Session, findings: list[Finding], *, limit: int = 3
) -> list[tuple[str, Source, str]]:
    """Distinct retrieved sources behind the findings: deciding passages first."""
    if not findings:
        return []
    rows = session.execute(
        select(Evidence, Source)
        .join(FindingEvidence, FindingEvidence.evidence_id == Evidence.id)
        .join(Source, Source.id == Evidence.source_id)
        .where(
            FindingEvidence.finding_id.in_([item.id for item in findings]),
            Source.retrieval_status == "RETRIEVED",
        )
    ).all()
    decided = {"SUPPORTS": 0, "CONTRADICTS": 0}
    rows.sort(key=lambda row: (decided.get(row[0].stance or "", 1), str(row[1].id)))
    picked: list[tuple[str, Source, str]] = []
    seen: set[str] = set()
    for evidence, source in rows:
        owner = owner_key(source.domain) or str(source.id)
        if owner in seen:
            continue
        seen.add(owner)
        picked.append((_source_name(source), source, evidence.content or ""))
        if len(picked) >= limit:
            break
    return picked


def _completed_case(
    session: Session, *, settings, sender_ref: str, reference: str | None
) -> tuple[Investigation, list[Finding]] | None:
    investigation = _find_case(
        session, settings=settings, sender_ref=sender_ref, reference=reference
    )
    if investigation is None:
        return None
    findings = list(
        session.scalars(
            select(Finding)
            .where(Finding.investigation_id == investigation.id)
            .order_by(Finding.created_at)
            .limit(5)
        )
    )
    return (investigation, findings) if findings else None


def _sources_message(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    language: str | None = None,
) -> str:
    language = language or common.language_for_sender(session, sender_ref)
    case = _completed_case(session, settings=settings, sender_ref=sender_ref, reference=reference)
    if case is None:
        return copy.no_result_yet(language)
    investigation, findings = case
    entries = []
    for name, source, passage in _decisive_sources(session, findings, limit=5):
        pairs = _source_pairs([source])
        if pairs:
            entries.append((name, pairs[0][1], passage))
    return copy.sources_message(entries, reference=investigation.reference, language=language)


def _share_message(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    language: str | None = None,
) -> str:
    language = language or common.language_for_sender(session, sender_ref)
    case = _completed_case(session, settings=settings, sender_ref=sender_ref, reference=reference)
    if case is None:
        return copy.no_result_yet(language)
    investigation, findings = case
    claims = {
        claim.id: claim.text
        for claim in session.scalars(
            select(Claim).where(Claim.investigation_id == investigation.id)
        )
    }
    return copy.share_card(
        [
            (
                claims.get(item.claim_id, ""),
                item.status,
                _plain_why(item),
                _outcome_of(item),
            )
            for item in findings
        ],
        source_names=[name for name, _source, _passage in _decisive_sources(session, findings)],
        reference=investigation.reference,
        whatsapp_number=getattr(settings, "whatsapp_public_number", None),
        site_url=(
            str(settings.public_site_url) if getattr(settings, "public_site_url", None) else None
        ),
        language=language,
        checked_at=getattr(investigation, "updated_at", None) or getattr(
            investigation, "created_at", None
        ),
    )


def _outcome_of(finding: Finding) -> dict | None:
    detail = getattr(finding, "confidence_detail", None)
    outcome = detail.get("outcome") if isinstance(detail, dict) else None
    return outcome if isinstance(outcome, dict) else None


def _result_buttons(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    language: str | None = None,
) -> list[tuple[str, str]] | None:
    """Sources, Share and Check another, for a result with saved findings."""
    case = _completed_case(session, settings=settings, sender_ref=sender_ref, reference=reference)
    if case is None:
        return None
    has_sources = bool(_decisive_sources(session, case[1], limit=1))
    return copy.result_buttons(
        case[0].reference,
        has_sources=has_sources,
        language=language or common.language_for_sender(session, sender_ref),
    )


def _retry_message(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    language: str | None = None,
) -> str:
    language = language or common.language_for_sender(session, sender_ref)
    reference = reference.upper() if reference else None
    if reference is None:
        return copy.t("retry_no_ref", language)
    statement = (
        select(Investigation)
        .join(Submission, Submission.investigation_id == Investigation.id)
        .where(
            Investigation.owner_id == common.owner_for(session, sender_ref),
            Investigation.channel == Channel.WHATSAPP,
            Submission.channel == Channel.WHATSAPP,
            Submission.source_metadata["sender_ref"].as_string() == sender_ref,
        )
    )
    statement = statement.where(Investigation.reference == reference)
    investigation = session.scalar(statement.with_for_update())
    if investigation is None:
        return copy.no_check_found(language)

    latest_job = session.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.investigation_id == investigation.id)
        .order_by(ProcessingJob.created_at.desc())
    )
    if latest_job is not None and latest_job.status in {"QUEUED", "RUNNING"}:
        return copy.fit(
            copy.t("retry_already_running", language), investigation.reference, language
        )
    if latest_job is not None and not is_retryable_failure_code(latest_job.error_code):
        return copy.fit(copy.t("retry_not_fixable", language), investigation.reference, language)

    try:
        ports.queue_investigation_retry(
            session,
            investigation=investigation,
            actor="whatsapp-user",
            max_model_calls=limit_for_kind(getattr(investigation, "input_type", None)),
        )
    except InvestigationRetryUnavailable as exc:
        keys = {
            "not_retryable": "retry_not_retryable",
            "job_missing": "retry_job_missing",
            "already_running": "retry_already_running",
            "budget_exhausted": "retry_budget",
        }
        return copy.fit(copy.t(keys[exc.reason], language), investigation.reference, language)

    return copy.fit(copy.t("retry_started", language), investigation.reference, language)


def _latest_case(session: Session, *, settings, sender_ref: str) -> Investigation | None:
    return session.scalar(
        select(Investigation)
        .join(Submission, Submission.investigation_id == Investigation.id)
        .where(
            Investigation.owner_id == common.owner_for(session, sender_ref),
            Investigation.channel == Channel.WHATSAPP,
            Submission.channel == Channel.WHATSAPP,
            Submission.source_metadata["sender_ref"].as_string() == sender_ref,
        )
        .order_by(Investigation.created_at.desc())
        .limit(1)
    )


def _status_message(
    session: Session,
    *,
    settings,
    sender_ref: str,
    reference: str | None,
    language: str | None = None,
) -> str:
    language = language or common.language_for_sender(session, sender_ref)
    reference = reference.upper() if reference else None
    investigation = _latest_case(session, settings=settings, sender_ref=sender_ref)
    if reference:
        investigation = session.scalar(
            select(Investigation)
            .join(Submission, Submission.investigation_id == Investigation.id)
            .where(
                Investigation.owner_id == common.owner_for(session, sender_ref),
                Investigation.channel == Channel.WHATSAPP,
                Investigation.reference == reference,
                Submission.channel == Channel.WHATSAPP,
                Submission.source_metadata["sender_ref"].as_string() == sender_ref,
            )
        )
    if investigation is None:
        return copy.no_check_found(language)
    latest_job = session.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.investigation_id == investigation.id)
        .order_by(ProcessingJob.created_at.desc())
    )
    retry_hint = None
    if investigation.status in {InvestigationStatus.NEEDS_REVIEW, InvestigationStatus.FAILED}:
        if _retry_available(session, investigation):
            retry_hint = copy.t("retry_hint", language, ref=investigation.reference)
        else:
            retry_hint = copy.t("retry_unavailable_hint", language)
    return copy.status_message(
        getattr(investigation, "current_stage", None),
        investigation.status.value,
        investigation.reference,
        queued_retry=latest_job is not None
        and latest_job.status == "QUEUED"
        and investigation.status in {InvestigationStatus.NEEDS_REVIEW, InvestigationStatus.FAILED},
        retry_hint=retry_hint,
        language=language,
    )


def _case_list_message(
    session: Session,
    *,
    settings,
    sender_ref: str,
    page: int = 1,
    language: str | None = None,
) -> str:
    language = language or common.language_for_sender(session, sender_ref)
    cases = list(
        session.scalars(
            select(Investigation)
            .join(Submission, Submission.investigation_id == Investigation.id)
            .where(
                Investigation.owner_id == common.owner_for(session, sender_ref),
                Investigation.channel == Channel.WHATSAPP,
                Submission.channel == Channel.WHATSAPP,
                Submission.source_metadata["sender_ref"].as_string() == sender_ref,
            )
            .order_by(Investigation.created_at.desc(), Investigation.id.desc())
            .offset((page - 1) * 10)
            .limit(10)
        )
    )
    if not cases:
        if page > 1:
            return copy.t("no_older", language)
        return copy.t("no_checks_yet", language)
    rows = []
    for case in cases:
        claim = session.scalar(
            select(Claim.text)
            .where(Claim.investigation_id == case.id)
            .order_by(Claim.created_at)
            .limit(1)
        )
        rows.append(
            (case.reference, copy.case_status_label(case.status.value, language), claim or "")
        )
    return copy.history_message(rows, page=page, language=language)
