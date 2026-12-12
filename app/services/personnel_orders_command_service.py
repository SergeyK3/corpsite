"""Write service for personnel orders draft/register flow (WP-PO-004B).

No employee_events apply and no void cascade in this work package.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, Optional

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.engine import engine
from app.db.models.personnel_orders import (
    ITEM_STATUS_ACTIVE,
    LOCALE_KK,
    LOCALE_RU,
    PERSONNEL_ORDER_HEADER_TYPE_CODES,
    PERSONNEL_ORDER_ITEM_TYPE_CODES,
    LEAVE_DRAFT_ITEM_TYPE_CODES,
    ORDER_STATUS_DRAFT,
    ORDER_STATUS_READY_FOR_SIGNATURE,
    ORDER_STATUS_REGISTERED,
    ORDER_STATUS_SIGNED,
    ORDER_STATUS_VOIDED,
    ORDER_TYPE_COMPOSITE,
    ORDER_TYPE_HIRE,
    SOURCE_MODE_DIGITAL,
    SOURCE_MODE_PAPER,
)
from app.services.personnel_order_archive_guard import assert_order_not_archived
from app.services.personnel_order_evidence_scope_service import (
    advance_personnel_order_evidence_scopes_tx,
    create_personnel_order_evidence_scope_tx,
    lock_personnel_order_evidence_scopes_tx,
)
from app.services.personnel_order_signatory_resolver import (
    apply_default_signatory_if_needed,
)
from app.services.personnel_orders_query_service import (
    PersonnelOrderNotFoundError,
    PersonnelOrderValidationError,
    get_personnel_order,
    personnel_orders_available,
)
from app.services.hr_event_registry import EVENT_CATEGORY_LEAVE, get_event_def

EDITABLE_ORDER_STATUSES = {
    ORDER_STATUS_DRAFT,
}
REGISTERABLE_FROM_STATUSES = {
    ORDER_STATUS_DRAFT,
    ORDER_STATUS_READY_FOR_SIGNATURE,
}
REGISTER_TARGET_STATUSES = {
    ORDER_STATUS_SIGNED,
    ORDER_STATUS_REGISTERED,
}
LOCKED_ORDER_STATUSES = {
    ORDER_STATUS_SIGNED,
    ORDER_STATUS_REGISTERED,
    ORDER_STATUS_VOIDED,
}
ALLOWED_LOCALES = {LOCALE_KK, LOCALE_RU}


def _require_hire_approval_for_order(conn, order_id: int) -> None:
    from app.personnel_applications.application.electronic_hire_service import (
        ElectronicHireError, order_has_hire_item, require_current_approval,
    )
    if order_has_hire_item(conn, order_id):
        try:
            require_current_approval(conn, order_id)
        except ElectronicHireError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc


class PersonnelOrderConflictError(RuntimeError):
    """Order is locked or business rule conflict."""


class PersonnelOrderDeletedError(PersonnelOrderConflictError):
    """A working-contour mutation was requested for a soft-deleted order."""

    code = "PERSONNEL_ORDER_DELETED"
    message = "Приказ удалён из рабочего контура"

    def __init__(self) -> None:
        super().__init__(self.message)


class PersonnelOrderItemNotFoundError(LookupError):
    """Personnel order item not found."""


def _mark_editorial_stale(conn, order_id: int, *, item_id: int | None = None) -> None:
    try:
        from app.services.personnel_orders_editorial_service import (
            mark_blocks_stale_after_structured_change,
        )

        mark_blocks_stale_after_structured_change(conn, int(order_id), item_id=item_id)
    except Exception:
        pass


def _require_available() -> None:
    if not personnel_orders_available():
        raise PersonnelOrderValidationError("Personnel orders schema is not available.")


def _normalize_header_type(order_type_code: str) -> str:
    normalized = str(order_type_code or "").strip().upper()
    if normalized not in PERSONNEL_ORDER_HEADER_TYPE_CODES:
        raise PersonnelOrderValidationError(f"Invalid order_type_code: {order_type_code}")
    return normalized


def _normalize_item_type(item_type_code: str) -> str:
    normalized = str(item_type_code or "").strip().upper()
    if normalized not in PERSONNEL_ORDER_ITEM_TYPE_CODES:
        raise PersonnelOrderValidationError(f"Invalid item_type_code: {item_type_code}")
    if normalized in LEAVE_DRAFT_ITEM_TYPE_CODES:
        definition = get_event_def(normalized)
        if definition is None or definition.category != EVENT_CATEGORY_LEAVE:
            raise PersonnelOrderValidationError(f"Invalid leave item_type_code: {item_type_code}")
    return normalized


def _validate_leave_draft_item(
    *,
    item_type_code: str,
    employee_id: Optional[int],
    effective_date: Optional[date],
    period_start: Optional[date],
    period_end: Optional[date],
    payload: Dict[str, Any],
) -> None:
    if item_type_code not in LEAVE_DRAFT_ITEM_TYPE_CODES:
        return
    if employee_id is None and not payload.get("unresolved_subject"):
        raise PersonnelOrderValidationError("Leave item requires employee_id or an explicit manual subject.")
    if item_type_code == "LEAVE.ANNUAL.RECALL":
        from app.services.personnel_order_recall_contract import values
        try:
            values(payload, effective_date)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
        if period_start is not None or period_end is not None:
            raise PersonnelOrderValidationError("Recall requires a recall date, not a leave period.")
        return
    if item_type_code == "LEAVE.CHILDCARE.GRANT":
        from app.services.personnel_order_childcare_contract import childcare_values
        try:
            childcare_values(payload, org_unit_ru=str(payload.get("source_org_unit_name") or payload.get("org_unit_name") or ""))
            if effective_date != period_start or payload.get("leave_start") != str(period_start) or payload.get("leave_end") != str(period_end):
                raise ValueError("Даты пункта должны совпадать с периодом отпуска.")
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
    try:
        if item_type_code == "LEAVE.UNPAID.GRANT":
            from app.services.personnel_order_unpaid_leave_contract import unpaid_leave_period

            period = unpaid_leave_period(payload)
            if effective_date is None or period_start is None or period_end is None:
                raise PersonnelOrderValidationError(
                    "Leave item requires effective_date, period_start and period_end."
                )
            if period_end < period_start:
                raise PersonnelOrderValidationError("Leave period_end cannot be earlier than period_start.")
            if period_start != period["start"] or period_end != period["end"]:
                raise PersonnelOrderValidationError(
                    "Leave period_start/period_end must match the leave period."
                )
            if effective_date != period_start:
                raise PersonnelOrderValidationError(
                    "Leave effective_date must equal period_start."
                )
            leave_days = int(period["days"])
        else:
            if effective_date is None or period_start is None or period_end is None:
                raise PersonnelOrderValidationError("Leave item requires effective_date, period_start and period_end.")
            if period_end < period_start:
                raise PersonnelOrderValidationError("Leave period_end cannot be earlier than period_start.")
            if str(payload.get("leave_start") or "") != period_start.isoformat():
                raise PersonnelOrderValidationError("Leave payload.leave_start must match period_start.")
            if str(payload.get("leave_end") or "") != period_end.isoformat():
                raise PersonnelOrderValidationError("Leave payload.leave_end must match period_end.")
            leave_days = int(payload.get("leave_days"))
    except (ValueError, TypeError) as exc:
        raise PersonnelOrderValidationError(str(exc) or "Leave payload is invalid.") from exc
    if (
        item_type_code != "LEAVE.UNPAID.GRANT"
        and payload.get("work_periods") is not None
        and leave_days != (period_end - period_start).days + 1
    ):
        raise PersonnelOrderValidationError("Leave payload.leave_days must equal inclusive leave period days.")
    basis = payload.get("basis") if isinstance(payload.get("basis"), dict) else {}
    if basis and (str(basis.get("kind") or "").strip() != "PERSONAL_APPLICATION" or not str(basis.get("date") or "").strip()):
        raise PersonnelOrderValidationError("Leave personal application requires kind PERSONAL_APPLICATION and date.")
    if item_type_code in {"LEAVE.UNPAID.GRANT", "LEAVE.CHILDCARE.GRANT"} and payload.get("work_periods") is not None:
        raise PersonnelOrderValidationError("Unpaid leave must not include work_periods.")
    if item_type_code == "LEAVE.ANNUAL.GRANT":
        work_periods = payload.get("work_periods")
        if work_periods is None:
            # Compatibility with existing leave drafts created before the constructor.
            linked_application = payload.get("source_application")
            has_application_link = isinstance(linked_application, dict) and isinstance(linked_application.get("application_id"), int)
            if not has_application_link and (not str(payload.get("work_period_start") or "").strip() or not str(payload.get("work_period_end") or "").strip()):
                raise PersonnelOrderValidationError("Annual leave requires work_period_start and work_period_end.")
        else:
            if not isinstance(work_periods, list) or not work_periods:
                raise PersonnelOrderValidationError("Annual leave requires at least one work_period.")
            total = 0
            for index, work_period in enumerate(work_periods, start=1):
                if not isinstance(work_period, dict):
                    raise PersonnelOrderValidationError(f"work_periods[{index}] must be an object.")
                try:
                    start = date.fromisoformat(str(work_period.get("start") or ""))
                    end = date.fromisoformat(str(work_period.get("end") or ""))
                    days = int(work_period.get("days"))
                except (TypeError, ValueError):
                    raise PersonnelOrderValidationError(f"work_periods[{index}] requires start, end and integer days.")
                if end < start:
                    raise PersonnelOrderValidationError(f"work_periods[{index}].end cannot be earlier than start.")
                if days < 1:
                    raise PersonnelOrderValidationError(f"work_periods[{index}].days must be positive.")
                total += days
            if total != leave_days:
                raise PersonnelOrderValidationError("Annual leave work_periods days must equal leave_days.")
        if work_periods is not None and payload.get("calculation_status") not in {"REQUESTED", "CALCULATED", "RETURNED_FOR_CORRECTION"}:
            raise PersonnelOrderValidationError("Annual leave requires calculation_status.")


def _normalize_source_mode(source_mode: str) -> str:
    normalized = str(source_mode or "").strip().upper()
    if normalized not in {SOURCE_MODE_DIGITAL, SOURCE_MODE_PAPER}:
        raise PersonnelOrderValidationError(f"Invalid source_mode: {source_mode}")
    return normalized


def _normalize_locale(locale: str) -> str:
    normalized = str(locale or "").strip().lower()
    if normalized not in ALLOWED_LOCALES:
        raise PersonnelOrderValidationError(f"Invalid locale: {locale}")
    return normalized


def _normalize_register_target(target_status: str) -> str:
    normalized = str(target_status or "").strip().upper()
    if normalized not in REGISTER_TARGET_STATUSES:
        raise PersonnelOrderValidationError(
            f"Invalid target_status: {target_status}. Allowed: SIGNED, REGISTERED."
        )
    return normalized


def _fetch_order_row(conn, order_id: int, *, lock: bool = False) -> Dict[str, Any]:
    row = conn.execute(
        text(
            """
            SELECT
                order_id,
                order_number,
                order_date,
                order_type_code,
                status,
                source_mode,
                void_kind,
                archived_at,
                deleted_at,
                created_by
            FROM public.personnel_orders
            WHERE order_id = :order_id
            """ + (" FOR UPDATE" if lock else "") + """
            """
        ),
        {"order_id": int(order_id)},
    ).mappings().first()
    if row is None:
        raise PersonnelOrderNotFoundError(f"Personnel order {order_id} not found.")
    order = dict(row)
    require_order_row_not_deleted(order)
    return order


def require_active_personnel_order(conn, order_id: int, *, lock: bool = False) -> None:
    """Reject mutations of an order removed from the working contour.

    The small, shared row check intentionally happens in the caller's existing
    transaction.  ``lock=True`` makes the check stable through the subsequent
    write command without each service inventing its own deleted-order SQL or
    response text.  A missing order remains the responsibility of the
    operation's existing not-found path.
    """
    suffix = " FOR UPDATE" if lock else ""
    row = conn.execute(
        text(
            "SELECT deleted_at FROM public.personnel_orders "
            "WHERE order_id = :order_id" + suffix
        ),
        {"order_id": int(order_id)},
    ).mappings().first()
    if row is not None and row["deleted_at"] is not None:
        raise PersonnelOrderDeletedError()


def require_order_row_not_deleted(order: Dict[str, Any]) -> None:
    """Apply the same contract where an order row is already locked/read."""
    if order.get("deleted_at") is not None:
        raise PersonnelOrderDeletedError()


def _ensure_order_editable(order: Dict[str, Any]) -> None:
    require_order_row_not_deleted(order)
    assert_order_not_archived(order)
    status = str(order["status"])
    if status in LOCKED_ORDER_STATUSES:
        raise PersonnelOrderConflictError(
            f"Personnel order {order['order_id']} is locked in status {status}."
        )
    if status not in EDITABLE_ORDER_STATUSES:
        raise PersonnelOrderConflictError(
            f"Personnel order {order['order_id']} cannot be edited in status {status}."
        )


def _ensure_employee_exists(conn, employee_id: int) -> None:
    row = conn.execute(
        text(
            """
            SELECT 1
            FROM public.employees
            WHERE employee_id = :employee_id
            LIMIT 1
            """
        ),
        {"employee_id": int(employee_id)},
    ).first()
    if row is None:
        raise PersonnelOrderValidationError(f"Employee {employee_id} not found.")


def _next_item_number(conn, order_id: int) -> int:
    current = conn.execute(
        text(
            """
            SELECT COALESCE(MAX(item_number), 0) AS max_item_number
            FROM public.personnel_order_items
            WHERE order_id = :order_id
            """
        ),
        {"order_id": int(order_id)},
    ).scalar_one()
    return int(current or 0) + 1


def _validate_combined_rates(conn, order_id: int) -> None:
    from app.services.personnel_order_combined_rates import validate_order_combined_rates
    try:
        validate_order_combined_rates(conn, order_id)
    except ValueError as exc:
        raise PersonnelOrderValidationError(str(exc)) from exc


def _validate_registerable_order(conn, order: Dict[str, Any]) -> None:
    _validate_combined_rates(conn, int(order["order_id"]))
    order_number = str(order.get("order_number") or "").strip()
    if not order_number:
        raise PersonnelOrderValidationError("order_number is required before registration.")

    if order.get("order_date") is None:
        raise PersonnelOrderValidationError("order_date is required before registration.")

    items = conn.execute(
        text(
            """
            SELECT
                item_id,
                item_type_code,
                employee_id,
                effective_date,
                item_status,
                payload
            FROM public.personnel_order_items
            WHERE order_id = :order_id
              AND item_status = :item_status
            ORDER BY item_number ASC, item_id ASC
            """
        ),
        {"order_id": int(order["order_id"]), "item_status": ITEM_STATUS_ACTIVE},
    ).mappings().all()
    if not items:
        raise PersonnelOrderValidationError("At least one active order item is required before registration.")

    from app.services.personnel_order_hire_from_person_service import validate_hire_item_identity

    for item in items:
        from app.services.personnel_orders_editorial.leave_application_basis import linked_annual_leave_basis_problem
        application_basis_problem = linked_annual_leave_basis_problem(conn, order_id=int(order["order_id"]), item=item)
        if application_basis_problem:
            raise PersonnelOrderValidationError(application_basis_problem)
        payload_raw = item.get("payload")
        payload = payload_raw if isinstance(payload_raw, dict) else {}
        validate_hire_item_identity(
            conn,
            item_type_code=str(item.get("item_type_code") or ""),
            employee_id=int(item["employee_id"]) if item.get("employee_id") is not None else None,
            payload=payload,
        )
        if not str(item.get("item_type_code") or "").strip():
            raise PersonnelOrderValidationError(
                f"Order item {item['item_id']} requires item_type_code before registration."
            )
        if item.get("effective_date") is None:
            raise PersonnelOrderValidationError(
                f"Order item {item['item_id']} requires effective_date before registration."
            )


def _require_journal_number(order: Dict[str, Any]) -> None:
    if str(order.get("order_number") or "").strip().upper().startswith("ПРОЕКТ-ЗАЯВЛЕНИЕ-"):
        raise PersonnelOrderValidationError(
            "Укажите номер из книги кадровых приказов вместо технического номера проекта."
        )


def _resolve_header_type_from_items(conn, order_id: int, fallback: str) -> str:
    rows = conn.execute(
        text(
            """
            SELECT DISTINCT item_type_code
            FROM public.personnel_order_items
            WHERE order_id = :order_id
              AND item_status = :item_status
            """
        ),
        {"order_id": int(order_id), "item_status": ITEM_STATUS_ACTIVE},
    ).scalars().all()
    types = {str(value).strip().upper() for value in rows if value}
    if not types:
        return fallback
    if types.intersection(LEAVE_DRAFT_ITEM_TYPE_CODES):
        if len(types) != 1:
            raise PersonnelOrderValidationError("Leave order cannot mix annual and unpaid leave items.")
        return next(iter(types))
    if len(types) == 1:
        return next(iter(types))
    return ORDER_TYPE_COMPOSITE


def create_personnel_order_draft(
    *,
    created_by: int,
    order_number: Optional[str] = None,
    order_date: Optional[date] = None,
    order_type_code: str,
    source_mode: str = SOURCE_MODE_DIGITAL,
    legal_basis_article: Optional[str] = None,
    signed_by_employee_id: Optional[int] = None,
    signed_by_name: Optional[str] = None,
    signed_by_position: Optional[str] = None,
    executor_name: Optional[str] = None,
    basis_summary: Optional[str] = None,
    storage_json: Optional[Dict[str, Any]] = None,
    comment: Optional[str] = None,
) -> Dict[str, Any]:
    _require_available()

    normalized_number = str(order_number) if order_number is not None else None
    if normalized_number is None or not normalized_number.strip():
        raise PersonnelOrderValidationError("order_number is required to save a personnel order.")
    if order_date is None:
        raise PersonnelOrderValidationError("order_date is required to save a personnel order.")
    normalized_type = _normalize_header_type(order_type_code)
    if normalized_type == "HIRE":
        raise PersonnelOrderValidationError("Приём на работу начинается с электронного заявления.")
    normalized_source_mode = _normalize_source_mode(source_mode)
    storage_json_value = json.dumps(storage_json or {})

    try:
        with engine.begin() as conn:
            (
                signed_by_employee_id,
                signed_by_name,
                signed_by_position,
                _signatory_warning,
            ) = apply_default_signatory_if_needed(
                signed_by_employee_id=signed_by_employee_id,
                signed_by_name=signed_by_name,
                signed_by_position=signed_by_position,
                conn=conn,
            )

            if signed_by_employee_id is not None:
                _ensure_employee_exists(conn, signed_by_employee_id)

            order_id = conn.execute(
                text(
                    """
                    INSERT INTO public.personnel_orders (
                        order_number,
                        order_date,
                        order_type_code,
                        status,
                        source_mode,
                        legal_basis_article,
                        signed_by_employee_id,
                        signed_by_name,
                        signed_by_position,
                        executor_name,
                        basis_summary,
                        storage_json,
                        comment,
                        created_by
                    )
                    VALUES (
                        :order_number,
                        :order_date,
                        :order_type_code,
                        :status,
                        :source_mode,
                        :legal_basis_article,
                        :signed_by_employee_id,
                        :signed_by_name,
                        :signed_by_position,
                        :executor_name,
                        :basis_summary,
                        CAST(:storage_json AS jsonb),
                        :comment,
                        :created_by
                    )
                    RETURNING order_id
                    """
                ),
                {
                    "order_number": normalized_number,
                    "order_date": order_date,
                    "order_type_code": normalized_type,
                    "status": ORDER_STATUS_DRAFT,
                    "source_mode": normalized_source_mode,
                    "legal_basis_article": legal_basis_article,
                    "signed_by_employee_id": signed_by_employee_id,
                    "signed_by_name": signed_by_name,
                    "signed_by_position": signed_by_position,
                    "executor_name": executor_name,
                    "basis_summary": basis_summary,
                    "storage_json": storage_json_value,
                    "comment": comment,
                    "created_by": int(created_by),
                },
            ).scalar_one()
            create_personnel_order_evidence_scope_tx(conn, order_id=int(order_id))
    except IntegrityError as exc:
        if normalized_number:
            raise PersonnelOrderConflictError(
                f"Personnel order number already exists: {normalized_number}"
            ) from exc
        raise

    return get_personnel_order(int(order_id))


def create_personnel_order_draft_tx(
    conn,
    *,
    created_by: int,
    order_number: str,
    order_date: date,
    order_type_code: str,
    storage_json: Optional[Dict[str, Any]] = None,
    comment: Optional[str] = None,
) -> int:
    """Create a DRAFT order in the caller's transaction.

    This is the transaction-bound counterpart for controlled imports.  It uses
    the same validation, defaults and evidence scope as the public draft
    command, but deliberately does not open its own transaction.
    """
    normalized_number = str(order_number) if order_number is not None else None
    if normalized_number is None or not normalized_number.strip():
        raise PersonnelOrderValidationError("order_number is required to save a personnel order.")
    if order_date is None:
        raise PersonnelOrderValidationError("order_date is required to save a personnel order.")
    normalized_type = _normalize_header_type(order_type_code)
    if normalized_type == "HIRE":
        raise PersonnelOrderValidationError("Приём на работу начинается с электронного заявления.")
    (
        signed_by_employee_id,
        signed_by_name,
        signed_by_position,
        _warning,
    ) = apply_default_signatory_if_needed(conn=conn)
    order_id = conn.execute(
        text(
            """
            INSERT INTO public.personnel_orders (
                order_number, order_date, order_type_code, status, source_mode,
                signed_by_employee_id, signed_by_name, signed_by_position,
                storage_json, comment, created_by
            ) VALUES (
                :order_number, :order_date, :order_type_code, :status, :source_mode,
                :signed_by_employee_id, :signed_by_name, :signed_by_position,
                CAST(:storage_json AS jsonb), :comment, :created_by
            ) RETURNING order_id
            """
        ),
        {
            "order_number": normalized_number,
            "order_date": order_date,
            "order_type_code": normalized_type,
            "status": ORDER_STATUS_DRAFT,
            "source_mode": SOURCE_MODE_DIGITAL,
            "signed_by_employee_id": signed_by_employee_id,
            "signed_by_name": signed_by_name,
            "signed_by_position": signed_by_position,
            "storage_json": json.dumps(storage_json or {}),
            "comment": comment,
            "created_by": int(created_by),
        },
    ).scalar_one()
    create_personnel_order_evidence_scope_tx(conn, order_id=int(order_id))
    return int(order_id)


def create_personnel_order_item_tx(
    conn,
    *,
    order_id: int,
    item_type_code: str,
    effective_date: date,
    payload: Dict[str, Any],
    employee_id: Optional[int] = None,
    allow_unlinked_employee: bool = False,
) -> int:
    """Add an active item in the caller's transaction.

    ``allow_unlinked_employee`` is for source-only structured drafts whose
    employee was read from an order but was not matched to an ``employees``
    record. Such a draft cannot pass the existing registration validation.
    """
    normalized_type = _normalize_item_type(item_type_code)
    order = _fetch_order_row(conn, int(order_id))
    _ensure_order_editable(order)
    from app.services.personnel_order_hire_from_person_service import validate_hire_item_identity

    normalized_employee_id = int(employee_id) if employee_id is not None else None
    if normalized_employee_id is not None:
        _ensure_employee_exists(conn, normalized_employee_id)
    if allow_unlinked_employee and normalized_employee_id is None:
        employee = payload.get("employee") if isinstance(payload, dict) else None
        name = employee.get("name") if isinstance(employee, dict) else None
        canonical = name.get("canonical") if isinstance(name, dict) else None
        if not isinstance(canonical, str) or not canonical.strip():
            raise PersonnelOrderValidationError(
                "Unlinked source item requires payload.employee.name.canonical."
            )
    else:
        validate_hire_item_identity(
            conn,
            item_type_code=normalized_type,
            employee_id=normalized_employee_id,
            payload=payload,
        )
    item_id = conn.execute(
        text(
            """
            INSERT INTO public.personnel_order_items (
                order_id, item_number, item_type_code, employee_id, effective_date,
                payload, item_status
            ) VALUES (
                :order_id, :item_number, :item_type_code, :employee_id, :effective_date,
                CAST(:payload AS jsonb), :item_status
            ) RETURNING item_id
            """
        ),
        {
            "order_id": int(order_id),
            "item_number": _next_item_number(conn, int(order_id)),
            "item_type_code": normalized_type,
            "employee_id": normalized_employee_id,
            "effective_date": effective_date,
            "payload": json.dumps(payload),
            "item_status": ITEM_STATUS_ACTIVE,
        },
    ).scalar_one()
    _validate_combined_rates(conn, int(order_id))
    return int(item_id)


def register_personnel_order_tx(
    conn, *, order_id: int, target_status: str,
    order_number: Optional[str] = None, order_date: Optional[date] = None,
) -> None:
    """Validate and register within the caller's transaction."""
    normalized_target = _normalize_register_target(target_status)
    scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[int(order_id)])
    order = _fetch_order_row(conn, int(order_id), lock=True)
    assert_order_not_archived(order)
    if str(order["status"]) not in REGISTERABLE_FROM_STATUSES:
        raise PersonnelOrderConflictError(
            f"Приказ №{order_id} нельзя зарегистрировать из статуса {order['status']}. Обновите карточку."
        )
    if order_number is not None or order_date is not None:
        number = str(order_number or "").strip()
        if not number:
            raise PersonnelOrderValidationError("Укажите номер из книги кадровых приказов.")
        if order_date is None:
            raise PersonnelOrderValidationError("Укажите дату приказа из книги кадровых приказов.")
        order["order_number"] = number
        order["order_date"] = order_date
    if not str(order.get("order_number") or "").strip():
        raise PersonnelOrderValidationError("Укажите номер из книги кадровых приказов.")
    if order.get("order_date") is None:
        raise PersonnelOrderValidationError("Укажите дату приказа из книги кадровых приказов.")
    _require_journal_number(order)
    from app.services.personnel_order_document_header_service import (
        PersonnelOrderDuplicateError, duplicate_preview,
    )
    duplicate = duplicate_preview(
        order_number=str(order["order_number"]), order_date=order["order_date"],
        order_id=int(order_id), conn=conn,
    )
    if duplicate["blocking"]:
        raise PersonnelOrderDuplicateError(duplicate)
    from app.services.personnel_order_registration_number_service import (
        lock_registration_number, occupied_in_year,
    )
    lock_registration_number(conn, order_number=str(order["order_number"]), year=order["order_date"].year)
    if occupied_in_year(conn, order_number=str(order["order_number"]),
                        order_date=order["order_date"], order_id=int(order_id)):
        raise PersonnelOrderConflictError(
            f"Номер {order['order_number']} уже занят в книге кадровых приказов за {order['order_date'].year} год. "
            "Выберите актуальный свободный номер."
        )
    _require_hire_approval_for_order(conn, order_id)
    _validate_registerable_order(conn, order)
    resolved_type = _resolve_header_type_from_items(conn, int(order_id), str(order["order_type_code"]))
    conn.execute(
        text(
            """
            UPDATE public.personnel_orders
            SET status = :status,
                order_number = :order_number,
                order_date = :order_date,
                order_type_code = :order_type_code,
                document_revision = document_revision + CASE
                    WHEN order_number IS DISTINCT FROM :order_number
                      OR order_date IS DISTINCT FROM :order_date THEN 1 ELSE 0 END,
                updated_at = now()
            WHERE order_id = :order_id
            """
        ),
        {"order_id": int(order_id), "status": normalized_target,
         "order_number": str(order["order_number"]), "order_date": order["order_date"],
         "order_type_code": resolved_type},
    )
    advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)


