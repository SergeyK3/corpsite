"""Canonical IIN and birth-date correction inside a caller-owned transaction."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.services.iin_writer_protocol import (
    IinWriterProtocolError,
    acquire_iin_advisory_locks_tx,
    ensure_employee_iin_identity_tx,
    lock_and_recheck_iin_tx,
)


def apply_general_identity_correction_tx(
    conn: Connection, *, person_id: int, employee_id: int | None,
    proposed: dict[str, str], actor_id: int,
    expected_updated_at: datetime | None = None,
) -> tuple[dict[str, str | None], dict[str, str | None]]:
    """Update Person and its active Employee IIN identity atomically.

    ``proposed`` is already validated by the shared general-section normalizer.
    A missing key leaves the existing value unchanged.  An explicit null is not
    accepted: this action fills or corrects values; it does not clear them.
    """
    row = conn.execute(text("""
        SELECT iin, birth_date, updated_at, person_status FROM public.persons
        WHERE person_id=:pid FOR UPDATE
    """), {"pid": person_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Личная карточка не найдена.")
    if row["person_status"] != "active":
        raise HTTPException(409, "Откройте действующую личную карточку.")
    if expected_updated_at is not None and row["updated_at"] != expected_updated_at:
        raise HTTPException(409, "Карточка изменилась. Обновите её и повторите исправление.")
    before = {"iin": row["iin"], "birth_date": row["birth_date"].isoformat() if row["birth_date"] else None}
    after = {**before, **proposed}
    if after == before:
        raise HTTPException(422, "Укажите новое значение ИИН или даты рождения.")

    new_iin = after["iin"]
    if "iin" in proposed and new_iin != before["iin"]:
        active_identities = []
        if employee_id is not None:
            active_identities = conn.execute(text("""
                SELECT identity_id, identity_value FROM public.employee_identities
                WHERE employee_id=:eid AND identity_type='IIN' AND valid_to IS NULL FOR UPDATE
            """), {"eid": employee_id}).mappings().all()
        acquire_iin_advisory_locks_tx(conn, [new_iin, *[str(item["identity_value"]) for item in active_identities]])
        holders = lock_and_recheck_iin_tx(conn, iin=new_iin)
        if set(holders.person_ids) - {person_id} or set(holders.active_identity_employee_ids) - ({employee_id} if employee_id else set()):
            raise HTTPException(409, "Этот ИИН уже указан в другой карточке. Проверьте номер.")
        for identity in active_identities:
            if identity["identity_value"] != new_iin:
                conn.execute(text("""
                    UPDATE public.employee_identities SET valid_to=CURRENT_DATE,is_primary=FALSE
                    WHERE identity_id=:id
                """), {"id": identity["identity_id"]})
        if employee_id is not None:
            try:
                ensure_employee_iin_identity_tx(conn, employee_id=employee_id, iin=new_iin, created_by=actor_id)
            except IinWriterProtocolError as exc:
                raise HTTPException(409, "Этот ИИН уже указан в другой карточке. Проверьте номер.") from exc

    conn.execute(text("""
        UPDATE public.persons SET iin=:iin, birth_date=:birth_date, updated_at=now()
        WHERE person_id=:pid
    """), {"pid": person_id, "iin": after["iin"],
          "birth_date": date.fromisoformat(after["birth_date"]) if after["birth_date"] else None})
    return before, after
