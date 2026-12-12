"""Basis-required policy for personnel order item types (WP-PO-EDIT-002)."""
from __future__ import annotations

from app.db.models.personnel_orders import (
    ORDER_TYPE_CONCURRENT_DUTY_END,
    ORDER_TYPE_CONCURRENT_DUTY_START,
    ORDER_TYPE_HIRE,
    ORDER_TYPE_RETURN_FROM_CHILDCARE_LEAVE,
    ORDER_TYPE_SUPPLEMENTARY_PAY,
    ORDER_TYPE_TERMINATION,
    ORDER_TYPE_TRANSFER,
)

_BASIS_REQUIRED_TYPES = frozenset(
    {
        ORDER_TYPE_HIRE,
        ORDER_TYPE_TRANSFER,
        ORDER_TYPE_TERMINATION,
        ORDER_TYPE_CONCURRENT_DUTY_START,
        ORDER_TYPE_CONCURRENT_DUTY_END,
    }
)


def resolve_basis_required(item_type_code: str) -> tuple[bool, str | None]:
    """Return ``(basis_required, unsupported_code)``.

    Supported MVP types always require a basis. Unknown types fail closed:
    treat as required AND unsupported so callers mark REVIEW_REQUIRED.
    """
    normalized = str(item_type_code or "").strip().upper()
    if normalized in {"PERSONAL_DATA_CHANGE", "SERVICE_LENGTH_CHANGE", "EDUCATION_INFORMATION_CHANGE"}:
        # The bilingual free-text basis is required by the document contract.
        return True, None
    if normalized in {ORDER_TYPE_SUPPLEMENTARY_PAY, ORDER_TYPE_RETURN_FROM_CHILDCARE_LEAVE}:
        # The journal title carries no reliable basis.  A reconstruction draft
        # must not invent one from the usual personnel-order default.
        return False, None
    if normalized in {"LEAVE.ANNUAL.GRANT", "LEAVE.ANNUAL.RECALL"}:
        return True, None
    if normalized == "LEAVE.CHILDCARE.GRANT":
        # The childcare contract validates two grounds in the item payload:
        # personal application and the separately dated birth certificate.
        return True, None
    if normalized == "LEAVE.UNPAID.GRANT":
        # The unpaid-leave generator has a dedicated, normalized personal
        # application basis. Legacy payload data is read only when that row
        # does not exist yet; it is never the canonical source.
        return True, None
    if normalized in _BASIS_REQUIRED_TYPES:
        return True, None
    return True, "UNSUPPORTED_ITEM_TYPE"
