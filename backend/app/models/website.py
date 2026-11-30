import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models._common import JSONType, TimestampMixin, UUIDPrimaryKeyMixin, enum_type
from app.models.enums import SiteStatus


class Website(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "websites"
    __table_args__ = (
        Index("ix_websites_owner_id", "owner_id"),
        Index("ix_websites_normalized_host", "normalized_host"),
        # A user cannot register the same URL twice (soft-deleted rows don't count).
        Index(
            "uq_websites_owner_url_active",
            "owner_id",
            "url",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_host: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    # Soft delete: a purge job removes history and report artifacts, then the row.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    owner: Mapped["User"] = relationship(back_populates="websites")  # noqa: F821
    config: Mapped["MonitoringConfig"] = relationship(
        back_populates="website", uselist=False, cascade="all, delete-orphan", passive_deletes=True
    )
    state: Mapped["WebsiteState"] = relationship(
        back_populates="website", uselist=False, cascade="all, delete-orphan", passive_deletes=True
    )


class MonitoringConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "monitoring_configs"
    __table_args__ = (
        CheckConstraint("uptime_interval_seconds >= 60", name="uptime_interval_min"),
        CheckConstraint("performance_interval_seconds >= 3600", name="performance_interval_min"),
        CheckConstraint("failure_threshold >= 1", name="failure_threshold_min"),
        CheckConstraint("recovery_threshold >= 1", name="recovery_threshold_min"),
        CheckConstraint("timeout_seconds BETWEEN 1 AND 60", name="timeout_range"),
        # Partial indexes keep the scheduler's "what is due?" query small.
        Index(
            "ix_monitoring_configs_next_uptime_run_at",
            "next_uptime_run_at",
            postgresql_where=text("uptime_enabled"),
        ),
        Index(
            "ix_monitoring_configs_next_performance_run_at",
            "next_performance_run_at",
            postgresql_where=text("performance_enabled"),
        ),
    )

    website_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("websites.id", ondelete="CASCADE"), nullable=False, unique=True
    )

    uptime_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    uptime_interval_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("300")
    )
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("10"))
    expected_status_codes: Mapped[list[int]] = mapped_column(
        JSONType, nullable=False, default=lambda: [200]
    )
    expected_content: Mapped[str | None] = mapped_column(Text)
    failure_threshold: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("3")
    )
    recovery_threshold: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("2")
    )

    performance_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    performance_interval_seconds: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("21600")
    )
    mobile_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    desktop_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    performance_categories: Mapped[list[str]] = mapped_column(
        JSONType, nullable=False, default=lambda: ["performance"]
    )

    next_uptime_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_performance_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    website: Mapped[Website] = relationship(back_populates="config")


class WebsiteState(Base):
    """Current derived state, so dashboards don't scan history tables."""

    __tablename__ = "website_states"

    website_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("websites.id", ondelete="CASCADE"), primary_key=True
    )
    current_status: Mapped[SiteStatus] = mapped_column(
        enum_type(SiteStatus, "site_status"), nullable=False, default=SiteStatus.UNKNOWN
    )
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    consecutive_successes: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status_code: Mapped[int | None] = mapped_column(Integer)
    last_response_time_ms: Mapped[int | None] = mapped_column(Integer)
    last_error_type: Mapped[str | None] = mapped_column(String(64))

    website: Mapped[Website] = relationship(back_populates="state")


__all__ = ["Website", "MonitoringConfig", "WebsiteState"]
