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
    "SUPPLEMENTARY_PAY.REQUEST": "SUPPLEMENTARY_PAY",
    "LEAVE.CHILDCARE.REQUEST": "LEAVE.CHILDCARE.GRANT",
    "MATERIAL_ASSISTANCE.REQUEST": "MATERIAL_ASSISTANCE",
}


def _replacement_name_form(full_name: str, *, locale: str, case: str) -> str:
    """Derive only unambiguous three-part Russian-style names for this pay route.

    An explicit document form still takes precedence. Unknown names stay empty
    so the order contract continues to request a reviewed form.
    """
    parts = str(full_name or "").strip().split()
    if len(parts) != 3 or case not in {"dative", "genitive"}:
        return ""
    last, first, middle = parts
    male = middle.endswith(("ович", "евич"))
    female = middle.endswith(("овна", "евна"))
    if not (male or female):
        return ""
    if locale == "kk":
        if female and case == "dative":
            return full_name.strip() + "ға"
        if female and case == "genitive":
            return full_name.strip() + "ның"
        if male and case == "genitive":
            return full_name.strip() + "тің"
        return ""
    if locale != "ru":
        return ""
    def surname(value: str) -> str:
        pieces = value.split("-")
        result = []
        for piece in pieces:
            if piece in {"Ли", "Ким", "Цой", "Шевченко"}:
                result.append(piece)
            elif male and piece.endswith(("ов", "ев", "ин")):
                result.append(piece + ("у" if case == "dative" else "а"))
            elif female and piece.endswith(("ова", "ева", "ина")):
                result.append(piece[:-1] + "ой")
            else:
                return ""
        return "-".join(result)
    last = surname(last)
    if not last:
        return ""
    if male:
        if first.endswith("ей"):
            first = first[:-2] + ("ею" if case == "dative" else "ея")
        elif first.endswith("ий"):
            first = first[:-2] + ("ию" if case == "dative" else "ия")
        elif first.endswith("й"):
            first = first[:-1] + ("ю" if case == "dative" else "я")
        elif first[-1] in "бвгджзклмнпрстфхцчшщ":
            first += "у" if case == "dative" else "а"
        else:
            return ""
        middle += "у" if case == "dative" else "а"
    else:
        if first.endswith("ия"):
            first = first[:-1] + "и"
        elif first.endswith("а"):
            first = first[:-1] + ("ы" if case == "genitive" else "е")
        elif first.endswith("я"):
            first = first[:-1] + ("и" if case == "genitive" else "е")
        elif first[-1] not in "бвгджзклмнпрстфхцчшщ" and not first.endswith(("е", "и", "о", "у", "ы", "ю")):
            return ""
        middle = middle[:-1] + ("ы" if case == "genitive" else "е")
    return " ".join((last, first, middle))


def _cessation_ablative_kk(employee: dict[str, Any]) -> str:
    """Conservative fallback for a clear three-part name; explicit form wins."""
    from app.services.personnel_order_kazakh_name import document_name_kk
    source = document_name_kk(employee.get("fio") or "", name=employee)
    parts = source.split()
    if len(parts) != 3 or "-" in parts[-1] or not parts[-1].endswith(("ов", "ев", "ин", "ова", "ева", "ина")):
        return ""
    surname = parts[-1]
    lower = surname.lower()
    vowels = "аәеёиіоуұүуыэюя"
    front_vowels = "әөүіеёэю"
    stem = surname[:-2] if lower.endswith(("ов", "ев")) else surname
    last_vowel = next((letter for letter in reversed(stem.lower()) if letter in vowels), "")
    front = lower.endswith("ин") or last_vowel in front_vowels
    last = lower[-1]
    suffix = ("нен" if front else "нан") if last in "мнң" else (
        ("тен" if front else "тан") if last in "пфкқтсшхцчбвгғд" else ("ден" if front else "дан"))
    return " ".join((*parts[:-1], surname + suffix))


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
    if row["type_code"] == "CONCURRENT_DUTY.REQUEST" and isinstance(snapshot.get("concurrent_details"), dict) \
            and isinstance(snapshot["concurrent_details"].get("cessation"), dict):
        order_type = "CONCURRENT_DUTY_END"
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


