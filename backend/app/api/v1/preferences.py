from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.db.session import get_db
from app.models import NotificationPreference
from app.models.enums import NotificationChannel
from app.schemas.notification import NotificationPreferencesRead, NotificationPreferencesUpdate

router = APIRouter(prefix="/me/notification-preferences", tags=["notification preferences"])


def _read(db: Session, user_id: UUID) -> NotificationPreferencesRead:
    preferences = {
        preference.channel: preference.enabled
        for preference in db.scalars(
            select(NotificationPreference).where(NotificationPreference.user_id == user_id)
        )
    }
    return NotificationPreferencesRead(
        in_app_enabled=preferences.get(NotificationChannel.IN_APP, True),
        email_enabled=preferences.get(NotificationChannel.EMAIL, False),
    )


@router.get("", response_model=NotificationPreferencesRead)
def get_notification_preferences(
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> NotificationPreferencesRead:
    return _read(db, owner.id)


@router.put("", response_model=NotificationPreferencesRead)
def update_notification_preferences(
    payload: NotificationPreferencesUpdate,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> NotificationPreferencesRead:
    preferences = {
        preference.channel: preference
        for preference in db.scalars(
            select(NotificationPreference)
            .where(NotificationPreference.user_id == owner.id)
            .with_for_update()
        )
    }
    values = {
        NotificationChannel.IN_APP: payload.in_app_enabled,
        NotificationChannel.EMAIL: payload.email_enabled,
    }
    for channel, enabled in values.items():
        preference = preferences.get(channel)
        if preference is None:
            db.add(NotificationPreference(user_id=owner.id, channel=channel, enabled=enabled))
        else:
            preference.enabled = enabled
    db.commit()
    return _read(db, owner.id)
