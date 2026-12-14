"""TEST pilot timesheet exclusions, scoped to a unit and whole months."""
from __future__ import annotations

from datetime import date

from sqlalchemy import text

TEST_DATABASE = "corpsite_hire_accept_20261120_test"


def _is_test_database(conn) -> bool:
    return conn.execute(text("SELECT current_database()"), {}).scalar_one() == TEST_DATABASE


def excluded_for_month(conn, unit_id: int, month_start: date) -> dict[int, str]:
    if not _is_test_database(conn):
        return {}
    rows = conn.execute(text("""
        SELECT employee_id, reason FROM public.pilot_timesheet_exclusions
        WHERE org_unit_id=:unit_id AND month_from<=:month_start
          AND (month_to IS NULL OR month_to>=:month_start)
        ORDER BY employee_id
    """), {"unit_id": unit_id, "month_start": month_start}).mappings().all()
    return {int(row["employee_id"]): str(row["reason"]) for row in rows}


def saved_excluded_cells(conn, unit_id: int, month_start: date) -> list[dict]:
    """Describe historical cells without mutating or hiding them."""
    if not _is_test_database(conn):
        return []
    rows = conn.execute(text("""
        SELECT g.grid_id,g.kind,c.employee_id,c.work_date,c.entry_source,x.reason
        FROM public.cabinet_month_grids g
        JOIN public.cabinet_grid_cells c ON c.grid_id=g.grid_id
        JOIN public.pilot_timesheet_exclusions x
          ON x.org_unit_id=g.org_unit_id AND x.employee_id=c.employee_id
          AND x.month_from<=g.month_start
          AND (x.month_to IS NULL OR x.month_to>=g.month_start)
        WHERE g.org_unit_id=:unit_id AND g.month_start=:month_start
        ORDER BY g.kind,c.employee_id,c.work_date
    """), {"unit_id": unit_id, "month_start": month_start}).mappings().all()
    return [{"grid_id": int(row["grid_id"]), "kind": row["kind"],
             "employee_id": int(row["employee_id"]),
             "date": row["work_date"].isoformat(), "source": row["entry_source"],
             "reason": row["reason"]} for row in rows]
