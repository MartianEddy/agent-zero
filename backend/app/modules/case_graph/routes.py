from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.modules.case_graph import service
from app.modules.investigations.routes import bind_web_client, current_owner_id

router = APIRouter(tags=["case-graph"], dependencies=[Depends(bind_web_client)])
DbSession = Annotated[Session, Depends(get_db)]


class ReviewRequest(BaseModel):
    decision: Literal["CONFIRMED", "REJECTED"]


@router.get("/graph")
def get_graph(session: DbSession, include_rejected: bool = False) -> dict[str, object]:
    return service.graph(session, current_owner_id(), include_rejected=include_rejected)


@router.post("/graph/rebuild")
def rebuild_graph(session: DbSession) -> dict[str, object]:
    result = service.rebuild(session, current_owner_id())
    return {
        "cases": result.cases,
        "created": result.created,
        "updated": result.updated,
        "removed": result.removed,
    }


@router.post("/graph/edges/{edge_id}/review")
def review_edge(edge_id: UUID, body: ReviewRequest, session: DbSession) -> dict[str, object]:
    edge = service.review(session, current_owner_id(), edge_id, body.decision)
    if edge is None:
        raise HTTPException(status_code=404, detail="Link not found")
    return edge


@router.get("/investigations/{investigation_id}/related")
def get_related(investigation_id: UUID, session: DbSession) -> dict[str, object]:
    found = service.related(session, current_owner_id(), investigation_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return found
