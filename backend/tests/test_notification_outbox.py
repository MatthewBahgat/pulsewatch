from datetime import UTC, datetime

from sqlalchemy import select

from app.models import Incident, Notification, NotificationPreference, User, Website
from app.models.enums import (
    IncidentStatus,
    IncidentType,
    NotificationChannel,
    NotificationStatus,
    Severity,
)
from app.services.notifications.outbox import record_incident_transition


def test_transition_creates_only_enabled_delivery_channels(db):
    user = User(email="notify@example.test", password_hash="test-hash")
    website = Website(
        owner=user,
        name="Notify site",
        url="https://example.com/",
        normalized_host="example.com",
    )
    db.add(website)
    db.flush()
    incident = Incident(
        website_id=website.id,
        incident_type=IncidentType.DOWNTIME,
        severity=Severity.HIGH,
        status=IncidentStatus.OPEN,
        started_at=datetime.now(UTC),
        summary="Repeated uptime failures",
    )
    db.add(incident)
    db.add(
        NotificationPreference(
            user_id=user.id,
            channel=NotificationChannel.IN_APP,
            enabled=False,
        )
    )
    db.add(
        NotificationPreference(
            user_id=user.id,
            channel=NotificationChannel.EMAIL,
            enabled=True,
        )
    )
    db.flush()

    record_incident_transition(db, website, incident, "opened")
    notifications = db.scalars(
        select(Notification).where(Notification.incident_id == incident.id)
    ).all()

    assert len(notifications) == 1
    assert notifications[0].channel == NotificationChannel.EMAIL
    assert notifications[0].status == NotificationStatus.PENDING
    assert notifications[0].deduplication_key.endswith(":email")
