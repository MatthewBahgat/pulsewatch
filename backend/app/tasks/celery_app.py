from celery import Celery
from kombu import Queue

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery("pulsewatch", broker=settings.redis_url)
celery_app.conf.update(
    task_queues=(
        Queue("uptime"),
        Queue("performance"),
        Queue("analysis"),
        Queue("notifications"),
    ),
    task_default_queue="uptime",
    task_routes={
        "app.tasks.uptime.check_website_task": {"queue": "uptime"},
        "app.tasks.uptime.dispatch_due_checks": {"queue": "uptime"},
        "app.tasks.performance.run_performance_test": {"queue": "performance"},
        "app.tasks.notifications.send_email_notification": {"queue": "notifications"},
    },
    beat_schedule={
        "dispatch-due-uptime-checks": {
            "task": "app.tasks.uptime.dispatch_due_checks",
            "schedule": 15.0,
        },
        "dispatch-due-performance-audits": {
            "task": "app.tasks.performance.dispatch_due_performance_audits",
            "schedule": 30.0,
        },
        "dispatch-pending-emails": {
            "task": "app.tasks.notifications.dispatch_pending_emails",
            "schedule": 15.0,
        },
    },
    imports=("app.tasks.uptime", "app.tasks.performance", "app.tasks.notifications"),
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=45,
    task_soft_time_limit=35,
    # Must exceed the four-minute Lighthouse task limit to prevent Redis redelivery mid-run.
    broker_transport_options={"visibility_timeout": 600},
    worker_prefetch_multiplier=1,
    timezone="UTC",
    enable_utc=True,
)
