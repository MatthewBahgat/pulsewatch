import asyncio
import socket
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.models import (
    Incident,
    MonitoringConfig,
    Notification,
    UptimeCheck,
    User,
    Website,
    WebsiteState,
)
from app.models.enums import IncidentStatus, SiteStatus
from app.services.uptime.checker import (
    BlockedDestinationError,
    PublicOnlyResolver,
    UptimeResult,
    check_url,
)
from app.services.uptime.monitoring import persist_result


def site_factory(db, *, failure_threshold=3, recovery_threshold=2):
    owner = User(email="uptime-test@pulsewatch.invalid", password_hash="unusable$test")
    website = Website(
        owner=owner,
        name="Test site",
        url="https://example.com/",
        normalized_host="example.com",
        config=MonitoringConfig(
            uptime_enabled=True,
            uptime_interval_seconds=300,
            expected_status_codes=[200],
            failure_threshold=failure_threshold,
            recovery_threshold=recovery_threshold,
            timeout_seconds=10,
        ),
        state=WebsiteState(),
    )
    db.add(website)
    db.flush()
    return website


def result(is_up: bool, *, status_code=200, error_type=None):
    return UptimeResult(
        checked_at=datetime.now(UTC),
        is_up=is_up,
        status_code=status_code,
        response_time_ms=120,
        dns_time_ms=5,
        ttfb_ms=80,
        redirect_count=0,
        final_url="https://example.com/",
        error_type=error_type,
        error_message=None if is_up else "The connection could not be established.",
    )


def test_incident_opens_only_after_failure_threshold_and_resolves_after_recovery(db):
    website = site_factory(db)

    persist_result(db, website, result(False, status_code=None, error_type="timeout"))
    db.flush()
    assert website.state.current_status == SiteStatus.UNKNOWN
    assert db.scalar(select(func.count()).select_from(Incident)) == 0

    persist_result(db, website, result(False, status_code=503, error_type="unexpected_status"))
    persist_result(db, website, result(False, status_code=503, error_type="unexpected_status"))
    db.flush()
    incident = db.scalar(select(Incident))
    assert website.state.current_status == SiteStatus.DOWN
    assert incident is not None and incident.status == IncidentStatus.OPEN
    assert db.scalar(select(func.count()).select_from(Notification)) == 1

    persist_result(db, website, result(True))
    db.flush()
    assert incident.status == IncidentStatus.OPEN
    persist_result(db, website, result(True))
    db.flush()
    assert website.state.current_status == SiteStatus.UP
    assert incident.status == IncidentStatus.RESOLVED
    assert db.scalar(select(func.count()).select_from(Notification)) == 2


def test_same_scheduled_uptime_slot_is_not_recorded_twice(db, monkeypatch):
    from app.services.uptime import monitoring

    website = site_factory(db)
    scheduled_for = datetime.now(UTC).replace(microsecond=0)
    persist_result(db, website, result(True), scheduled_for=scheduled_for)
    db.flush()

    async def unexpected_check(*_args, **_kwargs):
        pytest.fail("duplicate scheduled slot should be returned before making an HTTP request")

    monkeypatch.setattr(monitoring, "check_url", unexpected_check)
    duplicate = asyncio.run(
        monitoring.run_website_check(db, website.id, scheduled_for=scheduled_for)
    )
    assert duplicate is None
    assert db.scalar(select(func.count()).select_from(UptimeCheck)) == 1


def test_private_dns_answer_is_rejected_at_connection_resolution(monkeypatch):
    class FakeLoop:
        async def getaddrinfo(self, host, port, *, family, type):
            return [(socket.AF_INET, type, socket.IPPROTO_TCP, "", ("127.0.0.1", port))]

    monkeypatch.setattr(asyncio, "get_running_loop", lambda: FakeLoop())
    with pytest.raises(BlockedDestinationError):
        asyncio.run(PublicOnlyResolver().resolve("rebound.example", 443))


def test_literal_loopback_is_rejected_before_any_request():
    outcome = asyncio.run(
        check_url("http://127.0.0.1/", expected_status_codes=[200], timeout_seconds=1)
    )
    assert outcome.is_up is False
    assert outcome.error_type == "policy_error"
    assert outcome.status_code is None
