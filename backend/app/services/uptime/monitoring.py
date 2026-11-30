from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Incident, MonitoringConfig, UptimeCheck, Website
from app.models.enums import (
    IncidentStatus,
    IncidentType,
    Severity,
    SiteStatus,
)
from app.services.notifications.outbox import record_incident_transition
from app.services.uptime.checker import UptimeResult, check_url


def persist_result(
    db: Session,
    website: Website,
    result: UptimeResult,
    *,
    scheduled_for: datetime | None = None,
) -> UptimeCheck:
    config = website.config
    state = website.state
    check = UptimeCheck(
        website_id=website.id,
        checked_at=result.checked_at,
        scheduled_for=scheduled_for,
        is_up=result.is_up,
        status_code=result.status_code,
        response_time_ms=result.response_time_ms,
        dns_time_ms=result.dns_time_ms,
        ttfb_ms=result.ttfb_ms,
        redirect_count=result.redirect_count,
        final_url=result.final_url,
        error_type=result.error_type,
        error_message=result.error_message,
    )
    db.add(check)

    state.last_checked_at = result.checked_at
    state.last_status_code = result.status_code
    state.last_response_time_ms = result.response_time_ms
    state.last_error_type = result.error_type

    if result.is_up:
        state.consecutive_successes += 1
        state.consecutive_failures = 0
        if state.current_status == SiteStatus.UNKNOWN:
            state.current_status = SiteStatus.UP
        elif (
            state.current_status == SiteStatus.DOWN
            and state.consecutive_successes >= config.recovery_threshold
        ):
            state.current_status = SiteStatus.UP
            incident = db.scalar(
                select(Incident).where(
                    Incident.website_id == website.id,
                    Incident.incident_type == IncidentType.DOWNTIME,
                    Incident.status == IncidentStatus.OPEN,
                )
            )
            if incident:
                incident.status = IncidentStatus.RESOLVED
                incident.resolved_at = result.checked_at
                record_incident_transition(db, website, incident, "resolved")
    else:
        state.consecutive_failures += 1
        state.consecutive_successes = 0
        if state.consecutive_failures >= config.failure_threshold:
            state.current_status = SiteStatus.DOWN
            incident = db.scalar(
                select(Incident).where(
                    Incident.website_id == website.id,
                    Incident.incident_type == IncidentType.DOWNTIME,
                    Incident.status == IncidentStatus.OPEN,
                )
            )
            if incident is None:
                incident = Incident(
                    website_id=website.id,
                    incident_type=IncidentType.DOWNTIME,
                    severity=Severity.HIGH,
                    status=IncidentStatus.OPEN,
                    started_at=result.checked_at,
                    summary=(
                        f"{website.name} failed {config.failure_threshold} "
                        "consecutive uptime checks."
                    ),
                    last_error_type=result.error_type,
                )
                db.add(incident)
                db.flush()
                record_incident_transition(db, website, incident, "opened")
            else:
                incident.last_error_type = result.error_type

    return check


async def run_website_check(
    db: Session, website_id: UUID, *, scheduled_for: datetime | None = None
) -> UptimeCheck | None:
    website = db.scalar(
        select(Website)
        .options(selectinload(Website.config), selectinload(Website.state))
        .where(Website.id == website_id, Website.deleted_at.is_(None))
        .with_for_update()
    )
    if website is None or not website.is_active or not website.config.uptime_enabled:
        return None
    if scheduled_for is not None:
        completed_slot = db.scalar(
            select(UptimeCheck).where(
                UptimeCheck.website_id == website_id,
                UptimeCheck.scheduled_for == scheduled_for,
            )
        )
        if completed_slot is not None:
            return None

    result = await check_url(
        website.url,
        expected_status_codes=website.config.expected_status_codes,
        expected_content=website.config.expected_content,
        timeout_seconds=website.config.timeout_seconds,
    )
    return persist_result(db, website, result, scheduled_for=scheduled_for)


def advance_schedule(config: MonitoringConfig, now: datetime) -> None:
    """Move a due schedule forward without dispatching a burst of missed intervals."""
    config.next_uptime_run_at = now + timedelta(seconds=config.uptime_interval_seconds)


def utc_now() -> datetime:
    return datetime.now(UTC)
