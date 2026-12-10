import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid5

from sqlalchemy import select

from app.core.config import get_settings
from app.core.tracing import configure_tracing, tracer
from app.db.session import SessionLocal
from app.domain.investigation import Channel, InvestigationStatus
from app.modules.conversations.models import (
    WhatsAppConversation,
    WhatsAppNotificationPreference,
)
from app.modules.investigations.job_lease import (
    claim_processing_job,
    protect_job_lease,
    release_processing_job_lease,
)
from app.modules.investigations.models import (
    AuditEvent,
    Investigation,
    OutboxEvent,
    ProcessingJob,
    Submission,
)
from app.modules.investigations.orchestrator import (
    _queue_whatsapp_result_notification,
)
from app.modules.investigations.orchestrator import (
    process_investigation as run_pipeline,
)
from app.worker import celery_app

logger = logging.getLogger(__name__)


def _discard_pending_media(conversation) -> None:
    """Delete the private file of an image or video that never became a case."""
    from app.modules.conversations.media_intake import discard_object
    from app.modules.conversations.service import common

    discard_object(common.raw_pending_media(conversation))


def _expire_pending_media(session, now: datetime) -> None:
    """Drop waiting images and videos whose 30 minutes ran out, on conversations still alive."""
    from app.modules.conversations.service import common

    if not getattr(get_settings(), "whatsapp_media_enabled", False):
        return
    live = session.scalars(
        select(WhatsAppConversation).where(WhatsAppConversation.expires_at > now)
    )
    for conversation in live:
        raw = common.raw_pending_media(conversation)
        if raw is not None and common.pending_media(conversation, now) is None:
            _discard_pending_media(conversation)
            common.set_pending_media(conversation, None)


@celery_app.task(name="agent_zero.expire_whatsapp_conversations")
def expire_whatsapp_conversations() -> int:
    """Delete expired conversational context and its associated model usage.

    When a result template is configured (late results can still be pushed), an expired
    conversation whose owner has a running or just-finished WhatsApp case keeps only its
    encrypted reply route; its context, draft and model usage are cleared. Without that the
    template path could never find a route, because the window closes at the same moment the
    conversation expires. The route is deleted on a later sweep once the case is done.
    """
    from app.modules.channels.whatsapp import delivery_setting

    now = datetime.now(UTC)
    settings = get_settings()
    with SessionLocal() as session:
        keep_owners: set = set()
        if delivery_setting("whatsapp_result_template", settings) and delivery_setting(
            "whatsapp_auto_result", settings
        ):
            keep_owners = set(
                session.scalars(
                    select(Investigation.owner_id).where(
                        Investigation.channel == Channel.WHATSAPP,
                        Investigation.status.in_(ACTIVE_STATUSES)
                        | (Investigation.updated_at >= now - timedelta(minutes=30)),
                    )
                )
            )
        _expire_pending_media(session, now)
        expired = list(
            session.scalars(
                select(WhatsAppConversation).where(WhatsAppConversation.expires_at <= now)
            )
        )
        deleted = 0
        for conversation in expired:
            _discard_pending_media(conversation)
            if conversation.owner_id in keep_owners and conversation.recipient_encrypted:
                conversation.context_json = []
                conversation.processed_events = []
                conversation.model_calls = 0
                conversation.input_tokens = 0
                conversation.output_tokens = 0
                conversation.state = "IDLE"
                conversation.draft_text = None
                conversation.proposed_claims = []
                conversation.proposed_queries = []
                conversation.confirmation_token = None
            else:
                session.delete(conversation)
                deleted += 1
        session.commit()
        return deleted


# Records kept in the outbox table for bookkeeping; they are created already dispatched and
# are never published to a queue.
LOCAL_EVENT_TYPES = frozenset({"WHATSAPP_PROGRESS", "WHATSAPP_MESSAGE_STATUS"})


