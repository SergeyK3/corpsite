"""Read-only operational orders journal transport."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class JournalRowOut(BaseModel):
    source: Literal["SYSTEM", "ARCHIVE"]
    record_id: int
    order_number: str | None
    order_date: date | None
    title: str | None
    status: str
    submitting_org_unit_id: int | None


class JournalListOut(BaseModel):
    items: list[JournalRowOut] = Field(default_factory=list)
    total: int
    limit: int
    offset: int
