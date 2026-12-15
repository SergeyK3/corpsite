"""A month-scoped, manually selected second schedule on TEST."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _binding, _ensure_grid, _grid_row, _month
from app.services.cabinet_schedule_roster_service import (
    TEST_DATABASE, _bump, _check_revision, _day_range, _overrides, _reset_approvals,
)


def _scope(conn, user: dict[str, Any]) -> tuple[int, str, int]:
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
    return _binding(conn, user)


def extra_assignments(conn, unit: int, first: date, last: date) -> list[dict[str, Any]]:
    """Only explicitly added rows with a Personnel appointment effective on the day."""
    grid = _grid_row(conn, unit, first.replace(day=1), "schedule_extra")
    if not grid:
        return []
    rows = conn.execute(text("""
        SELECT pa.assignment_id,e.employee_id,e.full_name,pa.position_id,pa.rate,
               pa.is_primary,pa.start_date,pa.end_date,pd.name AS position_name,
               pa.org_unit_id,ou.name AS source_unit_name
        FROM public.cabinet_schedule_roster_rows r
        JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
        JOIN public.employees e ON e.person_id=pa.person_id AND e.employee_id=r.employee_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
        WHERE r.grid_id=:grid AND r.removed=false
          AND pa.active_flag=true AND pa.lifecycle_status='active'
          AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
        ORDER BY e.full_name,pa.assignment_id
    """), {"grid": int(grid["grid_id"]), "first": first, "last": last}).mappings().all()
    return [dict(row) for row in rows]


def get_extra_schedule_view(user: dict[str, Any], month: str) -> dict[str, Any]:
    from app.services.cabinet_schedule_view_service import get_schedule_view
    with engine.connect() as conn:
        _scope(conn, user)
    view = get_schedule_view(user, month, kind="schedule_extra")
    first, last = _month(month)
    with engine.connect() as conn:
        sources = {int(row["assignment_id"]): row["source_unit_name"] for row in
                   extra_assignments(conn, view["unit_id"], first, last)}
    for row in view.get("display_rows") or []:
        if row.get("assignment_id") is not None:
            row["source_unit_name"] = sources.get(int(row["assignment_id"]))
    return view


def create_extra_schedule(user: dict[str, Any], month: str) -> dict[str, Any]:
    first, _ = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule_extra", actor)
        return {"grid_id": int(grid["grid_id"]), "revision": int(grid["revision"]),
                "month": month, "unit_id": unit}


def search_extra_candidates(user: dict[str, Any], month: str, query: str = "") -> dict[str, Any]:
    first, last = _month(month)
    query = query.strip()
    if len(query) > 100:
        raise HTTPException(422, "Слишком длинный поисковый запрос.")
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user)
        rows = conn.execute(text("""
            SELECT DISTINCT ON (pa.assignment_id)
              pa.assignment_id,e.employee_id,e.full_name AS employee_name,
              pa.org_unit_id,ou.name AS unit_name,pa.position_id,pd.name AS position_name,
              pa.rate,pa.start_date,pa.end_date
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id AND e.is_active=true
            JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
            WHERE pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
              AND (pa.org_unit_id=:unit OR (:has_query=true AND position(lower(:query) in lower(e.full_name))>0))
            ORDER BY pa.assignment_id,e.employee_id
        """), {"first": first, "last": last, "unit": unit,
               "has_query": len(query) >= 2, "query": query}).mappings().all()
        grid = _grid_row(conn, unit, first, "schedule_extra")
        selected = {int(row["assignment_id"]) for row in _overrides(conn, int(grid["grid_id"]) if grid else None)
                    if row["assignment_id"] is not None and not row["removed"]}
    own, other = [], []
    for row in rows:
        item = {**dict(row), "rate": float(row["rate"]) if row["rate"] is not None else None,
                "start_date": row["start_date"].isoformat(),
                "end_date": row["end_date"].isoformat() if row["end_date"] else None,
                "already_added": int(row["assignment_id"]) in selected}
        (own if int(row["org_unit_id"]) == unit else other).append(item)
    own.sort(key=lambda row: (row["employee_name"].casefold(), row["position_name"].casefold()))
    other.sort(key=lambda row: (row["employee_name"].casefold(), row["unit_name"].casefold()))
    return {"month": month, "unit_id": unit, "unit_name": name,
            "own": own[:200], "other": other[:50]}


def add_extra_row(user: dict[str, Any], month: str, assignment_id: int,
                  expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule_extra", actor)
        _check_revision(grid, expected_revision)
        row = conn.execute(text("""
            SELECT pa.assignment_id,e.employee_id,pa.position_id,pa.rate,
                   pa.start_date,pa.end_date
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id AND e.is_active=true
            WHERE pa.assignment_id=:assignment AND pa.active_flag=true
              AND pa.lifecycle_status='active' AND pa.start_date<=:last
              AND (pa.end_date IS NULL OR pa.end_date>=:first)
            ORDER BY e.employee_id LIMIT 1
        """), {"assignment": assignment_id, "first": first, "last": last}).mappings().first()
        if row is None:
            raise HTTPException(422, "Действующее назначение за выбранный месяц не найдено.")
        key = f"a:{assignment_id}"
        existing = conn.execute(text("""
            SELECT removed FROM public.cabinet_schedule_roster_rows
            WHERE grid_id=:grid AND row_key=:key FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "key": key}).mappings().first()
        if existing and not existing["removed"]:
            return {"revision": expected_revision, "row_key": key, "changed": False}
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_roster_rows
              (grid_id,row_key,employee_id,assignment_id,position_id,rate,
               start_date,end_date,is_draft,removed,updated_by)
            VALUES (:grid,:key,:employee,:assignment,:position,:rate,
                    :start,:end,false,false,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              employee_id=EXCLUDED.employee_id,position_id=EXCLUDED.position_id,
              rate=EXCLUDED.rate,start_date=EXCLUDED.start_date,end_date=EXCLUDED.end_date,
              removed=false,updated_by=:actor,updated_at=now()
        """), {"grid": int(grid["grid_id"]), "key": key,
               "employee": int(row["employee_id"]), "assignment": assignment_id,
               "position": int(row["position_id"]), "rate": row["rate"],
               "start": row["start_date"], "end": row["end_date"], "actor": actor})
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]),
                                 _day_range(first, last, row["start_date"], row["end_date"]),
                                 revision, actor)
        return {"revision": revision, "row_key": key, "changed": True, "reset_days": reset}


def remove_extra_row(user: dict[str, Any], month: str, row_key: str,
                     expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный табель не найден.")
        row = conn.execute(text("""
            SELECT row_key,start_date,end_date FROM public.cabinet_schedule_roster_rows
            WHERE grid_id=:grid AND row_key=:key AND removed=false FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "key": row_key}).mappings().first()
        if row is None:
            raise HTTPException(404, "Строка дополнительного табеля не найдена.")
        conn.execute(text("""
            UPDATE public.cabinet_schedule_roster_rows SET removed=true,
              updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND row_key=:key
        """), {"grid": int(grid["grid_id"]), "key": row_key, "actor": actor})
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]),
                                 _day_range(first, last, row["start_date"], row["end_date"]),
                                 revision, actor)
        return {"revision": revision, "removed": True, "reset_days": reset}


