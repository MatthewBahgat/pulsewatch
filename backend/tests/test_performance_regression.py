from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import (
    Incident,
    Notification,
    PerformanceMetric,
    PerformanceTest,
    User,
    Website,
)
from app.models.enums import (
    DeviceProfile,
    IncidentStatus,
    IncidentType,
    NotificationChannel,
    TestStatus,
    TestTrigger,
)
from app.services.performance.regression import detect_regression, update_regression_incident


def test_detect_regression_requires_multi_run_baseline_and_two_of_three():
    assert detect_regression([90, 91, 89, 90], [60, 62, 65]) is None
    assert detect_regression([90, 91, 89, 90, 90], [60, 80, 62]) is not None
    assert detect_regression([90, 91, 89, 90, 90], [60, 80, 85]) is None


def test_completed_run_opens_one_regression_incident_and_in_app_alert(db):
    user = User(email="regression@example.test", password_hash="test-hash")
    website = Website(
        owner=user,
        name="Regression site",
        url="https://example.com/",
        normalized_host="example.com",
    )
    db.add(website)
    db.flush()
    now = datetime.now(UTC)
    prior_scores = [90, 90, 90, 70, 70]
    for index, score in enumerate(prior_scores):
        run = PerformanceTest(
            website_id=website.id,
            requested_by_user_id=user.id,
            url=website.url,
            normalized_host=website.normalized_host,
            device_profile=DeviceProfile.MOBILE,
            categories=["performance"],
            trigger=TestTrigger.SCHEDULED,
            status=TestStatus.COMPLETED,
            created_at=now - timedelta(hours=6 * (len(prior_scores) - index + 1)),
            completed_at=now - timedelta(hours=6 * (len(prior_scores) - index + 1)),
        )
        db.add(run)
        db.flush()
        db.add(PerformanceMetric(test_id=run.id, performance_score=score))

    current = PerformanceTest(
        website_id=website.id,
        requested_by_user_id=user.id,
        url=website.url,
        normalized_host=website.normalized_host,
        device_profile=DeviceProfile.MOBILE,
        categories=["performance"],
        trigger=TestTrigger.SCHEDULED,
        status=TestStatus.COMPLETED,
        created_at=now,
        completed_at=now,
    )
    db.add(current)
    db.flush()
    db.add(PerformanceMetric(test_id=current.id, performance_score=65))
    db.flush()

    update_regression_incident(db, current, 65)

    incident = db.scalar(
        select(Incident).where(
            Incident.website_id == website.id,
            Incident.incident_type == IncidentType.PERFORMANCE_REGRESSION,
        )
    )
    alert = db.scalar(
        select(Notification).where(
            Notification.incident_id == incident.id,
            Notification.channel == NotificationChannel.IN_APP,
        )
    )
    assert incident is not None
    assert incident.status == IncidentStatus.OPEN
    assert "mobile Lighthouse score regressed" in incident.summary
    assert alert is not None
    assert alert.payload["incident_type"] == "performance_regression"

    update_regression_incident(db, current, 65)
    incidents = db.scalars(
        select(Incident).where(
            Incident.website_id == website.id,
            Incident.incident_type == IncidentType.PERFORMANCE_REGRESSION,
            Incident.status == IncidentStatus.OPEN,
        )
    ).all()
    assert len(incidents) == 1
