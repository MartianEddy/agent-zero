from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.db.base import Base
from app.modules.investigations import models as _investigation_models  # noqa: F401

JSON_DOCUMENT = JSON().with_variant(JSONB, "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class CaseEdge(Base):
    """A suggested, confirmed or rejected link between two cases of the same owner.

    ``case_a_id`` sorts before ``case_b_id`` so a pair is stored once. A REJECTED row is
    kept on purpose: it is how a rejected pair is remembered and never suggested again.
    """

    __tablename__ = "case_edges"
    __table_args__ = (
        UniqueConstraint("owner_id", "case_a_id", "case_b_id", name="uq_case_edges_pair"),
        CheckConstraint("case_a_id <> case_b_id", name="not_self"),
        CheckConstraint("strength IN ('SUGGESTED', 'STRONG')", name="strength_valid"),
        CheckConstraint("status IN ('SUGGESTED', 'CONFIRMED', 'REJECTED')", name="status_valid"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id"), index=True)
    case_a_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("investigations.id", ondelete="CASCADE"), index=True
    )
    case_b_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("investigations.id", ondelete="CASCADE"), index=True
    )
    score: Mapped[float] = mapped_column(Float)
    strength: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="SUGGESTED")
    reasons: Mapped[list[dict[str, object]]] = mapped_column(JSON_DOCUMENT, default=list)
    shared_features: Mapped[list[str]] = mapped_column(JSON_DOCUMENT, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
