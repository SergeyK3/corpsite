"""The IIN confirmation must not claim an unlinked Person's IIN."""
from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.engine import engine
from app.services.employee_iin_confirmation_service import (
    EmployeeIinConfirmationError,
    confirm_employee_iin_tx,
)


def _unused_iin(conn, excluded: set[str] | None = None) -> str:
    while True:
        candidate = f"8{uuid4().int % 100_000_000_000:011d}"
        if candidate in (excluded or set()):
            continue
        occupied = conn.execute(text("""
            SELECT EXISTS (SELECT 1 FROM public.persons WHERE iin=:iin)
                OR EXISTS (SELECT 1 FROM public.employee_identities
                           WHERE identity_type='IIN' AND identity_value=:iin)
        """), {"iin": candidate}).scalar_one()
        if not occupied:
            return candidate


def _state(conn, employee_id: int, person_id: int) -> tuple:
    employee = conn.execute(text("""
        SELECT to_jsonb(e) FROM public.employees e WHERE employee_id=:id
    """), {"id": employee_id}).scalar_one()
    identities = tuple(conn.execute(text("""
        SELECT to_jsonb(i) FROM public.employee_identities i
        WHERE employee_id=:id ORDER BY identity_id
    """), {"id": employee_id}).scalars())
    person = conn.execute(text("""
        SELECT to_jsonb(p) FROM public.persons p WHERE person_id=:id
    """), {"id": person_id}).scalar_one()
    return employee, identities, person


def test_unlinked_person_iin_conflict_preserves_records_and_free_iin_succeeds():
    # A single rollback-only transaction makes this safe on TEST too.
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            actor = int(conn.execute(text("SELECT user_id FROM public.users ORDER BY user_id LIMIT 1")).scalar_one())
            chosen: set[str] = set()
            for _ in range(3):
                chosen.add(_unused_iin(conn, chosen))
            old_iin, taken_iin, free_iin = sorted(chosen)
            suffix = uuid4().hex[:12]
            employee_id = int(conn.execute(text("""
                INSERT INTO public.employees(full_name, is_active, operational_status)
                VALUES (:name, TRUE, 'active') RETURNING employee_id
            """), {"name": f"IIN confirmation test {suffix}"}).scalar_one())
            conn.execute(text("""
                INSERT INTO public.employee_identities
                    (employee_id, identity_type, identity_value, valid_to, is_primary, created_by)
                VALUES (:employee_id, 'IIN', :iin, CURRENT_DATE - 1, TRUE, :actor)
            """), {"employee_id": employee_id, "iin": old_iin, "actor": actor})
            person_id = int(conn.execute(text("""
                INSERT INTO public.persons(full_name, match_key, person_status, source, iin)
                VALUES (:name, :key, 'active', 'manual', :iin) RETURNING person_id
            """), {"name": f"Unlinked Person {suffix}", "key": f"iin-confirm:{suffix}", "iin": taken_iin}).scalar_one())
            assert conn.execute(text("SELECT count(*) FROM public.employees WHERE person_id=:id"), {"id": person_id}).scalar_one() == 0

            before = _state(conn, employee_id, person_id)
            assert before[0]["person_id"] is None
            assert [item["identity_value"] for item in before[1]] == [old_iin]
            with pytest.raises(EmployeeIinConfirmationError) as failure:
                confirm_employee_iin_tx(conn, employee_id=employee_id, iin=taken_iin, actor_user_id=actor)
            assert (failure.value.code, failure.value.status) == ("PERSON_IIN_EXISTS", 409)
            assert _state(conn, employee_id, person_id) == before

            result = confirm_employee_iin_tx(conn, employee_id=employee_id, iin=free_iin, actor_user_id=actor)
            assert result == {"employee_id": employee_id, "confirmed": True, "already_confirmed": False}
            after = _state(conn, employee_id, person_id)
            assert after[0]["person_id"] is None
            assert after[2] == before[2]
            assert [item["identity_value"] for item in after[1]] == [old_iin, free_iin]
            assert conn.execute(text("SELECT count(*) FROM public.persons WHERE iin=:iin"), {"iin": free_iin}).scalar_one() == 0
        finally:
            transaction.rollback()
