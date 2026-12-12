"""Employee-owned leave application drafts and their pinned published templates."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy import text

from app.api.ppr_self_orders_router import _employee_for_user
from app.db.engine import engine
from app.services.directory_service import get_employee
from app.services.personnel_application_template_service import TYPE_CODES, TRANSFER_TYPE_CODE, CONCURRENT_TYPE_CODE, SUPPLEMENTARY_TYPE_CODE, CHILDCARE_TYPE_CODE, EDUCATION_CHANGE_TYPE_CODE, CATEGORY_CHANGE_TYPE_CODE, SERVICE_LENGTH_CHANGE_TYPE_CODE, ANNUAL_RECALL_TYPE_CODE, EMPLOYEE_TERMINATION_TYPE_CODE, CHILDCARE_RETURN_TYPE_CODE, PERSONAL_NAME_CHANGE_TYPE_CODE, is_replacement_template, is_pay_replacement_template, is_own_salary_replacement_template, is_cessation_template

RECORD_CHANGE_FIELDS = {
    EDUCATION_CHANGE_TYPE_CODE: frozenset({"education_level_ru", "education_level_kk", "education_specialty_ru",
        "education_specialty_kk", "education_document_kind_ru", "education_document_kind_kk",
        "education_document_number", "education_document_date"}),
    CATEGORY_CHANGE_TYPE_CODE: frozenset({"medical_specialty_ru", "medical_specialty_kk", "category_level_ru",
        "category_level_kk", "category_valid_until", "certificate_number", "certificate_date"}),
    SERVICE_LENGTH_CHANGE_TYPE_CODE: frozenset({"service_length_ru", "service_length_kk", "basis_ru", "basis_kk"}),
    ANNUAL_RECALL_TYPE_CODE: frozenset({"recall_initiator", "original_leave_start", "original_leave_end"}),
    EMPLOYEE_TERMINATION_TYPE_CODE: frozenset(),
    CHILDCARE_RETURN_TYPE_CODE: frozenset({"return_mode"}),
    PERSONAL_NAME_CHANGE_TYPE_CODE: frozenset({"identity_document_kind_ru", "identity_document_kind_kk",
        "identity_document_number", "identity_document_date"}),
}
OPTIONAL_APPLICATION_FIELDS = {
    ANNUAL_RECALL_TYPE_CODE: frozenset({"original_leave_order_number", "original_leave_order_date"}),
    EMPLOYEE_TERMINATION_TYPE_CODE: frozenset({"termination_reason_ru", "termination_reason_kk"}),
    CHILDCARE_RETURN_TYPE_CODE: frozenset({"source_order_number", "source_order_date"}),
    PERSONAL_NAME_CHANGE_TYPE_CODE: frozenset({"old_surname", "new_surname", "old_patronymic", "new_patronymic",
        "identity_document_issuer_ru", "identity_document_issuer_kk"}),
}
RECORD_CHANGE_TYPES = frozenset(RECORD_CHANGE_FIELDS)
RECORD_CHANGE_DATE_FIELDS = frozenset({"education_document_date", "category_valid_until", "certificate_date",
    "original_leave_start", "original_leave_end", "original_leave_order_date", "source_order_date",
    "identity_document_date"})


class EmployeeApplicationError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _compact_person(record: dict[str, Any], *, assignment_id: int | None = None) -> dict[str, Any]:
    assignments = record.get("assignments") or []
    matching = [item for item in assignments if item.get("is_primary") is True and
                (assignment_id is None or item.get("assignment_id") == assignment_id)]
    assignment = matching[0] if len(matching) == 1 else None
    if assignment:
        position, org_unit = assignment.get("position") or {}, assignment.get("org_unit") or {}
    elif record.get("status") == "active" and not record.get("date_to"):
        position, org_unit = record.get("position") or {}, record.get("org_unit") or {}
    else:
        position, org_unit = {}, {}
    return {
        "fio": _text(record.get("fio")),
        "first_name": _text(record.get("first_name")),
        "middle_name": _text(record.get("middle_name")),
        "last_name": _text(record.get("last_name")),
        "document_forms_ru": record.get("document_forms_ru") or {},
        "document_forms_kk": record.get("document_forms_kk") or {},
        "position": {
            "name": _text(position.get("name")),
            "name_kk": _text(position.get("name_kk")),
            "document_possessive_kk": _text(position.get("document_possessive_kk")),
        },
        "org_unit": {
            "unit_id": org_unit.get("unit_id") or org_unit.get("org_unit_id"),
            "name": _text(org_unit.get("name")),
            "name_kk": _text(org_unit.get("name_kk")),
        },
    }


def _snapshot(employee_id: int) -> dict[str, Any]:
    employee_record = get_employee(employee_id=str(employee_id), include_assignments=True)
    employee = _compact_person(employee_record)
    if not employee["fio"] or not employee["position"]["name"] or not employee["org_unit"]["name"]:
        raise EmployeeApplicationError("EMPLOYEE_DATA_INCOMPLETE", "В действующей карточке сотрудника не хватает ФИО, должности или подразделения.", status=422)
    unit_id = employee["org_unit"]["unit_id"]
    if unit_id is None:
        raise EmployeeApplicationError("ORGANIZATION_NOT_FOUND", "Не определено подразделение сотрудника.", status=422)
    with engine.connect() as conn:
        roots = conn.execute(text("""
            WITH RECURSIVE chain AS (
              SELECT unit_id, parent_unit_id, name, name_kk, is_active FROM public.org_units WHERE unit_id=:unit
              UNION ALL
              SELECT parent.unit_id, parent.parent_unit_id, parent.name, parent.name_kk, parent.is_active
              FROM public.org_units parent JOIN chain child ON child.parent_unit_id=parent.unit_id
            )
            SELECT * FROM chain WHERE parent_unit_id IS NULL AND is_active IS TRUE
        """), {"unit": unit_id}).mappings().all()
        if len(roots) != 1 or not _text(roots[0]["name"]) or not _text(roots[0]["name_kk"]):
            raise EmployeeApplicationError("ORGANIZATION_NOT_FOUND", "Не определены официальные названия организации RU и KK для подразделения сотрудника.", status=422)
        root = roots[0]
        candidates = conn.execute(text("""
            WITH RECURSIVE descendants AS (
              SELECT unit_id FROM public.org_units WHERE unit_id=:root
              UNION ALL
              SELECT child.unit_id FROM public.org_units child
              JOIN descendants parent ON child.parent_unit_id=parent.unit_id
              WHERE child.is_active IS TRUE
            )
            SELECT pa.assignment_id, e.employee_id
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id AND e.is_active IS TRUE
            JOIN public.position_directory p ON p.position_id=pa.position_id
            WHERE pa.org_unit_id IN (SELECT unit_id FROM descendants)
              AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
              AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
              AND (lower(btrim(p.name))='директор' OR p.job_code='DIRECTOR')
        """), {"root": root["unit_id"]}).mappings().all()
    if len(candidates) != 1:
        raise EmployeeApplicationError("DIRECTOR_AMBIGUOUS", "Не удалось однозначно определить действующего директора организации.", status=422)
    director_record = get_employee(employee_id=str(candidates[0]["employee_id"]), include_assignments=True)
    director = _compact_person(director_record, assignment_id=candidates[0]["assignment_id"])
    if not director["fio"] or not director["position"]["name"]:
        raise EmployeeApplicationError("DIRECTOR_DATA_INCOMPLETE", "Не хватает ФИО или должности действующего директора.", status=422)
    return jsonable_encoder({
        "employee_id": employee_id,
        "employee": employee,
        "director": director,
        "director_assignment_id": candidates[0]["assignment_id"],
        "organization_ru": _text(root["name"]),
        "organization_kk": _text(root["name_kk"]),
        "organization_unit_id": root["unit_id"],
    })


def context_for_user(user: dict[str, Any]) -> dict[str, Any]:
    status, employee_id = _employee_for_user(user)
    if status != "READY" or employee_id is None:
        reason = "Аккаунт не привязан к действующему сотруднику." if status == "NO_EMPLOYEE_LINK" else "Привязка к сотруднику неоднозначна. Обратитесь в кадровую службу."
        return {"status": status, "reason": reason, "snapshot": None}
    try:
        return {"status": "READY", "reason": None, "snapshot": _snapshot(employee_id)}
    except EmployeeApplicationError as exc:
        return {"status": "CONTEXT_INCOMPLETE", "reason": str(exc), "snapshot": None}


def published_templates() -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT t.type_code, t.name_ru, t.name_kk, v.version_id, v.version_number,
                   v.header_ru, v.header_kk, v.title_ru, v.title_kk,
                   v.body_ru, v.body_kk, v.signature_ru, v.signature_kk
            FROM public.personnel_application_templates t
            JOIN public.personnel_application_template_versions v ON v.template_id=t.template_id
            WHERE v.status='PUBLISHED' AND t.type_code IN ('LEAVE.ANNUAL.GRANT','LEAVE.UNPAID.REQUEST','TRANSFER.REQUEST','CONCURRENT_DUTY.REQUEST','SUPPLEMENTARY_PAY.REQUEST','LEAVE.CHILDCARE.REQUEST','EDUCATION_INFORMATION_CHANGE.REQUEST','QUALIFICATION_CATEGORY.REQUEST','SERVICE_LENGTH_CHANGE.REQUEST','LEAVE.ANNUAL.RECALL.REQUEST','TERMINATION.EMPLOYEE_INITIATIVE.REQUEST','LEAVE.CHILDCARE.RETURN.REQUEST','PERSONAL_NAME_CHANGE.REQUEST','MATERIAL_ASSISTANCE.REQUEST')
            ORDER BY t.template_id
        """)).mappings().all()
        return [dict(row) for row in rows]


