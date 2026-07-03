"""Pydantic (v2) request/response schemas.

Field names match the API contract exactly; datetimes serialize as ISO 8601.
"""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Case-insensitive: uppercase schemes are valid per RFC 3986, and the
# frontend's scheme detection is case-insensitive too — the layers must agree.
_URL_RE = re.compile(r"^https?://", re.IGNORECASE)


class MonitorCreate(BaseModel):
    url: str
    name: str | None = None
    # None means "use the server default" (settings.default_check_interval_seconds).
    interval_seconds: int | None = Field(default=None, ge=10, le=3600)

    @field_validator("url")
    @classmethod
    def url_must_have_scheme(cls, value: str) -> str:
        # The frontend auto-prefixes "https://" for convenience, but the API
        # itself refuses schemeless URLs so bad data can never be stored.
        value = value.strip()
        if not _URL_RE.match(value):
            raise ValueError("url must start with http:// or https://")
        return value


class CheckBrief(BaseModel):
    """Compact check summary embedded in the monitor list (drives the tick-bar)."""

    model_config = ConfigDict(from_attributes=True)

    ok: bool
    status_code: int | None
    response_time_ms: float | None
    checked_at: datetime


class MonitorStatus(BaseModel):
    """A monitor plus a summary of its recent checks."""

    id: int
    url: str
    name: str | None
    interval_seconds: int
    created_at: datetime
    status: str  # "up" | "down" | "pending"
    last_status_code: int | None
    last_response_time_ms: float | None
    last_checked_at: datetime | None
    last_error: str | None
    # Percentage of ok checks in the trailing 24h, one decimal (e.g. 99.6);
    # None when the window holds no checks (fresh monitor).
    uptime_24h: float | None = None
    # Up to the 20 most recent checks, oldest -> newest.
    recent_checks: list[CheckBrief] = Field(default_factory=list)


class CheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    monitor_id: int
    status_code: int | None
    response_time_ms: float | None
    ok: bool
    error: str | None
    checked_at: datetime