def update_personnel_order_draft(
    *,
    order_id: int,
    order_number: Optional[str] = None,
    order_date: Optional[date] = None,
    order_type_code: Optional[str] = None,
    source_mode: Optional[str] = None,
    legal_basis_article: Optional[str] = None,
    signed_by_employee_id: Optional[int] = None,
    signed_by_name: Optional[str] = None,
    signed_by_position: Optional[str] = None,
    executor_name: Optional[str] = None,
    basis_summary: Optional[str] = None,
    comment: Optional[str] = None,
) -> Dict[str, Any]:
    _require_available()

    updates: Dict[str, Any] = {}
    if order_number is not None:
        normalized_number = str(order_number)
        if not normalized_number.strip():
            raise PersonnelOrderValidationError("order_number cannot be empty.")
        updates["order_number"] = normalized_number
    if order_date is not None:
        updates["order_date"] = order_date
    if order_type_code is not None:
        updates["order_type_code"] = _normalize_header_type(order_type_code)
    if source_mode is not None:
        updates["source_mode"] = _normalize_source_mode(source_mode)
    if legal_basis_article is not None:
        updates["legal_basis_article"] = legal_basis_article
    if signed_by_employee_id is not None:
        updates["signed_by_employee_id"] = int(signed_by_employee_id)
    if signed_by_name is not None:
        updates["signed_by_name"] = signed_by_name
    if signed_by_position is not None:
        updates["signed_by_position"] = signed_by_position
    if executor_name is not None:
        updates["executor_name"] = executor_name
    if basis_summary is not None:
        updates["basis_summary"] = basis_summary
    if comment is not None:
        updates["comment"] = comment

    if not updates:
        raise PersonnelOrderValidationError("No fields provided for update.")

    try:
        with engine.begin() as conn:
            scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[order_id])
            order = _fetch_order_row(conn, order_id)
            _ensure_order_editable(order)
            if signed_by_employee_id is not None:
                _ensure_employee_exists(conn, signed_by_employee_id)

            set_parts = [f"{column} = :{column}" for column in updates]
            set_parts.append("updated_at = now()")
            params = dict(updates)
            params["order_id"] = int(order_id)

            conn.execute(
                text(
                    f"""
                    UPDATE public.personnel_orders
                    SET {", ".join(set_parts)}
                    WHERE order_id = :order_id
                    """
                ),
                params,
            )
            try:
                _mark_editorial_stale(conn, int(order_id))
            except Exception:
                pass
            advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)
    except IntegrityError as exc:
        raise PersonnelOrderConflictError("Personnel order number already exists.") from exc

    return get_personnel_order(int(order_id))