def _require_link(user: dict[str, Any]) -> int:
    status, employee_id = _employee_for_user(user)
    if status != "READY" or employee_id is None:
        raise EmployeeApplicationError("EMPLOYEE_LINK_REQUIRED", "Аккаунт не привязан к действующему сотруднику.", status=403)
    return employee_id


def _validate_dates(start: date, end: date) -> None:
    if end < start:
        raise EmployeeApplicationError("DATE_RANGE_INVALID", "Дата окончания должна быть не раньше даты начала.", status=422)


def _special_details(type_code: str, *, percent: Decimal | None = None,
                     basis_ru: str | None = None, basis_kk: str | None = None,
                     certificate_date: date | None = None, certificate_number: str | None = None,
                     fields: dict[str, str] | None = None) -> dict[str, str] | None:
    if type_code in RECORD_CHANGE_TYPES:
        if any(value is not None for value in (percent, basis_ru, basis_kk, certificate_date, certificate_number)):
            raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Реквизиты другого вида заявления здесь не используются.", status=422)
        required = RECORD_CHANGE_FIELDS[type_code]
        optional = OPTIONAL_APPLICATION_FIELDS.get(type_code, frozenset())
        if not isinstance(fields, dict) or not required <= set(fields) or set(fields) - (required | optional):
            raise EmployeeApplicationError("RECORD_CHANGE_FIELDS_REQUIRED", "Заполните реквизиты выбранного вида заявления.", status=422)
        cleaned: dict[str, str] = {}
        for key in fields:
            value = fields[key]
            if not isinstance(value, str) or (key in required and not value.strip()) or len(value.strip()) > 2000:
                raise EmployeeApplicationError("RECORD_CHANGE_FIELDS_INVALID", f"Уточните поле {key}.", status=422)
            if value.strip():
                cleaned[key] = value.strip()
        for key in set(cleaned) & RECORD_CHANGE_DATE_FIELDS:
            try:
                parsed = date.fromisoformat(cleaned[key])
                if parsed.isoformat() != cleaned[key] or parsed.year < 1900:
                    raise ValueError()
            except ValueError as exc:
                raise EmployeeApplicationError("RECORD_CHANGE_DATE_INVALID", f"Укажите полную дату {key}.", status=422) from exc
        def pair(left: str, right: str) -> None:
            if bool(cleaned.get(left)) != bool(cleaned.get(right)):
                raise EmployeeApplicationError("APPLICATION_FIELD_PAIR_REQUIRED", f"Заполните вместе {left} и {right}.", status=422)
        if type_code == ANNUAL_RECALL_TYPE_CODE:
            if cleaned["recall_initiator"] not in {"EMPLOYER", "EMPLOYEE"}:
                raise EmployeeApplicationError("RECALL_INITIATOR_INVALID", "Укажите, кто инициирует отзыв.", status=422)
            if cleaned["original_leave_end"] < cleaned["original_leave_start"]:
                raise EmployeeApplicationError("ORIGINAL_LEAVE_PERIOD_INVALID", "Проверьте период исходного отпуска.", status=422)
            pair("original_leave_order_number", "original_leave_order_date")
        elif type_code == EMPLOYEE_TERMINATION_TYPE_CODE:
            pair("termination_reason_ru", "termination_reason_kk")
        elif type_code == CHILDCARE_RETURN_TYPE_CODE:
            if cleaned["return_mode"] not in {"EARLY", "AT_END"}:
                raise EmployeeApplicationError("CHILDCARE_RETURN_MODE_INVALID", "Укажите досрочный выход или выход по окончании отпуска.", status=422)
            pair("source_order_number", "source_order_date")
        elif type_code == PERSONAL_NAME_CHANGE_TYPE_CODE:
            pair("old_surname", "new_surname")
            pair("old_patronymic", "new_patronymic")
            pair("identity_document_issuer_ru", "identity_document_issuer_kk")
            if not (cleaned.get("old_surname") or cleaned.get("old_patronymic")):
                raise EmployeeApplicationError("PERSONAL_NAME_CHANGE_REQUIRED", "Укажите смену фамилии, отчества или обоих полей.", status=422)
        return cleaned
    if fields is not None:
        raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Дополнительные реквизиты относятся к другому виду заявления.", status=422)
    if type_code == SUPPLEMENTARY_TYPE_CODE:
        if percent not in (Decimal("25"), Decimal("50")) or not _text(basis_ru) or not _text(basis_kk):
            raise EmployeeApplicationError("SUPPLEMENTARY_FIELDS_REQUIRED", "Выберите 25% или 50% и укажите основания RU/KK.", status=422)
        if certificate_date is not None or certificate_number is not None:
            raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Реквизиты свидетельства относятся только к отпуску по уходу за ребёнком.", status=422)
        return {"percent": str(percent), "basis_ru": _text(basis_ru), "basis_kk": _text(basis_kk)}
    if type_code == CHILDCARE_TYPE_CODE:
        if certificate_date is None or not _text(certificate_number):
            raise EmployeeApplicationError("BIRTH_CERTIFICATE_REQUIRED", "Укажите дату и номер свидетельства о рождении.", status=422)
        if percent is not None or basis_ru is not None or basis_kk is not None:
            raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Поля доплаты относятся только к заявлению о дополнительной оплате.", status=422)
        return {"birth_certificate_date": certificate_date.isoformat(), "birth_certificate_number": _text(certificate_number)}
    if any(value is not None for value in (percent, basis_ru, basis_kk, certificate_date, certificate_number)):
        raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Для выбранного вида заявления дополнительные поля не предусмотрены.", status=422)
    return None


