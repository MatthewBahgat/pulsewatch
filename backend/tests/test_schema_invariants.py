"""Database-level guarantees the later phases rely on (one open incident, dedup, cascades)."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models import (
    Incident,
    MonitoringConfig,
    Notification,
    UptimeCheck,
    User,
    Website,
    WebsiteState,
)
from app.models.enums import (
    IncidentStatus,
    IncidentType,
    NotificationChannel,
    Severity,
    SiteStatus,
)

pytestmark = pytest.mark.db

NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


def make_user(db, email="a@example.com") -> User:
    user = User(email=email, password_hash="x")
    db.add(user)
    db.flush()
    return user


def make_website(db, owner, url="https://example.com") -> Website:
    site = Website(owner_id=owner.id, name="Example", url=url, normalized_host="example.com")
    db.add(site)
    db.flush()
    return site


def make_incident(db, site, *, type_=IncidentType.DOWNTIME, status=IncidentStatus.OPEN) -> Incident:
    inc = Incident(
        website_id=site.id,
        incident_type=type_,
        severity=Severity.HIGH,
        status=status,
        started_at=NOW,
        summary="down",
    )
    db.add(inc)
    db.flush()
    return inc


def test_only_one_open_incident_per_website_and_type(db):
    site = make_website(db, make_user(db))
    make_incident(db, site)
    with pytest.raises(IntegrityError), db.begin_nested():
        make_incident(db, site)


def test_new_incident_allowed_after_previous_is_resolved(db):
    site = make_website(db, make_user(db))
    first = make_incident(db, site)
    first.status = IncidentStatus.RESOLVED
    first.resolved_at = NOW
    db.flush()
    make_incident(db, site)  # must not raise


def test_different_incident_types_can_be_open_together(db):
    site = make_website(db, make_user(db))
    make_incident(db, site, type_=IncidentType.DOWNTIME)
    make_incident(db, site, type_=IncidentType.PERFORMANCE_REGRESSION)


def test_notification_dedup_key_is_unique(db):
    user = make_user(db)
    inc = make_incident(db, make_website(db, user))
    key = f"incident:{inc.id}:opened:email"
    db.add(Notification(user_id=user.id, incident_id=inc.id, channel=NotificationChannel.EMAIL,
                        deduplication_key=key))  # fmt: skip
    db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(Notification(user_id=user.id, incident_id=inc.id,
                            channel=NotificationChannel.EMAIL, deduplication_key=key))  # fmt: skip
        db.flush()


def test_monitoring_config_defaults_match_requirements(db):
    site = make_website(db, make_user(db))
    cfg = MonitoringConfig(website_id=site.id)
    db.add(cfg)
    db.flush()
    db.refresh(cfg)
    assert cfg.uptime_interval_seconds == 300
    assert cfg.performance_interval_seconds == 21600
    assert cfg.expected_status_codes == [200]
    assert cfg.failure_threshold == 3
    assert cfg.performance_enabled is False


@pytest.mark.parametrize(
    "bad",
    [
        {"uptime_interval_seconds": 30},
        {"performance_interval_seconds": 600},
        {"failure_threshold": 0},
        {"recovery_threshold": 0},
        {"timeout_seconds": 0},
        {"timeout_seconds": 61},
    ],
)
def test_monitoring_config_rejects_out_of_range_values(db, bad):
    site = make_website(db, make_user(db))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(MonitoringConfig(website_id=site.id, **bad))
        db.flush()


def test_only_one_config_per_website(db):
    site = make_website(db, make_user(db))
    db.add(MonitoringConfig(website_id=site.id))
    db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(MonitoringConfig(website_id=site.id))
        db.flush()


def test_same_url_cannot_be_registered_twice_but_can_after_soft_delete(db):
    owner = make_user(db)
    first = make_website(db, owner)
    with pytest.raises(IntegrityError), db.begin_nested():
        make_website(db, owner)
    first.deleted_at = NOW
    db.flush()
    make_website(db, owner)  # allowed again


def test_same_url_allowed_for_different_owners(db):
    make_website(db, make_user(db, "a@example.com"))
    make_website(db, make_user(db, "b@example.com"))


def test_email_uniqueness_is_case_insensitive(db):
    make_user(db, "Matt@Example.com")
    with pytest.raises(IntegrityError), db.begin_nested():
        make_user(db, "matt@example.com")


def test_invalid_enum_value_is_rejected_by_check_constraint(db):
    site = make_website(db, make_user(db))
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text(
                "INSERT INTO incidents (id, website_id, incident_type, severity, status, "
                "started_at, summary) VALUES (:id, :w, 'downtime', 'high', 'bogus', now(), 's')"
            ),
            {"id": uuid.uuid4(), "w": site.id},
        )


def test_deleting_a_website_cascades_to_all_its_data(db):
    site = make_website(db, make_user(db))
    db.add_all(
        [
            MonitoringConfig(website_id=site.id),
            WebsiteState(website_id=site.id, current_status=SiteStatus.UP),
            UptimeCheck(website_id=site.id, checked_at=NOW, is_up=True, status_code=200),
        ]
    )
    make_incident(db, site)
    db.flush()
    site_id = site.id

    db.execute(text("DELETE FROM websites WHERE id = :id"), {"id": site_id})
    db.expire_all()

    for model in (MonitoringConfig, WebsiteState, UptimeCheck, Incident):
        assert db.scalars(select(model).where(model.website_id == site_id)).all() == []


def test_uptime_history_query_uses_the_history_index(db):
    """The (website_id, checked_at DESC) index must exist and be usable for history queries."""
    site = make_website(db, make_user(db))
    db.add_all(
        UptimeCheck(website_id=site.id, checked_at=NOW, is_up=True, status_code=200)
        for _ in range(3)
    )
    db.flush()
    db.execute(text("SET LOCAL enable_seqscan = off"))
    plan = db.execute(
        text(
            "EXPLAIN SELECT * FROM uptime_checks WHERE website_id = :w "
            "ORDER BY checked_at DESC LIMIT 10"
        ),
        {"w": site.id},
    ).scalars().all()  # fmt: skip
    assert any("ix_uptime_checks_website_checked" in line for line in plan)
