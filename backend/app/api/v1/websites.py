from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.security import CurrentUser
from app.db.session import get_db
from app.models import (
    Incident,
    MonitoringConfig,
    PerformanceMetric,
    PerformanceTest,
    UptimeCheck,
    User,
    Website,
    WebsiteState,
)
from app.models.enums import DeviceProfile
from app.schemas.website import (
    CheckQueued,
    IncidentRead,
    PerformanceHistoryRead,
    UptimeCheckRead,
    WebsiteCreate,
    WebsiteRead,
    WebsiteUpdate,
)
from app.services.performance.url_policy import UnsafeTarget, validate_target_url

router = APIRouter(prefix="/websites", tags=["websites"])


def _to_read(website: Website) -> WebsiteRead:
    config = website.config
    state = website.state
    return WebsiteRead(
        id=website.id,
        name=website.name,
        url=website.url,
        normalized_host=website.normalized_host,
        is_active=website.is_active,
        created_at=website.created_at,
        uptime_enabled=config.uptime_enabled,
        uptime_interval_seconds=config.uptime_interval_seconds,
        expected_status_codes=config.expected_status_codes,
        expected_content=config.expected_content,
        failure_threshold=config.failure_threshold,
        recovery_threshold=config.recovery_threshold,
        current_status=state.current_status.value,
        last_checked_at=state.last_checked_at,
        last_status_code=state.last_status_code,
        last_response_time_ms=state.last_response_time_ms,
        consecutive_failures=state.consecutive_failures,
        performance_enabled=config.performance_enabled,
        performance_interval_seconds=config.performance_interval_seconds,
        mobile_enabled=config.mobile_enabled,
        desktop_enabled=config.desktop_enabled,
        performance_categories=config.performance_categories,
    )


def _owned_website(db: Session, owner: User, website_id: UUID) -> Website:
    website = db.scalar(
        select(Website)
        .options(selectinload(Website.config), selectinload(Website.state))
        .where(
            Website.id == website_id,
            Website.owner_id == owner.id,
            Website.deleted_at.is_(None),
        )
    )
    if website is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Website not found")
    return website


@router.post("", response_model=WebsiteRead, status_code=status.HTTP_201_CREATED)
def create_website(
    payload: WebsiteCreate,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> WebsiteRead:
    try:
        target = validate_target_url(payload.url)
    except UnsafeTarget as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    website = Website(
        owner_id=owner.id,
        name=payload.name or target.host,
        url=target.url,
        normalized_host=target.host,
    )
    now = datetime.now(UTC)
    website.config = MonitoringConfig(
        uptime_enabled=True,
        uptime_interval_seconds=payload.uptime_interval_seconds,
        expected_status_codes=payload.expected_status_codes,
        expected_content=payload.expected_content,
        performance_enabled=payload.performance_enabled,
        performance_interval_seconds=payload.performance_interval_seconds,
        mobile_enabled=payload.mobile_enabled,
        desktop_enabled=payload.desktop_enabled,
        performance_categories=payload.performance_categories,
        next_uptime_run_at=now,
        next_performance_run_at=now if payload.performance_enabled else None,
    )
    website.state = WebsiteState()
    db.add(website)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This website is already in your workspace.",
        ) from exc
    db.refresh(website)
    return _to_read(website)