def _cessation_payload(conn, snapshot: dict[str, Any], *, employee_id: int,
                       stop: date, application_id: int, basis_date: date) -> dict[str, Any]:
    from app.services.personnel_employee_application_service import _cessation_details
    from app.services.personnel_order_concurrent_end_contract import cessation_values
    from app.services.personnel_order_russian_reference_forms import russian_reference_case
    from app.services.personnel_order_unpaid_leave_contract import format_leave_date

    details = snapshot.get("concurrent_details") or {}
    selected = details.get("cessation") or {}
    source_id = selected.get("source_order_item_id")
    if not source_id or selected.get("cessation_date") != stop.isoformat():
        raise EmployeeApplicationError("CESSATION_SNAPSHOT_INVALID", "В завизированной версии нет выбранного совмещения или даты.", status=409)
    current = _cessation_details(conn, employee_id,
        source_order_item_id=int(source_id), cessation_date=stop)
    if current != details:
        raise EmployeeApplicationError("CESSATION_SOURCE_CHANGED", "Назначения или выбранное совмещение изменились после отправки заявления.", status=409)
    employee = snapshot["context_snapshot"]["employee"]
    forms_ru = employee.get("document_forms_ru") or {}
    forms_kk = employee.get("document_forms_kk") or {}
    concurrent = {
        "source_order_item_id": int(source_id),
        "source_order_id": selected["source_order_id"],
        "source_order_number": selected["source_order_number"],
        "source_order_date": selected["source_order_date"],
        "position_ru": details["position_ru"], "position_kk": details["position_kk"],
        "org_unit_ru": details["org_unit_ru"], "org_unit_kk": details["org_unit_kk"],
        "position_genitive_ru": details.get("position_genitive_ru") or
            russian_reference_case(details["position_ru"], "genitive"),
        "org_unit_genitive_ru": details.get("org_unit_genitive_ru") or
            russian_reference_case(details["org_unit_ru"], "genitive"),
        "employee_genitive_ru": forms_ru.get("employee_full_name_genitive_ru") or
            _replacement_name_form(employee["fio"], locale="ru", case="genitive"),
        "employee_ablative_kk": forms_kk.get("employee_full_name_ablative_kk") or
            _cessation_ablative_kk(employee),
        "rate": details["additional_rate"],
        "remaining_rate": selected["remaining_rate"],
        "basis_ru": f"личное заявление №{application_id} от {format_leave_date(basis_date, 'ru')}",
        "basis_kk": f"{format_leave_date(basis_date, 'kk')} күнгі №{application_id} жеке өтініш",
    }
    try:
        cessation_values(concurrent, stop.isoformat())
    except ValueError as exc:
        raise EmployeeApplicationError("CESSATION_REQUISITES_MISSING", str(exc), status=409) from exc
    return {"concurrent": concurrent, "concurrent_rate": details["additional_rate"],
            "remaining_rate": selected["remaining_rate"],
            "base_assignment_id": details.get("base_assignment_id")}


_PAY_ORDER_NAMES = {
    "MANUAL": "О совмещении (О замещении на время отпуска как доплата)",
    "RECIPIENT_BASE_SALARY": "О совмещении (простой, о замещении на время отпуска, как % доплаты)",
}


