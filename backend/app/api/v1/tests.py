from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.db.session import get_db
from app.models import PerformanceMetric, PerformanceTest, User
from app.models.enums import DeviceProfile, TestStatus, TestTrigger
from app.services.performance.url_policy import UnsafeTarget, validate_target_url

router = APIRouter(prefix="/tests", tags=["performance tests"])
CATEGORIES = {"performance", "accessibility", "best-practices", "seo"}


class TestCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    device_profile: DeviceProfile = DeviceProfile.MOBILE
    categories: list[str] = Field(default_factory=lambda: ["performance"], min_length=1)


def _read(test: PerformanceTest, metric: PerformanceMetric | None = None) -> dict:
    return {
        "id": str(test.id),
        "url": test.url,
        "device_profile": test.device_profile.value,
        "categories": test.categories,
        "status": test.status.value,
        "created_at": test.created_at,
        "started_at": test.started_at,
        "completed_at": test.completed_at,
        "error_type": test.error_type,
        "error_message": test.error_message,
        "metrics": {
            key: getattr(metric, key)
            for key in (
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
            )
        }
        if metric
        else None,
    }


def _owned_test(db: Session, owner: User, test_id: UUID) -> PerformanceTest:
    test = db.scalar(
        select(PerformanceTest).where(
            PerformanceTest.id == test_id, PerformanceTest.requested_by_user_id == owner.id
        )
    )
    if test is None:
        raise HTTPException(404, "Test not found")
    return test


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_test(
    payload: TestCreate,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
):
    db.scalar(select(User).where(User.id == owner.id).with_for_update())
    invalid = set(payload.categories) - CATEGORIES
    if invalid:
        raise HTTPException(422, f"Unsupported Lighthouse categories: {', '.join(sorted(invalid))}")
    try:
        target = validate_target_url(payload.url)
    except UnsafeTarget as exc:
        raise HTTPException(422, str(exc)) from exc
    running = (
        db.scalar(
            select(func.count())
            .select_from(PerformanceTest)
            .where(
                PerformanceTest.requested_by_user_id == owner.id,
                PerformanceTest.status.in_([TestStatus.PENDING, TestStatus.RUNNING]),
            )
        )
        or 0
    )
    recent = (
        db.scalar(
            select(func.count())
            .select_from(PerformanceTest)
            .where(
                PerformanceTest.requested_by_user_id == owner.id,
                PerformanceTest.created_at >= datetime.now(UTC) - timedelta(hours=1),
            )
        )
        or 0
    )
    if running >= 2 or recent >= 10:
        raise HTTPException(429, "Test limit reached. Wait for a running test or try again later.")
    test = PerformanceTest(
        requested_by_user_id=owner.id,
        url=target.url,
        normalized_host=target.host,
        device_profile=payload.device_profile,
        categories=payload.categories,
        trigger=TestTrigger.ON_DEMAND,
        status=TestStatus.PENDING,
        locked_until=datetime.now(UTC) + timedelta(seconds=60),
    )
    db.add(test)
    db.commit()
    db.refresh(test)
    from app.tasks.performance import run_performance_test

    try:
        run_performance_test.apply_async(args=[str(test.id)], queue="performance")
    except Exception as exc:
        test.status = TestStatus.FAILED
        test.error_type = "queue_unavailable"
        test.error_message = "The test queue is unavailable. Please try again shortly."
        test.completed_at = datetime.now(UTC)
        test.locked_until = None
        db.commit()
        raise HTTPException(503, "The test queue is unavailable") from exc
    return {
        "id": str(test.id),
        "status": test.status.value,
        "status_url": f"/api/v1/tests/{test.id}",
    }


@router.get("")
def list_tests(
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
):
    rows = db.execute(
        select(PerformanceTest, PerformanceMetric)
        .outerjoin(PerformanceMetric, PerformanceMetric.test_id == PerformanceTest.id)
        .where(PerformanceTest.requested_by_user_id == owner.id)
        .order_by(PerformanceTest.created_at.desc())
        .limit(50)
    ).all()
    return [_read(test, metric) for test, metric in rows]


@router.get("/{test_id}")
def get_test(
    test_id: UUID,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
):
    test = _owned_test(db, owner, test_id)
    metric = db.scalar(select(PerformanceMetric).where(PerformanceMetric.test_id == test.id))
    return _read(test, metric)


@router.get("/{test_id}/report")
def get_report(
    test_id: UUID,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
):
    test = _owned_test(db, owner, test_id)
    if test.status != TestStatus.COMPLETED or not test.report_object_key:
        raise HTTPException(409, "The report is not ready")
    from app.services.performance.report_store import read_report

    try:
        return read_report(test.report_object_key)
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "Report artifact unavailable") from exc
