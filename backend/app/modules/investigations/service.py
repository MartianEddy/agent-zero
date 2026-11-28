from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from app.domain.investigation import Channel, InputType, InvestigationStatus
from app.modules.investigations.models import (
    AuditEvent,
    Investigation,
    InvestigationUsage,
    MediaAsset,
    OutboxEvent,
    ProcessingJob,
    Submission,
    User,
)
from app.modules.investigations.provider_errors import FailureCategory, is_retryable
from app.modules.investigations.references import new_reference


def is_retryable_failure_code(error_code: str | None) -> bool:
    if error_code is None:
        return False
    try:
        return is_retryable(FailureCategory(error_code))
    except ValueError:
        return False


class InvestigationRetryUnavailable(RuntimeError):
    """A saved investigation cannot be queued for another run right now."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def queue_investigation_retry(
    session: Session,
    *,
    investigation: Investigation,
    actor: str,
    max_model_calls: int,
) -> ProcessingJob:
    """Queue one explicit, bounded retry for a saved investigation."""
    if investigation.status not in {InvestigationStatus.NEEDS_REVIEW, InvestigationStatus.FAILED}:
        raise InvestigationRetryUnavailable("not_retryable")

    latest_job = session.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.investigation_id == investigation.id)
        .order_by(ProcessingJob.created_at.desc())
        .with_for_update()
    )
    if latest_job is None:
        raise InvestigationRetryUnavailable("job_missing")
    if latest_job.status in {"QUEUED", "RUNNING"}:
        raise InvestigationRetryUnavailable("already_running")

    usage = session.scalar(
        select(InvestigationUsage).where(
            InvestigationUsage.investigation_id == investigation.id
        )
    )
    if usage is not None and usage.model_calls >= max_model_calls:
        raise InvestigationRetryUnavailable("budget_exhausted")

    job = ProcessingJob(
        investigation_id=investigation.id,
        stage="RECEIVED",
        status="QUEUED",
        idempotency_key=f"retry:{investigation.id}:{uuid4().hex}",
    )
    session.add(job)
    session.flush()
    session.add_all(
        [
            OutboxEvent(
                aggregate_id=investigation.id,
                event_type="INVESTIGATION_RETRIED",
                payload={"investigation_id": str(investigation.id), "job_id": str(job.id)},
            ),
            AuditEvent(
                investigation_id=investigation.id,
                event_type="INVESTIGATION_RETRIED",
                actor=actor,
                event_metadata={"previous_job_id": str(latest_job.id)},
            ),
        ]
    )
    return job

DEV_USER_ID = UUID("00000000-0000-4000-8000-000000000001")


class InvestigationService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        owner_id: UUID,
        content: str,
        input_type: InputType,
        idempotency_key: str,
        media_asset: dict[str, object] | None = None,
        channel: Channel = Channel.WEB,
        source_metadata: dict[str, object] | None = None,
        enqueue: bool = True,
        commit: bool = True,
    ) -> Investigation:
        existing_job = self.session.scalar(
            select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key)
        )
        if existing_job is not None:
            existing = self.session.get(Investigation, existing_job.investigation_id)
            if existing is not None:
                return existing

        user = self.session.get(User, owner_id)
        if user is None:
            self.session.add(User(id=owner_id, external_subject=f"local:{owner_id}"))
            self.session.flush()
        investigation_id = uuid4()
        reference = new_reference(
            lambda candidate: self.session.scalar(
                select(Investigation.id).where(Investigation.reference == candidate)
            )
            is not None
        )
        investigation = Investigation(
            id=investigation_id,
            reference=reference,
            owner_id=owner_id,
            channel=channel,
            input_type=input_type,
            status=InvestigationStatus.RECEIVED,
            current_stage="RECEIVED",
        )
        self.session.add(investigation)
        self.session.flush()
        records = [
            Submission(
                investigation_id=investigation_id,
                channel=channel,
                input_type=input_type,
                original_text=content,
                source_metadata=source_metadata or {},
            ),
            AuditEvent(
                investigation_id=investigation_id,
                event_type="INVESTIGATION_CREATED",
                actor=(
                    "meta-whatsapp-webhook"
                    if (source_metadata or {}).get("platform") == "meta_cloud_api"
                    else (
                        "clickcast-webhook"
                        if channel == Channel.WHATSAPP
                        else "local-development-user"
                    )
                ),
                event_metadata={"channel": channel.value, "input_type": input_type.value},
            ),
            InvestigationUsage(investigation_id=investigation_id),
        ]
        if enqueue:
            job = ProcessingJob(
                id=uuid4(),
                investigation_id=investigation_id,
                stage="RECEIVED",
                status="QUEUED",
                idempotency_key=idempotency_key,
            )
            records.extend(
                [
                    job,
                    OutboxEvent(
                        aggregate_id=investigation_id,
                        event_type="INVESTIGATION_RECEIVED",
                        payload={"investigation_id": str(investigation_id), "job_id": str(job.id)},
                    ),
                ]
            )
        if media_asset is not None:
            records.append(MediaAsset(investigation_id=investigation_id, **media_asset))
        self.session.add_all(records)
        self.session.flush()
        if commit:
            self.session.commit()
            self.session.refresh(investigation)
        return investigation

    def get(
        self,
        *,
        investigation_id: UUID,
        owner_id: UUID,
        also_visible: ColumnElement[bool] | None = None,
    ) -> Investigation | None:
        """The owner's case. `also_visible` adds read access, such as a linked WhatsApp history."""
        owned = Investigation.owner_id == owner_id
        return self.session.scalar(
            select(Investigation).where(
                Investigation.id == investigation_id,
                or_(owned, also_visible) if also_visible is not None else owned,
            )
        )

    def list_recent(
        self,
        *,
        owner_id: UUID,
        limit: int = 50,
        also_visible: ColumnElement[bool] | None = None,
    ) -> list[Investigation]:
        owned = Investigation.owner_id == owner_id
        return list(
            self.session.scalars(
                select(Investigation)
                .where(or_(owned, also_visible) if also_visible is not None else owned)
                .order_by(Investigation.created_at.desc())
                .limit(limit)
            )
        )