def create_personnel_order_item(
    *,
    order_id: int,
    item_type_code: str,
    unresolved_subject: Optional[Dict[str, Any]] = None,
    employee_id: Optional[int] = None,
    effective_date: Optional[date] = None,
    period_start: Optional[date] = None,
    period_end: Optional[date] = None,
    payload: Optional[Dict[str, Any]] = None,
    item_number: Optional[int] = None,
    actor_user_id: Optional[int] = None,
    template_version_id: Optional[int] = None,
    document_subject_context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    _require_available()
    normalized_type = _normalize_item_type(item_type_code)
    if normalized_type == "HIRE":
        raise PersonnelOrderValidationError("Пункт приёма создаётся только из электронного заявления.")
    normalized_payload = payload or {}
    payload_json = json.dumps(payload or {})

    with engine.begin() as conn:
        scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[order_id])
        order = _fetch_order_row(conn, order_id)
        _ensure_order_editable(order)
        from app.services.personnel_order_add_item_service import resolve_add_item_context, render_added_item
        from app.services.personnel_order_manual_draft_service import prepare_manual_item_payload
        context = resolve_add_item_context(conn, order)
        if template_version_id is None:
            # Old clients inherit the exact first-item version for the same type.
            if normalized_type != context['item_type_code']:
                raise PersonnelOrderValidationError("Выберите опубликованную версию шаблона для нового типа пункта.")
            template = context['template']
        else:
            template = conn.execute(text("SELECT * FROM personnel_order_template_versions WHERE template_version_id=:id AND item_type_code=:code AND status='PUBLISHED' FOR SHARE"), {"id": template_version_id, "code": normalized_type}).mappings().first()
            if template is None:
                raise PersonnelOrderValidationError("Выбранная опубликованная версия шаблона недоступна или не соответствует типу пункта.")
            template = dict(template)
        if employee_id is None and unresolved_subject is None:
            raise PersonnelOrderValidationError("Выберите сотрудника или подтвердите ручное ФИО.")
        if effective_date is None:
            raise PersonnelOrderValidationError("Укажите дату начала действия.")
        if employee_id is not None:
            _ensure_employee_exists(conn, employee_id)
        normalized_payload = prepare_manual_item_payload(conn, item_type_code=normalized_type, employee_id=employee_id, unresolved_subject=unresolved_subject, effective_date=effective_date, period_start=period_start, period_end=period_end, item_payload=payload, document_subject_context=document_subject_context, template_version_id=template['template_version_id'])
        payload_json = json.dumps(normalized_payload, ensure_ascii=False)

        from app.services.personnel_order_hire_from_person_service import validate_hire_item_identity

        if unresolved_subject is None:
            validate_hire_item_identity(
                conn,
                item_type_code=normalized_type,
                employee_id=int(employee_id) if employee_id is not None else None,
                payload=payload or {},
            )

        _validate_leave_draft_item(
            item_type_code=normalized_type,
            employee_id=employee_id,
            effective_date=effective_date,
            period_start=period_start,
            period_end=period_end,
            payload=normalized_payload,
        )

        next_number = int(item_number) if item_number is not None else _next_item_number(conn, order_id)
        if next_number < 1:
            raise PersonnelOrderValidationError("item_number must be positive.")

        new_item_id = conn.execute(
            text(
                """
                INSERT INTO public.personnel_order_items (
                    order_id,
                    item_number,
                    item_type_code,
                    employee_id,
                    effective_date,
                    period_start,
                    period_end,
                    payload,
                    item_status
                )
                VALUES (
                    :order_id,
                    :item_number,
                    :item_type_code,
                    :employee_id,
                    :effective_date,
                    :period_start,
                    :period_end,
                    CAST(:payload AS jsonb),
                    :item_status
                )
                RETURNING item_id
                """
            ),
            {
                "order_id": int(order_id),
                "item_number": next_number,
                "item_type_code": normalized_type,
                "employee_id": int(employee_id) if employee_id is not None else None,
                "effective_date": effective_date,
                "period_start": period_start,
                "period_end": period_end,
                "payload": payload_json,
                "item_status": ITEM_STATUS_ACTIVE,
            },
        ).scalar_one()
        _validate_combined_rates(conn, order_id)
        resolved_type = _resolve_header_type_from_items(conn, order_id, str(order['order_type_code']))
        render_added_item(conn, order_id=order_id, item_id=int(new_item_id), template=template, actor_user_id=int(actor_user_id or order['created_by']))

        conn.execute(
            text(
                """
                UPDATE public.personnel_orders
                SET updated_at = now(), document_revision = document_revision + 1, order_type_code = :type,
                    selected_template_version_id = COALESCE(selected_template_version_id, :version)
                WHERE order_id = :order_id
                """
            ),
            {"order_id": int(order_id), "version": context['template']['template_version_id'], "type": resolved_type},
        )
        advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)

    return get_personnel_order(int(order_id))


