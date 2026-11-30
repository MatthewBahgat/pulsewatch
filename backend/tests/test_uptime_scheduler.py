from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import MonitoringConfig, User, Website
from app.tasks.uptime import dispatch_due_checks


def make_session_factory(db):
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    return session_factory


def test_due_check_publishes_a_stable_schedule_slot_once(db, monkeypatch):
    user = User(email="uptime-scheduler@example.test", password_hash="test-hash")
    website = Website(
        owner=user,
        name="Scheduled uptime site",
        url="https://example.com/",
        normalized_host="example.com",
        config=MonitoringConfig(
            uptime_enabled=True,
            uptime_interval_seconds=300,
            next_uptime_run_at=datetime.now(UTC) - timedelta(seconds=300),
        ),
    )
    db.add(website)
    db.flush()
    due_slot = website.config.next_uptime_run_at
    monkeypatch.setattr("app.tasks.uptime.get_session_factory", lambda: make_session_factory(db))
    published: list[tuple[list[str], str]] = []
    monkeypatch.setattr(
        "app.tasks.uptime.check_website_task.apply_async",
        lambda args, queue: published.append((args, queue)),
    )

    assert dispatch_due_checks() == 1
    assert dispatch_due_checks() == 0
    assert published == [([str(website.id), due_slot.isoformat()], "uptime")]


def test_broker_failure_rolls_back_schedule_advance_for_retry(db, monkeypatch):
    user = User(email="uptime-broker-recovery@example.test", password_hash="test-hash")
    website = Website(
        owner=user,
        name="Broker recovery site",
        url="https://example.com/",
        normalized_host="example.com",
        config=MonitoringConfig(
            uptime_enabled=True,
            uptime_interval_seconds=300,
            next_uptime_run_at=datetime.now(UTC) - timedelta(seconds=300),
        ),
    )
    db.add(website)
    db.flush()
    due_slot = website.config.next_uptime_run_at
    monkeypatch.setattr("app.tasks.uptime.get_session_factory", lambda: make_session_factory(db))
    calls = 0
    published: list[list[str]] = []

    def publish(args, queue):
        nonlocal calls
        calls += 1
        assert queue == "uptime"
        if calls == 1:
            raise ConnectionError("broker unavailable")
        published.append(args)

    monkeypatch.setattr("app.tasks.uptime.check_website_task.apply_async", publish)

    try:
        dispatch_due_checks()
        raise AssertionError("first broker publish should fail")
    except ConnectionError:
        pass
    db.refresh(website.config)
    assert website.config.next_uptime_run_at == due_slot

    assert dispatch_due_checks() == 1
    assert published == [[str(website.id), due_slot.isoformat()]]
