from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class WebsiteCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2048)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    uptime_interval_seconds: int = Field(default=300, ge=60, le=86_400)
    expected_status_codes: list[int] = Field(
        default_factory=lambda: [200], min_length=1, max_length=20
    )
    expected_content: str | None = Field(default=None, max_length=2000)
    performance_enabled: bool = False
    performance_interval_seconds: int = Field(default=21_600, ge=3600, le=604_800)
    mobile_enabled: bool = True
    desktop_enabled: bool = True
    performance_categories: list[str] = Field(default_factory=lambda: ["performance"], min_length=1)

    @field_validator("performance_categories")
    @classmethod
    def validate_performance_categories(cls, value: list[str]) -> list[str]:
        allowed = {"performance", "accessibility", "best-practices", "seo"}
        if not value or any(category not in allowed for category in value):
            raise ValueError("Select one or more valid Lighthouse categories")
        return sorted(set(value))

    @model_validator(mode="after")
    def require_profile_when_enabled(self):
        if self.performance_enabled and not (self.mobile_enabled or self.desktop_enabled):
            raise ValueError("Enable at least one device profile for performance audits")
        return self

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("expected_status_codes")
    @classmethod
    def validate_status_codes(cls, value: list[int]) -> list[int]:
        if any(code < 100 or code > 599 for code in value):
            raise ValueError("Expected status codes must be between 100 and 599")
        return sorted(set(value))


class WebsiteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    url: str
    normalized_host: str
    is_active: bool
    created_at: datetime
    uptime_enabled: bool
    uptime_interval_seconds: int
    expected_status_codes: list[int]
    expected_content: str | None
    failure_threshold: int
    recovery_threshold: int
    current_status: str
    last_checked_at: datetime | None
    last_status_code: int | None
    last_response_time_ms: int | None
    consecutive_failures: int
    performance_enabled: bool
    performance_interval_seconds: int
    mobile_enabled: bool
    desktop_enabled: bool
    performance_categories: list[str]


class WebsiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None
    uptime_interval_seconds: int | None = Field(default=None, ge=60, le=86_400)
    expected_status_codes: list[int] | None = Field(default=None, min_length=1, max_length=20)
    expected_content: str | None = Field(default=None, max_length=2000)
    failure_threshold: int | None = Field(default=None, ge=1, le=10)
    recovery_threshold: int | None = Field(default=None, ge=1, le=10)
    timeout_seconds: int | None = Field(default=None, ge=1, le=60)
    performance_enabled: bool | None = None
    performance_interval_seconds: int | None = Field(default=None, ge=3600, le=604800)
    mobile_enabled: bool | None = None
    desktop_enabled: bool | None = None
    performance_categories: list[str] | None = Field(default=None, min_length=1)

    @field_validator("name")
    @classmethod
    def clean_update_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Name cannot be blank")
        return cleaned

    @field_validator("expected_status_codes")
    @classmethod
    def validate_update_status_codes(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return value
        if any(code < 100 or code > 599 for code in value):
            raise ValueError("Expected status codes must be between 100 and 599")
        return sorted(set(value))

    @field_validator("performance_categories")
    @classmethod
    def validate_update_performance_categories(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return value
        allowed = {"performance", "accessibility", "best-practices", "seo"}
        if not value or any(category not in allowed for category in value):
            raise ValueError("Select one or more valid Lighthouse categories")
        return sorted(set(value))

    @model_validator(mode="after")
    def require_profile_when_enabled(self):
        if (
            self.performance_enabled is True
            and self.mobile_enabled is False
            and self.desktop_enabled is False
        ):
            raise ValueError("Enable at least one device profile for performance audits")
        return self


class UptimeCheckRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    checked_at: datetime
    is_up: bool
    status_code: int | None
    response_time_ms: int | None
    dns_time_ms: int | None
    tcp_time_ms: int | None
    tls_time_ms: int | None
    ttfb_ms: int | None
    redirect_count: int
    final_url: str | None
    error_type: str | None
    error_message: str | None


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    website_id: UUID
    incident_type: str
    severity: str
    status: str
    started_at: datetime
    resolved_at: datetime | None
    summary: str
    last_error_type: str | None


class PerformanceHistoryRead(BaseModel):
    id: UUID
    url: str
    device_profile: str
    categories: list[str]
    status: str
    trigger: str
    created_at: datetime
    completed_at: datetime | None
    performance_score: int | None
    fcp_ms: float | None
    lcp_ms: float | None
    cls: float | None
    tbt_ms: float | None
    speed_index_ms: float | None
    lighthouse_version: str | None


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    incident_id: UUID | None
    channel: str
    payload: dict | None
    created_at: datetime
    read_at: datetime | None


class AlertUpdate(BaseModel):
    is_read: bool


class CheckQueued(BaseModel):
    task_id: str
    status: str
