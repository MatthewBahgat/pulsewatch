from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import get_current_user
from app.db.session import get_db
from app.main import create_app
from app.models import Notification, NotificationPreference, User
from app.models.enums import NotificationChannel, NotificationStatus


def make_client(db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: Settings()
    user = User(email="preferences@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app), user


def test_preferences_default_and_update_are_account_scoped(db):
    client, owner = make_client(db)
    response = client.get("/api/v1/me/notification-preferences")
    assert response.status_code == 200
    assert response.json() == {"in_app_enabled": True, "email_enabled": False}

    updated = client.put(
        "/api/v1/me/notification-preferences",
        json={"in_app_enabled": False, "email_enabled": True},
    )
    assert updated.status_code == 200
    assert updated.json() == {"in_app_enabled": False, "email_enabled": True}
    assert db.query(NotificationPreference).filter_by(user_id=owner.id).count() == 2


def test_alert_feed_contains_only_in_app_notifications(db):
    client, owner = make_client(db)
    db.add(
        Notification(
            user_id=owner.id,
            channel=NotificationChannel.EMAIL,
            status=NotificationStatus.PENDING,
            deduplication_key="email-only-event",
        )
    )
    db.flush()
    assert client.get("/api/v1/alerts").json() == []