def _validate_variant_effective_date(type_code: str, details: dict[str, str] | None, effective: date) -> None:
    if type_code == ANNUAL_RECALL_TYPE_CODE and details is not None:
        first = date.fromisoformat(details["original_leave_start"])
        last = date.fromisoformat(details["original_leave_end"])
        if not first <= effective <= last:
            raise EmployeeApplicationError("RECALL_DATE_OUTSIDE_LEAVE", "Дата выхода должна приходиться на исходный отпуск.", status=422)


def transfer_options() -> dict[str, list[dict[str, Any]]]:
    """The bilingual directory rows used by personnel transfer orders."""
    with engine.connect() as conn:
        units = conn.execute(text("""SELECT unit_id, name AS name_ru, name_kk
            FROM public.org_units WHERE is_active IS TRUE
              AND btrim(name) <> '' AND btrim(coalesce(name_kk,'')) <> ''
            ORDER BY name,unit_id""")).mappings().all()
        positions = conn.execute(text("""SELECT position_id, name AS name_ru, name_kk
            FROM public.position_directory WHERE btrim(name) <> '' AND btrim(coalesce(name_kk,'')) <> ''
            ORDER BY name,position_id""")).mappings().all()
    return {"units": [dict(row) for row in units], "positions": [dict(row) for row in positions]}


def concurrent_options(user: dict[str, Any]) -> dict[str, Any]:
    """Offer only this employee's active assignments as the base rate."""
    employee_id = _require_link(user)
    record = get_employee(employee_id=str(employee_id), include_assignments=True)
    assignments = []
    for item in record.get("assignments") or []:
        if item.get("rate") is None:
            continue
        position, unit = item.get("position") or {}, item.get("org_unit") or {}
        assignments.append({
            "assignment_id": int(item["assignment_id"]),
            "rate": format(Decimal(str(item["rate"])).normalize(), "f"),
            "is_primary": bool(item.get("is_primary")),
            "position_ru": _text(position.get("name")), "position_kk": _text(position.get("name_kk")),
            "org_unit_ru": _text(unit.get("name")), "org_unit_kk": _text(unit.get("name_kk")),
        })
    return {**transfer_options(), "assignments": assignments}


