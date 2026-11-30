from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Incident, Notification, NotificationPreference, Website
from app.models.enums import NotificationChannel, NotificationStatus


def record_incident_transition(
    db: Session,
    website: Website,
    incident: Incident,
    transition: str,
    *,
    extra: dict | None = None,
) -> None:
    """Write enabled channel deliveries for one incident transition."""
    preferences = {
        preference.channel: preference.enabled
        for preference in db.scalars(
            select(NotificationPreference).where(NotificationPreference.user_id == website.owner_id)
        )
    }
    enabled = {
        NotificationChannel.IN_APP: preferences.get(NotificationChannel.IN_APP, True),
        NotificationChannel.EMAIL: preferences.get(NotificationChannel.EMAIL, False),
    }
    now = datetime.now(UTC)
    payload = {
        "website_id": str(website.id),
        "website_name": website.name,
        "transition": transition,
        "incident_type": incident.incident_type.value,
        "summary": incident.summary,
        **(extra or {}),
    }
    for channel, is_enabled in enabled.items():
        if not is_enabled:
            continue
        in_app = channel == NotificationChannel.IN_APP
        db.add(
            Notification(
                user_id=website.owner_id,
                incident_id=incident.id,
                channel=channel,
                status=NotificationStatus.SENT if in_app else NotificationStatus.PENDING,
                deduplication_key=f"incident:{incident.id}:{transition}:{channel.value}",
                payload=payload,
                sent_at=now if in_app else None,
            )
        )
