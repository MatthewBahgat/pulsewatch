import asyncio
from datetime import datetime
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_session_factory
from app.models import MonitoringConfig, Website
from app.services.uptime.monitoring import advance_schedule, run_website_check, utc_now
from app.tasks.celery_app import celery_app

log = structlog.get_logger()


@celery_app.task(
    bind=True,
    name="app.tasks.uptime.check_website_task",
    max_retries=3,
    default_retry_delay=5,
)
def check_website_task(
    self, website_id: str, scheduled_for: str | None = None
) -> dict[str, str] | None:
    session = get_session_factory()()
    try:
        scheduled_at = datetime.fromisoformat(scheduled_for) if scheduled_for else None
        check = asyncio.run(
            run_website_check(session, UUID(website_id), scheduled_for=scheduled_at)
        )
        if check is None:
            session.rollback()
            return None
        session.commit()
        log.info(
            "uptime_check_saved",
            website_id=website_id,
            check_id=check.id,
            is_up=check.is_up,
            status_code=check.status_code,
        )
        return {"website_id": website_id, "check_id": str(check.id)}
    except SQLAlchemyError as exc:
        session.rollback()
        raise self.retry(exc=exc) from exc
    finally:
        session.close()


@celery_app.task(name="app.tasks.uptime.dispatch_due_checks")
def dispatch_due_checks() -> int:
    session = get_session_factory()()
    due_ids: list[tuple[str, str]] = []
    try:
        now = utc_now()
        due = session.scalars(
            select(MonitoringConfig)
            .join(Website, Website.id == MonitoringConfig.website_id)
            .where(
                MonitoringConfig.uptime_enabled.is_(True),
                MonitoringConfig.next_uptime_run_at <= now,
                Website.is_active.is_(True),
                Website.deleted_at.is_(None),
            )
            .order_by(MonitoringConfig.next_uptime_run_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for config in due:
            scheduled_for = config.next_uptime_run_at
            if scheduled_for is None:
                continue
            advance_schedule(config, now)
            due_ids.append((str(config.website_id), scheduled_for.isoformat()))
        # Publish while the schedule rows are still locked. A broker error rolls the schedule
        # advance back, so the same slot is retried on the next Beat tick. Duplicate messages are
        # harmless because the check row is keyed by website + scheduled_for.
        for website_id, scheduled_for in due_ids:
            check_website_task.apply_async(args=[website_id, scheduled_for], queue="uptime")
        session.commit()
    except Exception:
        session.rollback()
        log.exception("uptime_dispatch_failed")
        raise
    finally:
        session.close()

    if due_ids:
        log.info("uptime_checks_dispatched", count=len(due_ids))
    return len(due_ids)
