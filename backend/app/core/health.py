from collections.abc import Callable

import redis
import structlog
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine
from app.tasks.celery_app import celery_app

log = structlog.get_logger()

# A readiness check returns True when its dependency is usable. It must never raise.
ReadinessCheck = Callable[[], bool]


def check_database() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        log.warning("readiness_check_failed", dependency="database", exc_info=True)
        return False


def check_redis() -> bool:
    try:
        client = redis.Redis.from_url(
            get_settings().redis_url, socket_connect_timeout=1, socket_timeout=1
        )
        try:
            return bool(client.ping())
        finally:
            client.close()
    except Exception:
        log.warning("readiness_check_failed", dependency="redis", exc_info=True)
        return False


def _check_queue_worker(queue_name: str, dependency: str) -> bool:
    try:
        workers = celery_app.control.inspect(timeout=1.0).active_queues() or {}
        return any(
            queue.get("name") == queue_name for queues in workers.values() for queue in queues
        )
    except Exception:
        log.warning("readiness_check_failed", dependency=dependency, exc_info=True)
        return False


def check_uptime_worker() -> bool:
    return _check_queue_worker("uptime", "uptime_worker")


def check_performance_worker() -> bool:
    return _check_queue_worker("performance", "performance_worker")


def check_notification_worker() -> bool:
    return _check_queue_worker("notifications", "notification_worker")


def get_readiness_checks() -> dict[str, ReadinessCheck]:
    """FastAPI dependency; tests override it to simulate dependency failures."""
    return {
        "database": check_database,
        "redis": check_redis,
        "uptime_worker": check_uptime_worker,
        "performance_worker": check_performance_worker,
        "notification_worker": check_notification_worker,
    }
