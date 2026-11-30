from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.db.session import get_db
from app.models import Incident, Website
from app.schemas.website import IncidentRead

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=list[IncidentRead])
def list_incidents(
    owner: CurrentUser,
    state: Literal["open", "resolved", "all"] = Query(default="open"),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[IncidentRead]:
    query = (
        select(Incident)
        .join(Website, Website.id == Incident.website_id)
        .where(Website.owner_id == owner.id, Website.deleted_at.is_(None))
    )
    if state != "all":
        query = query.where(Incident.status == state)
    incidents = db.scalars(query.order_by(Incident.started_at.desc()).limit(200))
    return [IncidentRead.model_validate(incident) for incident in incidents]


@router.get("/{incident_id}", response_model=IncidentRead)
def get_incident(
    incident_id: UUID,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> IncidentRead:
    incident = db.scalar(
        select(Incident)
        .join(Website, Website.id == Incident.website_id)
        .where(
            Incident.id == incident_id,
            Website.owner_id == owner.id,
            Website.deleted_at.is_(None),
        )
    )
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found")
    return IncidentRead.model_validate(incident)