@celery_app.task(name="agent_zero.dispatch_outbox")
def dispatch_outbox() -> int:
    """Publish committed work records; repeated delivery is safe by job ID."""
    dispatched = 0
    with SessionLocal() as session:
        events = list(
            session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.dispatched_at.is_(None))
                .order_by(OutboxEvent.created_at)
                .limit(50)
                .with_for_update(skip_locked=True)
            )
        )
        for event in events:
            if event.event_type == "WHATSAPP_RESULT_READY":
                celery_app.send_task(
                    "agent_zero.send_whatsapp_result_notification",
                    args=[str(event.id)],
                    task_id=str(event.id),
                )
            elif event.event_type not in LOCAL_EVENT_TYPES:
                celery_app.send_task(
                    "agent_zero.process_investigation",
                    args=[event.payload["job_id"]],
                    task_id=str(event.id),
                )
            event.dispatched_at = datetime.now(UTC)
            dispatched += 1
        session.commit()
    if dispatched:
        logger.info("Dispatched investigation jobs count=%s", dispatched)
    return dispatched


RESULT_WINDOW = timedelta(hours=24)
PROGRESS_EVENT_TYPE = "WHATSAPP_PROGRESS"
PROGRESS_NAMESPACE = UUID("0e6a4a7e-3a1c-4d57-9a53-6b1f0c2d8e47")
PROGRESS_LOOKBACK = timedelta(hours=6)
STARTED_MAX_AGE_SECONDS = 60.0  # a "started" message later than this would be misleading
ACTIVE_STATUSES = (
    InvestigationStatus.RECEIVED,
    InvestigationStatus.PROCESSING,
    InvestigationStatus.ANALYZING,
    InvestigationStatus.RESEARCHING,
    InvestigationStatus.CORROBORATING,
    InvestigationStatus.GENERATING_BRIEF,
)


@dataclass
class Transport:
    """The WhatsApp calls the delivery tasks make. Tests pass fakes."""

    send_text: Callable[..., str | None]
    send_buttons: Callable[..., str | None]
    send_template: Callable[..., str | None]
    send_typing: Callable[[str], None]
    send_reaction: Callable[..., str | None]


def real_transport() -> Transport:
    from app.modules.channels import whatsapp

    return Transport(
        send_text=whatsapp.send_text_message,
        send_buttons=whatsapp.send_reply_buttons,
        send_template=whatsapp.send_template_message,
        send_typing=whatsapp.send_typing_indicator,
        send_reaction=whatsapp.send_reaction,
    )


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _case_sender(session, investigation: Investigation):
    """The sender reference, conversation and notification preference for a case."""
    submission = session.scalar(
        select(Submission)
        .where(Submission.investigation_id == investigation.id)
        .order_by(Submission.received_at)
    )
    metadata = submission.source_metadata if submission is not None else {}
    sender_ref = metadata.get("sender_ref") if isinstance(metadata, dict) else None
    if not sender_ref:
        return None, None, None
    conversation = session.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.owner_id == investigation.owner_id,
            WhatsAppConversation.sender_ref == sender_ref,
        )
    )
    preference = session.scalar(
        select(WhatsAppNotificationPreference).where(
            WhatsAppNotificationPreference.owner_id == investigation.owner_id,
            WhatsAppNotificationPreference.sender_ref == sender_ref,
        )
    )
    return sender_ref, conversation, preference


def _window_open(conversation, now: datetime) -> bool:
    last_inbound = _aware(conversation.last_inbound_at) if conversation else None
    expires = _aware(conversation.expires_at) if conversation else None
    return bool(
        last_inbound is not None
        and last_inbound + RESULT_WINDOW > now
        and expires is not None
        and expires > now
    )


def _last_inbound_message_id(session, conversation) -> str | None:
    from app.modules.conversations.models import WhatsAppInboundEvent

    return session.scalar(
        select(WhatsAppInboundEvent.message_id)
        .where(
            WhatsAppInboundEvent.conversation_id == conversation.id,
            WhatsAppInboundEvent.provider == "meta_whatsapp_cloud",
        )
        .order_by(WhatsAppInboundEvent.created_at.desc())
    )


