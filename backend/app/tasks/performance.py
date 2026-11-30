import os
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import structlog
from sqlalchemy import or_, select

from app.db.session import get_session_factory
from app.models import AuditIssue, MonitoringConfig, PerformanceMetric, PerformanceTest, Website
from app.models.enums import AuditSeverity, DeviceProfile, TestStatus, TestTrigger
from app.services.performance.parser import parse_lighthouse_report
from app.services.performance.regression import update_regression_incident
from app.services.performance.report_store import save_report
from app.services.uptime.monitoring import utc_now
from app.tasks.celery_app import celery_app

log = structlog.get_logger()
MAX_PERFORMANCE_ATTEMPTS = 3


def is_retryable_runner_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return True
    return isinstance(exc, httpx.HTTPStatusError) and (
        exc.response.status_code == 408
        or exc.response.status_code == 429
        or exc.response.status_code >= 500
    )


@celery_app.task(
    bind=True,
    name="app.tasks.performance.run_performance_test",
    max_retries=0,
    soft_time_limit=225,
    time_limit=240,
)
def run_performance_test(self, test_id: str) -> None:
    factory = get_session_factory()
    with factory() as db:
        test = db.scalar(
            select(PerformanceTest).where(PerformanceTest.id == UUID(test_id)).with_for_update()
        )
        if test is None or test.status in {TestStatus.COMPLETED, TestStatus.FAILED}:
            return
        if (
            test.status == TestStatus.RUNNING
            and test.locked_until
            and test.locked_until > datetime.now(UTC)
        ):
            return
        test.status = TestStatus.RUNNING
        test.started_at = datetime.now(UTC)
        test.attempt += 1
        test.locked_until = datetime.now(UTC) + timedelta(minutes=5)
        test.error_type = None
        test.error_message = None
        db.commit()
        url, profile, categories = test.url, test.device_profile.value, test.categories
    try:
        with httpx.Client(timeout=httpx.Timeout(210, connect=8), trust_env=False) as client:
            response = client.post(
                "http://performance-runner:8080/audit",
                json={
                    "url": url,
                    "profile": profile,
                    "categories": categories,
                },
                headers={"Authorization": f"Bearer {os.environ.get('RUNNER_TOKEN', '')}"},
            )
            response.raise_for_status()
            report = response.json()
        metrics = parse_lighthouse_report(report)
        key = save_report(test_id, report)
        with factory() as db:
            test = db.get(PerformanceTest, UUID(test_id))
            if test is None:
                return
            metric = PerformanceMetric(
                test_id=test.id,
                **{
                    k: v
                    for k, v in metrics.items()
                    if k
                    in {
                        "performance_score",
                        "accessibility_score",
                        "best_practices_score",
                        "seo_score",
                        "fcp_ms",
                        "lcp_ms",
                        "cls",
                        "tbt_ms",
                        "speed_index_ms",
                        "total_byte_weight",
                        "request_count",
                    }
                },
            )
            db.add(metric)
            test.lighthouse_version = str(metrics.get("lighthouse_version") or "")[:32] or None
            ua = str(metrics.get("chrome_version") or "")
            chrome = re.search(r"Chrome/([0-9.]+)", ua)
            test.chrome_version = chrome.group(1)[:64] if chrome else None
            test.report_object_key = key
            test.status = TestStatus.COMPLETED
            test.completed_at = datetime.now(UTC)
            test.locked_until = None
            for name, data in report.get("audits", {}).items():
                score = data.get("score")
                if (
                    data.get("details", {}).get("type") == "opportunity"
                    and isinstance(score, (int, float))
                    and score < 1
                ):
                    db.add(
                        AuditIssue(
                            test_id=test.id,
                            audit_id=name,
                            title=data.get("title", name),
                            description=data.get("description"),
                            score=score,
                            severity=AuditSeverity.HIGH if score < 0.5 else AuditSeverity.MEDIUM,
                            estimated_savings_ms=data.get("details", {}).get("overallSavingsMs"),
                            details_json={"displayValue": data.get("displayValue")},
                        )
                    )
            db.flush()
            if test.website_id is not None and metric.performance_score is not None:
                update_regression_incident(db, test, metric.performance_score)
            db.commit()
    except Exception as exc:
        with factory() as db:
            test = db.get(PerformanceTest, UUID(test_id))
            if test:
                retryable = (
                    is_retryable_runner_error(exc) and test.attempt < MAX_PERFORMANCE_ATTEMPTS
                )
                test.status = TestStatus.PENDING if retryable else TestStatus.FAILED
                test.error_type = type(exc).__name__[:64]
                test.error_message = (
                    "The browser audit is temporarily unavailable and will retry."
                    if retryable
                    else (
                        "The browser audit failed. Check that the target is publicly reachable "
                        "and try again."
                    )
                )
                test.completed_at = None if retryable else datetime.now(UTC)
                test.locked_until = None
                db.commit()
                log.warning(
                    "performance_audit_attempt_failed",
                    test_id=test_id,
                    attempt=test.attempt,
                    retryable=retryable,
                    error_type=type(exc).__name__,
                )