def _replacement_pay_payload(conn, snapshot: dict[str, Any], *, employee_id: int,
                             start: date, end: date, application_id: int,
                             basis_date: date) -> tuple[dict[str, Any], str]:
    """Validate the submitted pay basis and select the matching order variant."""
    from app.services.personnel_order_russian_reference_forms import russian_reference_case
    from app.services.personnel_order_unpaid_leave_contract import format_leave_date
    from app.services.personnel_order_replacement_contract import replacement_values
    from app.services.personnel_order_service_area_contract import values as service_area_values

    details = snapshot.get("concurrent_details") or {}
    replacement = details.get("replacement") or {}
    allowance = details.get("allowance") or {}
    basis_type = allowance.get("basis_type")
    version = conn.execute(text("""
        SELECT t.name_ru,v.body_ru,v.body_kk FROM public.personnel_application_template_versions v
        JOIN public.personnel_application_templates t ON t.template_id=v.template_id
        WHERE v.version_id=:id
    """), {"id": snapshot["template_version_id"]}).mappings().first()
    expected_name = _PAY_ORDER_NAMES.get(basis_type)
    token = "{{own_salary_basis}}" if basis_type == "RECIPIENT_BASE_SALARY" else "{{allowance_basis}}"
    if (not expected_name or version is None or version["name_ru"] != expected_name
            or token not in version["body_ru"] or token not in version["body_kk"]):
        raise EmployeeApplicationError("PAY_VARIANT_MISMATCH", "Вид доплаты в отправленном заявлении не соответствует шаблону приказа.", status=409)
    try:
        assignment_id = int(details["base_assignment_id"])
        base_rate = Decimal(str(details["base_rate"]))
        percent = Decimal(str(allowance["percent"]))
        if (assignment_id <= 0 or not base_rate.is_finite() or base_rate <= 0
                or not percent.is_finite() or percent <= 0
                or (basis_type == "RECIPIENT_BASE_SALARY" and percent not in (25, 50))
                or end < start):
            raise ValueError
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise EmployeeApplicationError("PAY_SNAPSHOT_INVALID", "В отправленном заявлении некорректны назначение, срок или процент доплаты.", status=409) from exc
    assignment = conn.execute(text("""
        SELECT pa.rate,p.name position_ru,p.name_kk position_kk,
               ou.name org_unit_ru,ou.name_kk org_unit_kk
        FROM public.person_assignments pa
        JOIN public.employees e ON e.person_id=pa.person_id
        JOIN public.position_directory p ON p.position_id=pa.position_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
        WHERE e.employee_id=:employee AND pa.assignment_id=:assignment
          AND pa.active_flag IS TRUE AND pa.lifecycle_status='active'
    """), {"employee": employee_id, "assignment": assignment_id}).mappings().first()
    if assignment is None or Decimal(str(assignment["rate"])) != base_rate:
        raise EmployeeApplicationError("BASE_ASSIGNMENT_CHANGED", "Выбранное основное назначение или его ставка изменились после отправки заявления.", status=409)
    employee = (snapshot.get("context_snapshot") or {}).get("employee") or {}
    forms_ru = employee.get("document_forms_ru") or {}
    forms_kk = employee.get("document_forms_kk") or {}
    concurrent = {
        "employee_dative_ru": forms_ru.get("employee_full_name_dative_ru") or _replacement_name_form(employee.get("fio"), locale="ru", case="dative"),
        "employee_dative_kk": forms_kk.get("employee_full_name_dative_kk") or _replacement_name_form(employee.get("fio"), locale="kk", case="dative"),
        "basis_ru": f"личное заявление №{application_id} от {format_leave_date(basis_date, 'ru')}",
        "basis_kk": f"{format_leave_date(basis_date, 'kk')} күнгі №{application_id} жеке өтініш",
        "base_assignment_id": assignment_id,
        "position_ru": details.get("position_ru") or "",
        "position_kk": details.get("position_kk") or "",
        "org_unit_ru": details.get("org_unit_ru") or "",
        "org_unit_kk": details.get("org_unit_kk") or "",
        "position_genitive_ru": details.get("position_genitive_ru") or replacement.get("position_genitive_ru") or russian_reference_case(details.get("position_ru") or "", "genitive"),
        "org_unit_genitive_ru": details.get("org_unit_genitive_ru") or replacement.get("org_unit_genitive_ru") or russian_reference_case(details.get("org_unit_ru") or "", "genitive"),
    }
    replaced = {**replacement,
                "employee_genitive_ru": replacement.get("employee_genitive_ru") or _replacement_name_form(replacement.get("employee_name_ru"), locale="ru", case="genitive"),
                "employee_genitive_kk": replacement.get("employee_genitive_kk") or _replacement_name_form(replacement.get("employee_name_kk"), locale="kk", case="genitive"),
                "mode": "PAY", "term_type": "DATE", "end_date": end.isoformat(),
                "allowance_percent": str(percent),
                "allowance_basis_ru": allowance.get("basis_ru") or "",
                "allowance_basis_kk": allowance.get("basis_kk") or ""}
    replaced["position_genitive_ru"] = replaced.get("position_genitive_ru") or russian_reference_case(replaced.get("position_ru") or "", "genitive")
    replaced["org_unit_genitive_ru"] = replaced.get("org_unit_genitive_ru") or russian_reference_case(replaced.get("org_unit_ru") or "", "genitive")
    recipient = {key: assignment[key] or "" for key in
                 ("position_ru", "position_kk", "org_unit_ru", "org_unit_kk")}
    recipient["org_unit_genitive_ru"] = russian_reference_case(assignment["org_unit_ru"], "genitive")
    try:
        if basis_type == "RECIPIENT_BASE_SALARY":
            service_area_values(concurrent, replaced, start.isoformat(), recipient)
        else:
            replacement_values(concurrent, replaced, start.isoformat(), "PAY")
    except ValueError as exc:
        raise EmployeeApplicationError("PAY_REQUISITES_MISSING", str(exc), status=409) from exc
    return {"concurrent": concurrent, "replacement": replaced,
            "allowance_recipient": recipient, "base_assignment_id": assignment_id}, expected_name


