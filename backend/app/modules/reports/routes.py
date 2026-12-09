from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.investigations.routes import bind_web_client, current_owner_id
from app.modules.reports.render import CONTENT_SECURITY_POLICY, render_report_html
from app.modules.reports.service import build_report

router = APIRouter(tags=["reports"], dependencies=[Depends(bind_web_client)])
DbSession = Annotated[Session, Depends(get_db)]

_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
}


@router.get("/investigations/{investigation_id}/report", response_model=None)
def get_report(
    investigation_id: UUID,
    session: DbSession,
    format: Annotated[Literal["json", "html"], Query()] = "json",
):
    report = build_report(session, current_owner_id(), investigation_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    if format == "html":
        return HTMLResponse(render_report_html(report), headers=_HEADERS)
    return JSONResponse(report, headers=_HEADERS)
