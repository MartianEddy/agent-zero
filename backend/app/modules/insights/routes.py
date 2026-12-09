import hashlib
import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.modules.insights import service

router = APIRouter(tags=["insights"])
DbSession = Annotated[Session, Depends(get_db)]


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def require_insights_key(x_insights_key: Annotated[str | None, Header()] = None) -> None:
    """503 when no key is configured, 401 when the header is missing or wrong."""
    configured = getattr(get_settings(), "insights_api_key", None)
    if configured is not None and hasattr(configured, "get_secret_value"):
        configured = configured.get_secret_value()
    if not configured:
        raise HTTPException(status_code=503, detail="Service not configured")
    # Compare fixed-length digests so neither the length nor the content leaks through timing.
    if not x_insights_key or not hmac.compare_digest(
        _digest(x_insights_key), _digest(str(configured))
    ):
        raise HTTPException(status_code=401, detail="Not authorised")


@router.get("/insights/summary", dependencies=[Depends(require_insights_key)])
def insights_summary(
    session: DbSession, days: Annotated[int, Query(ge=1, le=service.MAX_DAYS)] = 30
) -> JSONResponse:
    return JSONResponse(service.summary(session, days), headers={"Cache-Control": "no-store"})
