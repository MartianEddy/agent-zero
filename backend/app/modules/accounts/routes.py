"""Account login and management for the website.

Only the web server may call these routes (it sends the shared proxy secret). They answer
404 until `ACCOUNTS_ENABLED` is set, so the feature ships dark.

Sign-in: the person enters a phone number, receives a 6-digit code on WhatsApp, and enters
it with the same number (`/otp/request`, then `/otp/verify`). People who cannot receive a
message first can send LOGIN in WhatsApp and enter the 8-character code instead.
"""

from __future__ import annotations

import hmac
import re
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.modules.accounts import delivery, service, turnstile
from app.modules.accounts.models import Account, WebSession
from app.modules.investigations.routes import web_identity_key, web_owner_for

_CLIENT_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
_IP = re.compile(r"[0-9A-Fa-f:.]{3,45}")


def require_web_server(x_agent_zero_proxy: Annotated[str, Header()] = "") -> None:
    settings = get_settings()
    if not settings.accounts_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    secret = settings.web_proxy_secret.get_secret_value() if settings.web_proxy_secret else ""
    if not secret:
        # Without a proxy secret anyone could call these routes, so only local use is allowed.
        if settings.app_env not in {"development", "test"}:
            raise HTTPException(status_code=503, detail="Login is not configured")
        return
    if not hmac.compare_digest(x_agent_zero_proxy.encode(), secret.encode()):
        raise HTTPException(status_code=401, detail="Not authorised")


router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(require_web_server)])
DbSession = Annotated[Session, Depends(get_db)]


def _client(token: str, ip: str) -> tuple[str | None, str | None]:
    return (
        token if _CLIENT_TOKEN.fullmatch(token) else None,
        ip if _IP.fullmatch(ip) else None,
    )


class OtpRequest(BaseModel):
    phone: str = Field(min_length=1, max_length=32)
    turnstile_token: str | None = Field(default=None, max_length=2048)


class OtpRequested(BaseModel):
    # Always the same, whether or not the number has an account or can receive WhatsApp.
    status: str = "requested"
    resend_after_seconds: int = 60


