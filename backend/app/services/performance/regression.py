from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Incident, PerformanceMetric, PerformanceTest, Website
from app.models.enums import (
    IncidentStatus,
    IncidentType,
    Severity,
    TestStatus,
)
from app.services.notifications.outbox import record_incident_transition


@dataclass(frozen=True)
class RegressionSignal:
    baseline_score: float
    threshold_score: float
    recent_regressions: int
    latest_score: int


def detect_regression(
    baseline_scores: list[int], recent_scores: list[int], *, minimum_baseline: int = 5
) -> RegressionSignal | None:
    """Flag a drop only with five comparable baseline runs and 2 of the latest 3 regressions."""
    if len(baseline_scores) < minimum_baseline or len(recent_scores) < 3:
        return None
    baseline = float(median(baseline_scores))
    noise_band = max(10.0, baseline * 0.15)
    threshold = baseline - noise_band
    recent_regressions = sum(score < threshold for score in recent_scores[:3])
    if recent_regressions < 2:
        return None
    return RegressionSignal(
        baseline_score=baseline,
        threshold_score=threshold,
        recent_regressions=recent_regressions,
        latest_score=recent_scores[0],
    )


def update_regression_incident(db: Session, test: PerformanceTest, score: int) -> None:
    """Create or recover a website regression incident from same-profile, same-category runs."""
    if test.website_id is None or test.status != TestStatus.COMPLETED:
        return

    compatible = (
        PerformanceTest.website_id == test.website_id,
        PerformanceTest.device_profile == test.device_profile,
        PerformanceTest.categories == test.categories,
        PerformanceTest.lighthouse_version.is_not_distinct_from(test.lighthouse_version),
        PerformanceTest.status == TestStatus.COMPLETED,
        PerformanceMetric.performance_score.is_not(None),
    )
    baseline_scores = list(
        db.scalars(
            select(PerformanceMetric.performance_score)
            .join(PerformanceTest, PerformanceTest.id == PerformanceMetric.test_id)
            .where(*compatible, PerformanceTest.id != test.id)
            .order_by(PerformanceTest.completed_at.desc())
            .limit(5)
        ).all()
    )
    recent_scores = list(
        db.scalars(
            select(PerformanceMetric.performance_score)
            .join(PerformanceTest, PerformanceTest.id == PerformanceMetric.test_id)
            .where(*compatible)
            .order_by(PerformanceTest.completed_at.desc())
            .limit(3)
        ).all()
    )
    if not recent_scores or recent_scores[0] != score:
        recent_scores.insert(0, score)
        recent_scores = recent_scores[:3]
    signal = detect_regression(baseline_scores, recent_scores)
    website = db.get(Website, test.website_id)
    if website is None:
        return
    open_incident = db.scalar(
        select(Incident)
        .where(
            Incident.website_id == website.id,
            Incident.incident_type == IncidentType.PERFORMANCE_REGRESSION,
            Incident.status == IncidentStatus.OPEN,
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if signal is not None and open_incident is None:
        drop = signal.baseline_score - signal.latest_score
        incident = Incident(
            website_id=website.id,
            incident_type=IncidentType.PERFORMANCE_REGRESSION,
            severity=Severity.HIGH if drop >= 20 else Severity.MEDIUM,
            status=IncidentStatus.OPEN,
            started_at=now,
            summary=(
                f"{website.name} {test.device_profile.value} Lighthouse score regressed: "
                f"recent score {signal.latest_score} vs baseline {signal.baseline_score:.0f}."
            ),
        )
        db.add(incident)
        db.flush()
        record_incident_transition(
            db,
            website,
            incident,
            "opened",
            extra={"baseline_score": round(signal.baseline_score), "latest_score": score},
        )
    elif open_incident is not None and len(baseline_scores) >= 5 and len(recent_scores) >= 3:
        baseline = float(median(baseline_scores))
        threshold = baseline - max(10.0, baseline * 0.15)
        if all(recent >= threshold for recent in recent_scores[:3]):
            open_incident.status = IncidentStatus.RESOLVED
            open_incident.resolved_at = now
            record_incident_transition(
                db,
                website,
                open_incident,
                "resolved",
                extra={"baseline_score": round(baseline), "latest_score": score},
            )