def deliver_result_notification(
    session, event_id: str, *, transport: Transport | None = None, settings=None, now=None
) -> str:
    """Push a saved result once. Every outcome is recorded on the outbox record.

    Order (first match wins): already handled, not a WhatsApp case, superseded run,
    WHATSAPP_AUTO_RESULT off, person opted out, no valid reply route, window open (free-form
    result), window closed with WHATSAPP_RESULT_TEMPLATE (utility template), else no send.
    Free-form is never sent outside the 24-hour window.
    """
    from app.modules.channels.whatsapp import (
        WhatsAppConfigurationError,
        _configured_settings,
        delivery_setting,
        track_sent_message,
    )
    from app.modules.conversations.service.case_replies import _result_buttons, _result_message
    from app.modules.conversations.service.identity import _decrypt_recipient

    now = now or datetime.now(UTC)
    event = session.get(OutboxEvent, UUID(event_id))
    if event is None:
        return "missing"
    payload = dict(event.payload or {})
    if payload.get("delivery_state") != "PENDING":
        return str(payload.get("delivery_state", "unknown")).lower()
    # Claim the record before sending; a crash after this point never sends twice.
    event.payload = {**payload, "delivery_state": "SENDING"}
    session.commit()

    state, reason, wamid, kind = "SKIPPED", "unknown", None, "none"
    investigation = session.get(Investigation, event.aggregate_id)
    if investigation is None or investigation.channel != Channel.WHATSAPP:
        reason = "not_whatsapp_case"
    else:
        sender_ref, conversation, preference = _case_sender(session, investigation)
        latest_job = session.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.investigation_id == investigation.id)
            .order_by(ProcessingJob.created_at.desc())
        )
        if latest_job is None or str(latest_job.id) != str(payload.get("job_id")):
            reason = "superseded_run"
        elif not delivery_setting("whatsapp_auto_result", settings or get_settings()):
            reason = "auto_result_disabled"
        elif not _canary_allows(sender_ref, settings or get_settings()):
            reason = "not_in_canary_list"
        elif preference is not None and preference.notifications_disabled:
            reason = "notifications_disabled"
        elif conversation is None or not conversation.recipient_encrypted:
            reason = "recipient_route_unavailable"
        else:
            try:
                cfg = settings or _configured_settings()
            except WhatsAppConfigurationError:
                cfg = None
                state, reason = "FAILED", "channel_not_configured"
            recipient = (
                _decrypt_recipient(conversation.recipient_encrypted, cfg) if cfg else None
            )
            if cfg is None:
                pass
            elif recipient is None:
                reason = "recipient_route_unavailable"
            else:
                transport = transport or real_transport()
                state, reason, wamid, kind = _push_result(
                    session,
                    transport=transport,
                    settings=cfg,
                    investigation=investigation,
                    conversation=conversation,
                    sender_ref=sender_ref,
                    recipient=recipient,
                    now=now,
                    result_message=_result_message,
                    result_buttons=_result_buttons,
                )
    wamid = wamid if isinstance(wamid, str) else None
    event.payload = {
        **dict(event.payload or {}),
        "delivery_state": state,
        "delivery_reason": reason,
        **({"wamid": wamid, "delivery_kind": kind} if wamid else {}),
    }
    if wamid:
        track_sent_message(session, notification=event, wamid=wamid, kind="result")
    session.commit()
    logger.info("WhatsApp result notification state=%s reason=%s", state, reason)
    return state.lower()


def _push_result(
    session,
    *,
    transport,
    settings,
    investigation,
    conversation,
    sender_ref,
    recipient,
    now,
    result_message,
    result_buttons,
):
    from app.modules.channels.whatsapp import WhatsAppConfigurationError

    reference = investigation.reference
    if not _window_open(conversation, now):
        template, language = _template_choice(conversation, settings)
        if not template:
            return "SKIPPED", "service_window_closed", None, "none"
        try:
            wamid = transport.send_template(
                recipient, template, language=language, body_parameters=[reference]
            )
        except WhatsAppConfigurationError:
            return "FAILED", "channel_not_configured", None, "none"
        except Exception as exc:  # transport failures leave RESULT available
            return "FAILED", type(exc).__name__, None, "none"
        return "SENT", "accepted_by_whatsapp_template", wamid, "template"

    last_message_id = _last_inbound_message_id(session, conversation)
    if last_message_id:
        try:  # read receipt and typing before the result, where Meta allows it
            transport.send_typing(last_message_id)
        except Exception:  # noqa: BLE001 - optional
            logger.info("WhatsApp typing indicator before result could not be sent")
    message = result_message(
        session, settings=settings, sender_ref=sender_ref, reference=reference
    )
    buttons = result_buttons(
        session, settings=settings, sender_ref=sender_ref, reference=reference
    )
    support_url = getattr(settings, "whatsapp_support_url", None)
    help_line = f"Need a person? {support_url}" if support_url else None
    try:
        if buttons and len(message) <= 1024:
            footer = help_line if help_line and len(help_line) <= 60 else None
            body = message
            if help_line and not footer and len(f"{message}\n\n{help_line}") <= 1024:
                body = f"{message}\n\n{help_line}"
            wamid = transport.send_buttons(recipient, body, buttons, footer=footer)
        else:
            text = f"{message}\n\n{help_line}" if help_line else message
            wamid = transport.send_text(recipient, text[:4096])
    except WhatsAppConfigurationError:
        return "FAILED", "channel_not_configured", None, "none"
    except Exception as exc:  # transport failures leave RESULT available
        return "FAILED", type(exc).__name__, None, "none"
    return "SENT", "accepted_by_whatsapp", wamid, "free_form"