class OtpVerify(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    phone: str | None = Field(default=None, max_length=32)


class SessionResponse(BaseModel):
    session_token: str
    expires_at: str
    account_id: str


class AccountResponse(BaseModel):
    account_id: str
    phone_hint: str | None
    created_at: datetime


class SessionItem(BaseModel):
    id: str
    created_at: datetime
    last_used_at: datetime | None
    user_agent: str | None
    current: bool


@router.post("/otp/request", response_model=OtpRequested, status_code=202)
def request_code(
    body: OtpRequest,
    session: DbSession,
    x_agent_zero_client: Annotated[str, Header()] = "",
    x_agent_zero_client_ip: Annotated[str, Header()] = "",
) -> OtpRequested:
    settings = get_settings()
    client_token, client_ip = _client(x_agent_zero_client, x_agent_zero_client_ip)
    try:
        phone = service.normalize_phone(body.phone)
    except service.InvalidPhone as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        human = turnstile.verify(settings, token=body.turnstile_token, client_ip=client_ip)
    except turnstile.TurnstileNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Login is not configured") from exc
    if not human:
        raise HTTPException(
            status_code=400, detail="Please complete the human check, then try again."
        )
    try:
        issued = service.request_phone_code(
            session, settings, phone=phone, client_token=client_token, client_ip=client_ip
        )
        session.commit()
    except service.AccountsUnavailable as exc:
        raise HTTPException(status_code=503, detail="Login is not configured") from exc
    except service.DailyCapReached as exc:
        raise HTTPException(
            status_code=503,
            detail="Sign-in codes are paused for today. Please try again tomorrow.",
        ) from exc
    except service.TooManyRequests as exc:
        raise HTTPException(
            status_code=429,
            detail="You’ve asked for a lot of codes. Wait a few minutes, then try again.",
        ) from exc
    except service.TooManyCodes:
        # Quietly keep the existing code: this response must not reveal anything.
        return OtpRequested()
    # Delivery failure (not on WhatsApp, closed chat without a template) gets the same
    # answer, so the response cannot be used to find out who uses WhatsApp.
    delivery.send_phone_code(settings, digits=phone.digits, code=issued.code)
    return OtpRequested()


@router.post("/otp/verify", response_model=SessionResponse)
def verify_code(
    body: OtpVerify,
    session: DbSession,
    x_agent_zero_client: Annotated[str, Header()] = "",
    x_agent_zero_client_ip: Annotated[str, Header()] = "",
    x_agent_zero_user_agent: Annotated[str, Header()] = "",
) -> SessionResponse:
    settings = get_settings()
    client_token, client_ip = _client(x_agent_zero_client, x_agent_zero_client_ip)
    try:
        issued = service.redeem_code(
            session,
            settings,
            raw_code=body.code,
            raw_phone=body.phone,
            client_token=client_token,
            client_ip=client_ip,
            user_agent=x_agent_zero_user_agent,
        )
    except service.TooManyAttempts as exc:
        raise HTTPException(
            status_code=429, detail="Too many wrong codes. Wait a few minutes, then try again."
        ) from exc
    except service.InvalidCode as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except service.AccountsUnavailable as exc:
        raise HTTPException(status_code=503, detail="Login is not configured") from exc
    key = web_identity_key(settings)
    if client_token and key:
        account = session.get(Account, issued.account_id)
        if account is not None:
            service.adopt_anonymous_cases(
                session, from_owner=web_owner_for(client_token, key), account=account
            )
    return SessionResponse(
        session_token=issued.token,
        expires_at=issued.expires_at.isoformat(),
        account_id=str(issued.account_id),
    )


def current_login(
    session: DbSession,
    x_agent_zero_session: Annotated[str, Header()] = "",
) -> tuple[Account, WebSession]:
    try:
        found = service.resolve_session(session, get_settings(), token=x_agent_zero_session)
    except service.AccountsUnavailable as exc:
        raise HTTPException(status_code=503, detail="Login is not configured") from exc
    if found is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return found


CurrentLogin = Annotated[tuple[Account, WebSession], Depends(current_login)]


@router.get("/me", response_model=AccountResponse)
def me(login: CurrentLogin) -> AccountResponse:
    account, _ = login
    return AccountResponse(
        account_id=str(account.id), phone_hint=account.phone_hint, created_at=account.created_at
    )


@router.get("/sessions", response_model=list[SessionItem])
def sessions(login: CurrentLogin, session: DbSession) -> list[SessionItem]:
    account, current = login
    return [
        SessionItem(
            id=str(row.id),
            created_at=row.created_at,
            last_used_at=row.last_used_at,
            user_agent=row.user_agent,
            current=row.id == current.id,
        )
        for row in service.list_sessions(session, account=account)
    ]


@router.delete("/sessions/{session_id}", status_code=204)
def end_session(session_id: UUID, login: CurrentLogin, session: DbSession) -> Response:
    account, _ = login
    if not service.revoke_session_by_id(session, account=account, session_id=session_id):
        raise HTTPException(status_code=404, detail="Not found")
    return Response(status_code=204)


@router.post("/logout", status_code=204)
def logout(login: CurrentLogin, session: DbSession) -> Response:
    account, current = login
    service.revoke_session_by_id(session, account=account, session_id=current.id)
    return Response(status_code=204)


@router.post("/logout-others")
def logout_others(login: CurrentLogin, session: DbSession) -> dict[str, int]:
    account, current = login
    return {"ended": service.revoke_other_sessions(session, account=account, keep=current.id)}


@router.delete("/account", status_code=204)
def delete_my_account(login: CurrentLogin, session: DbSession) -> Response:
    account, _ = login
    service.delete_account(session, account=account)
    return Response(status_code=204)
