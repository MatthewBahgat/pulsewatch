"""Importing this package registers every model on Base.metadata (needed by Alembic)."""

from app.models.auth import RefreshSession
from app.models.incident import Incident
from app.models.notification import Notification, NotificationPreference
from app.models.performance import AuditIssue, PerformanceMetric, PerformanceTest
from app.models.uptime import UptimeCheck
from app.models.user import User
from app.models.website import MonitoringConfig, Website, WebsiteState

__all__ = [
    "AuditIssue",
    "Incident",
    "MonitoringConfig",
    "Notification",
    "NotificationPreference",
    "PerformanceMetric",
    "PerformanceTest",
    "RefreshSession",
    "UptimeCheck",
    "User",
    "Website",
    "WebsiteState",
]