@celery_app.task(name="agent_zero.send_whatsapp_result_notification", acks_late=True)
def send_whatsapp_result_notification(event_id: str) -> str:
    """Send a saved result once (see ``deliver_result_notification`` for the rules)."""
    with SessionLocal() as session:
        return deliver_result_notification(session, event_id)


def _progress_facts(session, investigation: Investigation, now: datetime):
    from sqlalchemy import func

    from app.modules.conversations import progress
    from app.modules.investigations.models import Claim, Source

    created = _aware(investigation.created_at) or now
    claims = session.scalar(
        select(func.count()).select_from(Claim).where(Claim.investigation_id == investigation.id)
    )
    found = session.scalar(
        select(func.count()).select_from(Source).where(Source.investigation_id == investigation.id)
    )
    read = session.scalar(
        select(func.count())
        .select_from(Source)
        .where(
            Source.investigation_id == investigation.id,
            Source.retrieval_status == "RETRIEVED",
        )
    )
    return progress.CaseFacts(
        stage=str(investigation.status.value),
        elapsed_seconds=max(0.0, (now - created).total_seconds()),
        claims=int(claims or 0),
        sources_found=int(found or 0),
        sources_read=int(read or 0),
    )


def _template_choice(conversation, settings) -> tuple[str, str]:
    """(template name, language code) for this person.

    ``WHATSAPP_RESULT_TEMPLATES`` maps a language to the approved template for it, for example
    ``en:case_result_ready,sw:case_result_ready_swahili``. Meta lets a template be a language
    version of one name or a separate name per language; this handles both. The person's own
    language is used when it is listed, else the default language, else the single template in
    ``WHATSAPP_RESULT_TEMPLATE`` (with ``WHATSAPP_RESULT_TEMPLATE_LANGUAGES`` as before).
    """
    from app.modules.channels.whatsapp import delivery_setting
    from app.modules.conversations.service import common as conversation_common

    default_language = str(delivery_setting("whatsapp_result_template_language", settings))
    mapping: dict[str, str] = {}
    for item in str(delivery_setting("whatsapp_result_templates", settings)).split(","):
        language, _, name = item.partition(":")
        if language.strip() and name.strip():
            mapping[language.strip()] = name.strip()
    wanted = conversation_common.language_of(conversation)
    if mapping:
        if wanted in mapping:
            return mapping[wanted], wanted
        if default_language in mapping:
            return mapping[default_language], default_language
        language, name = next(iter(mapping.items()))
        return name, language
    template = str(delivery_setting("whatsapp_result_template", settings) or "")
    approved = {
        item.strip()
        for item in str(delivery_setting("whatsapp_result_template_languages", settings)).split(",")
        if item.strip()
    }
    return template, wanted if wanted in approved else default_language


def _canary_allows(sender_ref: str, settings) -> bool:
    """While ``WHATSAPP_AUTO_DELIVERY_ONLY`` lists numbers, only those people get automatic
    results and progress. Empty means everyone. Entries are compared as keyed hashes, so the
    list can hold phone numbers or business-scoped ids and nothing is stored in the clear."""
    from app.modules.channels.whatsapp import delivery_setting
    from app.modules.conversations.service import identity

    entries = [
        item.strip().lstrip("+")
        for item in str(delivery_setting("whatsapp_auto_delivery_only", settings)).split(",")
        if item.strip()
    ]
    if not entries:
        return True
    key = settings.whatsapp_identity_key.get_secret_value()
    return any(identity._sender_reference(entry, key) == sender_ref for entry in entries)


