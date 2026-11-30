from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.db.session import get_db
from app.models import Notification
from app.models.enums import NotificationChannel
from app.schemas.website import AlertRead, AlertUpdate

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=list[AlertRead])
def list_alerts(
    owner: CurrentUser,
    limit: int = Query(default=50, ge=1, le=200),  # noqa: B008
    unread_only: bool = False,
    db: Session = Depends(get_db),  # noqa: B008
) -> list[AlertRead]:
    query = select(Notification).where(
        Notification.user_id == owner.id,
        Notification.channel == NotificationChannel.IN_APP,
    )
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    notifications = db.scalars(query.order_by(Notification.created_at.desc()).limit(limit))
    return [AlertRead.model_validate(notification) for notification in notifications]


@router.patch("/{alert_id}", response_model=AlertRead)
def update_alert(
    alert_id: UUID,
    owner: CurrentUser,
    payload: AlertUpdate,
    db: Session = Depends(get_db),  # noqa: B008
) -> AlertRead:
    notification = db.scalar(
        select(Notification).where(
            Notification.id == alert_id,
            Notification.user_id == owner.id,
        )
    )
    if notification is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")
    notification.read_at = datetime.now(UTC) if payload.is_read else None
    db.commit()
    db.refresh(notification)
    return AlertRead.model_validate(notification)