def cessation_options(user: dict[str, Any]) -> list[dict[str, Any]]:
    """Registered start items are the stable identity of a concurrent duty."""
    employee_id = _require_link(user)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT i.item_id AS source_order_item_id,o.order_id AS source_order_id,
                   o.order_number AS source_order_number,o.order_date AS source_order_date,
                   i.effective_date AS source_start_date,i.payload->'concurrent' AS concurrent
            FROM public.personnel_order_items i
            JOIN public.personnel_orders o ON o.order_id=i.order_id
            WHERE i.employee_id=:employee_id AND i.item_type_code='CONCURRENT_DUTY_START'
              AND o.status='REGISTERED'
              AND NOT EXISTS (
                SELECT 1 FROM public.personnel_order_items ended
                JOIN public.personnel_orders eo ON eo.order_id=ended.order_id
                WHERE ended.employee_id=i.employee_id AND ended.item_type_code='CONCURRENT_DUTY_END'
                  AND eo.status='REGISTERED'
                  AND ended.payload->'concurrent'->>'source_order_item_id'=i.item_id::text)
            ORDER BY i.effective_date DESC,i.item_id DESC
        """), {"employee_id": employee_id}).mappings().all()
    return [{**{key: value.isoformat() if isinstance(value, date) else value
                 for key, value in dict(row).items() if key != "concurrent"},
             "position_ru": (row["concurrent"] or {}).get("position_ru", ""),
             "position_kk": (row["concurrent"] or {}).get("position_kk", ""),
             "org_unit_ru": (row["concurrent"] or {}).get("org_unit_ru", ""),
             "org_unit_kk": (row["concurrent"] or {}).get("org_unit_kk", ""),
             "rate": (row["concurrent"] or {}).get("rate", "")}
            for row in rows if isinstance(row["concurrent"], dict)]


def _cessation_details(conn, employee_id: int, *, source_order_item_id: int | None,
                       cessation_date: date | None) -> dict[str, Any]:
    if source_order_item_id is None or cessation_date is None:
        raise EmployeeApplicationError("CESSATION_FIELDS_REQUIRED", "Выберите совмещение и первый день без совмещения.", status=422)
    source = conn.execute(text("""
        SELECT i.item_id,o.order_id,o.order_number,o.order_date,i.effective_date,
               i.payload->'concurrent' AS concurrent
        FROM public.personnel_order_items i
        JOIN public.personnel_orders o ON o.order_id=i.order_id
        WHERE i.item_id=:item_id AND i.employee_id=:employee_id
          AND i.item_type_code='CONCURRENT_DUTY_START' AND o.status='REGISTERED'
        FOR SHARE OF i,o
    """), {"item_id": source_order_item_id, "employee_id": employee_id}).mappings().first()
    if source is None or not isinstance(source["concurrent"], dict):
        raise EmployeeApplicationError("CESSATION_SOURCE_INVALID", "Выбранный приказ о совмещении недоступен.", status=422)
    if cessation_date < source["effective_date"]:
        raise EmployeeApplicationError("CESSATION_BEFORE_START", "Первый день без совмещения не может быть раньше начала выбранного совмещения.", status=422)
    prior_end = conn.execute(text("""
        SELECT 1 FROM public.personnel_order_items ended
        JOIN public.personnel_orders eo ON eo.order_id=ended.order_id
        WHERE ended.employee_id=:employee_id AND ended.item_type_code='CONCURRENT_DUTY_END'
          AND eo.status='REGISTERED'
          AND ended.payload->'concurrent'->>'source_order_item_id'=:source_id
        LIMIT 1
    """), {"employee_id": employee_id, "source_id": str(source_order_item_id)}).first()
    if prior_end:
        raise EmployeeApplicationError("CESSATION_ALREADY_REGISTERED", "Это совмещение уже прекращено зарегистрированным приказом.", status=422)
    concurrent = source["concurrent"]
    required = ("org_unit_id", "position_id", "org_unit_ru", "org_unit_kk",
                "position_ru", "position_kk", "rate")
    if any(not concurrent.get(key) for key in required):
        raise EmployeeApplicationError("CESSATION_SOURCE_INCOMPLETE", "В выбранном приказе не хватает данных совмещения RU/KK.", status=422)
    assignments = conn.execute(text("""
        SELECT pa.assignment_id,pa.rate,pa.is_primary,pa.org_unit_id,pa.position_id
        FROM public.person_assignments pa
        JOIN public.employees e ON e.person_id=pa.person_id
        WHERE e.employee_id=:employee_id AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=:on_date
          AND (pa.end_date IS NULL OR pa.end_date>=:on_date)
    """), {"employee_id": employee_id, "on_date": cessation_date}).mappings().all()
    if not assignments or not any(row["is_primary"] for row in assignments):
        raise EmployeeApplicationError("CESSATION_ASSIGNMENT_MISSING", "На дату прекращения нет действующего основного назначения.", status=422)
    source_rate = Decimal(str(concurrent["rate"]))
    matches = [row for row in assignments if not row["is_primary"]
               and row["org_unit_id"] == int(concurrent["org_unit_id"])
               and row["position_id"] == int(concurrent["position_id"])
               and Decimal(str(row["rate"])) == source_rate]
    if len(matches) > 1:
        raise EmployeeApplicationError("CESSATION_ASSIGNMENT_AMBIGUOUS", "Не удалось однозначно определить снимаемое назначение.", status=422)
    remaining = sum((Decimal(str(row["rate"])) for row in assignments
                     if not matches or row["assignment_id"] != matches[0]["assignment_id"]), Decimal(0))
    if remaining < 0:
        raise EmployeeApplicationError("CESSATION_RATE_INVALID", "Оставшаяся ставка некорректна.", status=422)
    return {"cessation": {
        "source_order_item_id": int(source["item_id"]), "source_order_id": int(source["order_id"]),
        "source_order_number": source["order_number"], "source_order_date": source["order_date"].isoformat(),
        "source_start_date": source["effective_date"].isoformat(),
        "cessation_date": cessation_date.isoformat(),
        "remaining_rate": format(remaining.normalize(), "f"),
    }, "base_assignment_id": concurrent.get("base_assignment_id"),
        "org_unit_id": int(concurrent["org_unit_id"]), "position_id": int(concurrent["position_id"]),
        "org_unit_ru": concurrent["org_unit_ru"], "org_unit_kk": concurrent["org_unit_kk"],
        "position_ru": concurrent["position_ru"], "position_kk": concurrent["position_kk"],
        "org_unit_genitive_ru": concurrent.get("org_unit_genitive_ru") or "",
        "position_genitive_ru": concurrent.get("position_genitive_ru") or "",
        "additional_rate": format(source_rate.normalize(), "f")}


def cessation_preview(user: dict[str, Any], *, source_order_item_id: int,
                      cessation_date: date) -> dict[str, Any]:
    """Calculate the same requisites as save, without creating a draft."""
    employee_id = _require_link(user)
    with engine.connect() as conn:
        return _cessation_details(conn, employee_id,
            source_order_item_id=source_order_item_id, cessation_date=cessation_date)


def _transfer_details(conn, *, org_unit_id: int | None, position_id: int | None,
                      rate: Decimal | None) -> dict[str, Any]:
    if org_unit_id is None or position_id is None or rate is None:
        raise EmployeeApplicationError("TRANSFER_FIELDS_REQUIRED", "Укажите новое подразделение, должность и ставку после перевода.", status=422)
    try:
        normalized_rate = Decimal(str(rate).replace(',', '.'))
    except (InvalidOperation, ValueError):
        raise EmployeeApplicationError("TRANSFER_RATE_INVALID", "Ставка после перевода должна быть положительным числом.", status=422) from None
    if not normalized_rate.is_finite() or normalized_rate <= 0:
        raise EmployeeApplicationError("TRANSFER_RATE_INVALID", "Ставка после перевода должна быть положительным числом.", status=422)
    unit = conn.execute(text("""SELECT unit_id,name,name_kk FROM public.org_units
        WHERE unit_id=:id AND is_active IS TRUE"""), {"id": org_unit_id}).mappings().one_or_none()
    position = conn.execute(text("""SELECT position_id,name,name_kk FROM public.position_directory
        WHERE position_id=:id"""), {"id": position_id}).mappings().one_or_none()
    if not unit or not position or not all(_text(value) for value in
            (unit["name"], unit["name_kk"], position["name"], position["name_kk"])):
        raise EmployeeApplicationError("TRANSFER_TARGET_INVALID", "Выбранные подразделение и должность должны иметь названия на русском и казахском.", status=422)
    return {"org_unit_id": int(unit["unit_id"]), "position_id": int(position["position_id"]),
            "org_unit_ru": _text(unit["name"]), "org_unit_kk": _text(unit["name_kk"]),
            "position_ru": _text(position["name"]), "position_kk": _text(position["name_kk"]),
            "rate": format(normalized_rate.normalize(), "f")}


def _concurrent_details(conn, employee_id: int, *, assignment_id: int | None,
                        org_unit_id: int | None, position_id: int | None,
                        additional_rate: Decimal | None) -> dict[str, Any]:
    assignments = concurrent_options_for_employee(employee_id)
    if assignment_id is None and len(assignments) == 1:
        assignment_id = assignments[0]["assignment_id"]
    base = next((item for item in assignments if item["assignment_id"] == assignment_id), None)
    if base is None:
        raise EmployeeApplicationError("BASE_ASSIGNMENT_REQUIRED", "Выберите действующее назначение для расчёта общей ставки.", status=422)
    try:
        extra = Decimal(str(additional_rate).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise EmployeeApplicationError("CONCURRENT_RATE_INVALID", "Дополнительная ставка должна быть положительным числом с точностью до сотых.", status=422) from None
    if not extra.is_finite() or extra <= 0 or extra.as_tuple().exponent < -2:
        raise EmployeeApplicationError("CONCURRENT_RATE_INVALID", "Дополнительная ставка должна быть положительным числом с точностью до сотых.", status=422)
    target = _transfer_details(conn, org_unit_id=org_unit_id, position_id=position_id, rate=additional_rate)
    target.pop("rate")
    base_rate = Decimal(base["rate"])
    if not base_rate.is_finite() or base_rate <= 0:
        raise EmployeeApplicationError("BASE_RATE_INVALID", "У выбранного назначения нет действующей положительной ставки.", status=422)
    return {**target, "base_assignment_id": assignment_id, "base_rate": format(base_rate.normalize(), "f"),
            "additional_rate": format(extra.normalize(), "f"),
            "total_rate": format((base_rate + extra).normalize(), "f")}


def _replacement_person(conn, applicant_id: int, replacement_employee_id: int | None) -> dict[str, Any]:
    if replacement_employee_id is None:
        raise EmployeeApplicationError("REPLACEMENT_EMPLOYEE_REQUIRED", "Выберите замещаемого сотрудника.", status=422)
    rows = conn.execute(text("""
        SELECT e.employee_id,e.full_name,pa.assignment_id,pa.position_id,pa.org_unit_id,
               p.name AS position_ru,p.name_kk AS position_kk,
               NULLIF(btrim(to_jsonb(p)->>'document_genitive_ru'),'') AS position_genitive_ru,
               ou.name AS org_unit_ru,ou.name_kk AS org_unit_kk,
               NULLIF(btrim(to_jsonb(ou)->>'document_genitive_ru'),'') AS org_unit_genitive_ru,
               NULLIF(btrim(to_jsonb(ou)->>'document_genitive_kk'),'') AS org_unit_genitive_kk
        FROM public.employees e
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
        JOIN public.position_directory p ON p.position_id=pa.position_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id AND ou.is_active IS TRUE
        WHERE e.employee_id=:replacement AND e.employee_id<>:applicant AND e.is_active IS TRUE
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
    """), {"replacement": replacement_employee_id, "applicant": applicant_id}).mappings().all()
    if len(rows) != 1 or not all(_text(rows[0][key]) for key in
            ("full_name", "position_ru", "position_kk", "org_unit_ru", "org_unit_kk")):
        raise EmployeeApplicationError("REPLACEMENT_EMPLOYEE_INVALID",
            "У замещаемого сотрудника должно быть одно действующее основное назначение с названиями RU и KK.", status=422)
    row = rows[0]
    record = get_employee(employee_id=str(row["employee_id"]), include_assignments=True)
    forms_ru = record.get("document_forms_ru") or {}
    forms_kk = record.get("document_forms_kk") or {}
    return {"employee_id": int(row["employee_id"]), "employee_name_ru": _text(row["full_name"]),
            "employee_name_kk": _text(row["full_name"]), "assignment_id": int(row["assignment_id"]),
            "employee_genitive_ru": _text(forms_ru.get("employee_full_name_genitive_ru")),
            "employee_genitive_kk": _text(forms_kk.get("employee_full_name_genitive_kk")),
            "position_id": int(row["position_id"]), "org_unit_id": int(row["org_unit_id"]),
            "position_ru": _text(row["position_ru"]), "position_kk": _text(row["position_kk"]),
            "position_genitive_ru": _text(row["position_genitive_ru"]),
            "org_unit_genitive_ru": _text(row["org_unit_genitive_ru"]),
            "org_unit_genitive_kk": _text(row["org_unit_genitive_kk"]),
            "org_unit_ru": _text(row["org_unit_ru"]), "org_unit_kk": _text(row["org_unit_kk"])}


def _replacement_pay_details(conn, employee_id: int, *, assignment_id: int | None,
                             replacement: dict[str, Any], percent: Decimal | None,
                             basis_ru: str | None, basis_kk: str | None,
                             own_salary: bool) -> dict[str, Any]:
    assignments = concurrent_options_for_employee(employee_id)
    if assignment_id is None and len(assignments) == 1:
        assignment_id = assignments[0]["assignment_id"]
    base = next((item for item in assignments if item["assignment_id"] == assignment_id), None)
    if base is None:
        raise EmployeeApplicationError("BASE_ASSIGNMENT_REQUIRED", "Выберите действующее назначение получателя доплаты.", status=422)
    base_rate = Decimal(str(base["rate"]))
    if not base_rate.is_finite() or base_rate <= 0:
        raise EmployeeApplicationError("BASE_RATE_INVALID", "У выбранного назначения нет действующей положительной ставки.", status=422)
    try:
        amount = Decimal(str(percent).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise EmployeeApplicationError("ALLOWANCE_PERCENT_INVALID", "Укажите процент доплаты.", status=422) from None
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2 or (own_salary and amount not in {Decimal(25), Decimal(50)}):
        raise EmployeeApplicationError("ALLOWANCE_PERCENT_INVALID", "Укажите допустимый процент доплаты; от собственного оклада — 25% или 50%.", status=422)
    if own_salary:
        basis_ru, basis_kk = "собственного должностного оклада", "өз лауазымдық айлықақымнан"
    elif not _text(basis_ru) or not _text(basis_kk):
        raise EmployeeApplicationError("ALLOWANCE_BASIS_REQUIRED", "Укажите базу расчёта доплаты на русском и казахском.", status=422)
    target = _transfer_details(conn, org_unit_id=replacement["org_unit_id"],
                               position_id=replacement["position_id"], rate=Decimal(1))
    target.pop("rate")
    return {**target, "base_assignment_id": assignment_id, "base_rate": format(base_rate.normalize(), "f"),
            "replacement": replacement, "allowance": {"percent": format(amount.normalize(), "f"),
            "basis_ru": _text(basis_ru), "basis_kk": _text(basis_kk),
            "basis_type": "RECIPIENT_BASE_SALARY" if own_salary else "MANUAL"}}


def concurrent_options_for_employee(employee_id: int) -> list[dict[str, Any]]:
    record = get_employee(employee_id=str(employee_id), include_assignments=True)
    result = []
    for item in record.get("assignments") or []:
        if item.get("rate") is None:
            continue
        result.append({"assignment_id": int(item["assignment_id"]), "rate": str(item["rate"])})
    return result


def list_drafts(user: dict[str, Any]) -> list[dict[str, Any]]:
    employee_id = _require_link(user)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT a.application_id,a.type_code,a.language,a.leave_start_date,a.leave_end_date,a.transfer_details,a.concurrent_details,a.application_details,
                   a.template_version_id,v.version_number,a.revision,a.status,a.submitted_at,
                   a.visa_decided_at,a.return_reason,a.substitute_consent_status,
                   a.substitute_employee_id,a.personnel_order_id,a.created_at,a.updated_at,t.name_ru,t.name_kk
            FROM public.personnel_employee_application_drafts a
            JOIN public.personnel_application_template_versions v ON v.version_id=a.template_version_id
            JOIN public.personnel_application_templates t ON t.template_id=v.template_id
            WHERE a.owner_user_id=:user AND a.employee_id=:employee
            ORDER BY a.updated_at DESC,a.application_id DESC
        """), {"user": int(user["user_id"]), "employee": employee_id}).mappings().all()
        return [dict(row) for row in rows]