def _conversation_language(conversation) -> str:
    from app.modules.conversations import progress, understanding

    turns = [
        str(item.get("content", ""))
        for item in (conversation.context_json or [])
        if isinstance(item, dict) and item.get("role") == "user"
    ][-3:]
    return progress.pick_language(understanding.detect_language(" ".join(turns)))


def run_progress_tick(
    session, *, transport: Transport | None = None, settings=None, now=None
) -> int:
    """Send due progress messages for running WhatsApp cases. Never raises.

    Reads the database and the clock only; it does not touch the investigation, so it cannot
    fail or delay it. Each case is handled in its own try block.
    """
    from app.modules.channels.whatsapp import delivery_setting
    from app.modules.conversations import progress
    from app.modules.conversations.service.identity import _decrypt_recipient

    settings = settings or get_settings()
    if not delivery_setting("whatsapp_progress_enabled", settings):
        return 0
    now = now or datetime.now(UTC)
    transport = transport or real_transport()
    min_gap = float(delivery_setting("whatsapp_progress_min_gap_seconds", settings))
    still_after = float(delivery_setting("whatsapp_progress_still_working_seconds", settings))
    auto_result = bool(delivery_setting("whatsapp_auto_result", settings))
    reaction = str(delivery_setting("whatsapp_ack_reaction", settings) or "")
    sent_count = 0
    try:
        cases = list(
            session.scalars(
                select(Investigation)
                .where(
                    Investigation.channel == Channel.WHATSAPP,
                    Investigation.status.in_(ACTIVE_STATUSES),
                    Investigation.created_at >= now - PROGRESS_LOOKBACK,
                )
                .order_by(Investigation.created_at)
                .limit(50)
            )
        )
    except Exception:
        logger.warning("WhatsApp progress tick could not read cases")
        return 0
    for investigation in cases:
        try:
            sent_count += _progress_for_case(
                session,
                investigation,
                transport=transport,
                settings=settings,
                now=now,
                min_gap=min_gap,
                still_after=still_after,
                auto_result=auto_result,
                reaction=reaction,
                decrypt=_decrypt_recipient,
                progress=progress,
            )
        except Exception:  # noqa: BLE001 - progress must never affect the investigation
            session.rollback()
            logger.warning("WhatsApp progress update failed for one case")
    return sent_count


def _progress_for_case(
    session,
    investigation,
    *,
    transport,
    settings,
    now,
    min_gap,
    still_after,
    auto_result,
    reaction,
    decrypt,
    progress,
) -> int:
    sender_ref, conversation, preference = _case_sender(session, investigation)
    if (
        conversation is None
        or not conversation.recipient_encrypted
        or (preference is not None and preference.notifications_disabled)
        or not _window_open(conversation, now)
        or not _canary_allows(sender_ref, settings)
    ):
        return 0
    row_id = uuid5(PROGRESS_NAMESPACE, str(investigation.id))
    row = session.get(OutboxEvent, row_id)
    if row is None:
        row = OutboxEvent(
            id=row_id,
            aggregate_id=investigation.id,
            event_type=PROGRESS_EVENT_TYPE,
            payload={"progress": progress.ProgressState().to_json()},
            dispatched_at=now,
        )
        session.add(row)
        session.commit()
    state = progress.ProgressState.from_json((row.payload or {}).get("progress"))
    facts = _progress_facts(session, investigation, now)
    if progress.KIND_STARTED not in state.sent and facts.elapsed_seconds > STARTED_MAX_AGE_SECONDS:
        # The feature was switched on, or the tick ran late: "started" would now be wrong.
        state = state.after_sending(progress.KIND_STARTED, facts.elapsed_seconds)
        row.payload = {"progress": state.to_json()}
        session.commit()
        return 0
    language = _conversation_language(conversation)
    decision = progress.decide(
        facts,
        state,
        language=language,
        auto_result=auto_result,
        min_gap=min_gap,
        still_working_after=still_after,
    )
    recipient = decrypt(conversation.recipient_encrypted, settings)
    if recipient is None:
        return 0
    last_message_id = _last_inbound_message_id(session, conversation)
    if decision.update is None:
        if decision.show_typing and last_message_id:
            try:
                transport.send_typing(last_message_id)
                row.payload = {
                    "progress": progress.with_typing_sent(state, facts.elapsed_seconds).to_json()
                }
                session.commit()
            except Exception:  # noqa: BLE001 - optional
                logger.info("WhatsApp typing indicator could not be sent")
        return 0
    # Record before sending: a lost message is better than a duplicated one.
    state = state.after_sending(decision.update.key, facts.elapsed_seconds)
    row.payload = {"progress": state.to_json()}
    session.commit()
    transport.send_text(recipient, decision.update.text)
    if decision.update.kind == progress.KIND_STARTED and reaction and last_message_id:
        try:
            transport.send_reaction(recipient, last_message_id, reaction)
        except Exception:  # noqa: BLE001 - optional
            logger.info("WhatsApp reaction could not be sent")
    return 1