def refresh_extra_rows(user: dict[str, Any], month: str,
                       expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный табель не найден.")
        current = _overrides(conn, int(grid["grid_id"]))
        active = {int(row["assignment_id"]): row for row in
                  extra_assignments(conn, unit, first, last)}
        changed = 0
        stale = []
        affected: set[date] = set()
        for row in current:
            if row["removed"] or row["assignment_id"] is None:
                continue
            candidate = active.get(int(row["assignment_id"]))
            if candidate is None:
                stale.append({"row_key": row["row_key"], "employee_name": row["employee_name"]})
                continue
            fields = (("position_id", "position_id"), ("rate", "rate"),
                      ("start_date", "start_date"), ("end_date", "end_date"))
            if all(row[left] == candidate[right] for left, right in fields):
                continue
            conn.execute(text("""
                UPDATE public.cabinet_schedule_roster_rows SET
                  position_id=:position,rate=:rate,start_date=:start,end_date=:end,
                  updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid AND row_key=:key
            """), {"grid": int(grid["grid_id"]), "key": row["row_key"],
                   "position": candidate["position_id"], "rate": candidate["rate"],
                   "start": candidate["start_date"], "end": candidate["end_date"],
                   "actor": actor})
            changed += 1
            affected.update(_day_range(first, last, row["start_date"], row["end_date"]))
            affected.update(_day_range(first, last, candidate["start_date"], candidate["end_date"]))
        if not changed:
            return {"revision": expected_revision, "changed_rows": 0, "stale": stale}
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]), sorted(affected), revision, actor)
        return {"revision": revision, "changed_rows": changed,
                "stale": stale, "reset_days": reset}
