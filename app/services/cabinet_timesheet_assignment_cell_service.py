"""Edit the assignment-scoped secondary rows shown in the TEST timesheet."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import (
    _assert_timesheet_editable, _binding, _ensure_grid, _month,
)
from app.services.schedule_absence_codes import normalize_absence_input
from app.services.test_surg1_sep2026_secondary_timesheet import enabled, assignments

ABSENCE_CODES = {"О", "ОТ", "Б", "А", "К", "ДО", "Д", "Ә", "Ә/Р", "ОБС", "Н", "ПР"}


def save_secondary_timesheet_cell(user: dict[str, Any], *, month: str,
                                  assignment_id: int, employee_id: int,
                                  work_date: date, expected_revision: int,
                                  shift_code: str | None, hours: Decimal | None,
                                  night_hours: Decimal | None,
                                  absence_code: str | None,
                                  kind: str = "timesheet") -> dict[str, Any]:
    if kind not in {"timesheet", "timesheet_extra"}:
        raise HTTPException(422, "Некорректный вид табеля.")
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне выбранного месяца.")
    shift = (shift_code or "").strip() or None
    absence = normalize_absence_input(absence_code)
    if (shift and len(shift) > 12) or (hours is not None and not 0 <= hours <= 24) \
            or (night_hours is not None and (hours is None or not 0 <= night_hours <= hours)) \
            or (absence and absence not in ABSENCE_CODES) \
            or sum(value is not None for value in (shift, hours, absence)) > 1:
        raise HTTPException(422, "Укажите часы, код смены или код отсутствия в одной ячейке.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user)
        if kind == "timesheet_extra":
            from app.services.cabinet_extra_timesheet_service import extra_timesheet_assignments
            if conn.execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
                raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
            candidates = extra_timesheet_assignments(conn, unit, work_date)
        else:
            if not enabled(conn, unit, first):
                raise HTTPException(403, "Дополнительная строка табеля недоступна.")
            candidates = assignments(conn)
        matching = [row for row in candidates
                    if int(row["assignment_id"]) == assignment_id
                    and int(row["employee_id"]) == employee_id]
        if len(matching) != 1:
            raise HTTPException(403, "Назначение не относится к доступной строке табеля.")
        grid = _ensure_grid(conn, unit, first, kind, actor)
        grid_id = int(grid["grid_id"])
        _assert_timesheet_editable(conn, grid_id)
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "Табель изменился. Обновите страницу.")
        values = {"shift_code": shift, "hours": hours,
                  "night_hours": night_hours, "absence_code": absence}
        params = {"grid": grid_id, "assignment": assignment_id,
                  "employee": employee_id, "day": work_date, "actor": actor, **values}
        prior = conn.execute(text("""
            SELECT shift_code,hours,night_hours,absence_code
            FROM public.cabinet_timesheet_assignment_cells
            WHERE grid_id=:grid AND assignment_id=:assignment AND work_date=:day
        """), params).mappings().first()
        if (prior is None and all(value is None for value in values.values())) \
                or (prior is not None and all(prior[key] == value for key, value in values.items())):
            return {"revision": expected_revision, "approved_reset": False}
        if all(value is None for value in values.values()):
            conn.execute(text("""
                DELETE FROM public.cabinet_timesheet_assignment_cells
                WHERE grid_id=:grid AND assignment_id=:assignment AND work_date=:day
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO public.cabinet_timesheet_assignment_cells
                  (grid_id,assignment_id,employee_id,work_date,shift_code,hours,
                   night_hours,absence_code,updated_by)
                VALUES (:grid,:assignment,:employee,:day,:shift_code,:hours,
                        :night_hours,:absence_code,:actor)
                ON CONFLICT (grid_id,assignment_id,work_date) DO UPDATE SET
                  shift_code=EXCLUDED.shift_code,hours=EXCLUDED.hours,
                  night_hours=EXCLUDED.night_hours,absence_code=EXCLUDED.absence_code,
                  updated_by=EXCLUDED.updated_by,updated_at=now()
            """), params)
        revision = expected_revision + 1
        reset = conn.execute(text("""
            UPDATE public.cabinet_schedule_day_approvals
            SET approved=false,mode=0,grid_revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND work_date=:day AND approved=true
        """), {"grid": grid_id, "day": work_date,
               "revision": revision, "actor": actor}).rowcount > 0
        conn.execute(text("""
            UPDATE public.cabinet_month_grids
            SET revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid
        """), {"grid": grid_id, "revision": revision, "actor": actor})
        return {"revision": revision, "approved_reset": reset}