@celery_app.task(name="agent_zero.send_whatsapp_progress")
def send_whatsapp_progress() -> int:
    """Beat task: send due progress messages (a no-op unless WHATSAPP_PROGRESS_ENABLED)."""
    with SessionLocal() as session:
        return run_progress_tick(session)


@celery_app.task(name="agent_zero.process_whatsapp_media", acks_late=True)
def process_whatsapp_media(message_id: str) -> str:
    """Download, validate and store a WhatsApp image or video, then answer the person.

    The webhook only stores the event. The work runs here so a slow download never holds
    the web request. If this task is lost, the inbound sweeper re-drives the stored event.
    """
    from app.modules.channels.whatsapp import (
        WhatsAppConfigurationError,
        _configured_settings,
        run_pending_event,
    )

    try:
        settings = _configured_settings()
    except WhatsAppConfigurationError:
        return "skipped"
    if not settings.whatsapp_conversation_enabled or not settings.whatsapp_media_enabled:
        return "skipped"
    return run_pending_event(message_id, settings)


@celery_app.task(name="agent_zero.sweep_whatsapp_inbound")
def sweep_whatsapp_inbound() -> int:
    """Beat task: re-drive inbound messages that were stored but never completed."""
    from app.modules.channels.whatsapp import (
        WhatsAppConfigurationError,
        _configured_settings,
        redrive_stale_inbound_events,
    )

    try:
        settings = _configured_settings()
    except WhatsAppConfigurationError:
        return 0
    if not settings.whatsapp_conversation_enabled:
        return 0
    return redrive_stale_inbound_events(settings)


def _register_delivery_schedule() -> None:
    from app.modules.channels.whatsapp import delivery_setting

    settings = get_settings()
    celery_app.conf.beat_schedule.setdefault(
        "send-whatsapp-progress",
        {
            "task": "agent_zero.send_whatsapp_progress",
            "schedule": float(delivery_setting("whatsapp_progress_tick_seconds", settings)),
        },
    )
    celery_app.conf.beat_schedule.setdefault(
        "sweep-whatsapp-inbound",
        {
            "task": "agent_zero.sweep_whatsapp_inbound",
            "schedule": float(delivery_setting("whatsapp_inbound_sweep_seconds", settings)),
        },
    )


_register_delivery_schedule()


QUEUED_STALL_MINUTES = 60


