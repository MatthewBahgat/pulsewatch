import os
import smtplib
import ssl
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from uuid import UUID

import structlog
from sqlalchemy import or_, select

from app.db.session import get_session_factory
from app.models import Notification, User
from app.models.enums import NotificationChannel, NotificationStatus
from app.services.uptime.monitoring import utc_now
from app.tasks.celery_app import celery_app

log = structlog.get_logger()
MAX_EMAIL_ATTEMPTS = 4


@celery_app.task(name="app.tasks.notifications.dispatch_pending_emails")
def dispatch_pending_emails() -> int:
    """Lease pending email rows before publishing, so simultaneous dispatchers do not duplicate."""
    factory = get_session_factory()
    now = utc_now()
    notification_ids: list[str] = []
    with factory() as db:
        pending = db.scalars(
            select(Notification)
            .where(
                Notification.channel == NotificationChannel.EMAIL,
                Notification.status == NotificationStatus.PENDING,
                Notification.attempt_count < MAX_EMAIL_ATTEMPTS,
                or_(Notification.locked_until.is_(None), Notification.locked_until <= now),
            )
            .order_by(Notification.created_at)
            .limit(100)
            .with_for_update(skip_locked=True)
        ).all()
        for notification in pending:
            notification.locked_until = now + timedelta(seconds=60)
            notification_ids.append(str(notification.id))
        db.commit()

    for notification_id in notification_ids:
        send_email_notification.apply_async(args=[notification_id], queue="notifications")
    if notification_ids:
        log.info("notification_emails_dispatched", count=len(notification_ids))
    return len(notification_ids)


@celery_app.task(name="app.tasks.notifications.send_email_notification", time_limit=30)
def send_email_notification(notification_id: str) -> None:
    factory = get_session_factory()
    with factory() as db:
        notification = db.scalar(
            select(Notification).where(Notification.id == UUID(notification_id)).with_for_update()
        )
        if (
            notification is None
            or notification.status != NotificationStatus.PENDING
            or notification.channel != NotificationChannel.EMAIL
        ):
            return
        user = db.get(User, notification.user_id)
        if user is None:
            notification.status = NotificationStatus.FAILED
            notification.error_message = "Notification recipient no longer exists"
            notification.locked_until = None
            db.commit()
            return

        payload = notification.payload or {}
        transition = payload.get("transition", "updated")
        incident_type = payload.get("incident_type")
        incident_label = (
            "performance regression"
            if incident_type == "performance_regression"
            else "uptime incident"
        )
        subject = (
            f"PulseWatch: {payload.get('website_name', 'Website')} {incident_label} {transition}"
        )
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = os.getenv("SMTP_FROM", "pulsewatch@localhost")
        message["To"] = user.email
        message.set_content(
            "PulseWatch monitoring alert\n\n"
            f"Website: {payload.get('website_name', 'Website')}\n"
            f"Event: {incident_label} {transition}\n"
            f"Details: {payload.get('summary', 'A monitoring incident changed state.')}\n"
            f"Occurred: {notification.created_at.isoformat()}\n"
        )
        try:
            username = os.getenv("SMTP_USERNAME", "").strip()
            password = os.getenv("SMTP_PASSWORD", "")
            use_starttls = os.getenv("SMTP_STARTTLS", "false").lower() in {"1", "true", "yes"}
            if bool(username) != bool(password):
                raise ValueError("SMTP username and password must be configured together")
            if username and not use_starttls:
                raise ValueError("SMTP_STARTTLS is required when SMTP authentication is enabled")
            with smtplib.SMTP(
                os.getenv("SMTP_HOST", "mailpit"),
                int(os.getenv("SMTP_PORT", "1025")),
                timeout=10,
            ) as smtp:
                if use_starttls:
                    smtp.starttls(context=ssl.create_default_context())
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            notification.attempt_count += 1
            notification.error_message = type(exc).__name__[:200]
            notification.locked_until = None
            if notification.attempt_count >= MAX_EMAIL_ATTEMPTS:
                notification.status = NotificationStatus.FAILED
            db.commit()
            log.warning(
                "notification_email_failed",
                notification_id=notification_id,
                attempt=notification.attempt_count,
                error_type=type(exc).__name__,
            )
            return

        notification.status = NotificationStatus.SENT
        notification.sent_at = datetime.now(UTC)
        notification.locked_until = None
        notification.error_message = None
        notification.attempt_count += 1
        db.commit()
        log.info("notification_email_sent", notification_id=notification_id)
