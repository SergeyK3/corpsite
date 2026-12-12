"""Personnel orders ORM models (WP-PO-003 storage foundation).

MVP order types: HIRE, TRANSFER, TERMINATION, CONCURRENT_DUTY_START, CONCURRENT_DUTY_END.
See docs/personnel-orders/WP-PO-002-personnel-orders-architecture-scope-decision.md.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.personnel_order_header_uniqueness import NUMBER_KEY_SQL,ACTIVE_HEADER_SQL,INDEX_NAME

ORDER_CLASS_PERSONNEL = "PERSONNEL"

ORDER_TYPE_HIRE = "HIRE"
ORDER_TYPE_TRANSFER = "TRANSFER"
ORDER_TYPE_TERMINATION = "TERMINATION"
ORDER_TYPE_CONCURRENT_DUTY_START = "CONCURRENT_DUTY_START"
ORDER_TYPE_CONCURRENT_DUTY_END = "CONCURRENT_DUTY_END"
ORDER_TYPE_SUPPLEMENTARY_PAY = "SUPPLEMENTARY_PAY"
ORDER_TYPE_RETURN_FROM_CHILDCARE_LEAVE = "RETURN_FROM_CHILDCARE_LEAVE"
ORDER_TYPE_LEAVE_CHILDCARE_GRANT = "LEAVE.CHILDCARE.GRANT"
ORDER_TYPE_COMPOSITE = "COMPOSITE"
ORDER_TYPE_QUALIFICATION_CATEGORY = "QUALIFICATION_CATEGORY"
ORDER_TYPE_MATERIAL_ASSISTANCE = "MATERIAL_ASSISTANCE"

# This draft-only reconstruction code is intentionally separate from the MVP
# event-producing types.  It has no employee-event or assignment semantics.
RECONSTRUCTION_DRAFT_ITEM_TYPE_CODES = (
    "PERSONAL_DATA_CHANGE",
    "EDUCATION_INFORMATION_CHANGE",
    "SERVICE_LENGTH_CHANGE",
    ORDER_TYPE_QUALIFICATION_CATEGORY,
    ORDER_TYPE_SUPPLEMENTARY_PAY,
    ORDER_TYPE_RETURN_FROM_CHILDCARE_LEAVE,
    ORDER_TYPE_MATERIAL_ASSISTANCE,
)

MVP_ORDER_TYPE_CODES = (
    ORDER_TYPE_HIRE,
    ORDER_TYPE_TRANSFER,
    ORDER_TYPE_TERMINATION,
    ORDER_TYPE_CONCURRENT_DUTY_START,
    ORDER_TYPE_CONCURRENT_DUTY_END,
)

MVP_ITEM_TYPE_CODES = MVP_ORDER_TYPE_CODES
LEAVE_DRAFT_ITEM_TYPE_CODES = (
    "LEAVE.ANNUAL.RECALL",
    "LEAVE.ANNUAL.GRANT",
    "LEAVE.UNPAID.GRANT",
    ORDER_TYPE_LEAVE_CHILDCARE_GRANT,
)
MVP_HEADER_ORDER_TYPE_CODES = MVP_ORDER_TYPE_CODES + (ORDER_TYPE_COMPOSITE,) + LEAVE_DRAFT_ITEM_TYPE_CODES
PERSONNEL_ORDER_HEADER_TYPE_CODES = (
    MVP_HEADER_ORDER_TYPE_CODES + RECONSTRUCTION_DRAFT_ITEM_TYPE_CODES
)
PERSONNEL_ORDER_ITEM_TYPE_CODES = (
    MVP_ITEM_TYPE_CODES + LEAVE_DRAFT_ITEM_TYPE_CODES + RECONSTRUCTION_DRAFT_ITEM_TYPE_CODES
)

ORDER_STATUS_DRAFT = "DRAFT"
ORDER_STATUS_READY_FOR_SIGNATURE = "READY_FOR_SIGNATURE"
ORDER_STATUS_SIGNED = "SIGNED"
ORDER_STATUS_REGISTERED = "REGISTERED"
ORDER_STATUS_VOIDED = "VOIDED"

ORDER_STATUSES = (
    ORDER_STATUS_DRAFT,
    ORDER_STATUS_READY_FOR_SIGNATURE,
    ORDER_STATUS_SIGNED,
    ORDER_STATUS_REGISTERED,
    ORDER_STATUS_VOIDED,
)

VOID_KIND_CANCEL = "CANCEL"
VOID_KIND_ANNUL = "ANNUL"
VOID_KINDS = (VOID_KIND_CANCEL, VOID_KIND_ANNUL)

LIFECYCLE_AUDIT_ACTION_CANCEL = "CANCEL"
LIFECYCLE_AUDIT_ACTION_ANNUL = "ANNUL"
LIFECYCLE_AUDIT_ACTION_ARCHIVE = "ARCHIVE"
LIFECYCLE_AUDIT_ACTION_RESTORE = "RESTORE"
LIFECYCLE_AUDIT_ACTION_VOID_APPLIED = "VOID_APPLIED"
LIFECYCLE_AUDIT_ACTION_HARD_DELETE = "HARD_DELETE"
LIFECYCLE_AUDIT_ACTION_COMPENSATE_LINK = "COMPENSATE_LINK"
LIFECYCLE_AUDIT_ACTION_DOCUMENT_CONFIRMED = "DOCUMENT_CONFIRMED"
LIFECYCLE_AUDIT_ACTION_DOCUMENT_REOPENED = "DOCUMENT_REOPENED"
LIFECYCLE_AUDIT_ACTION_HEADER_UPDATED = "HEADER_UPDATED"
LIFECYCLE_AUDIT_ACTION_ITEM_UPDATED = "ITEM_UPDATED"
LIFECYCLE_AUDIT_ACTIONS = (
    LIFECYCLE_AUDIT_ACTION_CANCEL,
    LIFECYCLE_AUDIT_ACTION_ANNUL,
    LIFECYCLE_AUDIT_ACTION_ARCHIVE,
    LIFECYCLE_AUDIT_ACTION_RESTORE,
    LIFECYCLE_AUDIT_ACTION_VOID_APPLIED,
    LIFECYCLE_AUDIT_ACTION_HARD_DELETE,
    LIFECYCLE_AUDIT_ACTION_COMPENSATE_LINK,
    LIFECYCLE_AUDIT_ACTION_DOCUMENT_CONFIRMED,
    LIFECYCLE_AUDIT_ACTION_DOCUMENT_REOPENED,
    LIFECYCLE_AUDIT_ACTION_HEADER_UPDATED,
    LIFECYCLE_AUDIT_ACTION_ITEM_UPDATED,
)

SOURCE_MODE_PAPER = "PAPER"
SOURCE_MODE_DIGITAL = "DIGITAL"
SOURCE_MODE_MANUAL = "MANUAL"

ITEM_STATUS_ACTIVE = "ACTIVE"
ITEM_STATUS_VOIDED = "VOIDED"

ACKNOWLEDGEMENT_EVENT_RECORDED = "RECORDED"
ACKNOWLEDGEMENT_EVENT_CORRECTED = "CORRECTED"
ACKNOWLEDGEMENT_EVENT_CLEARED = "CLEARED"
ACKNOWLEDGEMENT_EVENT_TYPES = (
    ACKNOWLEDGEMENT_EVENT_RECORDED,
    ACKNOWLEDGEMENT_EVENT_CORRECTED,
    ACKNOWLEDGEMENT_EVENT_CLEARED,
)

LOCALE_KK = "kk"
LOCALE_RU = "ru"

ATTACHMENT_KIND_SIGNED_SCAN = "SIGNED_SCAN"
ATTACHMENT_KIND_BASIS_DOCUMENT = "BASIS_DOCUMENT"
ATTACHMENT_KIND_UNSIGNED_DRAFT = "UNSIGNED_DRAFT"

STORAGE_TYPE_LOCAL_SHARE = "LOCAL_SHARE"
STORAGE_TYPE_URL = "URL"

PRINT_FORMAT_PDF = "pdf"
PRINT_FORMAT_DOCX = "docx"

# WP-PO-EDIT-002 editorial block types
ORDER_BLOCK_TYPE_TITLE = "title"
ORDER_BLOCK_TYPE_PREAMBLE = "preamble"
ORDER_BLOCK_TYPE_CLOSING = "closing"
ORDER_BLOCK_TYPES = (
    ORDER_BLOCK_TYPE_TITLE,
    ORDER_BLOCK_TYPE_PREAMBLE,
    ORDER_BLOCK_TYPE_CLOSING,
)

ITEM_BLOCK_TYPE_BODY = "body"
ITEM_BLOCK_TYPE_BASIS = "basis"
ITEM_BLOCK_TYPES = (
    ITEM_BLOCK_TYPE_BODY,
    ITEM_BLOCK_TYPE_BASIS,
)

REVIEW_STATUS_CURRENT = "CURRENT"
REVIEW_STATUS_STALE = "STALE"
REVIEW_STATUS_REVIEW_REQUIRED = "REVIEW_REQUIRED"
REVIEW_STATUS_GENERATION_FAILED = "GENERATION_FAILED"
REVIEW_STATUSES = (
    REVIEW_STATUS_CURRENT,
    REVIEW_STATUS_STALE,
    REVIEW_STATUS_REVIEW_REQUIRED,
    REVIEW_STATUS_GENERATION_FAILED,
)

BASIS_TYPE_PERSONAL_APPLICATION = "PERSONAL_APPLICATION"
BASIS_TYPE_MEMO = "MEMO"
BASIS_TYPE_MANAGEMENT_SUBMISSION = "MANAGEMENT_SUBMISSION"
BASIS_TYPE_MEDICAL_CONCLUSION = "MEDICAL_CONCLUSION"
BASIS_TYPE_COMMISSION_PROTOCOL = "COMMISSION_PROTOCOL"
BASIS_TYPE_COURT_ACT = "COURT_ACT"
BASIS_TYPE_OTHER = "OTHER"
BASIS_TYPES = (
    BASIS_TYPE_PERSONAL_APPLICATION,
    BASIS_TYPE_MEMO,
    BASIS_TYPE_MANAGEMENT_SUBMISSION,
    BASIS_TYPE_MEDICAL_CONCLUSION,
    BASIS_TYPE_COMMISSION_PROTOCOL,
    BASIS_TYPE_COURT_ACT,
    BASIS_TYPE_OTHER,
)


class PersonnelOrder(Base):
    """Header record for a personnel order (кадровый приказ)."""

    __tablename__ = "personnel_orders"
    __table_args__ = (
        Index(INDEX_NAME,text(NUMBER_KEY_SQL),'order_date',unique=True,postgresql_where=text(ACTIVE_HEADER_SQL)),
        CheckConstraint(
            "order_type_code IN "
            "('HIRE', 'TRANSFER', 'TERMINATION', 'RETURN_FROM_CHILDCARE_LEAVE', 'CONCURRENT_DUTY_START', "
            "'CONCURRENT_DUTY_END', 'COMPOSITE', 'LEAVE.ANNUAL.RECALL', 'LEAVE.ANNUAL.GRANT', "
            "'LEAVE.UNPAID.GRANT', 'LEAVE.CHILDCARE.GRANT', 'SUPPLEMENTARY_PAY', 'SERVICE_LENGTH_CHANGE', 'EDUCATION_INFORMATION_CHANGE', 'PERSONAL_DATA_CHANGE')",
            name="chk_personnel_orders_order_type_code",
        ),
        Index("ix_personnel_orders_status", "status"),
        Index("ix_personnel_orders_order_date", "order_date"),
        Index("ix_personnel_orders_type_code", "order_type_code"),
        CheckConstraint("document_revision >= 1", name="chk_personnel_orders_document_revision"),
        CheckConstraint("source_title_locale IS NULL OR source_title_locale IN ('kk', 'ru', 'unknown')", name="chk_personnel_orders_source_title_locale"),
    )

    order_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Nullable until paper-journal registration (WP-PO-008 Paper First drafts).
    order_number: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    order_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    order_type_code: Mapped[str] = mapped_column(Text, nullable=False)
    order_class: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text(f"'{ORDER_CLASS_PERSONNEL}'"),
    )
    status: Mapped[str] = mapped_column(Text, nullable=False)
    document_revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    selected_template_version_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    source_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_title_locale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_mode: Mapped[str] = mapped_column(Text, nullable=False)
    legal_basis_article: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    signed_by_employee_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("employees.employee_id", ondelete="SET NULL"),
        nullable=True,
    )
    signed_by_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    signed_by_position: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    executor_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    basis_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    storage_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    void_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    voided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    void_kind: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_by: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    archive_reason_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    archive_reason_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PersonnelOrderItem(Base):
    """Single numbered clause within a personnel order."""

    __tablename__ = "personnel_order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "item_number", name="uq_personnel_order_items_order_item_number"),
        CheckConstraint(
            "item_type_code IN "
            "('HIRE', 'TRANSFER', 'TERMINATION', 'RETURN_FROM_CHILDCARE_LEAVE', 'CONCURRENT_DUTY_START', "
            "'CONCURRENT_DUTY_END', 'LEAVE.ANNUAL.RECALL', 'LEAVE.ANNUAL.GRANT', "
            "'LEAVE.UNPAID.GRANT', 'LEAVE.CHILDCARE.GRANT', 'SUPPLEMENTARY_PAY', 'SERVICE_LENGTH_CHANGE', 'EDUCATION_INFORMATION_CHANGE', 'PERSONAL_DATA_CHANGE')",
            name="chk_personnel_order_items_item_type_code",
        ),
        Index("ix_personnel_order_items_order_id", "order_id"),
        Index("ix_personnel_order_items_employee_id", "employee_id"),
        Index("ix_personnel_order_items_type_code", "item_type_code"),
    )

    item_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    item_number: Mapped[int] = mapped_column(Integer, nullable=False)
    item_type_code: Mapped[str] = mapped_column(Text, nullable=False)
    employee_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("employees.employee_id", ondelete="RESTRICT"),
        nullable=True,
    )
    effective_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    item_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text(f"'{ITEM_STATUS_ACTIVE}'"),
    )
    void_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    voided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    voided_by: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PersonnelOrderAcknowledgementEvent(Base):
    """Append-only acknowledgement history keyed by order and unique worker."""

    __tablename__ = "personnel_order_acknowledgement_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('RECORDED', 'CORRECTED', 'CLEARED')",
            name="chk_personnel_order_ack_event_type",
        ),
        CheckConstraint(
            "(event_type = 'CLEARED' AND acknowledged_on IS NULL) OR "
            "(event_type IN ('RECORDED', 'CORRECTED') AND acknowledged_on IS NOT NULL)",
            name="chk_personnel_order_ack_event_date",
        ),
        Index(
            "ix_personnel_order_ack_events_order_employee_created",
            "order_id",
            "employee_id",
            "created_at",
            "acknowledgement_event_id",
        ),
    )

    acknowledgement_event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"), nullable=False)
    employee_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("employees.employee_id", ondelete="RESTRICT"), nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    acknowledged_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    created_by_user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False)


class PersonnelOrderLocalizedText(Base):
    """Rendered or edited order text for a locale (kk authoritative)."""

    __tablename__ = "personnel_order_localized_texts"
    __table_args__ = (
        UniqueConstraint("order_id", "locale", name="uq_personnel_order_localized_texts_order_locale"),
        Index("ix_personnel_order_localized_texts_order_id", "order_id"),
    )

    localized_text_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    preamble: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    body_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    render_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    is_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PersonnelOrderAttachment(Base):
    """File reference for signed scan, basis document, or draft export."""

    __tablename__ = "personnel_order_attachments"
    __table_args__ = (Index("ix_personnel_order_attachments_order_id", "order_id"),)

    attachment_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    attachment_kind: Mapped[str] = mapped_column(Text, nullable=False)
    storage_type: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text(f"'{STORAGE_TYPE_LOCAL_SHARE}'"),
    )
    file_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_comment: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    locale: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PersonnelOrderPrint(Base):
    """Generated printable snapshot (PDF/DOCX metadata; generation out of MVP scope)."""

    __tablename__ = "personnel_order_prints"
    __table_args__ = (Index("ix_personnel_order_prints_order_id", "order_id"),)

    print_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str] = mapped_column(Text, nullable=False)
    file_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    file_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_signed_copy: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    render_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    generated_by: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )


class PersonnelOrderEditorialBlock(Base):
    """Order-level editorial block (title / preamble / closing) per locale."""

    __tablename__ = "personnel_order_editorial_blocks"
    __table_args__ = (
        UniqueConstraint(
            "order_id",
            "locale",
            "block_type",
            name="uq_personnel_order_editorial_blocks_order_locale_type",
        ),
        Index("ix_personnel_order_editorial_blocks_order_id", "order_id"),
    )

    editorial_block_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(Text, nullable=False)
    block_type: Mapped[str] = mapped_column(Text, nullable=False)
    generated_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    override_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generator_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generator_version: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_fingerprint: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text(f"'{REVIEW_STATUS_CURRENT}'"),
    )
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    edited_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class PersonnelOrderItemEditorialBlock(Base):
    """Item-level editorial block (body / basis) per locale."""

    __tablename__ = "personnel_order_item_editorial_blocks"
    __table_args__ = (
        UniqueConstraint(
            "order_item_id",
            "locale",
            "block_type",
            name="uq_personnel_order_item_editorial_blocks_item_locale_type",
        ),
        Index("ix_personnel_order_item_editorial_blocks_item_id", "order_item_id"),
    )

    item_editorial_block_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    order_item_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_order_items.item_id", ondelete="RESTRICT"),
        nullable=False,
    )
    locale: Mapped[str] = mapped_column(Text, nullable=False)
    block_type: Mapped[str] = mapped_column(Text, nullable=False)
    generated_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    override_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generator_key: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    generator_version: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_fingerprint: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        server_default=text(f"'{REVIEW_STATUS_CURRENT}'"),
    )
    basis_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    generated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    edited_by_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class PersonnelOrderItemBasis(Base):
    """Structured basis facts for an order item (1:1). metadata is optional extras only."""

    __tablename__ = "personnel_order_item_bases"
    __table_args__ = (
        UniqueConstraint("order_item_id", name="uq_personnel_order_item_bases_order_item_id"),
        Index("ix_personnel_order_item_bases_order_item_id", "order_item_id"),
    )

    item_basis_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_item_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_order_items.item_id", ondelete="RESTRICT"),
        nullable=False,
    )
    basis_type: Mapped[str] = mapped_column(Text, nullable=False)
    subject_employee_id: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("employees.employee_id", ondelete="SET NULL"),
        nullable=True,
    )
    document_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    document_number: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    free_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Column name is "metadata"; attr renamed to avoid SQLAlchemy reserved name.
    basis_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class PersonnelOrderLifecycleAudit(Base):
    """Append-only lifecycle audit trail for personnel orders (WP-PO-LC-DEL-003)."""

    __tablename__ = "personnel_order_lifecycle_audit"
    __table_args__ = (
        Index("ix_po_lifecycle_audit_order_created", "order_id", "created_at"),
        Index("ix_po_lifecycle_audit_actor_created", "actor_user_id", "created_at"),
        Index("ix_po_lifecycle_audit_action", "action"),
        Index("ix_po_lifecycle_audit_order_document_action_created", "order_id", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("personnel_orders.order_id", ondelete="RESTRICT"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(Text, nullable=False)
    previous_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_status: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    previous_void_kind: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_void_kind: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    reason_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reason_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
