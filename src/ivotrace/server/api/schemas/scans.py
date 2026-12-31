"""Bodies of the scans API."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ivotrace.server.api.schemas.common import ApiModel, Page
from ivotrace.server.db.models import ScanStatus

Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ScanCreate(ApiModel):
    """A scan to queue."""

    archive: Sha256 | None = Field(
        default=None,
        description="SHA-256 of the archive to scan; the source's latest archive when not set.",
    )


class ScanStats(BaseModel):
    """Figures of a successful scan."""

    files: int
    datasets: int
    transformations: int
    edges: int
    coverage: dict[str, int] = Field(description="Coverage entries by severity.")


class ScanOut(BaseModel):
    """A scan and how far it went."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    source_id: str
    status: ScanStatus
    revision: str | None = Field(description="What was analyzed: the archive's SHA-256.")
    options: dict[str, Any] = Field(description="Scan options, frozen when it was queued.")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    stats: ScanStats | None = Field(description="Set when the scan succeeded.")
    error_code: str | None = Field(description="Stable code of the failure, e.g. SCAN_TIMEOUT.")
    error: str | None = Field(description="Explanation of the failure.")
    log_truncated: bool = Field(description="Whether the log was cut at its size limit.")


class ScanPage(Page[ScanOut]):
    """One page of scans."""
