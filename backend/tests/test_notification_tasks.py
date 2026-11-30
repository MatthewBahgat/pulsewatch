from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Notification, User
from app.models.enums import NotificationChannel, NotificationStatus
from app.tasks.notifications import dispatch_pending_emails, send_email_notification


def _factory_for_test_session(db):
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    return session_factory


def test_dispatcher_leases_pending_email_rows(db, monkeypatch):
    user = User(email="delivery@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    notification = Notification(
        user_id=user.id,
        channel=NotificationChannel.EMAIL,
        status=NotificationStatus.PENDING,
        deduplication_key="email-dispatch-test",
        payload={"website_name": "Example", "transition": "opened"},
    )
    db.add(notification)
    db.flush()
    monkeypatch.setattr(
        "app.tasks.notifications.get_session_factory", lambda: _factory_for_test_session(db)
    )
    dispatched: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.tasks.notifications.send_email_notification.apply_async",
        lambda args, queue: dispatched.append((args[0], queue)),
    )

    assert dispatch_pending_emails() == 1
    db.refresh(notification)
    assert notification.locked_until is not None
    assert notification.locked_until > datetime.now(UTC)
    assert dispatched == [(str(notification.id), "notifications")]


def test_email_worker_sends_and_persists_success(db, monkeypatch):
    user = User(email="delivery@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    notification = Notification(
        user_id=user.id,
        channel=NotificationChannel.EMAIL,
        status=NotificationStatus.PENDING,
        deduplication_key="email-success-test",
        payload={
            "website_name": "Example",
            "transition": "opened",
            "incident_type": "performance_regression",
            "summary": "Recent score 60 versus baseline 90",
        },
        created_at=datetime.now(UTC),
    )
    db.add(notification)
    db.flush()
    monkeypatch.setattr(
        "app.tasks.notifications.get_session_factory", lambda: _factory_for_test_session(db)
    )
    monkeypatch.setenv("SMTP_HOST", "mailpit")
    monkeypatch.setenv("SMTP_PORT", "1025")
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("mailpit", 1025, 10)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr("app.tasks.notifications.smtplib.SMTP", FakeSMTP)

    send_email_notification(str(notification.id))

    db.refresh(notification)
    assert notification.status == NotificationStatus.SENT
    assert notification.sent_at is not None
    assert notification.attempt_count == 1
    assert len(sent) == 1
    assert sent[0]["To"] == user.email
    assert "performance regression" in sent[0]["Subject"]


def test_email_worker_records_retryable_failure_without_leaking_error(db, monkeypatch):
    user = User(email="retry@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    notification = Notification(
        user_id=user.id,
        channel=NotificationChannel.EMAIL,
        status=NotificationStatus.PENDING,
        deduplication_key="email-failure-test",
        payload={"website_name": "Example", "transition": "opened"},
        locked_until=datetime.now(UTC) + timedelta(seconds=30),
    )
    db.add(notification)
    db.flush()
    monkeypatch.setattr(
        "app.tasks.notifications.get_session_factory", lambda: _factory_for_test_session(db)
    )
    monkeypatch.setenv("SMTP_STARTTLS", "false")
    monkeypatch.delenv("SMTP_USERNAME", raising=False)
    monkeypatch.delenv("SMTP_PASSWORD", raising=False)

    class FailedSMTP:
        def __init__(self, *_args, **_kwargs):
            raise OSError("private SMTP endpoint details")

    monkeypatch.setattr("app.tasks.notifications.smtplib.SMTP", FailedSMTP)

    send_email_notification(str(notification.id))

    db.refresh(notification)
    assert notification.status == NotificationStatus.PENDING
    assert notification.attempt_count == 1
    assert notification.error_message == "OSError"
    assert "private SMTP" not in notification.error_message


def test_email_worker_authenticates_only_after_starttls(db, monkeypatch):
    user = User(email="tls@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    notification = Notification(
        user_id=user.id,
        channel=NotificationChannel.EMAIL,
        status=NotificationStatus.PENDING,
        deduplication_key="email-tls-test",
        payload={"website_name": "Example", "transition": "opened"},
    )
    db.add(notification)
    db.flush()
    monkeypatch.setattr(
        "app.tasks.notifications.get_session_factory", lambda: _factory_for_test_session(db)
    )
    monkeypatch.setenv("SMTP_STARTTLS", "true")
    monkeypatch.setenv("SMTP_USERNAME", "pulsewatch")
    monkeypatch.setenv("SMTP_PASSWORD", "test-password")
    events = []

    class SecureSMTP:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, context):
            assert context is not None
            events.append("starttls")

        def login(self, username, password):
            events.append(("login", username, password))

        def send_message(self, _message):
            events.append("send")

    monkeypatch.setattr("app.tasks.notifications.smtplib.SMTP", SecureSMTP)
    send_email_notification(str(notification.id))

    assert events == ["starttls", ("login", "pulsewatch", "test-password"), "send"]
