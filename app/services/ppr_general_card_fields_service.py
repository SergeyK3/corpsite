"""Transactional updates of canonical general card fields and display names."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection


_FIELDS = frozenset({"last_name", "first_name", "middle_name", "birth_date"})
_NAME_FIELDS = frozenset({"last_name", "first_name", "middle_name"})


def apply_general_card_fields(conn: Connection, *, person_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    """Apply whitelisted values inside the caller's transaction; return name sync details."""
    if not updates or not updates.keys() <= _FIELDS:
        raise ValueError("Invalid general card fields")
    before = conn.execute(text("""SELECT full_name,last_name,first_name,middle_name,birth_date
        FROM public.persons WHERE person_id=:p FOR UPDATE"""), {"p":person_id}).mappings().one()
    values = {key:before[key] for key in _FIELDS}
    normalized_updates: dict[str, Any] = {}
    for key, value in updates.items():
        if key == "birth_date":
            if value is not None and not isinstance(value, date):
                raise ValueError("Invalid birth date")
        elif value is not None:
            value = " ".join(str(value).split())
            if not value:
                raise ValueError("Empty name part")
        values[key] = value
        normalized_updates[key] = value
    full_name = before["full_name"]
    if updates.keys() & _NAME_FIELDS:
        if not values["last_name"] or not values["first_name"]:
            raise ValueError("Last and first name are required")
        full_name = " ".join(str(values[key]) for key in ("last_name", "first_name", "middle_name") if values[key])
    assignments = ",".join(f"{key}=:{key}" for key in normalized_updates)
    conn.execute(text(f"UPDATE public.persons SET {assignments},full_name=:full_name,updated_at=now() WHERE person_id=:p"),
                 {**normalized_updates,"full_name":full_name,"p":person_id})
    employee_ids: list[int] = []
    if updates.keys() & _NAME_FIELDS:
        employee_ids = [int(value) for value in conn.execute(text("""UPDATE public.employees
            SET full_name=:full_name WHERE person_id=:p RETURNING employee_id"""),
            {"full_name":full_name,"p":person_id}).scalars()]
    return {"before_full_name":before["full_name"],"full_name":full_name,"employee_ids":employee_ids}