def delete_personnel_order_draft(*, order_id: int) -> None:
    """Physically remove an unused DRAFT only; never touches applied records."""
    _require_available()
    with engine.begin() as conn:
        order = _fetch_order_row(conn, order_id)
        _ensure_order_editable(order)
        linked_events = conn.execute(
            text("SELECT COUNT(*) FROM public.employee_events WHERE order_id = :order_id"),
            {"order_id": int(order_id)},
        ).scalar_one()
        if int(linked_events or 0):
            raise PersonnelOrderConflictError("Cannot delete a personnel order with employee_events.")
        for table in (
            "personnel_order_attachments",
            "personnel_order_editorial_blocks",
            "personnel_order_items",
            "personnel_order_lifecycle_audit",
            "personnel_order_localized_texts",
            "personnel_order_prints",
            "personnel_order_evidence_scopes",
        ):
            conn.execute(text(f"DELETE FROM public.{table} WHERE order_id = :order_id"), {"order_id": int(order_id)})
        result = conn.execute(
            text("DELETE FROM public.personnel_orders WHERE order_id = :order_id AND status = :status"),
            {"order_id": int(order_id), "status": ORDER_STATUS_DRAFT},
        )
        if result.rowcount != 1:
            raise PersonnelOrderConflictError("Personnel order is not an editable DRAFT.")


