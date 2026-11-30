import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UptimeCheck(Base):
    """One HTTP availability check. High volume: raw rows are retained for a limited window."""

    __tablename__ = "uptime_checks"
    __table_args__ = (
        Index("ix_uptime_checks_website_checked", "website_id", sql_text("checked_at DESC")),
        Index(
            "uq_uptime_checks_website_scheduled",
            "website_id",
            "scheduled_for",
            unique=True,
            postgresql_where=sql_text("scheduled_for IS NOT NULL"),
        ),
    )

    # BigInteger identity: ~105k rows per site per year at 5-minute intervals.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    website_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("websites.id", ondelete="CASCADE"), nullable=False
    )
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_up: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer)
    response_time_ms: Mapped[int | None] = mapped_column(Integer)
    dns_time_ms: Mapped[int | None] = mapped_column(Integer)
    tcp_time_ms: Mapped[int | None] = mapped_column(Integer)
    tls_time_ms: Mapped[int | None] = mapped_column(Integer)
    ttfb_ms: Mapped[int | None] = mapped_column(Integer)
    redirect_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=sql_text("0")
    )
    final_url: Mapped[str | None] = mapped_column(Text)
    error_type: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