def create_order_from_approved_application(user: dict[str, Any], application_id: int,
                                           *, amount_tenge: Decimal | None = None) -> dict[str, Any]:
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

        if order_type == "MATERIAL_ASSISTANCE":
            try:
                amount = Decimal(str(amount_tenge))
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise EmployeeApplicationError("MATERIAL_AMOUNT_REQUIRED", "Укажите сумму материальной помощи.", status=422) from exc
            if not amount.is_finite() or amount <= 0 or amount > 999999999 or amount.as_tuple().exponent < -2:
                raise EmployeeApplicationError("MATERIAL_AMOUNT_INVALID", "Укажите положительную сумму в тенге, не более двух знаков после запятой.", status=422)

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
            "document_forms_ru": dict(employee.get("document_forms_ru") or {}),
            "document_forms_kk": dict(employee.get("document_forms_kk") or {}),
            "application_date": basis_date,
            "application_number": str(application_id),
            "basis": basis,
            "source_application": {"application_id": application_id, "url": source_url,
                                   "submitted_revision": snapshot.get("revision")},
        }
        if order_type == "MATERIAL_ASSISTANCE":
            payload["material_assistance"] = {"amount_tenge": str(amount)}
            payload["position_document_possessive_kk"] = position.get("document_possessive_kk") or ""
            for locale in ("ru", "kk"):
                key = f"employee_full_name_dative_{locale}"
                if not payload[f"document_forms_{locale}"].get(key):
                    payload[f"document_forms_{locale}"][key] = _replacement_name_form(employee["fio"], locale=locale, case="dative")
            unit_form = str((employee.get("document_forms_kk") or {}).get("org_unit_document_genitive_kk") or "").strip()
            if not unit_form:
                unit_form = conn.execute(text("""
                    SELECT document_genitive_kk FROM public.org_units WHERE unit_id=:id
                """), {"id": int(snapshot["org_unit_id"])}).scalar() or ""
            # The agreed wording for unit 56 is scoped to this draft; the directory stays untouched.
            if not unit_form and int(snapshot["org_unit_id"]) == 56:
                unit_form = "Адами ресурстарды басқару бөлімінің"
            payload["document_forms_kk"]["org_unit_document_genitive_kk"] = unit_form
        pay_order_name = None
        if order_type == "CONCURRENT_DUTY_START":
            if (snapshot.get("concurrent_details") or {}).get("allowance"):
                pay_payload, pay_order_name = _replacement_pay_payload(
                    conn, snapshot, employee_id=int(row["employee_id"]), start=start, end=end,
                    application_id=application_id, basis_date=row["submitted_at"].date())
                payload.update(pay_payload)
            else:
                payload.update(_concurrent_payload(conn, snapshot, employee_id=int(row["employee_id"]),
                    start=start, end=end, application_id=application_id, basis_date=row["submitted_at"].date()))
        elif order_type == "CONCURRENT_DUTY_END":
            payload.update(_cessation_payload(conn, snapshot, employee_id=int(row["employee_id"]),
                stop=start, application_id=application_id, basis_date=row["submitted_at"].date()))
        elif order_type == "TRANSFER":
            payload.update(_transfer_payload(snapshot, start=start, end=end,
                application_id=application_id, basis_date=row["submitted_at"].date()))
        elif order_type == "SUPPLEMENTARY_PAY":
            details = snapshot.get("application_details") or {}
            forms_ru = employee.get("document_forms_ru") or {}
            forms_kk = employee.get("document_forms_kk") or {}
            payload["allowance"] = {
                "percent": details.get("percent"),
                "basis_ru": details.get("basis_ru"), "basis_kk": details.get("basis_kk"),
                "employee_dative_ru": forms_ru.get("employee_full_name_dative_ru") or "",
                "employee_dative_kk": forms_kk.get("employee_full_name_dative_kk") or "",
            }
            payload["allowance_recipient"] = {
                "position_ru": position.get("name") or "", "position_kk": position.get("name_kk") or "",
                "org_unit_ru": unit.get("name") or "", "org_unit_kk": unit.get("name_kk") or "",
            }
        elif order_type == "LEAVE.CHILDCARE.GRANT":
            details = snapshot.get("application_details") or {}
            payload.update({"leave_start": start.isoformat(), "leave_end": end.isoformat(),
                            "leave_days": (end - start).days + 1,
                            "org_unit_name": unit.get("name") or "", "position_name": position.get("name") or ""})
            payload["basis"]["birth_certificate"] = {
                "date": details.get("birth_certificate_date"),
                "number": details.get("birth_certificate_number"),
            }
        elif order_type == "LEAVE.UNPAID.GRANT":
            days = (end - start).days + 1
            payload["leave"] = {"period_type": "SINGLE_DAY" if start == end else "CONTINUOUS_RANGE",
                                "start": start.isoformat(), "end": end.isoformat(), "days": days}
        elif order_type == "MATERIAL_ASSISTANCE":
            pass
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
        if order_type == "MATERIAL_ASSISTANCE":
            selected = conn.execute(text("""
                SELECT v.template_version_id FROM public.personnel_order_templates t
                JOIN public.personnel_order_template_versions v ON v.template_id=t.template_id
                WHERE t.item_type_code='MATERIAL_ASSISTANCE' AND t.is_default IS TRUE
                  AND v.status='PUBLISHED'
                FOR SHARE OF v
            """)).scalars().all()
            if len(selected) != 1:
                raise EmployeeApplicationError("MATERIAL_TEMPLATE_UNAVAILABLE", "Опубликованный основной вариант приказа о материальной помощи недоступен.", status=409)
            conn.execute(text("""UPDATE public.personnel_orders
                                 SET selected_template_version_id=:version_id WHERE order_id=:order_id"""),
                         {"version_id": selected[0], "order_id": order_id})
        if order_type == "CONCURRENT_DUTY_START":
            selected = conn.execute(text("""
                SELECT v.template_version_id FROM public.personnel_order_templates t
                JOIN public.personnel_order_template_versions v ON v.template_id=t.template_id
                WHERE t.item_type_code='CONCURRENT_DUTY_START'
                  AND t.name_ru=:name
                  AND (:is_pay OR t.is_default IS TRUE)
                  AND v.status='PUBLISHED'
                FOR SHARE OF v
            """), {"name": pay_order_name or "О совмещении (простой, как по доп ставке)",
                   "is_pay": pay_order_name is not None}).scalars().all()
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
        if order_type not in {"TRANSFER", "MATERIAL_ASSISTANCE"}:
            conn.execute(text("""UPDATE public.personnel_order_items
                                 SET period_start=:start,period_end=:end WHERE item_id=:item_id"""),
                         {"start": start, "end": end, "item_id": item_id})
        if order_type in {"TRANSFER", "MATERIAL_ASSISTANCE"}:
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