def delete_personnel_order_item(*, order_id: int, item_id: int) -> Dict[str, Any]:
    """Delete one item from an editable draft and compact its numbering."""
    _require_available()
    with engine.begin() as conn:
        scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[order_id])
        order = _fetch_order_row(conn, order_id)
        from app.security.sysadmin_assistant import assert_delete_owner
        assert_delete_owner(order)
        from app.security.sysadmin_assistant import _action, DELETE_OWN
        assistant_action = _action.get()
        if assistant_action and assistant_action["permission"] == DELETE_OWN:
            applied = conn.execute(text("SELECT EXISTS(SELECT 1 FROM public.employee_events WHERE order_id=:id)"),
                {"id": int(order_id)}).scalar_one()
            if applied:
                raise PersonnelOrderConflictError("Cannot delete items of an applied personnel order.")
        _ensure_order_editable(order)
        item = conn.execute(
            text(
                """
                SELECT item_id
                FROM public.personnel_order_items
                WHERE item_id = :item_id AND order_id = :order_id
                """
            ),
            {"item_id": int(item_id), "order_id": int(order_id)},
        ).first()
        if item is None:
            raise PersonnelOrderItemNotFoundError(
                f"Personnel order item {item_id} not found for order {order_id}."
            )

        # Editorial and basis records are item-scoped and must disappear with
        # the structured item so a later generation cannot include it.
        for table, column in (
            ("personnel_order_item_editorial_blocks", "order_item_id"),
            ("personnel_order_item_bases", "order_item_id"),
        ):
            conn.execute(
                text(f"DELETE FROM public.{table} WHERE {column} = :item_id"),
                {"item_id": int(item_id)},
            )
        conn.execute(
            text(
                """
                DELETE FROM public.personnel_order_items
                WHERE item_id = :item_id AND order_id = :order_id
                """
            ),
            {"item_id": int(item_id), "order_id": int(order_id)},
        )
        # Avoid transient collisions on the order/item number uniqueness rule
        # while preserving the positive-number database check.
        conn.execute(
            text(
                """
                UPDATE public.personnel_order_items
                SET item_number = item_number + 1000000
                WHERE order_id = :order_id
                """
            ),
            {"order_id": int(order_id)},
        )
        conn.execute(
            text(
                """
                WITH numbered AS (
                    SELECT item_id, ROW_NUMBER() OVER (ORDER BY item_number ASC, item_id ASC) AS item_number
                    FROM public.personnel_order_items
                    WHERE order_id = :order_id
                )
                UPDATE public.personnel_order_items poi
                SET item_number = numbered.item_number
                FROM numbered
                WHERE poi.item_id = numbered.item_id
                """
            ),
            {"order_id": int(order_id)},
        )
        conn.execute(
            text("UPDATE public.personnel_orders SET updated_at = now() WHERE order_id = :order_id"),
            {"order_id": int(order_id)},
        )
        try:
            _mark_editorial_stale(conn, int(order_id))
        except Exception:
            pass
        advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)

    return get_personnel_order(int(order_id))