@router.get("", response_model=list[WebsiteRead])
def list_websites(
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> list[WebsiteRead]:
    websites = db.scalars(
        select(Website)
        .options(selectinload(Website.config), selectinload(Website.state))
        .where(Website.owner_id == owner.id, Website.deleted_at.is_(None))
        .order_by(Website.created_at.desc())
    )
    return [_to_read(website) for website in websites]


@router.patch("/{website_id}", response_model=WebsiteRead)
def update_website(
    website_id: UUID,
    payload: WebsiteUpdate,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> WebsiteRead:
    website = _owned_website(db, owner, website_id)
    changes = {
        field: value
        for field, value in payload.model_dump(exclude_unset=True).items()
        if value is not None
    }
    performance_enabled = changes.get("performance_enabled", website.config.performance_enabled)
    mobile_enabled = changes.get("mobile_enabled", website.config.mobile_enabled)
    desktop_enabled = changes.get("desktop_enabled", website.config.desktop_enabled)
    if performance_enabled and not (mobile_enabled or desktop_enabled):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Enable at least one device profile for performance audits",
        )
    now = datetime.now(UTC)

    config_fields = (
        "uptime_interval_seconds",
        "expected_status_codes",
        "expected_content",
        "failure_threshold",
        "recovery_threshold",
        "timeout_seconds",
        "performance_interval_seconds",
        "mobile_enabled",
        "desktop_enabled",
        "performance_categories",
    )
    for field in ("name", *config_fields):
        if field in changes:
            setattr(website if field == "name" else website.config, field, changes[field])

    if "is_active" in changes:
        website.is_active = changes["is_active"]
        website.config.uptime_enabled = changes["is_active"]
        website.config.paused_at = None if changes["is_active"] else now
        website.config.next_uptime_run_at = now if changes["is_active"] else None
        website.config.next_performance_run_at = (
            now if changes["is_active"] and website.config.performance_enabled else None
        )
    elif "uptime_interval_seconds" in changes and website.is_active:
        website.config.next_uptime_run_at = now

    if "performance_enabled" in changes:
        website.config.performance_enabled = changes["performance_enabled"]
        website.config.next_performance_run_at = (
            now if website.is_active and changes["performance_enabled"] else None
        )
    elif (
        website.is_active
        and website.config.performance_enabled
        and any(
            field in changes
            for field in (
                "performance_interval_seconds",
                "mobile_enabled",
                "desktop_enabled",
                "performance_categories",
            )
        )
    ):
        website.config.next_performance_run_at = now

    db.commit()
    db.refresh(website)
    return _to_read(website)


@router.delete("/{website_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_website(
    website_id: UUID,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> Response:
    website = _owned_website(db, owner, website_id)
    now = datetime.now(UTC)
    website.deleted_at = now
    website.is_active = False
    website.config.uptime_enabled = False
    website.config.paused_at = now
    website.config.next_uptime_run_at = None
    website.config.performance_enabled = False
    website.config.next_performance_run_at = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{website_id}/check",
    response_model=CheckQueued,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_check(
    website_id: UUID,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> CheckQueued:
    website = _owned_website(db, owner, website_id)
    if not website.is_active or not website.config.uptime_enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Resume this website before checking it",
        )

    from app.tasks.uptime import check_website_task

    task = check_website_task.apply_async(args=[str(website.id)], queue="uptime")
    return CheckQueued(task_id=task.id, status="pending")


@router.get("/{website_id}/history", response_model=list[UptimeCheckRead])
def website_history(
    website_id: UUID,
    owner: CurrentUser,
    limit: int = Query(default=100, ge=1, le=500),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[UptimeCheckRead]:
    _owned_website(db, owner, website_id)
    checks = db.scalars(
        select(UptimeCheck)
        .where(UptimeCheck.website_id == website_id)
        .order_by(UptimeCheck.checked_at.desc())
        .limit(limit)
    )
    return [UptimeCheckRead.model_validate(check) for check in checks]


@router.get("/{website_id}/incidents", response_model=list[IncidentRead])
def website_incidents(
    website_id: UUID,
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> list[IncidentRead]:
    _owned_website(db, owner, website_id)
    incidents = db.scalars(
        select(Incident)
        .where(Incident.website_id == website_id)
        .order_by(Incident.started_at.desc())
    )
    return [IncidentRead.model_validate(incident) for incident in incidents]


@router.get("/{website_id}/performance-history", response_model=list[PerformanceHistoryRead])
def website_performance_history(
    website_id: UUID,
    owner: CurrentUser,
    profile: DeviceProfile | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=100, ge=1, le=500),  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[PerformanceHistoryRead]:
    _owned_website(db, owner, website_id)
    query = (
        select(PerformanceTest, PerformanceMetric)
        .outerjoin(PerformanceMetric, PerformanceMetric.test_id == PerformanceTest.id)
        .where(PerformanceTest.website_id == website_id)
    )
    if profile is not None:
        query = query.where(PerformanceTest.device_profile == profile)
    rows = db.execute(query.order_by(PerformanceTest.created_at.desc()).limit(limit)).all()
    return [
        PerformanceHistoryRead(
            id=test.id,
            url=test.url,
            device_profile=test.device_profile.value,
            categories=test.categories,
            status=test.status.value,
            trigger=test.trigger.value,
            created_at=test.created_at,
            completed_at=test.completed_at,
            performance_score=metric.performance_score if metric else None,
            fcp_ms=metric.fcp_ms if metric else None,
            lcp_ms=metric.lcp_ms if metric else None,
            cls=metric.cls if metric else None,
            tbt_ms=metric.tbt_ms if metric else None,
            speed_index_ms=metric.speed_index_ms if metric else None,
            lighthouse_version=test.lighthouse_version,
        )
        for test, metric in rows
    ]