@celery_app.task(name="app.tasks.performance.dispatch_due_performance_audits")
def dispatch_due_performance_audits() -> int:
    """Create due profile-specific audit records and dispatch pending scheduled rows.

    A short database lease prevents concurrent Beat dispatchers from enqueueing the same row.
    Expired leases allow pending runs to be recovered if the dispatcher stops after committing.
    """
    factory = get_session_factory()
    now = utc_now()
    dispatch_ids: list[str] = []
    with factory() as db:
        due = db.scalars(
            select(MonitoringConfig)
            .join(Website, Website.id == MonitoringConfig.website_id)
            .where(
                MonitoringConfig.performance_enabled.is_(True),
                MonitoringConfig.next_performance_run_at <= now,
                Website.is_active.is_(True),
                Website.deleted_at.is_(None),
            )
            .order_by(MonitoringConfig.next_performance_run_at)
            .limit(50)
            .with_for_update(skip_locked=True)
        ).all()
        for config in due:
            website = config.website
            if config.mobile_enabled:
                profiles = [DeviceProfile.MOBILE]
            else:
                profiles = []
            if config.desktop_enabled:
                profiles.append(DeviceProfile.DESKTOP)
            for profile in profiles:
                test = PerformanceTest(
                    website_id=website.id,
                    requested_by_user_id=website.owner_id,
                    url=website.url,
                    normalized_host=website.normalized_host,
                    device_profile=profile,
                    categories=config.performance_categories,
                    trigger=TestTrigger.SCHEDULED,
                    status=TestStatus.PENDING,
                )
                db.add(test)
                db.flush()
                dispatch_ids.append(str(test.id))
            config.next_performance_run_at = now + timedelta(
                seconds=config.performance_interval_seconds
            )

        # Recover dead workers after their execution lease expires. Transient runner failures also
        # return to pending and are capped by the same attempt limit.
        stale_running = db.scalars(
            select(PerformanceTest)
            .where(
                PerformanceTest.status == TestStatus.RUNNING,
                or_(PerformanceTest.locked_until.is_(None), PerformanceTest.locked_until <= now),
            )
            .order_by(PerformanceTest.locked_until)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for test in stale_running:
            if test.attempt >= MAX_PERFORMANCE_ATTEMPTS:
                test.status = TestStatus.FAILED
                test.error_type = "worker_lost"
                test.error_message = (
                    "The audit worker stopped repeatedly before completing this run."
                )
                test.completed_at = now
                test.locked_until = None
            else:
                test.status = TestStatus.PENDING
                test.error_type = "worker_lost"
                test.error_message = "The audit worker stopped; the run will be retried."
                test.completed_at = None
                test.locked_until = None

        # Reclaim pending runs whose queue publish or worker start was interrupted. The short
        # lease prevents overlapping Beat invocations from enqueueing the same record.
        pending = db.scalars(
            select(PerformanceTest)
            .where(
                PerformanceTest.status == TestStatus.PENDING,
                or_(PerformanceTest.locked_until.is_(None), PerformanceTest.locked_until <= now),
            )
            .order_by(PerformanceTest.created_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for test in pending:
            test.locked_until = now + timedelta(seconds=60)
            if str(test.id) not in dispatch_ids:
                dispatch_ids.append(str(test.id))
        db.commit()

    for test_id in dispatch_ids:
        run_performance_test.apply_async(args=[test_id], queue="performance")
    if dispatch_ids:
        log.info("performance_audits_dispatched", count=len(dispatch_ids))
    return len(dispatch_ids)