def _detail(conn, application_id: int, user_id: int, employee_id: int, *, lock: bool = False) -> dict[str, Any]:
    suffix = " FOR UPDATE OF a" if lock else ""
    row = conn.execute(text("""
        SELECT a.*,t.name_ru,t.name_kk,v.version_id,v.version_number,v.header_ru,v.header_kk,
               v.title_ru,v.title_kk,v.body_ru,v.body_kk,v.signature_ru,v.signature_kk
        FROM public.personnel_employee_application_drafts a
        JOIN public.personnel_application_template_versions v ON v.version_id=a.template_version_id
        JOIN public.personnel_application_templates t ON t.template_id=v.template_id
        WHERE a.application_id=:id AND a.owner_user_id=:user AND a.employee_id=:employee
    """ + suffix), {"id": application_id, "user": user_id, "employee": employee_id}).mappings().first()
    if row is None:
        raise EmployeeApplicationError("APPLICATION_NOT_FOUND", "Черновик заявления не найден.", status=404)
    result = dict(row)
    result["history"] = [dict(event) for event in conn.execute(text("""
        SELECT h.event_id,h.event_code,h.actor_user_id,e.full_name AS actor_name,
               h.comment,h.submitted_snapshot,h.created_at
        FROM public.personnel_employee_application_events h
        LEFT JOIN public.users u ON u.user_id=h.actor_user_id
        LEFT JOIN public.employees e ON e.employee_id=u.employee_id
        WHERE h.application_id=:id ORDER BY h.event_id
    """), {"id": application_id}).mappings().all()]
    return result


