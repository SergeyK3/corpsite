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
    if employee["person_id"] is not None:
        raise EmployeeIinConfirmationError("PERSON_ALREADY_LINKED", "Личная карточка уже связана с сотрудником.")

    # The same Person resolver used by the active personal-card workflow must
    # approve a new card before an Employee can claim the identifier.
    try:
        lock_and_recheck_iin_tx(conn, iin=iin)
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
    except IinWriterProtocolError as exc:
        messages = {
            "IIN_INVALID": ("Укажите подтверждённый ИИН из 12 цифр.", 422),
            "IIN_EMPLOYEE_CONFLICT": ("ИИН уже закреплён за другим сотрудником.", 409),
            "EMPLOYEE_IIN_CONFLICT": ("У сотрудника уже есть другой действующий ИИН.", 409),
        }
        message, status = messages.get(exc.code, ("Не удалось подтвердить ИИН.", 409))
        raise EmployeeIinConfirmationError(exc.code, message, status) from None

    if inserted:
        conn.execute(text("""
            INSERT INTO public.audit_log(actor_user_id, entity, entity_id, action, after_data)
            VALUES (:actor, 'employee_identities', :identity_id, 'employee_iin_confirmed',
                    CAST(:after_data AS jsonb))
        """), {
            "actor": actor_user_id,
            "identity_id": identity_id,
            "after_data": json.dumps({"employee_id": employee_id, "identity_type": "IIN", "source": "hr_dossier"}),
        })
    return {"employee_id": employee_id, "confirmed": True, "already_confirmed": not inserted}
