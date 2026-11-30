from enum import StrEnum


class DeviceProfile(StrEnum):
    MOBILE = "mobile"
    DESKTOP = "desktop"


class TestStatus(StrEnum):
    __test__ = False  # not a pytest class

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class TestTrigger(StrEnum):
    __test__ = False  # not a pytest class

    ON_DEMAND = "on_demand"
    SCHEDULED = "scheduled"


class SiteStatus(StrEnum):
    UNKNOWN = "unknown"
    UP = "up"
    DOWN = "down"


class IncidentType(StrEnum):
    DOWNTIME = "downtime"
    PERFORMANCE_REGRESSION = "performance_regression"


class IncidentStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AuditSeverity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class NotificationChannel(StrEnum):
    IN_APP = "in_app"
    EMAIL = "email"


class NotificationStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"
