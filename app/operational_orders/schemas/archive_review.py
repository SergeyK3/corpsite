"""Read-only transport schemas for archive-import staging review."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


ArchiveInitialReviewState = Literal[
    "REQUISITES_PRECONFIRMED",
    "NEEDS_REQUISITES",
    "NEEDS_DOCUMENT_TYPE",
    "POSSIBLE_NON_ORDER",
]
ArchiveReviewOutcome = Literal[
    "CONFIRMED",
    "NEEDS_CLARIFICATION",
    "DRAFT_ORDER",
    "ORDER_ANNEX",
    "SUPPORTING_DOCUMENT",
    "DUPLICATE",
    "NOT_AN_ORDER",
]
ArchiveReviewOutcomeFilter = Literal[
    "WORK_QUEUE",
    "UNREVIEWED",
    "CONFIRMED",
    "NEEDS_CLARIFICATION",
    "DRAFT_ORDER",
    "ORDER_ANNEX",
    "SUPPORTING_DOCUMENT",
    "DUPLICATE",
    "NOT_AN_ORDER",
]


class ArchiveReviewBatchOut(BaseModel):
    batch_id: int
    batch_fingerprint: str
    source_manifest_name: str
    imported_at: datetime
    actor_user_id: int


class ArchiveReviewInitialQualityOut(BaseModel):
    total: int
    preconfirmed: int
    incomplete: int
    state_counts: dict[str, int] = Field(default_factory=dict)


class ArchiveReviewWorkQueueOut(BaseModel):
    pending_review: int
    needs_clarification: int
    completed_review: int
    outcome_counts: dict[str, int] = Field(default_factory=dict)


class ArchiveReviewStatsOut(BaseModel):
    initial_quality: ArchiveReviewInitialQualityOut
    work_queue: ArchiveReviewWorkQueueOut
    archive_section_count: int
    extension_counts: dict[str, int] = Field(default_factory=dict)
    duplicate_sha_excel_rows: list[int] = Field(default_factory=list)
    repeated_298_excel_rows: list[int] = Field(default_factory=list)


class ArchiveReviewRowOut(BaseModel):
    row_id: int
    excel_row: int
    source_file_id: int | None = None
    source_excel_order_id: int | None = None
    archive_section: str
    file_name: str
    source_status: str
    initial_review_state: ArchiveInitialReviewState
    order_number: str | None
    order_date: date | None
    clarified_order_number: str | None = None
    clarified_order_date: date | None = None
    subject: str
    source_subject: str
    relative_path: str
    duplicate_sha: bool
    repeated_298: bool
    official_document_id: int | None
    review_outcome: ArchiveReviewOutcome | None = None
    reviewer_display_name: str | None = None
    reviewed_at: datetime | None = None
    version: int


class ArchiveReviewDetailOut(ArchiveReviewRowOut):
    source_document_type: str
    confirmed_document_type: str | None
    confirmed_order_number: str | None
    confirmed_order_date: date | None
    confirmed_subject: str | None
    clarified_subject: str | None
    review_comment: str | None
    return_history: list["ArchiveReviewReturnOut"] = Field(default_factory=list)
    unit_links: list["ArchiveUnitLinkOut"] = Field(default_factory=list)
    acknowledgements: list["ArchiveAcknowledgementOut"] = Field(default_factory=list)
    controls: list["ArchiveControlOut"] = Field(default_factory=list)
    controllers: list["ArchiveControllerOut"] = Field(default_factory=list)
    attachments: list["ArchiveAttachmentOut"] = Field(default_factory=list)
    comments: list["ArchiveReviewCommentOut"] = Field(default_factory=list)


class ArchiveUnitLinkOut(BaseModel):
    id: int
    archive_code: str
    archive_name: str
    unit_id: int | None
    system_code: str | None
    system_name: str | None
    origin: str
    comment: str | None
    removed_at: datetime | None = None


class ArchiveAcknowledgementOut(BaseModel):
    source_record_id: int
    person_name: str | None
    position_name: str | None
    role_name: str | None
    fact_text: str | None
    acknowledged_on: date | None
    source_text: str | None
    archive_code: str | None
    needs_review: str | None
    note: str | None


class ArchiveControlOut(BaseModel):
    source_record_id: int
    controller_position: str | None
    controller_name: str | None
    periodicity_text: str | None
    periodicity_code: str | None = None
    periodicity_label: str | None = None
    next_due_on: date | None
    reporting_form: str | None
    last_checked_on: date | None
    last_result: str | None
    note: str | None


class ArchiveControllerOut(BaseModel):
    id: int
    controller_key: str
    employee_id: int
    person_name: str
    position_name: str
    acting_for_position: str | None
    periodicity_code: str | None
    periodicity_label: str | None


class ArchiveAttachmentOut(BaseModel):
    id: int
    original_filename: str
    content_type: str
    size_bytes: int
    created_at: datetime


class ArchiveReviewCommentOut(BaseModel):
    id: int
    review_version: int
    comment_text: str
    author_user_id: int
    author_name: str
    author_position: str | None
    created_at: datetime


class ArchiveReviewReturnOut(BaseModel):
    id: int
    previous_version: int
    previous_review_outcome: ArchiveReviewOutcome
    previous_confirmed_document_type: str | None
    previous_confirmed_order_number: str | None
    previous_confirmed_order_date: date | None
    previous_confirmed_subject: str | None
    previous_review_comment: str | None
    previous_reviewer_user_id: int | None
    previous_reviewer_display_name: str | None
    previous_reviewed_at: datetime | None
    returned_by_user_id: int
    returned_by_display_name: str
    returned_at: datetime
    reason: str


class ArchiveReviewReturnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def normalize_reason(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        if not normalized:
            raise ValueError("Return reason is required.")
        return normalized


class ArchiveReviewUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    review_outcome: ArchiveReviewOutcome
    confirmed_document_type: str | None = Field(default=None, max_length=200)
    confirmed_order_number: str | None = Field(default=None, max_length=100)
    confirmed_order_date: date | None = None
    clarified_order_number: str | None = Field(default=None, max_length=100)
    clarified_order_date: date | None = None
    confirmed_subject: str | None = Field(default=None, max_length=1000)
    clarified_subject: str | None = Field(default=None, max_length=1000)
    review_comment: str | None = Field(default=None, max_length=2000)

    @field_validator("confirmed_order_date", "clarified_order_date")
    @classmethod
    def validate_confirmed_order_date(cls, value: date | None) -> date | None:
        if value is not None and not 1900 <= value.year <= 2100:
            raise ValueError("Confirmed order date must be between 1900 and 2100.")
        return value

    @field_validator(
        "confirmed_document_type",
        "confirmed_order_number",
        "clarified_order_number",
        "confirmed_subject",
        "clarified_subject",
        "review_comment",
        mode="before",
    )
    @classmethod
    def normalize_optional_text(cls, value: object) -> object:
        if value is None:
            return None
        normalized = str(value).strip()
        return normalized or None


class ArchiveControlPeriodicityChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_record_id: int = Field(ge=1)
    periodicity_code: Literal["ONCE", "QUARTERLY", "SEMIANNUAL", "YEARLY"] | None = None


class ArchiveControllerChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    controller_key: str = Field(min_length=1, max_length=100)
    periodicity_code: Literal["ONCE", "QUARTERLY", "SEMIANNUAL", "YEARLY"] | None = None


class ArchiveReviewCardUpdateIn(ArchiveReviewUpdateIn):
    unit_ids_to_add: list[int] = Field(default_factory=list, max_length=100)
    unit_link_ids_to_remove: list[int] = Field(default_factory=list, max_length=100)
    control_periodicities: list[ArchiveControlPeriodicityChange] = Field(default_factory=list, max_length=500)
    controllers: list[ArchiveControllerChange] = Field(default_factory=list, max_length=100)


class ArchiveReviewListOut(BaseModel):
    batch: ArchiveReviewBatchOut | None
    stats: ArchiveReviewStatsOut | None
    sections: list[str] = Field(default_factory=list)
    items: list[ArchiveReviewRowOut] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


ArchiveReviewDetailOut.model_rebuild()
