"""TEST administration of dated department-head assignments.

HEAD and CURATOR are distinct manager types. This service only changes HEAD.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.services.security_audit_service import write_security_event
from app.services.test_account_lifecycle_service import require_test_database


def _head_state(conn, unit_id: int, on_date: date) -> dict[str, Any]:
    current = conn.execute(text("""SELECT m.manager_id, m.user_id, m.date_from, m.date_to,
            u.full_name, u.login, u.employee_id
        FROM public.org_unit_managers m
        JOIN public.users u ON u.user_id=m.user_id
        WHERE m.unit_id=:unit AND upper(btrim(m.manager_type))='HEAD'
          AND m.is_active=TRUE AND u.is_active=TRUE
          AND (m.date_from IS NULL OR m.date_from<=:day)
          AND (m.date_to IS NULL OR m.date_to>=:day)
        ORDER BY m.date_from DESC NULLS LAST, m.manager_id DESC LIMIT 1"""),
        {"unit": unit_id, "day": on_date}).mappings().first()
    curator = conn.execute(text("""SELECT m.manager_id, m.user_id, m.date_from, m.date_to,
            u.full_name, u.login
        FROM public.org_unit_managers m
        JOIN public.users u ON u.user_id=m.user_id
        WHERE m.unit_id=:unit AND upper(btrim(m.manager_type))='CURATOR'
          AND m.is_active=TRUE AND u.is_active=TRUE
          AND (m.date_from IS NULL OR m.date_from<=:day)
          AND (m.date_to IS NULL OR m.date_to>=:day)
        ORDER BY m.date_from DESC NULLS LAST, m.manager_id DESC LIMIT 1"""),
        {"unit": unit_id, "day": on_date}).mappings().first()
    candidates = conn.execute(text("""SELECT u.user_id, u.login, u.full_name, u.employee_id,
            e.position_id, p.name AS position_name
        FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id
        JOIN public.roles r ON r.role_id=u.role_id
        LEFT JOIN public.positions p ON p.position_id=e.position_id
        WHERE e.org_unit_id=:unit AND e.is_active=TRUE
          AND (e.date_from IS NULL OR e.date_from<=:day)
          AND (e.date_to IS NULL OR e.date_to>=:day)
          AND u.is_active=TRUE AND u.locked_at IS NULL AND u.login IS NOT NULL
          AND r.code='EMPLOYEE'
        ORDER BY u.full_name, u.user_id"""),
        {"unit": unit_id, "day": on_date}).mappings().all()
    return {"unit_id": unit_id, "on_date": on_date.isoformat(),
            "current_head": dict(current) if current else None,
            "curator": dict(curator) if curator else None,
            "candidates": [dict(row) for row in candidates]}


def get_unit_head_settings(unit_id: int, *, on_date: date | None = None) -> dict[str, Any]:
    require_test_database()
    day = on_date or date.today()
    with engine.connect() as conn:
        exists = conn.execute(text("SELECT 1 FROM public.org_units WHERE unit_id=:unit"),
                              {"unit": unit_id}).scalar_one_or_none()
        if exists is None:
            raise LookupError("Подразделение не найдено.")
        return _head_state(conn, unit_id, day)


def assign_unit_head(*, unit_id: int, user_id: int, effective_date: date,
                     actor_user_id: int) -> dict[str, Any]:
    require_test_database()
    if effective_date < date.today():
        raise ValueError("Дата начала не может быть раньше текущего дня.")
    with engine.begin() as conn:
        unit = conn.execute(text("""SELECT unit_id, is_active FROM public.org_units
            WHERE unit_id=:unit FOR UPDATE"""), {"unit": unit_id}).mappings().first()
        if unit is None:
            raise LookupError("Подразделение не найдено.")
        if not unit["is_active"]:
            raise ValueError("Назначить руководителя неактивного подразделения нельзя.")
        candidate = conn.execute(text("""SELECT u.user_id, u.employee_id, u.full_name,
                u.is_active, u.locked_at, u.login, e.org_unit_id, e.is_active AS employee_active,
                e.date_from AS employee_from, e.date_to AS employee_to, r.code AS role_code
            FROM public.users u
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            LEFT JOIN public.roles r ON r.role_id=u.role_id
            WHERE u.user_id=:user FOR SHARE OF u"""), {"user": user_id}).mappings().first()
        if (candidate is None or candidate["employee_id"] is None
                or not candidate["is_active"] or candidate["locked_at"] is not None
                or not candidate["login"] or candidate["role_code"] != "EMPLOYEE"
                or not candidate["employee_active"] or candidate["org_unit_id"] != unit_id
                or (candidate["employee_from"] is not None and candidate["employee_from"] > effective_date)
                or (candidate["employee_to"] is not None and candidate["employee_to"] < effective_date)):
            raise ValueError("Выберите действующий аккаунт сотрудника этого подразделения с рабочей ролью.")
        existing = conn.execute(text("""SELECT manager_id, user_id, date_from, date_to
            FROM public.org_unit_managers
            WHERE unit_id=:unit AND upper(btrim(manager_type))='HEAD'
              AND is_active=TRUE AND (date_to IS NULL OR date_to>=:start)
            ORDER BY manager_id FOR UPDATE"""),
            {"unit": unit_id, "start": effective_date}).mappings().all()
        current = next((row for row in existing
                        if (row["date_from"] is None or row["date_from"] <= effective_date)
                        and (row["date_to"] is None or row["date_to"] >= effective_date)), None)
        if current and int(current["user_id"]) == user_id:
            return {**_head_state(conn, unit_id, effective_date),
                    "assignment_status": "ALREADY_EFFECTIVE"}
        if any(row["date_from"] is not None and row["date_from"] >= effective_date
               for row in existing):
            raise ValueError("На эту дату уже начинается другое назначение руководителя.")
        previous_ids = [int(row["manager_id"]) for row in existing]
        cutoff = effective_date - timedelta(days=1)
        for row in existing:
            conn.execute(text("""UPDATE public.org_unit_managers
                SET date_to=:cutoff, is_active=:active
                WHERE manager_id=:manager"""),
                {"cutoff": cutoff, "active": cutoff >= date.today(),
                 "manager": int(row["manager_id"])})
        inserted = conn.execute(text("""INSERT INTO public.org_unit_managers
            (unit_id, user_id, manager_type, date_from, date_to, is_active)
            VALUES (:unit, :user, 'HEAD', :start, NULL, TRUE)
            RETURNING manager_id"""),
            {"unit": unit_id, "user": user_id, "start": effective_date}).scalar_one()
        write_security_event(event_type="ACCESS_CHANGED", actor_user_id=actor_user_id,
            target_user_id=user_id, target_employee_id=int(candidate["employee_id"]),
            metadata={"action": "org_unit_head_assigned", "unit_id": unit_id,
                      "effective_date": effective_date.isoformat(),
                      "new_manager_id": int(inserted), "previous_manager_ids": previous_ids}, conn=conn)
        return {**_head_state(conn, unit_id, effective_date),
                "assignment_status": "CREATED"}
