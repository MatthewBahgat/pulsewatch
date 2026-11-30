import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import TimestampMixin, UUIDPrimaryKeyMixin, enum_type
from app.models.enums import IncidentStatus, IncidentType, Severity


class Incident(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        # Core invariant: repeated failures can never open a second incident of the same type.
        Index(
            "uq_incidents_one_open_per_type",
            "website_id",
            "incident_type",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index("ix_incidents_website_started", "website_id", text("started_at DESC")),
    )

    website_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("websites.id", ondelete="CASCADE"), nullable=False
    )
    incident_type: Mapped[IncidentType] = mapped_column(
        enum_type(IncidentType, "incident_type"), nullable=False
    )
    severity: Mapped[Severity] = mapped_column(enum_type(Severity, "severity"), nullable=False)
    status: Mapped[IncidentStatus] = mapped_column(
        enum_type(IncidentStatus, "incident_status"), nullable=False, default=IncidentStatus.OPEN
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    last_error_type: Mapped[str | None] = mapped_column(String(64))
