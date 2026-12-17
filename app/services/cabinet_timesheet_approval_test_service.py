"""TEST-only submission and department-head decision for month timesheets."""
from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _binding, _grid_row, _month, get_month_grid
from app.services.timesheet_review_route import resolve_review_route
from app.services.timesheet_approval_service import claim_review, decide_review


TEST_DATABASE = "corpsite_hire_accept_20261120_test"


def _test(conn) -> None:
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        raise HTTPException(403, "Available only on TEST")


def _sender(conn, user: dict[str, Any], unit: int) -> None:
    row = conn.execute(text("""
        SELECT 1 FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=:unit AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE u.user_id=:actor AND u.is_active IS TRUE
          AND pd.job_code='SENIOR_NURSE'
    """), {"actor": int(user["user_id"]), "unit": unit}).first()
    if not row:
        raise HTTPException(403, "Only the department senior nurse can submit")


def _head(conn, user: dict[str, Any], unit: int) -> None:
    row = conn.execute(text("""
        SELECT 1 FROM public.timesheet_active_reviewers a
        JOIN public.users u ON u.user_id=a.reviewer_user_id AND u.is_active IS TRUE
        WHERE a.reviewer_user_id=:actor AND a.org_unit_id=:unit
          AND a.reviewer_role='head'
    """), {"actor": int(user["user_id"]), "unit": unit}).first()
    if not row:
        raise HTTPException(403, "Only the department head can approve")


def _reviewer(conn, unit: int) -> dict[str, Any]:
    rows = conn.execute(text("""
        SELECT a.reviewer_user_id AS user_id,u.full_name
        FROM public.timesheet_active_reviewers a
        JOIN public.users u ON u.user_id=a.reviewer_user_id AND u.is_active IS TRUE
        WHERE a.org_unit_id=:unit AND a.reviewer_role='head'
    """), {"unit": unit}).mappings().all()
    if len(rows) != 1:
        raise HTTPException(409, "The department head review assignment is missing")
    return {"role": "head", "user_id": int(rows[0]["user_id"]), "name": rows[0]["full_name"]}


def _latest(conn, grid_id: int) -> tuple[int, str] | None:
    row = conn.execute(text("""
        SELECT version_number,status FROM public.timesheet_versions
        WHERE grid_id=:grid ORDER BY version_number DESC LIMIT 1
    """), {"grid": grid_id}).first()
    return (int(row.version_number), str(row.status)) if row else None


def preview_timesheet_submission(user: dict[str, Any], month: str,
                                 requested_unit: int | None = None) -> dict[str, Any]:
    first, _ = _month(month)
    with engine.connect() as conn:
        _test(conn)
        unit, name, _ = _binding(conn, user, requested_unit)
        _sender(conn, user, unit)
        grid = _grid_row(conn, unit, first, "timesheet")
        if grid is None:
            raise HTTPException(409, "The timesheet has not been formed")
        latest = _latest(conn, int(grid["grid_id"]))
        if latest and latest[1] in {"head_review", "hr_review", "economist_review", "parallel_review", "agreed"}:
            raise HTTPException(409, "The timesheet was already submitted")
        route = resolve_review_route(conn, unit, int(user["user_id"]))
        reviewer = _reviewer(conn, unit)
        if route[0]["user_id"] != reviewer["user_id"]:
            raise HTTPException(409, "The department head review assignment does not match the active department head")
        totals = conn.execute(text("""
            SELECT count(*) FILTER (WHERE hours>0) AS days,
                   coalesce(sum(hours),0) AS hours,
                   coalesce(sum(night_hours),0) AS night_hours,
                   count(*) AS cells
            FROM public.cabinet_grid_cells WHERE grid_id=:grid
        """), {"grid": int(grid["grid_id"])}).mappings().one()
        if int(totals["cells"]) == 0 or grid["calendar_year"] is None:
            raise HTTPException(409, "The timesheet has no cells or calendar")
        return {"month": month, "unit_id": unit, "unit_name": name,
                "version_number": latest[0]+1 if latest else 1,
                "grid_revision": int(grid["revision"]),
                "calendar_year": int(grid["calendar_year"]),
                "totals": {"days": int(totals["days"]), "hours": float(totals["hours"]),
                           "night_hours": float(totals["night_hours"])},
                "route": route}


