"""Rows of the additional timesheet, isolated by grid and appointment."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _binding, _grid_row, _month


def extra_timesheet_rows(conn, grid_id: int | None) -> list[dict[str, Any]]:
    if grid_id is None:
        return []
    return [dict(row) for row in conn.execute(text("""
        SELECT r.assignment_id,r.employee_id,e.full_name AS employee_name,
               r.position_id,pd.name AS position_name,pd.job_code,r.rate,
               r.start_date,r.end_date
        FROM public.cabinet_schedule_roster_rows r
        JOIN public.employees e ON e.employee_id=r.employee_id
        JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
          AND pa.person_id=e.person_id
        JOIN public.position_directory pd ON pd.position_id=r.position_id
        WHERE r.grid_id=:grid AND r.removed=false AND r.assignment_id IS NOT NULL
        ORDER BY e.full_name,r.assignment_id
    """), {"grid": grid_id}).mappings()]


def extra_timesheet_assignments(conn, unit: int, day: date) -> list[dict[str, Any]]:
    grid = _grid_row(conn, unit, day.replace(day=1), "timesheet_extra")
    if grid is None:
        return []
    return [dict(row) for row in conn.execute(text("""
        SELECT r.assignment_id,r.employee_id,e.full_name,pa.position_id,
               pd.name AS position_name,pa.rate,pa.is_primary,
               pa.start_date,pa.end_date
        FROM public.cabinet_schedule_roster_rows r
        JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
        JOIN public.employees e ON e.employee_id=r.employee_id AND e.person_id=pa.person_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE r.grid_id=:grid AND r.removed=false
          AND pa.active_flag=true AND pa.lifecycle_status='active'
          AND pa.start_date<=:day AND (pa.end_date IS NULL OR pa.end_date>=:day)
    """), {"grid": int(grid["grid_id"]), "day": day}).mappings()]


def get_extra_timesheet_view(user: dict[str, Any], month: str) -> dict[str, Any]:
    from app.services.cabinet_month_grid_service import get_month_grid
    first, _ = _month(month)
    with engine.connect() as conn:
        _binding(conn, user)
        if conn.execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
            raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
    return get_month_grid(user, kind="timesheet_extra", month=month)
