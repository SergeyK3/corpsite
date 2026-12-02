"""Create one ordinary personnel-order draft from an approved application."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.security.admin_guard import evaluate_admin_access
from app.security.admin_permissions import HR_ENROLLMENT_MANAGER_CODE, has_admin_permission
from app.services.leave_application_visa_service import _can_view
from app.services.personnel_employee_application_service import EmployeeApplicationError
from app.services.personnel_orders_command_service import (
    create_personnel_order_draft_tx,
    create_personnel_order_item_tx,
)


ORDER_TYPE_BY_APPLICATION = {
    "LEAVE.ANNUAL.GRANT": "LEAVE.ANNUAL.GRANT",
    "LEAVE.UNPAID.REQUEST": "LEAVE.UNPAID.GRANT",
    "TRANSFER.REQUEST": "TRANSFER",
    "CONCURRENT_DUTY.REQUEST": "CONCURRENT_DUTY_START",
}


def can_prepare_leave_order(user: dict[str, Any]) -> bool:
    user_id = int(user["user_id"])
    return (
        evaluate_admin_access(user)
        or has_admin_permission(user_id, HR_ENROLLMENT_MANAGER_CODE)
    )


def _accessible_row(conn, user: dict[str, Any], application_id: int, *, lock: bool = False) -> dict[str, Any]:
    suffix = " FOR UPDATE" if lock else ""
    row = conn.execute(text("""
        SELECT application_id,owner_user_id,employee_id,type_code,status,revision,
               template_version_id,submitted_snapshot,submitted_at,visa_user_id,
               visa_route_code,visa_decided_by_user_id,visa_decided_at,
               substitute_consent_status,personnel_order_id
        FROM public.personnel_employee_application_drafts
        WHERE application_id=:id
    """ + suffix), {"id": application_id}).mappings().first()
    if row is None or not _can_view(conn, user, dict(row)):
        raise EmployeeApplicationError("APPLICATION_NOT_FOUND", "Заявление недоступно.", status=404)
    return dict(row)


def order_action_state(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        row = _accessible_row(conn, user, application_id)
        order_id = row["personnel_order_id"]
        return {
            "can_prepare_personnel_order": row["type_code"] in ORDER_TYPE_BY_APPLICATION
                and row["status"] == "VISA_APPROVED" and can_prepare_leave_order(user),
            "personnel_order_id": int(order_id) if order_id is not None else None,
        }


def _approved_snapshot(conn, row: dict[str, Any]) -> tuple[dict[str, Any], str, date, date]:
    snapshot = row["submitted_snapshot"]
    if (row["status"] != "VISA_APPROVED" or not isinstance(snapshot, dict)
            or row["visa_decided_at"] is None or row["visa_user_id"] is None
            or row["visa_decided_by_user_id"] != row["visa_user_id"]):
        raise EmployeeApplicationError("POSITIVE_VISA_REQUIRED", "Нужна положительная виза по отправленной версии заявления.", status=409)
    visa_event = conn.execute(text("""
        SELECT 1 FROM public.personnel_employee_application_events
        WHERE application_id=:id AND event_code='visa_approved'
          AND actor_user_id=:reviewer AND submitted_snapshot=CAST(:snapshot AS jsonb)
        LIMIT 1
    """), {"id": row["application_id"], "reviewer": row["visa_user_id"],
           "snapshot": json.dumps(snapshot, ensure_ascii=False)}).first()
    if visa_event is None:
        raise EmployeeApplicationError("VISA_VERSION_MISMATCH", "Виза не относится к текущей отправленной версии заявления.", status=409)
    if snapshot.get("type_code") != row["type_code"] or snapshot.get("template_version_id") != row["template_version_id"]:
        raise EmployeeApplicationError("APPLICATION_VERSION_MISMATCH", "Тип или шаблон заявления изменён после отправки.", status=409)
    order_type = ORDER_TYPE_BY_APPLICATION.get(row["type_code"])
    if order_type is None:
        raise EmployeeApplicationError("ORDER_TYPE_UNSUPPORTED", "Для этого вида заявления нет кадрового приказа.", status=422)
    try:
        start = date.fromisoformat(str(snapshot["leave_start_date"]))
        end = date.fromisoformat(str(snapshot["leave_end_date"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise EmployeeApplicationError("APPLICATION_DATES_MISSING", "В отправленной версии нет даты заявления.", status=409) from exc
    if end < start:
        raise EmployeeApplicationError("APPLICATION_DATES_INVALID", "Даты в отправленной версии некорректны.", status=409)
    context = snapshot.get("context_snapshot") or {}
    if (context.get("employee_id") != row["employee_id"]
            or not snapshot.get("org_unit_id")
            or (snapshot.get("substitute") is not None and row["substitute_consent_status"] != "APPROVED")):
        raise EmployeeApplicationError("APPLICATION_SNAPSHOT_INVALID", "Данные сотрудника, подразделения или согласия замещающего не совпадают с отправленной версией.", status=409)
    return snapshot, order_type, start, end


def _transfer_payload(snapshot: dict[str, Any], *, start: date, end: date,
                      application_id: int, basis_date: date) -> dict[str, Any]:
    """Validate the immutable submitted destination before creating the order."""
    from app.services.personnel_order_transfer_contract import transfer_values
    details = snapshot.get("transfer_details")
    if start != end or not isinstance(details, dict):
        raise EmployeeApplicationError("TRANSFER_SNAPSHOT_INVALID", "В завизированной версии нет единственной даты перевода и реквизитов назначения.", status=409)
    try:
        org_unit_id, position_id = int(details["org_unit_id"]), int(details["position_id"])
        if org_unit_id <= 0 or position_id <= 0:
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise EmployeeApplicationError("TRANSFER_SNAPSHOT_INVALID", "В завизированной версии нет выбранных подразделения и должности.", status=409) from exc
    from app.services.personnel_order_unpaid_leave_contract import format_leave_date
    transfer = {
        "org_unit_ru": details.get("org_unit_ru"), "org_unit_kk": details.get("org_unit_kk"),
        "position_ru": details.get("position_ru"), "position_kk": details.get("position_kk"),
        "rate": details.get("rate"),
        "basis_ru": f"личное заявление №{application_id} от {format_leave_date(basis_date, 'ru')}",
        "basis_kk": f"{format_leave_date(basis_date, 'kk')} күнгі №{application_id} жеке өтініш",
    }
    try:
        transfer_values(transfer)
    except ValueError as exc:
        raise EmployeeApplicationError("TRANSFER_SNAPSHOT_INVALID", str(exc), status=409) from exc
    return {"transfer": transfer, "to_org_unit_id": org_unit_id, "to_position_id": position_id,
            "to_org_unit_name": {"ru": transfer["org_unit_ru"], "kk": transfer["org_unit_kk"]},
            "to_position_name": {"ru": transfer["position_ru"], "kk": transfer["position_kk"]},
            "to_rate": str(transfer["rate"])}


def _concurrent_payload(conn, snapshot: dict[str, Any], *, employee_id: int,
                        start: date, end: date, application_id: int,
                        basis_date: date) -> dict[str, Any]:
    """Copy the submitted placement and rates, checking its selected assignment."""
    from app.services.personnel_order_russian_reference_forms import russian_reference_case
    from app.services.personnel_order_unpaid_leave_contract import format_leave_date

    details = snapshot.get("concurrent_details")
    if start != end or not isinstance(details, dict):
        raise EmployeeApplicationError("CONCURRENT_SNAPSHOT_INVALID", "В завизированной версии нет даты и данных совмещения.", status=409)
    try:
        assignment_id = int(details["base_assignment_id"])
        unit_id = int(details["org_unit_id"])
        position_id = int(details["position_id"])
        base_rate = Decimal(str(details["base_rate"]))
        extra_rate = Decimal(str(details["additional_rate"]))
        total_rate = Decimal(str(details["total_rate"]))
        if (min(assignment_id, unit_id, position_id) <= 0 or
                not all(x.is_finite() for x in (base_rate, extra_rate, total_rate)) or
                base_rate <= 0 or extra_rate <= 0 or total_rate != base_rate + extra_rate):
            raise ValueError
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise EmployeeApplicationError("CONCURRENT_SNAPSHOT_INVALID", "В завизированной версии некорректны назначение или ставки.", status=409) from exc
    assignment = conn.execute(text("""
        SELECT pa.rate FROM public.person_assignments pa
        JOIN public.employees e ON e.person_id=pa.person_id
        WHERE e.employee_id=:employee_id AND pa.assignment_id=:assignment_id
          AND pa.active_flag IS TRUE AND pa.lifecycle_status='active'
    """), {"employee_id": employee_id, "assignment_id": assignment_id}).mappings().first()
    if assignment is None or Decimal(str(assignment["rate"])) != base_rate:
        raise EmployeeApplicationError("BASE_ASSIGNMENT_CHANGED", "Выбранное назначение или его ставка изменились после отправки заявления.", status=409)
    for field in ("org_unit_ru", "org_unit_kk", "position_ru", "position_kk"):
        if not str(details.get(field) or "").strip():
            raise EmployeeApplicationError("CONCURRENT_SNAPSHOT_INVALID", "В завизированной версии нет названий подразделения или должности RU/KK.", status=409)
    forms_ru = snapshot["context_snapshot"]["employee"].get("document_forms_ru") or {}
    forms_kk = snapshot["context_snapshot"]["employee"].get("document_forms_kk") or {}
    concurrent = {
        "base_assignment_id": assignment_id,
        "base_rate": str(base_rate),
        "org_unit_id": unit_id, "position_id": position_id,
        "org_unit_ru": details["org_unit_ru"], "org_unit_kk": details["org_unit_kk"],
        "position_ru": details["position_ru"], "position_kk": details["position_kk"],
        "org_unit_genitive_ru": russian_reference_case(details["org_unit_ru"], "genitive"),
        "position_genitive_ru": russian_reference_case(details["position_ru"], "genitive"),
        "employee_dative_ru": forms_ru.get("employee_full_name_dative_ru") or "",
        "employee_dative_kk": forms_kk.get("employee_full_name_dative_kk") or "",
        "rate": str(extra_rate), "total_rate": str(total_rate),
        "basis_ru": f"личное заявление №{application_id} от {format_leave_date(basis_date, 'ru')}",
        "basis_kk": f"{format_leave_date(basis_date, 'kk')} күнгі №{application_id} жеке өтініш",
    }
    return {"concurrent": concurrent, "base_assignment_id": assignment_id,
            "concurrent_rate": str(extra_rate), "total_rate": str(total_rate)}


def create_order_from_approved_application(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    if not can_prepare_leave_order(user):
        raise EmployeeApplicationError("PERSONNEL_ORDER_PREPARE_FORBIDDEN", "Нет права подготовки кадровых приказов.", status=403)
    actor = int(user["user_id"])
    with engine.begin() as conn:
        # The application row serializes simultaneous clicks and owns the single link.
        row = _accessible_row(conn, user, application_id, lock=True)
        snapshot, order_type, start, end = _approved_snapshot(conn, row)
        if row["personnel_order_id"] is not None:
            order_id = int(row["personnel_order_id"])
            return {"order_id": order_id, "created": False, "order_type_code": order_type}

        employee = snapshot["context_snapshot"].get("employee") or {}
        position = employee.get("position") or {}
        unit = employee.get("org_unit") or {}
        if not employee.get("fio") or not unit.get("name") or not position.get("name"):
            raise EmployeeApplicationError("APPLICATION_REQUISITES_MISSING", "В завизированной версии не хватает ФИО, должности или подразделения.", status=409)
        basis_date = row["submitted_at"].date().isoformat()
        source_url = f"/profile/orders?visa_application_id={application_id}"
        basis = {"kind": "PERSONAL_APPLICATION", "date": basis_date,
                 "number": str(application_id), "application_id": application_id, "url": source_url}
        payload: dict[str, Any] = {
            "source_employee_name": employee["fio"],
            "source_position_name": position["name"],
            "source_org_unit_name": unit["name"],
            "position_title_kk": position.get("name_kk") or "",
            "org_unit_title_kk": unit.get("name_kk") or "",
            "org_unit_id": int(snapshot["org_unit_id"]),
            "document_forms_ru": employee.get("document_forms_ru") or {},
            "document_forms_kk": employee.get("document_forms_kk") or {},
            "application_date": basis_date,
            "application_number": str(application_id),
            "basis": basis,
            "source_application": {"application_id": application_id, "url": source_url,
                                   "submitted_revision": snapshot.get("revision")},
        }
        if order_type == "CONCURRENT_DUTY_START":
            payload.update(_concurrent_payload(conn, snapshot, employee_id=int(row["employee_id"]),
                start=start, end=end, application_id=application_id, basis_date=row["submitted_at"].date()))
        elif order_type == "TRANSFER":
            payload.update(_transfer_payload(snapshot, start=start, end=end,
                application_id=application_id, basis_date=row["submitted_at"].date()))
        elif order_type == "LEAVE.UNPAID.GRANT":
            days = (end - start).days + 1
            payload["leave"] = {"period_type": "SINGLE_DAY" if start == end else "CONTINUOUS_RANGE",
                                "start": start.isoformat(), "end": end.isoformat(), "days": days}
        else:
            days = (end - start).days + 1
            payload.update({"leave_start": start.isoformat(), "leave_end": end.isoformat(),
                            "leave_days": days})
        order_id = create_personnel_order_draft_tx(
            conn, created_by=actor, order_number=f"ПРОЕКТ-ЗАЯВЛЕНИЕ-{application_id}",
            order_date=row["visa_decided_at"].date(), order_type_code=order_type,
            storage_json={"source_application": {"application_id": application_id,
                                                  "url": source_url,
                                                  "submitted_revision": snapshot.get("revision")}},
        )
        if order_type == "CONCURRENT_DUTY_START":
            selected = conn.execute(text("""
                SELECT v.template_version_id FROM public.personnel_order_templates t
                JOIN public.personnel_order_template_versions v ON v.template_id=t.template_id
                WHERE t.item_type_code='CONCURRENT_DUTY_START'
                  AND t.name_ru='О совмещении (простой, как по доп ставке)'
                  AND t.is_default IS TRUE AND v.status='PUBLISHED'
                FOR SHARE OF v
            """)).scalars().all()
            if len(selected) != 1:
                raise EmployeeApplicationError("CONCURRENT_TEMPLATE_UNAVAILABLE", "Опубликованный шаблон приказа о совмещении недоступен.", status=409)
            conn.execute(text("""UPDATE public.personnel_orders
                                 SET selected_template_version_id=:version_id WHERE order_id=:order_id"""),
                         {"version_id": selected[0], "order_id": order_id})
        conn.execute(text("""UPDATE public.personnel_orders SET basis_summary=:basis
                             WHERE order_id=:order_id"""),
                     {"basis": f"Заявление №{application_id} от {basis_date}", "order_id": order_id})
        item_id = create_personnel_order_item_tx(
            conn, order_id=order_id, item_type_code=order_type,
            effective_date=start, employee_id=int(row["employee_id"]), payload=payload,
        )
        conn.execute(text("""
            INSERT INTO public.personnel_order_item_bases
              (order_item_id,basis_type,subject_employee_id,document_date,document_number)
            VALUES (:item_id,'PERSONAL_APPLICATION',:employee_id,:document_date,:document_number)
        """), {"item_id": item_id, "employee_id": int(row["employee_id"]),
               "document_date": row["submitted_at"].date(),
               "document_number": str(application_id)})
        if order_type != "TRANSFER":
            conn.execute(text("""UPDATE public.personnel_order_items
                                 SET period_start=:start,period_end=:end WHERE item_id=:item_id"""),
                         {"start": start, "end": end, "item_id": item_id})
        if order_type == "TRANSFER":
            from app.services.personnel_orders_editorial.generation_service import generate_editorial
            generate_editorial(order_id, user_id=actor, conn=conn)
        conn.execute(text("""UPDATE public.personnel_employee_application_drafts
                             SET personnel_order_id=:order_id,updated_at=now()
                             WHERE application_id=:id"""),
                     {"order_id": order_id, "id": application_id})
        conn.execute(text("""INSERT INTO public.personnel_employee_application_events
                             (application_id,actor_user_id,event_code,submitted_snapshot)
                             VALUES (:id,:actor,'personnel_order_draft_created',CAST(:snapshot AS jsonb))"""),
                     {"id": application_id, "actor": actor,
                      "snapshot": json.dumps(snapshot, ensure_ascii=False)})
        conn.execute(text("""INSERT INTO public.audit_log
                             (actor_user_id,entity,entity_id,action,after_data)
                             VALUES (:actor,'personnel_employee_application',:id,
                                     'personnel_order_draft_created',CAST(:data AS jsonb))"""),
                     {"actor": actor, "id": application_id,
                      "data": json.dumps({"order_id": order_id, "order_type_code": order_type})})
    return {"order_id": order_id, "created": True, "order_type_code": order_type}
