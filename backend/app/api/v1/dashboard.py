from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.security import CurrentUser
from app.db.session import get_db
from app.models import Incident, UptimeCheck, Website

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview")
def dashboard_overview(
    owner: CurrentUser,
    db: Session = Depends(get_db),  # noqa: B008
) -> dict:
    since = datetime.now(UTC) - timedelta(days=30)
    website_count = db.scalar(
        select(func.count(Website.id)).where(
            Website.owner_id == owner.id,
            Website.deleted_at.is_(None),
            Website.is_active.is_(True),
        )
    )
    open_incident_count = db.scalar(
        select(func.count(Incident.id))
        .join(Website, Website.id == Incident.website_id)
        .where(
            Website.owner_id == owner.id,
            Website.deleted_at.is_(None),
            Incident.status == "open",
        )
    )
    check_stats = db.execute(
        select(
            func.count(UptimeCheck.id),
            func.coalesce(func.sum(case((UptimeCheck.is_up.is_(True), 1), else_=0)), 0),
            func.avg(UptimeCheck.response_time_ms),
            func.max(UptimeCheck.checked_at),
        )
        .join(Website, Website.id == UptimeCheck.website_id)
        .where(
            Website.owner_id == owner.id,
            Website.deleted_at.is_(None),
            UptimeCheck.checked_at >= since,
        )
    ).one()
    total_checks, successful_checks, average_response, last_updated_at = check_stats
    uptime_percentage = round((successful_checks / total_checks) * 100, 2) if total_checks else None
    return {
        "website_count": website_count or 0,
        "open_incident_count": open_incident_count or 0,
        "uptime_30d_percentage": uptime_percentage,
        "average_response_time_ms": (
            round(average_response) if average_response is not None else None
        ),
        "last_updated_at": last_updated_at,
    }


@router.get("/history")
def dashboard_history(
    owner: CurrentUser,
    days: int = 30,  # noqa: B008
    db: Session = Depends(get_db),  # noqa: B008
) -> list[dict]:
    days = min(max(days, 1), 90)
    since = datetime.now(UTC) - timedelta(days=days)
    day = func.date_trunc("day", UptimeCheck.checked_at, "UTC").label("day")
    rows = db.execute(
        select(
            day,
            func.count(UptimeCheck.id).label("checks"),
            func.coalesce(func.sum(case((UptimeCheck.is_up.is_(True), 1), else_=0)), 0).label(
                "successes"
            ),
            func.avg(UptimeCheck.response_time_ms).label("average_response_time_ms"),
        )
        .join(Website, Website.id == UptimeCheck.website_id)
        .where(
            Website.owner_id == owner.id,
            Website.deleted_at.is_(None),
            UptimeCheck.checked_at >= since,
        )
        .group_by(day)
        .order_by(day)
    ).all()
    return [
        {
            "date": row.day.astimezone(UTC).date().isoformat(),
            "check_count": row.checks,
            "uptime_percentage": round((row.successes / row.checks) * 100, 2),
            "average_response_time_ms": (
                round(row.average_response_time_ms)
                if row.average_response_time_ms is not None
                else None
            ),
        }
        for row in rows
    ]
