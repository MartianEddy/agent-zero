"""Accounts, the identities linked to them, one-time login codes and web sessions."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.investigations.models import User, utcnow


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    # Each account owns a users row, so it can own investigations without another key.
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey(User.id), unique=True)
    # Last digits of the phone number, shown on the account page. Never the full number.
    phone_hint: Mapped[str | None] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when this account was folded into another one (the same person seen twice).
    merged_into_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("accounts.id"), nullable=True
    )


class AccountIdentity(Base):
    """A keyed reference that proves "this is the same person".

    One person can have a phone reference (typed on the web) and a WhatsApp business-scoped
    user reference (from chat). Both point at one account. Raw numbers are never stored.
    """

    __tablename__ = "account_identities"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey(Account.id), index=True
    )
    identity_ref: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # "phone" or "bsuid"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LoginCode(Base):
    __tablename__ = "login_codes"
    __table_args__ = (
        Index("ix_login_codes_identity_ref_created_at", "identity_ref", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    # "phone": 6 digits, requested on the web for a typed number, redeemed with that number.
    # "chat": 8 characters, requested by sending LOGIN in WhatsApp, redeemed on its own.
    purpose: Mapped[str] = mapped_column(String(10))
    identity_ref: Mapped[str] = mapped_column(String(64))
    # Set for "chat" codes, where the sender is already known. A "phone" code creates or finds
    # the account only when it is redeemed.
    account_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey(Account.id))
    phone_hint: Mapped[str | None] = mapped_column(String(12))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebSession(Base):
    __tablename__ = "web_sessions"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    account_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey(Account.id), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Base):
    """One counted event (a wrong code or a code request) for throttling. Keyed hashes only."""

    __tablename__ = "login_attempts"
    __table_args__ = (Index("ix_login_attempts_key_hash_created_at", "key_hash", "created_at"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    key_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
