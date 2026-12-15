"""Confirm an existing Employee's IIN before creating the linked Person card."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.services.adr048_person_resolution_service import resolve_person_create_or_link_exact_iin_tx
from app.services.iin_writer_protocol import (
    IinWriterProtocolError,
    ensure_employee_iin_identity_tx,
    lock_and_recheck_iin_tx,
)


class EmployeeIinConfirmationError(ValueError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        self.code = code
        self.status = status
        super().__init__(message)


def confirm_employee_iin_tx(
    conn: Connection,
    *,
    employee_id: int,
    iin: str,
    actor_user_id: int,
    scope_unit_ids: set[int] | None = None,
) -> dict[str, Any]:
    """Store only the identifier on the existing Employee; leave Person and jobs alone."""
    employee = conn.execute(text("""
        SELECT employee_id, person_id, org_unit_id, is_active, operational_status
        FROM public.employees WHERE employee_id=:employee_id FOR UPDATE
    """), {"employee_id": employee_id}).mappings().one_or_none()
    if employee is None:
        raise EmployeeIinConfirmationError("EMPLOYEE_NOT_FOUND", "Сотрудник не найден.", 404)
    if scope_unit_ids is not None and employee["org_unit_id"] not in scope_unit_ids:
        raise EmployeeIinConfirmationError("ORG_SCOPE_DENIED", "Сотрудник вне доступного подразделения.", 403)
    if employee["is_active"] is not True or employee["operational_status"] != "active":
        raise EmployeeIinConfirmationError("EMPLOYEE_INACTIVE", "Подтверждение доступно только действующему сотруднику.")
    person_id = employee["person_id"]
    person = None
    if person_id is not None:
        person = conn.execute(text("""
            SELECT person_id, iin, person_status, merged_into_person_id
            FROM public.persons WHERE person_id=:person_id FOR UPDATE
        """), {"person_id": person_id}).mappings().one_or_none()
        if person is None or person["person_status"] != "active" or person["merged_into_person_id"] is not None:
            raise EmployeeIinConfirmationError("PERSON_LINK_INVALID", "Связанная личная карточка недоступна для подтверждения ИИН.")
        if person["iin"] is not None and person["iin"] != iin:
            raise EmployeeIinConfirmationError("PERSON_IIN_CONFLICT", "В личной карточке уже указан другой ИИН.")

    # The same Person resolver used by the active personal-card workflow must
    # approve a new card before an Employee can claim the identifier.
    try:
        lock_and_recheck_iin_tx(conn, iin=iin)
        if person is not None:
            state = lock_and_recheck_iin_tx(conn, iin=iin)
            if set(state.person_ids) - {int(person_id)}:
                raise EmployeeIinConfirmationError("PERSON_IIN_EXISTS", "Для этого ИИН уже существует другая личная карточка.")
            if set(state.active_identity_employee_ids) - {int(employee_id)}:
                raise EmployeeIinConfirmationError("IIN_EMPLOYEE_CONFLICT", "ИИН уже закреплён за другим сотрудником.")
        else:
            resolution = resolve_person_create_or_link_exact_iin_tx(
                conn, iin=iin, target_employee_id=employee_id,
            )
            if resolution.decision != "P0_CREATE":
                raise EmployeeIinConfirmationError(
                    "PERSON_IIN_EXISTS", "Для этого ИИН уже существует личная карточка. Требуется сверка личности."
                )
        identity_id, inserted = ensure_employee_iin_identity_tx(
            conn, employee_id=employee_id, iin=iin, created_by=actor_user_id
        )
        person_updated = False
        if person is not None and person["iin"] is None:
            person_updated = conn.execute(text("""
                UPDATE public.persons SET iin=:iin, updated_at=now()
                WHERE person_id=:person_id AND iin IS NULL
            """), {"iin": iin, "person_id": person_id}).rowcount == 1
            if not person_updated:
                raise EmployeeIinConfirmationError("PERSON_IIN_CONFLICT", "Личная карточка изменилась. Повторите проверку.")
    except IinWriterProtocolError as exc:
        messages = {
            "IIN_INVALID": ("Укажите подтверждённый ИИН из 12 цифр.", 422),
            "IIN_EMPLOYEE_CONFLICT": ("ИИН уже закреплён за другим сотрудником.", 409),
            "EMPLOYEE_IIN_CONFLICT": ("У сотрудника уже есть другой действующий ИИН.", 409),
        }
        message, status = messages.get(exc.code, ("Не удалось подтвердить ИИН.", 409))
        raise EmployeeIinConfirmationError(exc.code, message, status) from None

    if inserted or person_updated:
        conn.execute(text("""
            INSERT INTO public.audit_log(actor_user_id, entity, entity_id, action, after_data)
            VALUES (:actor, :entity, :entity_id, 'employee_iin_confirmed',
                    CAST(:after_data AS jsonb))
        """), {
            "actor": actor_user_id,
            "entity": "persons" if person is not None else "employee_identities",
            "entity_id": int(person_id) if person is not None else identity_id,
            "after_data": json.dumps({"employee_id": employee_id, "person_id": person_id,
                                      "identity_type": "IIN", "source": "hr_dossier"}),
        })
    return {"employee_id": employee_id, "confirmed": True,
            "already_confirmed": not inserted and not person_updated}