def update_personnel_order_item(
    *,
    order_id: int,
    item_id: int,
    item_type_code: Optional[str] = None,
    unresolved_subject: Optional[Dict[str, Any]] = None,
    employee_id: Optional[int] = None,
    effective_date: Optional[date] = None,
    period_start: Optional[date] = None,
    period_end: Optional[date] = None,
    payload: Optional[Dict[str, Any]] = None,
    item_number: Optional[int] = None,
    template_version_id: Optional[int] = None,
    actor_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    _require_available()

    updates: Dict[str, Any] = {}
    if item_type_code is not None:
        updates["item_type_code"] = _normalize_item_type(item_type_code)
    if employee_id is not None:
        updates["employee_id"] = int(employee_id)
    if unresolved_subject is not None:
        if employee_id is not None:
            raise PersonnelOrderValidationError("Specify either employee_id or unresolved_subject.")
        updates["employee_id"] = None
    if effective_date is not None:
        updates["effective_date"] = effective_date
    if period_start is not None:
        updates["period_start"] = period_start
    if period_end is not None:
        updates["period_end"] = period_end
    if payload is not None:
        updates["payload"] = json.dumps(payload)
    if item_number is not None:
        if int(item_number) < 1:
            raise PersonnelOrderValidationError("item_number must be positive.")
        updates["item_number"] = int(item_number)

    if not updates:
        raise PersonnelOrderValidationError("No fields provided for item update.")

    with engine.begin() as conn:
        scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[order_id])
        order = _fetch_order_row(conn, order_id)
        _ensure_order_editable(order)

        item_row = conn.execute(
            text(
                """
                SELECT item_id
                FROM public.personnel_order_items
                WHERE item_id = :item_id
                  AND order_id = :order_id
                """
            ),
            {"item_id": int(item_id), "order_id": int(order_id)},
        ).first()
        if item_row is None:
            raise PersonnelOrderItemNotFoundError(
                f"Personnel order item {item_id} not found for order {order_id}."
            )

        current_item = conn.execute(
            text(
                """
                SELECT item_id, item_number, item_type_code, employee_id, effective_date, period_start, period_end, payload
                FROM public.personnel_order_items
                WHERE item_id = :item_id
                  AND order_id = :order_id
                """
            ),
            {"item_id": int(item_id), "order_id": int(order_id)},
        ).mappings().one()

        merged_type = updates.get("item_type_code", current_item["item_type_code"])
        if str(merged_type) == "HIRE" and str(current_item["item_type_code"]) != "HIRE":
            raise PersonnelOrderValidationError("Пункт приёма создаётся только из электронного заявления.")
        merged_employee_id = updates.get("employee_id", current_item.get("employee_id"))
        merged_payload_raw = payload if payload is not None else current_item.get("payload")
        merged_payload = merged_payload_raw if isinstance(merged_payload_raw, dict) else {}
        if str(merged_type)=='HIRE' and payload is not None and 'hire_position_manual_forms' in payload:
            from app.services.personnel_order_hire_terms import normalize_hire_position_manual_forms
            try: merged_payload = {**merged_payload, 'hire_position_manual_forms': normalize_hire_position_manual_forms(payload['hire_position_manual_forms'])}
            except ValueError as exc: raise PersonnelOrderValidationError(str(exc)) from exc
        if str(merged_type)=='HIRE' and payload is not None and 'hire_basis' in payload:
            from app.services.personnel_order_hire_terms import normalize_hire_basis
            try: merged_payload={**merged_payload,'hire_basis':normalize_hire_basis(payload['hire_basis'])}
            except ValueError as exc: raise PersonnelOrderValidationError(str(exc)) from exc
            updates['payload']=json.dumps(merged_payload,ensure_ascii=False)
        if str(merged_type) == 'HIRE' and payload is not None and 'hire_details' in payload:
            from app.services.personnel_order_hire_terms import normalize_hire_details
            try: merged_payload = {**merged_payload, 'hire_details': normalize_hire_details(payload['hire_details'])}
            except ValueError as exc: raise PersonnelOrderValidationError(str(exc)) from exc
            updates['payload'] = json.dumps(merged_payload, ensure_ascii=False)
        if merged_employee_id is not None and int(merged_employee_id) != int(current_item.get("employee_id") or 0):
            from app.services.personnel_order_catalog_context import employee_catalog_context, snapshot_catalog_forms
            subject = employee_catalog_context(conn, int(merged_employee_id), updates.get("effective_date"))
            if subject is None:
                raise PersonnelOrderValidationError("EMPLOYEE_NOT_FOUND")
            recipient = merged_payload.get("allowance_recipient")
            if isinstance(recipient, dict) and recipient.get("assignment_id") is not None:
                owned = conn.execute(text("SELECT 1 FROM person_assignments a JOIN employees e ON e.person_id=a.person_id WHERE e.employee_id=:employee AND a.assignment_id=:assignment"),
                    {"employee": int(merged_employee_id), "assignment": recipient["assignment_id"]}).first()
                if owned is None:
                    raise PersonnelOrderValidationError("Выбранное назначение не принадлежит получателю доплаты.")
            merged_payload = dict(merged_payload)
            merged_payload.pop("unresolved_subject", None)
            for key in ("assignment_id", "job_code", "position_translation_status", "position_document_form_status"):
                merged_payload.pop(key, None)
            if str(merged_type) == "SUPPLEMENTARY_PAY":
                merged_payload.pop("position_id", None)
            merged_payload = snapshot_catalog_forms({**merged_payload, "source_employee_name": subject["full_name"]}, subject)
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)
        if str(merged_type) == "PERSONAL_DATA_CHANGE":
            from app.services.personnel_order_personal_data_contract import prepare_personal_data_payload
            try:merged_payload=prepare_personal_data_payload(conn,merged_payload,merged_employee_id,updates.get("effective_date",current_item.get("effective_date")),unresolved_subject)
            except ValueError as exc:raise PersonnelOrderValidationError(str(exc)) from exc
            updates["payload"]=json.dumps(merged_payload,ensure_ascii=False)
        if str(merged_type) == "EDUCATION_INFORMATION_CHANGE":
            from app.services.personnel_order_education_template_contract import prepare_education_payload
            try:
                merged_payload = prepare_education_payload(conn, merged_payload, merged_employee_id,
                    updates.get("effective_date", current_item.get("effective_date")), unresolved_subject)
            except ValueError as exc:
                raise PersonnelOrderValidationError(str(exc)) from exc
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)
        if str(merged_type) == "SERVICE_LENGTH_CHANGE":
            from app.services.personnel_order_service_length_contract import prepare_service_length_payload
            try:
                merged_payload = prepare_service_length_payload(conn, merged_payload, merged_employee_id,
                    updates.get("effective_date", current_item.get("effective_date")), unresolved_subject)
            except ValueError as exc:
                raise PersonnelOrderValidationError(str(exc)) from exc
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)
        if str(merged_type) == "QUALIFICATION_CATEGORY":
            from app.services.personnel_order_category_contract import prepare_category_payload
            current_date = conn.execute(text("SELECT effective_date FROM personnel_order_items WHERE item_id=:id"), {"id":item_id}).scalar_one()
            try:
                merged_payload = prepare_category_payload(conn,merged_payload,merged_employee_id,updates.get("effective_date",current_date),current_item.get("payload"))
            except ValueError as exc:
                raise PersonnelOrderValidationError(str(exc)) from exc
            updates["payload"] = json.dumps(merged_payload,ensure_ascii=False)
        template = None
        if template_version_id is not None:
            template = conn.execute(text("SELECT * FROM personnel_order_template_versions WHERE template_version_id=:id AND item_type_code=:code AND status='PUBLISHED' FOR SHARE"), {"id": template_version_id, "code": merged_type}).mappings().first()
            if template is None:
                raise PersonnelOrderValidationError("Выбранная опубликованная версия шаблона недоступна или не соответствует типу пункта.")
            from app.services.personnel_order_manual_draft_service import prepare_manual_item_payload
            current_date = conn.execute(text("SELECT effective_date FROM personnel_order_items WHERE item_id=:id"), {"id": item_id}).scalar_one()
            if str(merged_type) != "QUALIFICATION_CATEGORY":
                prepared_payload = prepare_manual_item_payload(conn, item_type_code=merged_type, employee_id=merged_employee_id, effective_date=updates.get("effective_date", current_date), period_start=period_start, period_end=period_end, item_payload=merged_payload, template_version_id=template_version_id)
                merged_payload = {**merged_payload, **prepared_payload} if str(merged_type) == "LEAVE.ANNUAL.GRANT" else prepared_payload
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)
        elif str(merged_type) != str(current_item["item_type_code"]):
            raise PersonnelOrderValidationError("При изменении типа пункта выберите опубликованный шаблон.")
        elif str(merged_type) == 'HIRE' and isinstance(merged_payload.get('hire_position_manual_forms'), dict):
            # Refresh generated wording for the editable HIRE position snapshot.
            # Keep the exact existing binding; repository upserts retain overrides.
            from app.services.personnel_order_item_templates import resolve_item_templates
            bound_order = conn.execute(text("SELECT * FROM personnel_orders WHERE order_id=:id"), {"id": order_id}).mappings().one()
            has_binding = bound_order.get("selected_template_version_id") is not None or conn.execute(
                text("SELECT EXISTS(SELECT 1 FROM personnel_order_template_applications WHERE order_id=:id)"), {"id": order_id}
            ).scalar_one()
            if has_binding:
                active_items = list(conn.execute(text("SELECT * FROM personnel_order_items WHERE order_id=:id AND item_status='ACTIVE' ORDER BY item_number,item_id"), {"id": order_id}).mappings())
                template = resolve_item_templates(conn, bound_order, active_items)[int(item_id)]
                template_version_id = int(template['template_version_id'])
        elif (merged_type in {"PERSONAL_DATA_CHANGE", "QUALIFICATION_CATEGORY", "SERVICE_LENGTH_CHANGE", "EDUCATION_INFORMATION_CHANGE"} or (merged_type in {"TRANSFER", "CONCURRENT_DUTY_START"}
              and isinstance(merged_payload.get("transfer" if merged_type == "TRANSFER" else "concurrent"), dict))):
            # Saving a bound point must refresh its text even when the user
            # keeps its exact template. Never select a current default here.
            bound_order = conn.execute(text("SELECT * FROM personnel_orders WHERE order_id=:id"), {"id": order_id}).mappings().one()
            has_binding = bound_order.get("selected_template_version_id") is not None or conn.execute(
                text("SELECT EXISTS(SELECT 1 FROM personnel_order_template_applications WHERE order_id=:id)"), {"id": order_id}
            ).scalar_one()
            if has_binding:
                from app.services.personnel_order_item_templates import resolve_item_templates
                active_items = list(conn.execute(text("SELECT * FROM personnel_order_items WHERE order_id=:id AND item_status='ACTIVE' ORDER BY item_number,item_id"), {"id": order_id}).mappings())
                template = resolve_item_templates(conn, bound_order, active_items)[int(item_id)]
                template_version_id = int(template["template_version_id"])
        if isinstance(merged_payload.get("document_position"), dict):
            from app.services.personnel_order_document_position import apply_document_position
            incoming = merged_payload["document_position"]
            context = {target: incoming.get(source) for source, target in (
                ("position_id", "document_position_id"), ("name", "position_name"),
                ("name_kk", "document_position_kk"), ("document_nominative_ru", "document_position_nominative_ru"),
                ("document_possessive_kk", "document_position_possessive_kk"))}
            previous_payload = current_item.get("payload") or {}
            base = {**merged_payload, "document_position": previous_payload.get("document_position")}
            merged_payload = apply_document_position(conn, base, context)
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)

        document_unit = merged_payload.get("document_org_unit")
        if isinstance(document_unit, dict) and isinstance(document_unit.get("draft"), dict):
            from app.services.personnel_order_document_department import apply_document_department
            previous = current_item.get("payload") or {}
            merged_payload = apply_document_department(conn, {**merged_payload,"document_org_unit":previous.get("document_org_unit")},
                {"document_department":document_unit["draft"],"document_org_unit_genitive_kk":document_unit.get("document_genitive_kk")})
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)
        manual = unresolved_subject if unresolved_subject is not None else (merged_payload.get("unresolved_subject") if merged_employee_id is None else None)
        if manual is not None:
            from app.services.personnel_order_manual_draft_service import prepare_manual_item_payload
            if template_version_id is None:
                from app.services.personnel_order_item_templates import resolve_item_templates
                bound_order = conn.execute(text("SELECT * FROM personnel_orders WHERE order_id=:id"), {"id": order_id}).mappings().one()
                has_applications = conn.execute(text("SELECT to_regclass('public.personnel_order_template_applications') IS NOT NULL")).scalar_one()
                has_binding = bound_order.get("selected_template_version_id") is not None or (has_applications and conn.execute(text("SELECT EXISTS(SELECT 1 FROM personnel_order_template_applications WHERE order_id=:id)"), {"id": order_id}).scalar_one())
                if has_binding:
                    active_items = list(conn.execute(text("SELECT * FROM personnel_order_items WHERE order_id=:id AND item_status='ACTIVE' ORDER BY item_number,item_id"), {"id": order_id}).mappings())
                    template_version_id = resolve_item_templates(conn, bound_order, active_items)[int(item_id)]["template_version_id"]
            prepared_payload = prepare_manual_item_payload(conn, item_type_code=merged_type, employee_id=None,
                unresolved_subject=manual, effective_date=updates.get("effective_date", current_item.get("effective_date")),
                period_start=updates.get("period_start", current_item.get("period_start")), period_end=updates.get("period_end", current_item.get("period_end")),
                item_payload=merged_payload, template_version_id=template_version_id)
            merged_payload = {**merged_payload, **prepared_payload}
            updates["payload"] = json.dumps(merged_payload, ensure_ascii=False)
        current_periods = conn.execute(
            text("SELECT effective_date, period_start, period_end FROM public.personnel_order_items WHERE item_id = :item_id"),
            {"item_id": int(item_id)},
        ).mappings().one()
        _validate_leave_draft_item(
            item_type_code=str(merged_type),
            employee_id=int(merged_employee_id) if merged_employee_id is not None else None,
            effective_date=updates.get("effective_date", current_periods["effective_date"]),
            period_start=updates.get("period_start", current_periods["period_start"]),
            period_end=updates.get("period_end", current_periods["period_end"]),
            payload=merged_payload,
        )

        from app.services.personnel_order_hire_from_person_service import validate_hire_item_identity

        if manual is None:
            validate_hire_item_identity(
                conn,
                item_type_code=str(merged_type or ""),
                employee_id=int(merged_employee_id) if merged_employee_id is not None else None,
                payload=merged_payload,
            )

        if employee_id is not None:
            _ensure_employee_exists(conn, employee_id)

        set_parts = []
        params: Dict[str, Any] = {
            "item_id": int(item_id),
            "order_id": int(order_id),
        }
        for column, value in updates.items():
            if column == "payload":
                set_parts.append("payload = CAST(:payload AS jsonb)")
                params["payload"] = value
            else:
                set_parts.append(f"{column} = :{column}")
                params[column] = value

        conn.execute(
            text(
                f"""
                UPDATE public.personnel_order_items
                SET {", ".join(set_parts)}
                WHERE item_id = :item_id
                  AND order_id = :order_id
                """
            ),
            params,
        )
        _validate_combined_rates(conn, int(order_id))
        if template is not None:
            from app.services.personnel_order_add_item_service import render_added_item
            render_added_item(conn, order_id=order_id, item_id=item_id, template=dict(template), actor_user_id=int(actor_user_id or order['created_by']))
            first_id = conn.execute(text("SELECT item_id FROM personnel_order_items WHERE order_id=:id AND item_status='ACTIVE' ORDER BY item_number,item_id LIMIT 1"), {"id": order_id}).scalar_one()
            if int(first_id) == int(item_id):
                conn.execute(text("UPDATE personnel_orders SET selected_template_version_id=:v WHERE order_id=:id"), {"v": template_version_id, "id": order_id})
            resolved_type = _resolve_header_type_from_items(conn, order_id, str(order['order_type_code']))
            conn.execute(text("UPDATE personnel_orders SET order_type_code=:type, document_revision=document_revision+1 WHERE order_id=:id"), {"type": resolved_type, "id": order_id})

        conn.execute(
            text(
                """
                UPDATE public.personnel_orders
                SET updated_at = now()
                WHERE order_id = :order_id
                """
            ),
            {"order_id": int(order_id)},
        )
        try:
            _mark_editorial_stale(conn, int(order_id), item_id=int(item_id))
        except Exception:
            pass
        advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)
        if template is None and str(merged_type) == ORDER_TYPE_HIRE and conn.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1 FROM public.personnel_applications
                    WHERE personnel_order_id = :order_id AND application_source = 'electronic'
                )
            """), {"order_id": int(order_id)}
        ).scalar_one():
            from app.services.personnel_orders_editorial.generation_service import generate_editorial

            generate_editorial(
                int(order_id), user_id=actor_user_id or order["created_by"],
                conn=conn, scope={"item_id": int(item_id)},
            )

    return get_personnel_order(int(order_id))


def upsert_personnel_order_localized_text(
    *,
    order_id: int,
    locale: str,
    title: Optional[str] = None,
    preamble: Optional[str] = None,
    body_text: Optional[str] = None,
    is_authoritative: Optional[bool] = None,
) -> Dict[str, Any]:
    _require_available()
    normalized_locale = _normalize_locale(locale)

    with engine.begin() as conn:
        scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[order_id])
        order = _fetch_order_row(conn, order_id)
        _ensure_order_editable(order)

        existing = conn.execute(
            text(
                """
                SELECT localized_text_id
                FROM public.personnel_order_localized_texts
                WHERE order_id = :order_id
                  AND locale = :locale
                """
            ),
            {"order_id": int(order_id), "locale": normalized_locale},
        ).scalar_one_or_none()

        if existing is None:
            conn.execute(
                text(
                    """
                    INSERT INTO public.personnel_order_localized_texts (
                        order_id,
                        locale,
                        title,
                        preamble,
                        body_text,
                        is_authoritative
                    )
                    VALUES (
                        :order_id,
                        :locale,
                        :title,
                        :preamble,
                        :body_text,
                        COALESCE(:is_authoritative, FALSE)
                    )
                    """
                ),
                {
                    "order_id": int(order_id),
                    "locale": normalized_locale,
                    "title": title,
                    "preamble": preamble,
                    "body_text": body_text,
                    "is_authoritative": is_authoritative,
                },
            )
        else:
            updates: Dict[str, Any] = {}
            if title is not None:
                updates["title"] = title
            if preamble is not None:
                updates["preamble"] = preamble
            if body_text is not None:
                updates["body_text"] = body_text
            if is_authoritative is not None:
                updates["is_authoritative"] = bool(is_authoritative)

            if not updates:
                raise PersonnelOrderValidationError("No fields provided for localized text update.")

            set_parts = [f"{column} = :{column}" for column in updates]
            set_parts.append("updated_at = now()")
            set_parts.append("render_version = render_version + 1")
            params = dict(updates)
            params["order_id"] = int(order_id)
            params["locale"] = normalized_locale

            conn.execute(
                text(
                    f"""
                    UPDATE public.personnel_order_localized_texts
                    SET {", ".join(set_parts)}
                    WHERE order_id = :order_id
                      AND locale = :locale
                    """
                ),
                params,
            )

        conn.execute(
            text(
                """
                UPDATE public.personnel_orders
                SET updated_at = now()
                WHERE order_id = :order_id
                """
            ),
            {"order_id": int(order_id)},
        )
        advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)

    return get_personnel_order(int(order_id))


def mark_personnel_order_ready_for_signature(*, order_id: int) -> Dict[str, Any]:
    _require_available()

    with engine.begin() as conn:
        order = _fetch_order_row(conn, order_id)
        assert_order_not_archived(order)
        if str(order["status"]) != ORDER_STATUS_DRAFT:
            raise PersonnelOrderConflictError(
                f"Only DRAFT orders can move to READY_FOR_SIGNATURE (current: {order['status']})."
            )
        _require_hire_approval_for_order(conn, order_id)
        _validate_registerable_order(conn, order)

    from app.services.personnel_orders_editorial_service import (
        PersonnelOrderReadyGateError,
        editorial_tables_available,
        evaluate_ready_gate,
    )

    if editorial_tables_available():
        problems = evaluate_ready_gate(int(order_id))
        if problems:
            try:
                from app.services.security_audit_service import write_security_event

                write_security_event(
                    event_type="READY_GATE_REJECTED",
                    success=False,
                    metadata={
                        "order_id": int(order_id),
                        "result": "READY_GATE_FAILED",
                        "problem_count": len(problems),
                        "problem_codes": sorted(
                            {str(p.get("code")) for p in problems if p.get("code")}
                        ),
                    },
                )
            except Exception:
                pass
            raise PersonnelOrderReadyGateError(problems)

    with engine.begin() as conn:
        scope_tokens = lock_personnel_order_evidence_scopes_tx(conn, order_ids=[order_id])
        order = _fetch_order_row(conn, order_id)
        assert_order_not_archived(order)
        if str(order["status"]) != ORDER_STATUS_DRAFT:
            raise PersonnelOrderConflictError(
                f"Only DRAFT orders can move to READY_FOR_SIGNATURE (current: {order['status']})."
            )
        _require_hire_approval_for_order(conn, order_id)
        conn.execute(
            text(
                """
                UPDATE public.personnel_orders
                SET status = :status,
                    updated_at = now()
                WHERE order_id = :order_id
                """
            ),
            {"order_id": int(order_id), "status": ORDER_STATUS_READY_FOR_SIGNATURE},
        )
        advance_personnel_order_evidence_scopes_tx(conn, tokens=scope_tokens)

    return get_personnel_order(int(order_id))


def register_personnel_order(
    *,
    order_id: int,
    target_status: str,
    order_number: Optional[str] = None,
    order_date: Optional[date] = None,
) -> Dict[str, Any]:
    _require_available()
    with engine.begin() as conn:
        register_personnel_order_tx(
            conn, order_id=order_id, target_status=target_status,
            order_number=order_number, order_date=order_date,
        )

    return get_personnel_order(int(order_id))