def get_draft(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    employee_id = _require_link(user)
    with engine.connect() as conn:
        return _detail(conn, application_id, int(user["user_id"]), employee_id)


def create_draft(user: dict[str, Any], *, type_code: str, template_version_id: int,
                 language: str, leave_start_date: date | None = None, leave_end_date: date | None = None,
                 transfer_date: date | None = None, target_org_unit_id: int | None = None,
                  target_position_id: int | None = None, transfer_rate: Decimal | None = None,
                  concurrent_start_date: date | None = None, base_assignment_id: int | None = None,
                  additional_rate: Decimal | None = None, replacement_employee_id: int | None = None,
                  replacement_end_date: date | None = None, allowance_percent: Decimal | None = None,
                   allowance_basis_ru: str | None = None, allowance_basis_kk: str | None = None,
                   source_order_item_id: int | None = None, cessation_date: date | None = None,
                   effective_date: date | None = None, supplementary_percent: Decimal | None = None,
                   supplementary_basis_ru: str | None = None, supplementary_basis_kk: str | None = None,
                   birth_certificate_date: date | None = None, birth_certificate_number: str | None = None,
                   application_fields: dict[str, str] | None = None) -> dict[str, Any]:
    employee_id = _require_link(user)
    if type_code not in TYPE_CODES or language not in {"ru", "kk"}:
        raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Выберите опубликованный тип и язык заявления.", status=422)
    if type_code == TRANSFER_TYPE_CODE:
        if transfer_date is None:
            raise EmployeeApplicationError("TRANSFER_DATE_REQUIRED", "Укажите дату перевода.", status=422)
        leave_start_date = leave_end_date = transfer_date
    elif type_code == SUPPLEMENTARY_TYPE_CODE or type_code in RECORD_CHANGE_TYPES:
        if effective_date is None:
            raise EmployeeApplicationError("SUPPLEMENTARY_DATE_REQUIRED" if type_code == SUPPLEMENTARY_TYPE_CODE
                else "EFFECTIVE_DATE_REQUIRED", "Укажите дату начала действия.", status=422)
        leave_start_date = leave_end_date = effective_date
    elif type_code == CONCURRENT_TYPE_CODE:
        # The pinned template, checked below, determines whether this is a start or an end.
        pass
    else:
        if leave_start_date is None or leave_end_date is None:
            raise EmployeeApplicationError("APPLICATION_DATES_REQUIRED", "Укажите даты отпуска.", status=422)
        _validate_dates(leave_start_date, leave_end_date)
    snapshot = _snapshot(employee_id)
    with engine.begin() as conn:
        version = conn.execute(text("""
            SELECT v.version_id,v.body_ru,v.body_kk FROM public.personnel_application_template_versions v
            JOIN public.personnel_application_templates t ON t.template_id=v.template_id
            WHERE v.version_id=:version AND v.status='PUBLISHED' AND t.type_code=:type FOR SHARE OF v
        """), {"version": template_version_id, "type": type_code}).mappings().first()
        if version is None:
            raise EmployeeApplicationError("TEMPLATE_VERSION_CHANGED", "Опубликованная версия шаблона изменилась. Обновите форму.", status=409)
        cessation_mode = is_cessation_template(version, type_code)
        if cessation_mode:
            if cessation_date is None:
                raise EmployeeApplicationError("CESSATION_DATE_REQUIRED", "Укажите первый день без совмещения.", status=422)
            leave_start_date = leave_end_date = cessation_date
        elif type_code == CONCURRENT_TYPE_CODE:
            if concurrent_start_date is None:
                raise EmployeeApplicationError("CONCURRENT_DATE_REQUIRED", "Укажите дату начала совмещения.", status=422)
            leave_start_date = leave_end_date = concurrent_start_date
        elif source_order_item_id is not None or cessation_date is not None:
            raise EmployeeApplicationError("CESSATION_FIELDS_UNSUPPORTED", "Поля прекращения доступны только в соответствующем шаблоне.", status=422)
        application_details = _special_details(type_code, percent=supplementary_percent,
            basis_ru=supplementary_basis_ru, basis_kk=supplementary_basis_kk,
            certificate_date=birth_certificate_date, certificate_number=birth_certificate_number,
            fields=application_fields)
        if type_code in RECORD_CHANGE_TYPES:
            _validate_variant_effective_date(type_code, application_details, leave_start_date)
        transfer = (_transfer_details(conn, org_unit_id=target_org_unit_id,
            position_id=target_position_id, rate=transfer_rate) if type_code == TRANSFER_TYPE_CODE else None)
        replacement_mode = is_replacement_template(version, type_code)
        pay_mode = is_pay_replacement_template(version, type_code)
        replacement = None
        if cessation_mode:
            if any(value is not None for value in (base_assignment_id, target_org_unit_id,
                    target_position_id, additional_rate, replacement_employee_id,
                    replacement_end_date, allowance_percent, allowance_basis_ru, allowance_basis_kk)):
                raise EmployeeApplicationError("CESSATION_FIELDS_INVALID", "Для прекращения выберите только совмещение и дату.", status=422)
        elif replacement_mode:
            if replacement_end_date is None or replacement_end_date < concurrent_start_date:
                raise EmployeeApplicationError("REPLACEMENT_PERIOD_INVALID", "Укажите дату окончания замещения не раньше даты начала.", status=422)
            replacement = _replacement_person(conn, employee_id, replacement_employee_id)
            replacement["end_date"] = replacement_end_date.isoformat()
            target_org_unit_id, target_position_id = replacement["org_unit_id"], replacement["position_id"]
            leave_end_date = replacement_end_date
        elif replacement_employee_id is not None or replacement_end_date is not None:
            raise EmployeeApplicationError("REPLACEMENT_FIELDS_UNSUPPORTED", "Поля замещения доступны только в шаблоне заявления о замещении.", status=422)
        if cessation_mode:
            concurrent = _cessation_details(conn, employee_id,
                source_order_item_id=source_order_item_id, cessation_date=cessation_date)
        elif pay_mode:
            if additional_rate is not None:
                raise EmployeeApplicationError("ALLOWANCE_RATE_UNSUPPORTED", "Для процентной доплаты не указывайте дополнительную ставку.", status=422)
            concurrent = _replacement_pay_details(conn, employee_id, assignment_id=base_assignment_id,
                replacement=replacement, percent=allowance_percent, basis_ru=allowance_basis_ru,
                basis_kk=allowance_basis_kk, own_salary=is_own_salary_replacement_template(version, type_code))
        else:
            if allowance_percent is not None or allowance_basis_ru is not None or allowance_basis_kk is not None:
                raise EmployeeApplicationError("ALLOWANCE_FIELDS_UNSUPPORTED", "Поля доплаты доступны только в шаблоне с процентной доплатой.", status=422)
            concurrent = (_concurrent_details(conn, employee_id, assignment_id=base_assignment_id,
                org_unit_id=target_org_unit_id, position_id=target_position_id,
                additional_rate=additional_rate) if type_code == CONCURRENT_TYPE_CODE else None)
        if concurrent is not None and replacement is not None:
            concurrent["replacement"] = replacement
        application_id = conn.execute(text("""
            INSERT INTO public.personnel_employee_application_drafts
              (owner_user_id,employee_id,template_version_id,type_code,language,
                leave_start_date,leave_end_date,context_snapshot,transfer_details,concurrent_details,application_details)
            VALUES (:user,:employee,:version,:type,:language,:start,:end,CAST(:snapshot AS jsonb),
                    CAST(:transfer AS jsonb),CAST(:concurrent AS jsonb),CAST(:details AS jsonb))
            RETURNING application_id
        """), {"user": int(user["user_id"]), "employee": employee_id, "version": template_version_id,
               "type": type_code, "language": language, "start": leave_start_date, "end": leave_end_date,
               "snapshot": json.dumps(snapshot, ensure_ascii=False),
                "transfer": json.dumps(transfer, ensure_ascii=False) if transfer else None,
                "concurrent": json.dumps(concurrent, ensure_ascii=False) if concurrent else None,
                "details": json.dumps(application_details, ensure_ascii=False) if application_details else None}).scalar_one()
        return _detail(conn, application_id, int(user["user_id"]), employee_id)


def update_draft(user: dict[str, Any], application_id: int, *, expected_revision: int,
                 language: str, leave_start_date: date | None = None, leave_end_date: date | None = None,
                 transfer_date: date | None = None, target_org_unit_id: int | None = None,
                 target_position_id: int | None = None, transfer_rate: Decimal | None = None,
                  concurrent_start_date: date | None = None, base_assignment_id: int | None = None,
                  additional_rate: Decimal | None = None, replacement_employee_id: int | None = None,
                  replacement_end_date: date | None = None, allowance_percent: Decimal | None = None,
                  allowance_basis_ru: str | None = None, allowance_basis_kk: str | None = None,
                  source_order_item_id: int | None = None, cessation_date: date | None = None,
                  effective_date: date | None = None, supplementary_percent: Decimal | None = None,
                  supplementary_basis_ru: str | None = None, supplementary_basis_kk: str | None = None,
                  birth_certificate_date: date | None = None, birth_certificate_number: str | None = None,
                  application_fields: dict[str, str] | None = None,
                 refresh_context: bool = False, explanation: str | None = None,
                 substitute_employee_id: int | None = None) -> dict[str, Any]:
    employee_id = _require_link(user)
    if language not in {"ru", "kk"}:
        raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Выберите язык заявления.", status=422)
    with engine.begin() as conn:
        current = _detail(conn, application_id, int(user["user_id"]), employee_id, lock=True)
        if current["status"] not in {"DRAFT", "RETURNED"}:
            raise EmployeeApplicationError("APPLICATION_NOT_DRAFT", "Отправленное заявление нельзя изменить.", status=409)
        if current["revision"] != expected_revision:
            raise EmployeeApplicationError("APPLICATION_REVISION_CONFLICT", "Черновик изменился. Откройте его заново.", status=409)
        if current["type_code"] == TRANSFER_TYPE_CODE:
            transfer_date = transfer_date or current["leave_start_date"]
            leave_start_date = leave_end_date = transfer_date
            if substitute_employee_id is not None:
                raise EmployeeApplicationError("TRANSFER_SUBSTITUTE_UNSUPPORTED", "Замещающий не указывается в заявлении о переводе.", status=422)
            previous = current.get("transfer_details") or {}
            unit_id = target_org_unit_id or previous.get("org_unit_id")
            position_id = target_position_id or previous.get("position_id")
            rate = transfer_rate if transfer_rate is not None else previous.get("rate")
            if (not refresh_context and previous and unit_id == previous.get("org_unit_id")
                    and position_id == previous.get("position_id") and Decimal(str(rate)) == Decimal(str(previous.get("rate")))):
                transfer = previous
            else:
                transfer = _transfer_details(conn, org_unit_id=unit_id, position_id=position_id, rate=rate)
            concurrent = None
        elif current["type_code"] == CONCURRENT_TYPE_CODE and is_cessation_template(current, current["type_code"]):
            previous = (current.get("concurrent_details") or {}).get("cessation") or {}
            source_id = source_order_item_id or previous.get("source_order_item_id")
            stop_date = cessation_date or current["leave_start_date"]
            if substitute_employee_id is not None:
                raise EmployeeApplicationError("CONCURRENT_SUBSTITUTE_UNSUPPORTED", "Замещающий не указывается в заявлении о прекращении совмещения.", status=422)
            concurrent = _cessation_details(conn, employee_id,
                source_order_item_id=source_id, cessation_date=stop_date)
            leave_start_date = leave_end_date = stop_date
            transfer = None
        elif current["type_code"] == CONCURRENT_TYPE_CODE:
            concurrent_start_date = concurrent_start_date or current["leave_start_date"]
            leave_start_date = leave_end_date = concurrent_start_date
            if substitute_employee_id is not None:
                raise EmployeeApplicationError("CONCURRENT_SUBSTITUTE_UNSUPPORTED", "Замещающий не указывается в заявлении о совмещении.", status=422)
            previous = current.get("concurrent_details") or {}
            replacement_mode = is_replacement_template(current, current["type_code"])
            replacement = None
            if replacement_mode:
                prior_replacement = previous.get("replacement") or {}
                replacement_id = replacement_employee_id or prior_replacement.get("employee_id")
                replacement_end = replacement_end_date or current["leave_end_date"]
                if replacement_end is None or replacement_end < concurrent_start_date:
                    raise EmployeeApplicationError("REPLACEMENT_PERIOD_INVALID", "Укажите дату окончания замещения не раньше даты начала.", status=422)
                leave_end_date = replacement_end
                if (not refresh_context and prior_replacement and replacement_id == prior_replacement.get("employee_id")
                        and replacement_end.isoformat() == prior_replacement.get("end_date")):
                    replacement = prior_replacement
                else:
                    replacement = _replacement_person(conn, employee_id, replacement_id)
                    replacement["end_date"] = replacement_end.isoformat()
            elif replacement_employee_id is not None or replacement_end_date is not None:
                raise EmployeeApplicationError("REPLACEMENT_FIELDS_UNSUPPORTED", "Поля замещения доступны только в шаблоне заявления о замещении.", status=422)
            assignment_id = base_assignment_id or previous.get("base_assignment_id")
            unit_id = replacement["org_unit_id"] if replacement else target_org_unit_id or previous.get("org_unit_id")
            position_id = replacement["position_id"] if replacement else target_position_id or previous.get("position_id")
            pay_mode = is_pay_replacement_template(current, current["type_code"])
            if pay_mode:
                if additional_rate is not None:
                    raise EmployeeApplicationError("ALLOWANCE_RATE_UNSUPPORTED", "Для процентной доплаты не указывайте дополнительную ставку.", status=422)
                prior_allowance = previous.get("allowance") or {}
                concurrent = _replacement_pay_details(conn, employee_id, assignment_id=assignment_id,
                    replacement=replacement,
                    percent=allowance_percent if allowance_percent is not None else prior_allowance.get("percent"),
                    basis_ru=allowance_basis_ru if allowance_basis_ru is not None else prior_allowance.get("basis_ru"),
                    basis_kk=allowance_basis_kk if allowance_basis_kk is not None else prior_allowance.get("basis_kk"),
                    own_salary=is_own_salary_replacement_template(current, current["type_code"]))
            else:
                if allowance_percent is not None or allowance_basis_ru is not None or allowance_basis_kk is not None:
                    raise EmployeeApplicationError("ALLOWANCE_FIELDS_UNSUPPORTED", "Поля доплаты доступны только в шаблоне с процентной доплатой.", status=422)
                rate = additional_rate if additional_rate is not None else previous.get("additional_rate")
                if (not refresh_context and previous and assignment_id == previous.get("base_assignment_id")
                        and unit_id == previous.get("org_unit_id") and position_id == previous.get("position_id")
                        and Decimal(str(rate)) == Decimal(str(previous.get("additional_rate")))
                        and replacement == previous.get("replacement")):
                    concurrent = previous
                else:
                    concurrent = _concurrent_details(conn, employee_id, assignment_id=assignment_id,
                        org_unit_id=unit_id, position_id=position_id, additional_rate=rate)
                    if replacement is not None:
                        concurrent["replacement"] = replacement
            transfer = None
        elif current["type_code"] == SUPPLEMENTARY_TYPE_CODE or current["type_code"] in RECORD_CHANGE_TYPES:
            start = effective_date or current["leave_start_date"]
            leave_start_date = leave_end_date = start
            transfer = concurrent = None
        else:
            if leave_start_date is None or leave_end_date is None:
                raise EmployeeApplicationError("APPLICATION_DATES_REQUIRED", "Укажите даты отпуска.", status=422)
            _validate_dates(leave_start_date, leave_end_date)
            transfer = None
            concurrent = None
        previous_details = current.get("application_details") or {}
        previous_legacy_details = previous_details if current["type_code"] not in RECORD_CHANGE_TYPES else {}
        application_details = _special_details(current["type_code"],
            percent=supplementary_percent if supplementary_percent is not None else
                (Decimal(str(previous_legacy_details["percent"])) if "percent" in previous_legacy_details else None),
            basis_ru=supplementary_basis_ru if supplementary_basis_ru is not None else previous_legacy_details.get("basis_ru"),
            basis_kk=supplementary_basis_kk if supplementary_basis_kk is not None else previous_legacy_details.get("basis_kk"),
            certificate_date=birth_certificate_date if birth_certificate_date is not None else
                (date.fromisoformat(previous_legacy_details["birth_certificate_date"]) if "birth_certificate_date" in previous_legacy_details else None),
            certificate_number=birth_certificate_number if birth_certificate_number is not None else previous_legacy_details.get("birth_certificate_number"),
            fields=(application_fields if application_fields is not None else previous_details)
                if current["type_code"] in RECORD_CHANGE_TYPES else application_fields)
        if current["type_code"] in RECORD_CHANGE_TYPES:
            _validate_variant_effective_date(current["type_code"], application_details, leave_start_date)
        new_snapshot = _snapshot(employee_id) if refresh_context else None
        if substitute_employee_id == employee_id:
            raise EmployeeApplicationError("SUBSTITUTE_SELF", "Нельзя выбрать себя замещающим.", status=422)
        if substitute_employee_id is not None:
            from app.services.leave_application_visa_service import _substitute_candidate
            _substitute_candidate(conn, substitute_employee_id, employee_id)
        consent_changed = (current["leave_start_date"] != leave_start_date or
                           current["leave_end_date"] != leave_end_date or
                           current["substitute_employee_id"] != substitute_employee_id)
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET language=:language,leave_start_date=:start,leave_end_date=:end,
                transfer_details=CAST(:transfer AS jsonb),
                 concurrent_details=CAST(:concurrent AS jsonb),application_details=CAST(:details AS jsonb),
                explanation=:explanation,substitute_employee_id=:substitute,
                substitute_user_id=CASE WHEN :changed THEN NULL ELSE substitute_user_id END,
                substitute_consent_status=CASE WHEN :changed THEN NULL ELSE substitute_consent_status END,
                substitute_comment=CASE WHEN :changed THEN NULL ELSE substitute_comment END,
                substitute_decided_at=CASE WHEN :changed THEN NULL ELSE substitute_decided_at END,
                context_snapshot=COALESCE(CAST(:snapshot AS jsonb),context_snapshot),
                revision=revision+1,updated_at=now()
            WHERE application_id=:id
        """), {"language": language, "start": leave_start_date, "end": leave_end_date,
               "explanation": _text(explanation) or None, "substitute": substitute_employee_id,
               "changed": consent_changed,
               "transfer": json.dumps(transfer, ensure_ascii=False) if transfer else None,
               "concurrent": json.dumps(concurrent, ensure_ascii=False) if concurrent else None,
               "details": json.dumps(application_details, ensure_ascii=False) if application_details else None,
               "snapshot": json.dumps(new_snapshot, ensure_ascii=False) if new_snapshot is not None else None,
               "id": application_id})
        if refresh_context:
            conn.execute(text("""
                INSERT INTO public.audit_log(actor_user_id,entity,entity_id,action,after_data)
                VALUES (:actor,'personnel_employee_application',:id,'draft_context_refreshed',CAST(:payload AS jsonb))
            """), {"actor": int(user["user_id"]), "id": application_id,
                   "payload": json.dumps({"revision": expected_revision + 1,
                       "template_version_id": current["template_version_id"],
                       "director_assignment_id": new_snapshot["director_assignment_id"]})})
        return _detail(conn, application_id, int(user["user_id"]), employee_id)