def send_timesheet(user: dict[str, Any], month: str, expected_revision: int,
                   requested_unit: int | None = None) -> dict[str, Any]:
    preview = preview_timesheet_submission(user, month, requested_unit)
    if preview["grid_revision"] != expected_revision:
        raise HTTPException(409, "The timesheet changed; preview again")
    snapshot = get_month_grid(user, kind="timesheet", month=month,
                              requested_unit=requested_unit)
    first, _ = _month(month)
    from app.services.cabinet_personnel_summary_service import build_cabinet_personnel_summary
    personnel_summary = build_cabinet_personnel_summary(
        {**user, "cabinet_unit_id": preview["unit_id"]}, first)
    with engine.begin() as conn:
        _test(conn)
        unit, _, actor = _binding(conn, user, requested_unit)
        _sender(conn, user, unit)
        grid = _grid_row(conn, unit, first, "timesheet", lock=True)
        if grid is None or int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "The timesheet changed; preview again")
        latest = _latest(conn, int(grid["grid_id"]))
        if latest and latest[1] in {"head_review", "hr_review", "economist_review", "parallel_review", "agreed"}:
            raise HTTPException(409, "The timesheet was already submitted")
        route = resolve_review_route(conn, unit, actor)
        reviewer = _reviewer(conn, unit)
        if route[0]["user_id"] != reviewer["user_id"]:
            raise HTTPException(409, "The department head review assignment does not match the active department head")
        version_number = latest[0]+1 if latest else 1
        version_id = conn.execute(text("""
            INSERT INTO public.timesheet_versions
              (grid_id,version_number,grid_revision,calendar_year,snapshot,sent_by,status)
            VALUES (:grid,:number,:revision,:calendar,CAST(:snapshot AS jsonb),:actor,'head_review')
            RETURNING version_id
        """), {"grid": int(grid["grid_id"]), "number": version_number,
               "revision": expected_revision, "calendar": int(grid["calendar_year"]),
               "snapshot": json.dumps({"month":month,"unit_id":unit,"grid":snapshot,
                                        "personnel_summary": personnel_summary},
                                      ensure_ascii=False,default=str), "actor": actor}).scalar_one()
        for assigned in route:
            conn.execute(text("""
                INSERT INTO public.timesheet_review_tasks
                  (version_id,reviewer_role,reviewer_user_id,status,opened_at)
                VALUES (:version,:role,:reviewer,:status,
                        CASE WHEN :role='head' THEN now() ELSE NULL END)
            """), {"version": int(version_id), "role": assigned["role"],
                   "reviewer": assigned["user_id"],
                   "status": "pending" if assigned["role"] == "head" else "closed"})
    return {"version_id": int(version_id), "version_number": version_number,
            "status": "head_review"}


def approve_timesheet_as_head(user: dict[str, Any], month: str, version_id: int,
                              requested_unit: int | None = None) -> dict[str, Any]:
    first, _ = _month(month)
    with engine.connect() as conn:
        _test(conn)
        unit, _, actor = _binding(conn, user, requested_unit)
        _head(conn, user, unit)
        grid = _grid_row(conn, unit, first, "timesheet")
        if grid is None:
            raise HTTPException(404, "Timesheet not found")
        task = conn.execute(text("""
            SELECT t.task_id,v.version_number FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            WHERE t.version_id=:version AND v.grid_id=:grid AND t.reviewer_role='head'
              AND t.reviewer_user_id=:actor
        """), {"version": version_id, "grid": int(grid["grid_id"]),
               "actor": actor}).mappings().first()
        if task is None:
            raise HTTPException(409, "No pending head review for this timesheet")
    claim_review(user, int(task["task_id"]))
    result = decide_review(user, int(task["task_id"]), "approve", None)
    return {"version_id": version_id, "version_number": int(task["version_number"]),
            "status": result["status"]}
