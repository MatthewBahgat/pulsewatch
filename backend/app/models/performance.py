import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSONType, UUIDPrimaryKeyMixin, enum_type
from app.models.enums import AuditSeverity, DeviceProfile, TestStatus, TestTrigger


class PerformanceTest(UUIDPrimaryKeyMixin, Base):
    """A single Lighthouse run (on-demand or scheduled). PostgreSQL is the job-state source."""

    __tablename__ = "performance_tests"
    __table_args__ = (
        # Baselines: last N completed runs of one website + profile.
        Index(
            "ix_performance_tests_baseline",
            "website_id",
            "device_profile",
            text("completed_at DESC"),
        ),
        # Stale-job recovery: find running/pending rows whose lease expired.
        Index("ix_performance_tests_status_locked", "status", "locked_until"),
        # Per-user quotas and listing.
        Index("ix_performance_tests_user_created", "requested_by_user_id", text("created_at DESC")),
    )

    website_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("websites.id", ondelete="CASCADE")
    )
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE")
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_host: Mapped[str] = mapped_column(String(255), nullable=False)
    device_profile: Mapped[DeviceProfile] = mapped_column(
        enum_type(DeviceProfile, "device_profile"), nullable=False
    )
    categories: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    trigger: Mapped[TestTrigger] = mapped_column(
        enum_type(TestTrigger, "test_trigger"), nullable=False
    )
    status: Mapped[TestStatus] = mapped_column(
        enum_type(TestStatus, "test_status"), nullable=False, default=TestStatus.PENDING
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    error_type: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)

    report_object_key: Mapped[str | None] = mapped_column(String(512))
    lighthouse_version: Mapped[str | None] = mapped_column(String(32))
    chrome_version: Mapped[str | None] = mapped_column(String(64))
    config_json: Mapped[dict | None] = mapped_column(JSONType)


class PerformanceMetric(UUIDPrimaryKeyMixin, Base):
    """Normalized lab metrics. Full reports live in object storage, not here."""

    __tablename__ = "performance_metrics"

    test_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("performance_tests.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    # Category scores are 0-100 and null when that category was not requested.
    performance_score: Mapped[int | None] = mapped_column(Integer)
    accessibility_score: Mapped[int | None] = mapped_column(Integer)
    best_practices_score: Mapped[int | None] = mapped_column(Integer)
    seo_score: Mapped[int | None] = mapped_column(Integer)
    fcp_ms: Mapped[float | None] = mapped_column(Float)
    lcp_ms: Mapped[float | None] = mapped_column(Float)
    cls: Mapped[float | None] = mapped_column(Float)
    tbt_ms: Mapped[float | None] = mapped_column(Float)
    speed_index_ms: Mapped[float | None] = mapped_column(Float)
    total_byte_weight: Mapped[int | None] = mapped_column(BigInteger)
    request_count: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AuditIssue(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_issues"
    __table_args__ = (Index("ix_audit_issues_test_id", "test_id"),)

    test_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("performance_tests.id", ondelete="CASCADE"), nullable=False
    )
    audit_id: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    severity: Mapped[AuditSeverity] = mapped_column(
        enum_type(AuditSeverity, "audit_severity"), nullable=False
    )
    estimated_savings_ms: Mapped[float | None] = mapped_column(Float)
    details_json: Mapped[dict | None] = mapped_column(JSONType)
