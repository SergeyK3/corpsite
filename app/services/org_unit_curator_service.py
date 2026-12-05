"""Curating deputy assignments stored separately from department heads."""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from app.db.engine import engine

DEPUTY_CODES = frozenset({"DEP_MED", "DEP_ADMIN", "DEP_OUTPATIENT_AUDIT", "DEP_STRATEGY"})


def curator_candidates() -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT u.user_id,e.employee_id,e.full_name,p.job_code,p.name AS position_name,
                   pa.assignment_id,pa.start_date,pa.end_date
            FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
            JOIN public.position_directory p ON p.position_id=pa.position_id
            WHERE u.is_active IS TRUE AND pa.is_primary IS TRUE
              AND pa.active_flag IS TRUE AND pa.lifecycle_status='active'
              AND pa.start_date<=CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
              AND p.job_code = ANY(:codes)
            ORDER BY e.full_name,u.user_id
        """), {"codes": list(DEPUTY_CODES)}).mappings().all()
        return [dict(row) for row in rows]


def unit_curator(unit_id: int, *, on_date: date | None = None) -> dict[str, Any]:
    with engine.connect() as conn:
        on_date = on_date or conn.execute(text("SELECT CURRENT_DATE")).scalar_one()
        unit = conn.execute(text("SELECT unit_id,name FROM public.org_units WHERE unit_id=:unit"),
                            {"unit": unit_id}).mappings().first()
        if unit is None:
            raise LookupError(f"org unit not found: unit_id={unit_id}")
        rows = conn.execute(text("""
            SELECT m.manager_id,m.unit_id,m.user_id,m.date_from,m.date_to,m.is_active,
                   e.full_name AS curator_name
            FROM public.org_unit_managers m
            LEFT JOIN public.users u ON u.user_id=m.user_id
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            WHERE m.unit_id=:unit AND m.manager_type='CURATOR'
            ORDER BY m.date_from DESC,m.manager_id DESC
        """), {"unit": unit_id}).mappings().all()
    items = [dict(row) for row in rows]
    current = [row for row in items if row["is_active"] and row["date_from"] <= on_date
               and (row["date_to"] is None or row["date_to"] >= on_date)]
    return {"unit_id": unit_id, "unit_name": unit["name"], "on_date": on_date,
            "current": current[0] if len(current) == 1 else None,
            "ambiguous": len(current) > 1, "history": items}


def set_unit_curator(*, actor_user_id: int, unit_id: int, user_id: int | None,
                     date_from: date, date_to: date | None = None) -> dict[str, Any]:
    if date_to is not None and date_to < date_from:
        raise ValueError("Дата окончания курации раньше даты начала.")
    with engine.begin() as conn:
        unit = conn.execute(text("SELECT unit_id FROM public.org_units WHERE unit_id=:unit FOR UPDATE"),
                            {"unit": unit_id}).mappings().first()
        if unit is None:
            raise LookupError(f"org unit not found: unit_id={unit_id}")
        if user_id is not None:
            candidates = conn.execute(text("""
                SELECT u.user_id,e.employee_id,p.job_code
                FROM public.users u
                JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
                JOIN public.person_assignments pa ON pa.person_id=e.person_id
                JOIN public.position_directory p ON p.position_id=pa.position_id
                WHERE u.user_id=:user AND u.is_active IS TRUE
                  AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
                  AND pa.lifecycle_status='active' AND pa.start_date<=:as_of
                  AND (pa.end_date IS NULL OR pa.end_date>=:as_of)
                  AND p.job_code = ANY(:codes)
            """), {"user": user_id, "as_of": date_from,
                   "codes": list(DEPUTY_CODES)}).mappings().all()
            if len(candidates) != 1:
                raise ValueError("Куратор должен иметь один активный аккаунт и действующее основное назначение заместителя на дату начала.")
        existing = conn.execute(text("""
            SELECT manager_id,user_id,date_from,date_to FROM public.org_unit_managers
            WHERE unit_id=:unit AND manager_type='CURATOR' AND is_active IS TRUE
              AND date_from<=:as_of AND (date_to IS NULL OR date_to>=:as_of)
            FOR UPDATE
        """), {"unit": unit_id, "as_of": date_from}).mappings().all()
        if len(existing) > 1:
            raise ValueError("У подразделения несколько действующих кураторов на эту дату.")
        if existing:
            old = existing[0]
            if old["user_id"] == user_id and old["date_from"] == date_from and old["date_to"] == date_to:
                return unit_curator(unit_id)
            if old["date_from"] < date_from:
                conn.execute(text("""
                    UPDATE public.org_unit_managers SET date_to=:end_date
                    WHERE manager_id=:id
                """), {"end_date": date_from - timedelta(days=1), "id": old["manager_id"]})
            else:
                conn.execute(text("UPDATE public.org_unit_managers SET is_active=FALSE WHERE manager_id=:id"),
                             {"id": old["manager_id"]})
        if user_id is not None:
            overlap = conn.execute(text("""
                SELECT manager_id FROM public.org_unit_managers
                WHERE unit_id=:unit AND manager_type='CURATOR' AND is_active IS TRUE
                  AND date_from<=COALESCE(:date_to,'infinity'::date)
                  AND (date_to IS NULL OR date_to>=:date_from)
                LIMIT 1
            """), {"unit": unit_id, "date_from": date_from, "date_to": date_to}).scalar_one_or_none()
            if overlap is not None:
                raise ValueError("Период нового куратора пересекается с существующим назначением.")
            conn.execute(text("""
                INSERT INTO public.org_unit_managers
                  (unit_id,user_id,manager_type,date_from,date_to,is_active)
                VALUES (:unit,:user,'CURATOR',:date_from,:date_to,TRUE)
            """), {"unit": unit_id, "user": user_id,
                   "date_from": date_from, "date_to": date_to})
        conn.execute(text("""
            INSERT INTO public.audit_log(actor_user_id,entity,entity_id,action,after_data)
            VALUES (:actor,'org_unit',:unit,'curator_changed',CAST(:data AS jsonb))
        """), {"actor": actor_user_id, "unit": unit_id,
               "data": json.dumps({"curator_user_id": user_id, "date_from": date_from.isoformat(),
                                   "date_to": date_to.isoformat() if date_to else None})})
    return unit_curator(unit_id)
