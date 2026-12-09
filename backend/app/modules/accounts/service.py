"""Accounts, one-time login codes and web sessions.

Two ways to get a code, both delivered over WhatsApp:
- "phone": the person types their number on the website. A 6-digit code is sent to that
  number and must be entered together with the same number.
- "chat": the person sends LOGIN in WhatsApp. An 8-character code is sent back in the same
  chat and is entered on its own.

Security properties:
- Codes and session tokens are stored only as keyed hashes.
- A code is single use (claimed with one conditional UPDATE), short lived, replaced when a
  newer one is requested, and dies after 5 wrong tries.
- Sending and guessing are throttled per number, per browser and per address, and sending
  has a daily cap, so the endpoint cannot be used to spam strangers or run up costs.
- The result of a code request never reveals whether a number has an account.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import phonenumbers
from sqlalchemy import Text as sa_text
from sqlalchemy import Uuid, column, delete, func, select, table, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.accounts.models import (
    Account,
    AccountIdentity,
    LoginAttempt,
    LoginCode,
    WebSession,
)
from app.modules.investigations.models import Investigation, User

# No 0, O, 1, I or L, so a code read off a phone screen is hard to mistype.
CHAT_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CHAT_CODE_LENGTH = 8
PHONE_CODE_LENGTH = 6
CODES_PER_WINDOW = 3
CODE_WINDOW = timedelta(minutes=10)
FAILED_ATTEMPTS_PER_WINDOW = 10
REQUESTS_PER_WINDOW = 5
ATTEMPT_WINDOW = timedelta(minutes=10)
MAX_FAILED_TRIES_PER_CODE = 5
SESSION_TOUCH_INTERVAL = timedelta(minutes=5)
DEFAULT_REGION = "KE"


class AccountsUnavailable(RuntimeError):
    """The signing key is not configured."""


class LoginRefused(Exception):
    """Base for refusals the caller should show as a plain message."""


class TooManyCodes(LoginRefused):
    pass


class TooManyRequests(LoginRefused):
    pass


class DailyCapReached(LoginRefused):
    pass


class TooManyAttempts(LoginRefused):
    pass


class InvalidCode(LoginRefused):
    pass


class InvalidPhone(LoginRefused):
    pass


@dataclass(frozen=True)
class Phone:
    digits: str  # E.164 without "+", the same form Meta uses as the WhatsApp ID
    hint: str


@dataclass(frozen=True)
class IssuedCode:
    code: str
    expires_at: datetime


@dataclass(frozen=True)
class IssuedSession:
    token: str
    expires_at: datetime
    account_id: UUID


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _key(settings) -> bytes:
    secret = getattr(settings, "whatsapp_identity_key", None)
    value = secret.get_secret_value() if secret else ""
    if len(value) < 32:
        raise AccountsUnavailable("WHATSAPP_IDENTITY_KEY is required for accounts")
    return value.encode()


def _digest(settings, purpose: str, value: str) -> str:
    return hmac.new(_key(settings), f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()


def sender_reference(settings, sender: str) -> str:
    """Same formula conversations use for `sender_ref`, so identities line up."""
    return hmac.new(_key(settings), sender.encode(), hashlib.sha256).hexdigest()


def normalize_phone(raw: str, region: str = DEFAULT_REGION) -> Phone:
    text = (raw or "").strip()
    if not text or len(text) > 32:
        raise InvalidPhone("Enter a valid phone number.")
    try:
        parsed = phonenumbers.parse(text, None if text.startswith(("+", "00")) else region)
    except phonenumbers.NumberParseException as exc:
        raise InvalidPhone("Enter a valid phone number.") from exc
    if not phonenumbers.is_valid_number(parsed):
        raise InvalidPhone("Enter a valid phone number.")
    digits = f"{parsed.country_code}{parsed.national_number}"
    return Phone(digits=digits, hint=f"•••{digits[-3:]}")


def format_chat_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def normalize_chat_code(raw: str) -> str | None:
    cleaned = "".join(ch for ch in raw.upper() if ch not in " -")
    if len(cleaned) != CHAT_CODE_LENGTH or any(ch not in CHAT_ALPHABET for ch in cleaned):
        return None
    return cleaned


def normalize_phone_code(raw: str) -> str | None:
    cleaned = "".join(ch for ch in raw if ch not in " -")
    if len(cleaned) != PHONE_CODE_LENGTH or not cleaned.isascii() or not cleaned.isdigit():
        return None
    return cleaned


# ---- accounts and identities -----------------------------------------------------


def account_for_ref(session: Session, ref: str) -> Account | None:
    """The account that holds this keyed reference, if any (no side effects)."""
    return session.scalar(
        select(Account)
        .join(AccountIdentity, AccountIdentity.account_id == Account.id)
        .where(AccountIdentity.identity_ref == ref)
    )


def _attach(session: Session, account: Account, ref: str, kind: str) -> None:
    exists = session.scalar(select(AccountIdentity.id).where(AccountIdentity.identity_ref == ref))
    if exists is not None:
        return
    try:
        with session.begin_nested():
            session.add(AccountIdentity(account_id=account.id, identity_ref=ref, kind=kind))
            session.flush()
    except IntegrityError:
        pass  # another request attached the same reference first


def _create_account(session: Session, *, phone_hint: str | None) -> Account:
    account_id = uuid4()
    user = User(id=uuid4(), external_subject=f"account:{account_id}")
    session.add(user)
    session.flush()
    account = Account(id=account_id, user_id=user.id, phone_hint=phone_hint)
    session.add(account)
    session.flush()
    return account


def get_or_create_account(
    session: Session, *, refs: list[tuple[str, str]], phone_hint: str | None = None
) -> Account:
    """Find the account any of these (reference, kind) pairs belongs to, or create one.

    Every reference ends up linked to the same account. If the references already belong to
    two different accounts they are left alone and the first match is returned.
    """
    account = None
    for ref, _ in refs:
        account = account_for_ref(session, ref)
        if account is not None:
            break
    if account is None:
        try:
            with session.begin_nested():
                account = _create_account(session, phone_hint=phone_hint)
                for ref, kind in refs:
                    session.add(AccountIdentity(account_id=account.id, identity_ref=ref, kind=kind))
                session.flush()
        except IntegrityError:
            # Two first contacts raced; the other transaction created the account.
            account = next(
                (a for a in (account_for_ref(session, r) for r, _ in refs) if a is not None),
                None,
            )
            if account is None:
                raise
    for ref, kind in refs:
        _attach(session, account, ref, kind)
    if phone_hint and not account.phone_hint:
        account.phone_hint = phone_hint
    return account


def link_known_identities(session: Session, refs: list[tuple[str, str]]) -> None:
    """If one of these references already has an account, attach the others to it.

    Called on every chat message when accounts are on, so a person who signed up on the
    web with a number is recognised once they message from WhatsApp (where their
    conversation is keyed by a business-scoped ID).
    """
    refs = [(r, k) for r, k in refs if r]
    if len(refs) < 2:
        return
    for ref, _ in refs:
        account = account_for_ref(session, ref)
        if account is not None and account.disabled_at is None:
            for other, kind in refs:
                _attach(session, account, other, kind)
            return


# Tables owned by other modules that carry an owner. Core constructs keep this module free of
# imports from conversations and the case graph; only the owner column is touched.
_OWNED_TABLES = ("whatsapp_conversations", "whatsapp_notification_preferences", "case_edges")


def merge_accounts(session: Session, *, keep: Account, drop: Account) -> None:
    """Fold ``drop`` into ``keep``: one person, one owner.

    Happens when the same person is first seen under two identifiers (for example a web
    sign-up by phone number, then a WhatsApp chat under a business-scoped ID) and later
    shown to be one person. Everything the dropped account owned moves to the kept one.
    The dropped account is disabled, not deleted, so the move is traceable.
    """
    if keep.id == drop.id:
        return
    old_owner, new_owner = drop.user_id, keep.user_id
    session.execute(
        update(Investigation).where(Investigation.owner_id == old_owner).values(owner_id=new_owner)
    )
    for name in _OWNED_TABLES:
        owned = table(name, column("owner_id", Uuid(as_uuid=True)))
        session.execute(
            update(owned).where(owned.c.owner_id == old_owner).values(owner_id=new_owner)
        )
    session.execute(
        update(AccountIdentity)
        .where(AccountIdentity.account_id == drop.id)
        .values(account_id=keep.id)
    )
    session.execute(
        update(WebSession).where(WebSession.account_id == drop.id).values(account_id=keep.id)
    )
    session.execute(
        update(LoginCode).where(LoginCode.account_id == drop.id).values(account_id=keep.id)
    )
    if keep.phone_hint is None:
        keep.phone_hint = drop.phone_hint
    drop.disabled_at = _now()
    drop.merged_into_id = keep.id
    session.flush()


def follow_merge(session: Session, account: Account | None) -> Account | None:
    """The account that now stands for this one, if it was merged into another."""
    seen = 0
    while account is not None and account.merged_into_id is not None and seen < 5:
        account = session.get(Account, account.merged_into_id)
        seen += 1
    return account


def resolve_chat_account(session: Session, refs: list[tuple[str, str]]) -> Account:
    """The one account behind the identifiers on a WhatsApp message, created if new.

    Every WhatsApp sender has an account from their first message, so every case has a
    real owner. Identifiers that already belong to different accounts mean one person was
    seen twice: the accounts are merged into the older one.

    Locks: the identifiers use the same ``ref:`` lock as web sign-in, and every account that
    is about to be merged is locked too (in sorted order), because a merge rewrites rows that
    other requests may be writing for any of that account's identifiers.
    """
    refs = [(r, k) for r, k in refs if r]
    if not refs:
        raise ValueError("at least one identity reference is required")
    _serialize(session, *(f"ref:{r}" for r, _ in refs))

    def discover() -> list[Account]:
        found: list[Account] = []
        for ref, _ in refs:
            account = follow_merge(session, account_for_ref(session, ref))
            if account is not None and account.disabled_at is None and account not in found:
                found.append(account)
        return found

    found = discover()
    if len(found) > 1:
        _serialize(session, *(f"account:{a.id}" for a in found))
        for account in found:
            session.refresh(account)
        found = discover()  # a concurrent merge may have changed the picture
    if not found:
        return get_or_create_account(session, refs=refs)
    found.sort(key=lambda a: (_aware(a.created_at), str(a.id)))
    keep = found[0]
    for other in found[1:]:
        merge_accounts(session, keep=keep, drop=other)
    for ref, kind in refs:
        _attach(session, keep, ref, kind)
    return keep


# ---- codes -----------------------------------------------------------------------


def _expire_unused(session: Session, identity_ref: str, now: datetime) -> None:
    session.execute(
        update(LoginCode)
        .where(LoginCode.identity_ref == identity_ref, LoginCode.used_at.is_(None))
        .values(used_at=now)
    )


def _count_recent_codes(session: Session, identity_ref: str, now: datetime) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(LoginCode)
            .where(
                LoginCode.identity_ref == identity_ref,
                LoginCode.created_at > now - CODE_WINDOW,
            )
        )
        or 0
    )


def _count_attempts(session: Session, key: str, now: datetime) -> int:
    return (
        session.scalar(
            select(func.count())
            .select_from(LoginAttempt)
            .where(LoginAttempt.key_hash == key, LoginAttempt.created_at > now - ATTEMPT_WINDOW)
        )
        or 0
    )


def _serialize(session: Session, *names: str) -> None:
    """Hold a transaction-scoped lock per name, so count-then-insert limits cannot be raced.

    Without it, parallel requests all read "under the limit" before any of them records
    itself. Locks are taken in sorted order to avoid deadlocks and released on commit or
    rollback. Only PostgreSQL needs this; SQLite (tests) already serialises writers.
    """
    if session.get_bind().dialect.name != "postgresql":
        return
    for name in sorted(set(names)):
        session.execute(select(func.pg_advisory_xact_lock(func.hashtext(name))))


def _client_keys(
    settings, kind: str, *, client_token: str | None, client_ip: str | None
) -> list[str]:
    keys = []
    if client_token:
        keys.append(_digest(settings, f"{kind}-browser", client_token))
    if client_ip:
        keys.append(_digest(settings, f"{kind}-ip", client_ip))
    return keys


def request_phone_code(
    session: Session,
    settings,
    *,
    phone: Phone,
    client_token: str | None,
    client_ip: str | None,
) -> IssuedCode:
    """Create a 6-digit code for a typed number. The caller delivers it over WhatsApp."""
    now = _now()
    keys = _client_keys(settings, "otp-request", client_token=client_token, client_ip=client_ip)
    ref = sender_reference(settings, phone.digits)
    _serialize(session, "otp-request-global", f"ref:{ref}", *keys)
    for key in keys:
        if _count_attempts(session, key, now) >= REQUESTS_PER_WINDOW:
            raise TooManyRequests("Too many code requests.")
    cap = int(getattr(settings, "login_otp_daily_cap", 300))
    sent_today = (
        session.scalar(
            select(func.count())
            .select_from(LoginCode)
            .where(LoginCode.purpose == "phone", LoginCode.created_at > now - timedelta(days=1))
        )
        or 0
    )
    if sent_today >= cap:
        raise DailyCapReached("Login codes are paused for today.")
    if _count_recent_codes(session, ref, now) >= CODES_PER_WINDOW:
        raise TooManyCodes("Too many login codes requested.")
    # Count the request even though it succeeds, so one address cannot ask for codes for
    # many different numbers.
    for key in keys:
        session.add(LoginAttempt(key_hash=key, created_at=now))
    _expire_unused(session, ref, now)
    ttl = timedelta(seconds=int(getattr(settings, "login_code_ttl_seconds", 300)))
    code = "".join(secrets.choice("0123456789") for _ in range(PHONE_CODE_LENGTH))
    session.add(
        LoginCode(
            purpose="phone",
            identity_ref=ref,
            phone_hint=phone.hint,
            code_hash=_digest(settings, "login-code", f"{ref}:{code}"),
            created_at=now,
            expires_at=now + ttl,
        )
    )
    session.flush()
    return IssuedCode(code=code, expires_at=now + ttl)


def issue_chat_code(session: Session, settings, *, account: Account, ref: str) -> IssuedCode:
    """Create an 8-character code for someone who sent LOGIN in WhatsApp."""
    now = _now()
    if account.disabled_at is not None:
        raise LoginRefused("This account is disabled.")
    _serialize(session, f"ref:{ref}")
    if _count_recent_codes(session, ref, now) >= CODES_PER_WINDOW:
        raise TooManyCodes("Too many login codes requested.")
    _expire_unused(session, ref, now)
    ttl = timedelta(seconds=int(getattr(settings, "login_code_ttl_seconds", 300)))
    code = "".join(secrets.choice(CHAT_ALPHABET) for _ in range(CHAT_CODE_LENGTH))
    session.add(
        LoginCode(
            purpose="chat",
            identity_ref=ref,
            account_id=account.id,
            code_hash=_digest(settings, "login-code", code),
            created_at=now,
            expires_at=now + ttl,
        )
    )
    session.flush()
    return IssuedCode(code=code, expires_at=now + ttl)


def redeem_code(
    session: Session,
    settings,
    *,
    raw_code: str,
    raw_phone: str | None,
    client_token: str | None,
    client_ip: str | None,
    user_agent: str | None,
) -> IssuedSession:
    now = _now()
    phone: Phone | None = None
    ref: str | None = None
    if raw_phone:
        try:
            phone = normalize_phone(raw_phone)
        except InvalidPhone:
            phone = None
        else:
            ref = sender_reference(settings, phone.digits)

    keys = _client_keys(settings, "attempt", client_token=client_token, client_ip=client_ip)
    if ref:
        keys.append(_digest(settings, "attempt-identity", ref))
    # One guess at a time per number, so parallel requests cannot exceed the tries per code.
    _serialize(session, *([f"ref:{ref}"] if ref else []), *keys)
    for key in keys:
        if _count_attempts(session, key, now) >= FAILED_ATTEMPTS_PER_WINDOW:
            raise TooManyAttempts("Too many wrong codes.")

    def fail(record: LoginCode | None = None) -> InvalidCode:
        for key in keys:
            session.add(LoginAttempt(key_hash=key, created_at=now))
        if record is not None:
            record.failed_attempts = (record.failed_attempts or 0) + 1
            if record.failed_attempts >= MAX_FAILED_TRIES_PER_CODE:
                record.used_at = now
        session.commit()
        return InvalidCode("That code didn’t work. Check it and try again, or request a new one.")

    record: LoginCode | None
    if raw_phone:
        code = normalize_phone_code(raw_code)
        if phone is None or code is None:
            raise fail()
        record = session.scalar(
            select(LoginCode)
            .where(
                LoginCode.purpose == "phone",
                LoginCode.identity_ref == ref,
                LoginCode.used_at.is_(None),
            )
            .order_by(LoginCode.created_at.desc())
            .limit(1)
        )
        expected = _digest(settings, "login-code", f"{ref}:{code}")
        if (
            record is None
            or _aware(record.expires_at) <= now
            or not hmac.compare_digest(record.code_hash, expected)
        ):
            raise fail(record)
    else:
        code = normalize_chat_code(raw_code)
        if code is None:
            raise fail()
        record = session.scalar(
            select(LoginCode).where(
                LoginCode.purpose == "chat",
                LoginCode.code_hash == _digest(settings, "login-code", code),
            )
        )
        if record is None or record.used_at is not None or _aware(record.expires_at) <= now:
            raise fail()

    # One conditional update decides who wins if the same code is submitted twice at once.
    claimed = session.execute(
        update(LoginCode)
        .where(LoginCode.id == record.id, LoginCode.used_at.is_(None))
        .values(used_at=now)
    )
    if claimed.rowcount != 1:
        raise fail()

    if record.purpose == "chat":
        account = session.get(Account, record.account_id)
    else:
        account = get_or_create_account(
            session, refs=[(record.identity_ref, "phone")], phone_hint=record.phone_hint
        )
    account = follow_merge(session, account)
    if account is not None:
        # A merge rewrites sessions; hold the same lock so ours is not created under a
        # dropped account, then look again in case one finished while we waited.
        _serialize(session, f"account:{account.id}")
        session.refresh(account)
        account = follow_merge(session, account)
    if account is None or account.disabled_at is not None:
        raise fail()

    issued = _create_session(session, settings, account=account, user_agent=user_agent, now=now)
    account.last_seen_at = now
    session.commit()
    return issued


# ---- sessions --------------------------------------------------------------------


def _create_session(
    session: Session, settings, *, account: Account, user_agent: str | None, now: datetime
) -> IssuedSession:
    ttl = timedelta(days=int(getattr(settings, "web_session_ttl_days", 30)))
    token = secrets.token_urlsafe(32)
    session.add(
        WebSession(
            account_id=account.id,
            token_hash=_digest(settings, "web-session", token),
            user_agent=(user_agent or "")[:200] or None,
            created_at=now,
            last_used_at=now,
            expires_at=now + ttl,
        )
    )
    return IssuedSession(token=token, expires_at=now + ttl, account_id=account.id)


def resolve_session(
    session: Session, settings, *, token: str
) -> tuple[Account, WebSession] | None:
    if not token or len(token) > 200:
        return None
    record = session.scalar(
        select(WebSession).where(WebSession.token_hash == _digest(settings, "web-session", token))
    )
    now = _now()
    if record is None or record.revoked_at is not None or _aware(record.expires_at) <= now:
        return None
    account = follow_merge(session, session.get(Account, record.account_id))
    if account is None or account.disabled_at is not None:
        return None
    if record.last_used_at is None or _aware(record.last_used_at) < now - SESSION_TOUCH_INTERVAL:
        record.last_used_at = now
        account.last_seen_at = now
        session.commit()
    return account, record


def list_sessions(session: Session, *, account: Account) -> list[WebSession]:
    now = _now()
    rows = session.scalars(
        select(WebSession)
        .where(WebSession.account_id == account.id, WebSession.revoked_at.is_(None))
        .order_by(WebSession.created_at.desc())
    ).all()
    return [row for row in rows if _aware(row.expires_at) > now]


def revoke_session_by_id(session: Session, *, account: Account, session_id: UUID) -> bool:
    result = session.execute(
        update(WebSession)
        .where(
            WebSession.id == session_id,
            WebSession.account_id == account.id,
            WebSession.revoked_at.is_(None),
        )
        .values(revoked_at=_now())
    )
    session.commit()
    return result.rowcount == 1


def revoke_other_sessions(session: Session, *, account: Account, keep: UUID) -> int:
    result = session.execute(
        update(WebSession)
        .where(
            WebSession.account_id == account.id,
            WebSession.id != keep,
            WebSession.revoked_at.is_(None),
        )
        .values(revoked_at=_now())
    )
    session.commit()
    return result.rowcount or 0


def delete_account(session: Session, *, account: Account) -> None:
    """Close the account and forget how to find it.

    Sessions are revoked and identities and codes are removed, so the same number starts a
    fresh account next time. Investigations stay with the account's user row; their
    retention is an open product decision.
    """
    now = _now()
    session.execute(
        update(WebSession)
        .where(WebSession.account_id == account.id, WebSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    refs = session.scalars(
        select(AccountIdentity.identity_ref).where(AccountIdentity.account_id == account.id)
    ).all()
    if refs:
        session.execute(delete(LoginCode).where(LoginCode.identity_ref.in_(refs)))
    session.execute(delete(LoginCode).where(LoginCode.account_id == account.id))
    session.execute(delete(AccountIdentity).where(AccountIdentity.account_id == account.id))
    # Stop WhatsApp reaching the person: no stored reply route means no result messages, and
    # the open dialogue and draft are cleared. Their past cases stay (retention is open).
    chats = table(
        "whatsapp_conversations",
        column("owner_id", Uuid(as_uuid=True)),
        column("recipient_encrypted", sa_text()),
        column("draft_text", sa_text()),
    )
    session.execute(
        update(chats)
        .where(chats.c.owner_id == account.user_id)
        .values(recipient_encrypted=None, draft_text=None)
    )
    account.disabled_at = now
    account.phone_hint = None
    session.commit()


def adopt_anonymous_cases(session: Session, *, from_owner: UUID, account: Account) -> int:
    """Move the cases a browser made before signing in onto the account.

    Cases follow the person across devices from then on. Nothing else about them changes.
    Only the browser that just proved the sign-in is adopted, so signing in cannot pull in
    someone else's history.
    """
    result = session.execute(
        update(Investigation)
        .where(Investigation.owner_id == from_owner)
        .values(owner_id=account.user_id)
    )
    session.commit()
    return result.rowcount or 0


def identity_refs(session: Session, *, account: Account) -> tuple[str, ...]:
    """Every keyed reference linked to the account (phone and WhatsApp chat)."""
    return tuple(
        session.scalars(
            select(AccountIdentity.identity_ref).where(AccountIdentity.account_id == account.id)
        )
    )
