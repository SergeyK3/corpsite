"""Shared weekend absence visibility for schedules, timesheets and exports."""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from sqlalchemy import text

from app.services.schedule_absence_codes import absence_kind


def nonworking_weekend_days(days: Iterable[str], working_weekends: Iterable[str]) -> set[str]:
    working = set(working_weekends)
    return {day for day in days if date.fromisoformat(day).weekday() >= 5 and day not in working}


def planned_shift_days(conn: Any, unit_id: int, month: str) -> set[tuple[int, str]]:
    """A shift is planned only when an assignment has hours, times or a shift code."""
    grid_id = conn.execute(text("""
        SELECT grid_id FROM public.cabinet_month_grids
        WHERE org_unit_id=:unit AND month_start=CAST(:month AS date) AND kind='schedule'
    """), {"unit": unit_id, "month": month + "-01"}).scalar_one_or_none()
    if grid_id is None:
        return set()
    rows = conn.execute(text("""
        SELECT employee_id,work_date,hours,shift_code,absence_code,shift_start_at,shift_end_at
        FROM public.cabinet_schedule_assignment_cells WHERE grid_id=:grid
        UNION ALL
        SELECT employee_id,work_date,hours,shift_code,absence_code,shift_start_at,shift_end_at
        FROM public.cabinet_grid_cells WHERE grid_id=:grid
    """), {"grid": int(grid_id)}).mappings().all()
    return {(int(row["employee_id"]), row["work_date"].isoformat()) for row in rows
            if (row["hours"] is not None and row["hours"] > 0)
            or row["shift_start_at"] is not None or row["shift_end_at"] is not None
            or (row["shift_code"] and not row["absence_code"]
                and absence_kind(row["shift_code"]) is None)}


def suppress_absence(code: str | None, employee_id: int | None, day: str,
                     weekend_days: set[str], shifts: set[tuple[int, str]]) -> bool:
    return bool(code and absence_kind(code) is not None and day in weekend_days
                and (employee_id is None or (int(employee_id), day) not in shifts))


def filtered_display_rows(rows: list[dict[str, Any]], days: list[str],
                          weekend_days: set[str], shifts: set[tuple[int, str]]) -> list[dict[str, Any]]:
    result = []
    for row in rows:
        copy = dict(row)
        if row.get("days_display") is not None:
            copy["days_display"] = [None if isinstance(value, str) and suppress_absence(
                value, row.get("employee_id"), day, weekend_days, shifts) else value
                for day, value in zip(days, row["days_display"])]
            if isinstance(row.get("totals"), dict):
                totals = dict(row["totals"])
                for kind in ("admin_leave", "leave", "sick", "trip"):
                    totals[kind] = sum(absence_kind(value) == kind for value in copy["days_display"]
                                       if isinstance(value, str))
                copy["totals"] = totals
        result.append(copy)
    return result
