"""Create the first primary assignment for an existing operational Employee."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.services.enrollment_service import _ensure_assignment_link
from app.services.position_directory_service import require_selectable_position


class FirstPrimaryAssignmentError(ValueError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        self.code = code
        self.status = status
        super().__init__(message)


def _fail(code: str, message: str, status: int = 409) -> None:
    raise FirstPrimaryAssignmentError(code, message, status)


def first_primary_assignment_eligibility(conn: Connection, *, employee_id: int) -> dict[str, Any]:
    """Read-only admission check; the command rechecks all conditions under locks."""
    employee = conn.execute(text("""
        SELECT employee_id, person_id, is_active, operational_status
        FROM public.employees WHERE employee_id=:id
    """), {"id": employee_id}).mappings().one_or_none()
    if employee is None:
        _fail("EMPLOYEE_NOT_FOUND", "Сотрудник не найден.", 404)

    def blocked(code: str) -> dict[str, Any]:
        return {"eligible": False, "code": code}

    if employee["person_id"] is None:
        return blocked("PERSON_LINK_REQUIRED")
    if employee["is_active"] is not True or employee["operational_status"] != "active":
        return blocked("EMPLOYEE_INACTIVE")
    person_id = int(employee["person_id"])
    person = conn.execute(text("""
        SELECT person_status, merged_into_person_id
        FROM public.persons WHERE person_id=:id
    """), {"id": person_id}).mappings().one_or_none()
    if person is None or person["person_status"] != "active" or person["merged_into_person_id"] is not None:
        return blocked("PERSON_NOT_ACTIVE")
    active_employees = conn.execute(text("""
        SELECT employee_id FROM public.employees
        WHERE person_id=:person AND is_active IS TRUE ORDER BY employee_id
    """), {"person": person_id}).scalars().all()
    if active_employees != [employee_id]:
        return blocked("EMPLOYEE_PERSON_AMBIGUOUS")
    assignment_exists = conn.execute(text("""
        SELECT 1 FROM public.person_assignments WHERE person_id=:person LIMIT 1
    """), {"person": person_id}).first()
    if assignment_exists:
        return blocked("ASSIGNMENT_ALREADY_EXISTS")
    return {"eligible": True, "code": None}


def create_first_primary_assignment(
    conn: Connection,
    *,
    employee_id: int,
    expected_person_id: int,
    org_unit_id: int,
    position_id: int,
    rate: Decimal,
    start_date: date,
    reason: str,
    actor_user_id: int,
) -> dict[str, Any]:
    """Use the existing Employee/Person and the enrollment link, with safe replay."""
    if not reason.strip():
        _fail("REASON_REQUIRED", "Укажите основание первого назначения.", 422)
    if start_date > date.today():
        _fail("FUTURE_ASSIGNMENT", "Дата начала первого назначения не может быть в будущем.", 422)
    rate = Decimal(str(rate))
    if not rate.is_finite() or rate <= 0 or rate > Decimal("1.5"):
        _fail("RATE_INVALID", "Ставка должна быть больше 0 и не больше 1,5.", 422)

    employee = conn.execute(text("""
        SELECT employee_id, person_id, is_active, operational_status, full_name
        FROM public.employees WHERE employee_id=:id FOR UPDATE
    """), {"id": employee_id}).mappings().one_or_none()
    if employee is None:
        _fail("EMPLOYEE_NOT_FOUND", "Сотрудник не найден.", 404)
    if employee["person_id"] is None:
        _fail("PERSON_LINK_REQUIRED", "Сначала подтвердите личность и свяжите сотрудника с Person.")
    person_id = int(employee["person_id"])
    if person_id != expected_person_id:
        _fail("PERSON_LINK_CHANGED", "Связь сотрудника с Person изменилась. Обновите список.")
    if employee["is_active"] is not True or employee["operational_status"] != "active":
        _fail("EMPLOYEE_INACTIVE", "Первое назначение доступно только действующему сотруднику.")
    person = conn.execute(text("""
        SELECT person_id, person_status, merged_into_person_id
        FROM public.persons WHERE person_id=:id FOR UPDATE
    """), {"id": person_id}).mappings().one_or_none()
    if person is None or person["person_status"] != "active" or person["merged_into_person_id"] is not None:
        _fail("PERSON_NOT_ACTIVE", "Person сотрудника не является действующей однозначной карточкой.")
    active_employees = conn.execute(text("""
        SELECT employee_id FROM public.employees
        WHERE person_id=:person AND is_active IS TRUE ORDER BY employee_id FOR UPDATE
    """), {"person": person_id}).scalars().all()
    if active_employees != [employee_id]:
        _fail("EMPLOYEE_PERSON_AMBIGUOUS", "С Person связан не один действующий сотрудник.")

    key = f"first-primary:employee:{employee_id}"
    assignments = conn.execute(text("""
        SELECT assignment_id, assignment_key, org_unit_id, position_id, rate,
               start_date, is_primary, active_flag, lifecycle_status
        FROM public.person_assignments WHERE person_id=:person ORDER BY assignment_id FOR UPDATE
    """), {"person": person_id}).mappings().all()
    matches = [row for row in assignments if row["assignment_key"] == key]
    if matches:
        if len(matches) != 1 or len(assignments) != 1:
            _fail("ASSIGNMENT_AMBIGUOUS", "Для Person найдены неоднозначные назначения.")
        previous = matches[0]
        if not (previous["is_primary"] and previous["active_flag"] and
                previous["lifecycle_status"] == "active" and
                int(previous["org_unit_id"]) == org_unit_id and
                int(previous["position_id"]) == position_id and
                Decimal(str(previous["rate"])) == rate and previous["start_date"] == start_date):
            _fail("ASSIGNMENT_REPLAY_CONFLICT", "Первое назначение уже оформлено с другими реквизитами.")
        assignment_id = int(previous["assignment_id"])
        links = conn.execute(text("""
            SELECT link_id FROM public.employee_assignment_links
            WHERE employee_id=:employee AND assignment_id=:assignment AND link_status='active'
        """), {"employee": employee_id, "assignment": assignment_id}).scalars().all()
        if len(links) != 1:
            _fail("ASSIGNMENT_LINK_MISSING", "Назначение есть, но его связь с сотрудником нарушена.")
        return {"employee_id": employee_id, "person_id": person_id,
                "assignment_id": assignment_id, "link_id": int(links[0]), "already_applied": True}
    if assignments:
        _fail("ASSIGNMENT_ALREADY_EXISTS", "У Person уже есть назначение. Первое назначение повторно не создаётся.")

    unit = conn.execute(text("""
        SELECT unit_id, group_id FROM public.org_units
        WHERE unit_id=:id AND is_active IS TRUE
    """), {"id": org_unit_id}).mappings().one_or_none()
    if unit is None or unit["group_id"] not in (1, 2, 3):
        _fail("ORG_UNIT_INVALID", "Выберите действующее подразделение с указанной группой.", 422)
    require_selectable_position(conn, position_id)
    position = conn.execute(text("""
        SELECT position_id, job_code FROM public.position_directory WHERE position_id=:id
    """), {"id": position_id}).mappings().one_or_none()
    if position is None or not str(position["job_code"] or "").strip():
        _fail("POSITION_CODE_MISSING", "Выберите должность с кодом в справочнике.", 422)

    assignment_id = int(conn.execute(text("""
        INSERT INTO public.person_assignments
          (person_id, org_unit_id, position_id, employment_type, rate,
           start_date, active_flag, is_primary, lifecycle_status, assignment_key, source)
        VALUES (:person, :unit, :position, 'primary', :rate,
                :start_date, TRUE, TRUE, 'active', :key, 'enrollment')
        RETURNING assignment_id
    """), {"person": person_id, "unit": org_unit_id, "position": position_id,
           "rate": rate, "start_date": start_date, "key": key}).scalar_one())
    link_id = _ensure_assignment_link(
        conn, employee_id=employee_id, assignment_id=assignment_id,
        actor_user_id=actor_user_id, queue_id=None,
    )
    conn.execute(text("""
        UPDATE public.employees
        SET org_unit_id=:unit, position_id=:position, employment_rate=:rate,
            date_from=:start_date, updated_at=now()
        WHERE employee_id=:employee
    """), {"unit": org_unit_id, "position": position_id,
           "rate": rate, "start_date": start_date, "employee": employee_id})
    conn.execute(text("""
        INSERT INTO public.audit_log(actor_user_id, entity, entity_id, action, after_data)
        VALUES (:actor, 'person_assignments', :assignment, 'first_primary_assignment_created',
                CAST(:data AS jsonb))
    """), {"actor": actor_user_id, "assignment": assignment_id,
           "data": json.dumps({"employee_id": employee_id, "person_id": person_id,
                               "org_unit_id": org_unit_id, "position_id": position_id,
                               "rate": str(rate), "start_date": start_date.isoformat(),
                               "link_id": link_id, "reason": reason.strip()}, ensure_ascii=False)})
    return {"employee_id": employee_id, "person_id": person_id,
            "assignment_id": assignment_id, "link_id": link_id, "already_applied": False}
