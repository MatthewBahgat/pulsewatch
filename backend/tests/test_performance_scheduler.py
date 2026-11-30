from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MonitoringConfig, PerformanceTest, User, Website
from app.models.enums import DeviceProfile, TestStatus, TestTrigger
from app.tasks.celery_app import celery_app
from app.tasks.performance import (
    dispatch_due_performance_audits,
    is_retryable_runner_error,
    run_performance_test,
)


def test_performance_task_retries_only_transient_runner_errors_and_visibility_covers_task():
    request = httpx.Request("GET", "https://example.com")
    server_error = httpx.HTTPStatusError(
        "503", request=request, response=httpx.Response(503, request=request)
    )
    not_found = httpx.HTTPStatusError(
        "404", request=request, response=httpx.Response(404, request=request)
    )
    assert is_retryable_runner_error(httpx.ConnectTimeout("timeout"))
    assert is_retryable_runner_error(server_error)
    assert not is_retryable_runner_error(not_found)
    assert (
        celery_app.conf.broker_transport_options["visibility_timeout"]
        > run_performance_test.time_limit
    )
    assert run_performance_test.soft_time_limit < run_performance_test.time_limit
    assert run_performance_test.soft_time_limit >= 225


def test_due_schedule_creates_profile_specific_jobs_and_dispatches(db, monkeypatch):
    user = User(email="scheduled@example.test", password_hash="test-hash")
    website = Website(
        owner=user,
        name="Scheduled site",
        url="https://example.com/",
        normalized_host="example.com",
        config=MonitoringConfig(
            uptime_enabled=True,
            uptime_interval_seconds=300,
            performance_enabled=True,
            performance_interval_seconds=21600,
            mobile_enabled=True,
            desktop_enabled=True,
            performance_categories=["performance", "seo"],
            next_performance_run_at=datetime.now(UTC) - timedelta(seconds=1),
        ),
    )
    db.add(website)
    db.flush()

    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    dispatched: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "app.tasks.performance.run_performance_test.apply_async",
        lambda args, queue: dispatched.append((args[0], queue)),
    )

    assert dispatch_due_performance_audits() == 2

    tests = db.scalars(
        select(PerformanceTest).where(
            PerformanceTest.website_id == website.id,
            PerformanceTest.trigger == TestTrigger.SCHEDULED,
        )
    ).all()
    assert {test.device_profile.value for test in tests} == {"mobile", "desktop"}
    assert all(test.requested_by_user_id == user.id for test in tests)
    assert all(test.categories == ["performance", "seo"] for test in tests)
    assert len(dispatched) == 2
    assert all(queue == "performance" for _, queue in dispatched)
    assert dispatch_due_performance_audits() == 0
    db.refresh(website.config)
    assert website.config.next_performance_run_at > datetime.now(UTC)


def test_non_due_or_paused_schedules_do_not_dispatch(db, monkeypatch):
    user = User(email="paused@example.test", password_hash="test-hash")
    website = Website(
        owner=user,
        name="Paused site",
        url="https://example.com/",
        normalized_host="example.com",
        is_active=False,
        config=MonitoringConfig(
            uptime_enabled=False,
            uptime_interval_seconds=300,
            performance_enabled=True,
            next_performance_run_at=datetime.now(UTC) - timedelta(minutes=1),
        ),
    )
    db.add(website)
    db.flush()
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    dispatched: list[str] = []
    monkeypatch.setattr(
        "app.tasks.performance.run_performance_test.apply_async",
        lambda args, queue: dispatched.append(args[0]),
    )

    assert dispatch_due_performance_audits() == 0
    assert dispatched == []


def test_orphaned_on_demand_pending_job_is_reclaimed_once(db, monkeypatch):
    user = User(email="orphaned-pending@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    test = PerformanceTest(
        requested_by_user_id=user.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.ON_DEMAND,
        status=TestStatus.PENDING,
    )
    db.add(test)
    db.flush()
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    dispatched: list[str] = []
    monkeypatch.setattr(
        "app.tasks.performance.run_performance_test.apply_async",
        lambda args, queue: dispatched.append(args[0]),
    )

    assert dispatch_due_performance_audits() == 1
    assert dispatch_due_performance_audits() == 0
    db.refresh(test)
    assert dispatched == [str(test.id)]
    assert test.locked_until is not None


def test_expired_dispatch_lease_recovers_after_queue_publish_failure(db, monkeypatch):
    user = User(email="queue-recovery@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    test = PerformanceTest(
        requested_by_user_id=user.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.ON_DEMAND,
        status=TestStatus.PENDING,
    )
    db.add(test)
    db.flush()
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    base_time = datetime.now(UTC)
    now_values = iter([base_time, base_time + timedelta(seconds=61)])
    monkeypatch.setattr("app.tasks.performance.utc_now", lambda: next(now_values))
    dispatch_calls = 0
    dispatched: list[str] = []

    def publish(args, queue):
        nonlocal dispatch_calls
        dispatch_calls += 1
        if dispatch_calls == 1:
            raise ConnectionError("temporary broker failure")
        assert queue == "performance"
        dispatched.append(args[0])

    monkeypatch.setattr("app.tasks.performance.run_performance_test.apply_async", publish)
    with pytest.raises(ConnectionError):
        dispatch_due_performance_audits()

    db.refresh(test)
    assert test.status == TestStatus.PENDING
    assert test.locked_until == base_time + timedelta(seconds=60)
    assert dispatch_due_performance_audits() == 1
    assert dispatched == [str(test.id)]


def test_expired_running_job_returns_to_queue_with_worker_lost_marker(db, monkeypatch):
    user = User(email="lost-worker@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    test = PerformanceTest(
        requested_by_user_id=user.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.ON_DEMAND,
        status=TestStatus.RUNNING,
        attempt=1,
        locked_until=datetime.now(UTC) - timedelta(seconds=1),
    )
    db.add(test)
    db.flush()
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    dispatched: list[str] = []
    monkeypatch.setattr(
        "app.tasks.performance.run_performance_test.apply_async",
        lambda args, queue: dispatched.append(args[0]),
    )

    assert dispatch_due_performance_audits() == 1
    db.refresh(test)
    assert test.status.value == "pending"
    assert test.error_type == "worker_lost"
    assert test.locked_until is not None
    assert dispatched == [str(test.id)]


def test_repeated_worker_loss_fails_after_attempt_limit(db, monkeypatch):
    user = User(email="exhausted-worker@example.test", password_hash="test-hash")
    db.add(user)
    db.flush()
    test = PerformanceTest(
        requested_by_user_id=user.id,
        url="https://example.com/",
        normalized_host="example.com",
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.ON_DEMAND,
        status=TestStatus.RUNNING,
        attempt=3,
        locked_until=datetime.now(UTC) - timedelta(seconds=1),
    )
    db.add(test)
    db.flush()
    connection = db.connection()

    def session_factory():
        return Session(
            bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

    monkeypatch.setattr("app.tasks.performance.get_session_factory", lambda: session_factory)
    monkeypatch.setattr(
        "app.tasks.performance.run_performance_test.apply_async",
        lambda **_kwargs: pytest.fail("exhausted job must not be dispatched"),
    )

    assert dispatch_due_performance_audits() == 0
    db.refresh(test)
    assert test.status.value == "failed"
    assert test.error_type == "worker_lost"
    assert test.completed_at is not None