@celery_app.task(name="agent_zero.recover_stalled_investigations")
def recover_stalled_investigations() -> int:
    """Stop reporting work as active when its worker has disappeared."""
    now = datetime.now(UTC)
    cutoff = now - timedelta(minutes=10)
    # A queued job is waiting behind other cases, not stalled: the worker runs one case at
    # a time, so a short burst of messages can keep a case queued for many minutes.
    queued_cutoff = now - timedelta(minutes=QUEUED_STALL_MINUTES)
    recovered = 0
    active_statuses = (
        InvestigationStatus.RECEIVED,
        InvestigationStatus.PROCESSING,
        InvestigationStatus.ANALYZING,
        InvestigationStatus.RESEARCHING,
        InvestigationStatus.CORROBORATING,
        InvestigationStatus.GENERATING_BRIEF,
    )
    with SessionLocal() as session:
        rows = list(
            session.execute(
                select(Investigation, ProcessingJob)
                .join(ProcessingJob, ProcessingJob.investigation_id == Investigation.id)
                .where(
                    Investigation.status.in_(active_statuses),
                    ProcessingJob.status.in_(["QUEUED", "RUNNING"]),
                    (
                        (ProcessingJob.status == "RUNNING")
                        & ProcessingJob.lease_expires_at.is_not(None)
                        & (ProcessingJob.lease_expires_at <= now)
                    )
                    | (
                        (ProcessingJob.status == "QUEUED")
                        & (Investigation.updated_at < queued_cutoff)
                    )
                    | (
                        (ProcessingJob.status == "RUNNING")
                        & ProcessingJob.lease_expires_at.is_(None)
                        & (Investigation.updated_at < cutoff)
                    ),
                )
                .order_by(Investigation.updated_at)
                .limit(50)
                .with_for_update(skip_locked=True)
            ).all()
        )
        for investigation, job in rows:
            # Recheck under lock; a worker may have advanced the stage while
            # the sweep query was being assembled.
            lease_expires_at = job.lease_expires_at
            if lease_expires_at is not None and lease_expires_at.tzinfo is None:
                lease_expires_at = lease_expires_at.replace(tzinfo=UTC)
            lease_expired = lease_expires_at is not None and lease_expires_at <= now
            updated_at = investigation.updated_at
            if updated_at is not None and updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            stale_legacy_or_queued = (
                job.lease_expires_at is None
                and updated_at is not None
                and updated_at < (queued_cutoff if job.status == "QUEUED" else cutoff)
            )
            if job.status not in {"QUEUED", "RUNNING"} or not (
                lease_expired or stale_legacy_or_queued
            ):
                continue
            investigation.status = InvestigationStatus.FAILED
            investigation.current_stage = InvestigationStatus.FAILED.value
            investigation.failure_reason = (
                "This investigation stopped progressing before its evidence review was complete. "
                "You can retry it; any evidence already collected remains available."
            )
            job.status = "BLOCKED"
            job.error_code = "WORKER_STALLED"
            job.lease_token = None
            job.lease_expires_at = None
            job.attempts += 1
            session.add(
                AuditEvent(
                    investigation_id=investigation.id,
                    event_type="INVESTIGATION_WORKER_STALLED",
                    actor="system",
                    event_metadata={"last_stage": job.stage},
                )
            )
            _queue_whatsapp_result_notification(session, investigation, job)
            recovered += 1
        if recovered:
            session.commit()
    if recovered:
        logger.warning("Marked stalled investigations for retry count=%s", recovered)
    return recovered


@celery_app.task(
    name="agent_zero.process_investigation",
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
)
def process_investigation(_task, job_id: str) -> str:
    """Run the channel-neutral investigation workflow in the worker process."""
    configure_tracing(get_settings().otel_exporter_otlp_endpoint)
    logger.info("Starting investigation job job_id=%s", job_id)
    try:
        with tracer(__name__).start_as_current_span(
            "investigation.process", record_exception=False, set_status_on_exception=False
        ) as span:
            span.set_attribute("agent_zero.job_id", job_id)
            with SessionLocal() as session:
                lease = claim_processing_job(session, UUID(job_id))
                if lease is None:
                    logger.info("Skipped duplicate investigation delivery job_id=%s", job_id)
                    span.set_attribute("agent_zero.job.duplicate", True)
                    return "already_claimed"
                result: str | None = None
                try:
                    with protect_job_lease(session, lease, SessionLocal) as lease_lost:
                        result = run_pipeline(session, job_id=UUID(job_id))
                        if lease_lost.is_set():
                            result = "lease_lost"
                finally:
                    session.rollback()
                    if result is not None and result != "lease_lost":
                        release_processing_job_lease(session, lease)
    except Exception:
        logger.exception("Investigation job failed job_id=%s", job_id)
        raise
    if result is None:
        raise RuntimeError("Investigation pipeline returned without a result")
    logger.info("Finished investigation job job_id=%s result=%s", job_id, result)
    return result
