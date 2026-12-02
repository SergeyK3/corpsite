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
from app.services.personnel_application_template_service import TYPE_CODES, TRANSFER_TYPE_CODE, CONCURRENT_TYPE_CODE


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
            WHERE v.status='PUBLISHED' AND t.type_code IN ('LEAVE.ANNUAL.GRANT','LEAVE.UNPAID.REQUEST','TRANSFER.REQUEST','CONCURRENT_DUTY.REQUEST')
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
            SELECT a.application_id,a.type_code,a.language,a.leave_start_date,a.leave_end_date,a.transfer_details,a.concurrent_details,
                   a.template_version_id,v.version_number,a.revision,a.status,a.submitted_at,
                   a.visa_decided_at,a.return_reason,a.substitute_consent_status,
                   a.substitute_employee_id,a.created_at,a.updated_at,t.name_ru,t.name_kk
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
                  additional_rate: Decimal | None = None) -> dict[str, Any]:
    employee_id = _require_link(user)
    if type_code not in TYPE_CODES or language not in {"ru", "kk"}:
        raise EmployeeApplicationError("APPLICATION_FIELDS_INVALID", "Выберите опубликованный тип и язык заявления.", status=422)
    if type_code == TRANSFER_TYPE_CODE:
        if transfer_date is None:
            raise EmployeeApplicationError("TRANSFER_DATE_REQUIRED", "Укажите дату перевода.", status=422)
        leave_start_date = leave_end_date = transfer_date
    elif type_code == CONCURRENT_TYPE_CODE:
        if concurrent_start_date is None:
            raise EmployeeApplicationError("CONCURRENT_DATE_REQUIRED", "Укажите дату начала совмещения.", status=422)
        leave_start_date = leave_end_date = concurrent_start_date
    else:
        if leave_start_date is None or leave_end_date is None:
            raise EmployeeApplicationError("APPLICATION_DATES_REQUIRED", "Укажите даты отпуска.", status=422)
        _validate_dates(leave_start_date, leave_end_date)
    snapshot = _snapshot(employee_id)
    with engine.begin() as conn:
        version = conn.execute(text("""
            SELECT v.version_id FROM public.personnel_application_template_versions v
            JOIN public.personnel_application_templates t ON t.template_id=v.template_id
            WHERE v.version_id=:version AND v.status='PUBLISHED' AND t.type_code=:type FOR SHARE OF v
        """), {"version": template_version_id, "type": type_code}).first()
        if version is None:
            raise EmployeeApplicationError("TEMPLATE_VERSION_CHANGED", "Опубликованная версия шаблона изменилась. Обновите форму.", status=409)
        transfer = (_transfer_details(conn, org_unit_id=target_org_unit_id,
            position_id=target_position_id, rate=transfer_rate) if type_code == TRANSFER_TYPE_CODE else None)
        concurrent = (_concurrent_details(conn, employee_id, assignment_id=base_assignment_id,
            org_unit_id=target_org_unit_id, position_id=target_position_id,
            additional_rate=additional_rate) if type_code == CONCURRENT_TYPE_CODE else None)
        application_id = conn.execute(text("""
            INSERT INTO public.personnel_employee_application_drafts
              (owner_user_id,employee_id,template_version_id,type_code,language,
                leave_start_date,leave_end_date,context_snapshot,transfer_details,concurrent_details)
            VALUES (:user,:employee,:version,:type,:language,:start,:end,CAST(:snapshot AS jsonb),
                    CAST(:transfer AS jsonb),CAST(:concurrent AS jsonb))
            RETURNING application_id
        """), {"user": int(user["user_id"]), "employee": employee_id, "version": template_version_id,
               "type": type_code, "language": language, "start": leave_start_date, "end": leave_end_date,
               "snapshot": json.dumps(snapshot, ensure_ascii=False),
                "transfer": json.dumps(transfer, ensure_ascii=False) if transfer else None,
                "concurrent": json.dumps(concurrent, ensure_ascii=False) if concurrent else None}).scalar_one()
        return _detail(conn, application_id, int(user["user_id"]), employee_id)


def update_draft(user: dict[str, Any], application_id: int, *, expected_revision: int,
                 language: str, leave_start_date: date | None = None, leave_end_date: date | None = None,
                 transfer_date: date | None = None, target_org_unit_id: int | None = None,
                 target_position_id: int | None = None, transfer_rate: Decimal | None = None,
                  concurrent_start_date: date | None = None, base_assignment_id: int | None = None,
                  additional_rate: Decimal | None = None,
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
        elif current["type_code"] == CONCURRENT_TYPE_CODE:
            concurrent_start_date = concurrent_start_date or current["leave_start_date"]
            leave_start_date = leave_end_date = concurrent_start_date
            if substitute_employee_id is not None:
                raise EmployeeApplicationError("CONCURRENT_SUBSTITUTE_UNSUPPORTED", "Замещающий не указывается в заявлении о совмещении.", status=422)
            previous = current.get("concurrent_details") or {}
            assignment_id = base_assignment_id or previous.get("base_assignment_id")
            unit_id = target_org_unit_id or previous.get("org_unit_id")
            position_id = target_position_id or previous.get("position_id")
            rate = additional_rate if additional_rate is not None else previous.get("additional_rate")
            if (not refresh_context and previous and assignment_id == previous.get("base_assignment_id")
                    and unit_id == previous.get("org_unit_id") and position_id == previous.get("position_id")
                    and Decimal(str(rate)) == Decimal(str(previous.get("additional_rate")))):
                concurrent = previous
            else:
                concurrent = _concurrent_details(conn, employee_id, assignment_id=assignment_id,
                    org_unit_id=unit_id, position_id=position_id, additional_rate=rate)
            transfer = None
        else:
            if leave_start_date is None or leave_end_date is None:
                raise EmployeeApplicationError("APPLICATION_DATES_REQUIRED", "Укажите даты отпуска.", status=422)
            _validate_dates(leave_start_date, leave_end_date)
            transfer = None
            concurrent = None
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
                 concurrent_details=CAST(:concurrent AS jsonb),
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
