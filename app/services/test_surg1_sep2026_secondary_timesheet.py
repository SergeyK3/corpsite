"""Assignment-scoped September pilot rows in the TEST timesheet.

The legacy timesheet is keyed by employee/day. These eleven approved secondary
appointments must remain separate from those cells and from each other.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text

TEST_DB = "corpsite_hire_accept_20261120_test"
PREFIX = "test-surg1-sep2026-initial:source-row-"
SOURCE_ROWS = frozenset((13, 17, 19, 31, 34, 36, 39, 42, 51, 57, 64))


def enabled(conn, unit: int, first: date) -> bool:
    return (unit == 30 and first == date(2026, 9, 1)
            and conn.execute(text("SELECT current_database()")).scalar_one() == TEST_DB)


def assignments(conn) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT pa.assignment_id,pa.assignment_key,e.employee_id,e.full_name AS employee_name,
               pa.position_id,pd.name AS position_name,pd.job_code,pa.rate
        FROM public.person_assignments pa
        JOIN public.employees e ON e.person_id=pa.person_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE pa.org_unit_id=30 AND pa.assignment_key LIKE :prefix
          AND pa.start_date=DATE '2026-09-01' AND pa.end_date=DATE '2026-09-30'
          AND pa.lifecycle_status='active' AND pa.active_flag=true
        ORDER BY pa.assignment_id
    """), {"prefix": PREFIX + "%"}).mappings().all()
    result = []
    for row in rows:
        source_row = int(row["assignment_key"].removeprefix(PREFIX))
        if source_row not in SOURCE_ROWS:
            continue
        result.append({**dict(row), "source_row": source_row})
    return result


def cells(conn, grid_id: int | None) -> dict[tuple[int, date], dict[str, Any]]:
    if grid_id is None:
        return {}
    rows = conn.execute(text("""
        SELECT c.assignment_id,c.employee_id,c.work_date,c.shift_code,c.hours,
               c.night_hours,c.absence_code,c.updated_at
        FROM public.cabinet_timesheet_assignment_cells c
        WHERE c.grid_id=:grid
    """), {"grid": grid_id}).mappings().all()
    return {(int(row["assignment_id"]), row["work_date"]): {
        "assignment_id": int(row["assignment_id"]),
        "employee_id": int(row["employee_id"]),
        "date": row["work_date"].isoformat(),
        "shift_code": row["shift_code"],
        "hours": float(row["hours"]) if row["hours"] is not None else None,
        "night_hours": float(row["night_hours"]) if row["night_hours"] is not None else None,
        "absence_code": row["absence_code"],
        "shift_start_at": None, "shift_end_at": None,
        "source": "MANUAL", "source_event_id": None,
    } for row in rows}
