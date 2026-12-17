"""TEST-only, month-scoped edits to schedule composition.

Personnel assignments remain the source of employment facts. This table records
only what the timekeeper wants displayed in one draft schedule month.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _binding, _ensure_grid, _grid_row, _month, _roster
from app.services.pilot_timesheet_exclusions import excluded_for_month

TEST_DATABASE = "corpsite_hire_accept_20261120_test"


def _scope(conn, user: dict[str, Any]) -> tuple[int, str, int]:
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        raise HTTPException(403, "Редактирование состава доступно только на TEST.")
    return _binding(conn, user)


def _assignments(conn, unit: int, first: date, last: date) -> list[dict[str, Any]]:
    excluded = excluded_for_month(conn, unit, first)
    rows = conn.execute(text("""
        SELECT pa.assignment_id, e.employee_id, e.full_name AS employee_name,
               pa.position_id, pd.name AS position_name, pa.rate,
               pa.start_date, pa.end_date, pa.is_primary
        FROM public.person_assignments pa
        JOIN public.employees e ON e.person_id=pa.person_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE pa.org_unit_id=:unit
          AND COALESCE(pa.lifecycle_status,'active') NOT IN ('cancelled','void','draft')
          AND pa.start_date<=:last
          AND (pa.end_date IS NULL OR pa.end_date>=:first)
        ORDER BY e.full_name,pa.is_primary DESC,pa.assignment_id
    """), {"unit": unit, "first": first, "last": last}).mappings().all()
    return [dict(row) for row in rows if int(row["employee_id"]) not in excluded]


def _overrides(conn, grid_id: int | None) -> list[dict[str, Any]]:
    if grid_id is None:
        return []
    rows = conn.execute(text("""
        SELECT r.row_key,r.employee_id,COALESCE(e.full_name,r.draft_name) AS employee_name,
               r.draft_name,r.assignment_id,
                r.position_id,COALESCE(r.position_name,pd.name,'') AS position_name,
                pd.job_code,
               r.rate,r.start_date,r.end_date,r.is_draft,r.removed
        FROM public.cabinet_schedule_roster_rows r
        LEFT JOIN public.employees e ON e.employee_id=r.employee_id
        LEFT JOIN public.position_directory pd ON pd.position_id=r.position_id
        WHERE r.grid_id=:grid ORDER BY r.updated_at,r.row_key
    """), {"grid": grid_id}).mappings().all()
    return [dict(row) for row in rows]


def _draft_name(value: str | None) -> str:
    name = " ".join((value or "").split())
    if not 5 <= len(name) <= 200 or len(name.split()) < 2 or any(ch.isdigit() or ord(ch) < 32 for ch in name):
        raise HTTPException(422, "Укажите ФИО черновой строки без цифр, минимум два слова.")
    return name


def _cell_dates(conn, grid_id: int | None, employee_id: int, assignment_id: int | None) -> list[date]:
    if grid_id is None:
        return []
    if assignment_id is not None:
        primary = bool(conn.execute(text("""
            SELECT is_primary FROM public.person_assignments WHERE assignment_id=:assignment
        """), {"assignment": assignment_id}).scalar())
        rows = conn.execute(text("""
            SELECT work_date FROM public.cabinet_schedule_assignment_cells
            WHERE grid_id=:grid AND assignment_id=:assignment
            ORDER BY work_date
        """), {"grid": grid_id, "assignment": assignment_id, "employee": employee_id}).scalars().all()
        if primary:
            rows.extend(conn.execute(text("""
                SELECT work_date FROM public.cabinet_grid_cells
                WHERE grid_id=:grid AND employee_id=:employee ORDER BY work_date
            """), {"grid": grid_id, "employee": employee_id}).scalars().all())
    else:
        rows = conn.execute(text("""
            SELECT work_date FROM public.cabinet_grid_cells
            WHERE grid_id=:grid AND employee_id=:employee ORDER BY work_date
        """), {"grid": grid_id, "employee": employee_id}).scalars().all()
    return sorted(set(rows))


def _day_range(first: date, last: date, start: date | None, end: date | None) -> list[date]:
    left, right = max(first, start or first), min(last, end or last)
    if left > right:
        return []
    return [left + timedelta(days=offset) for offset in range((right - left).days + 1)]


def _reset_approvals(conn, grid_id: int, days: list[date], revision: int, actor: int) -> list[str]:
    if not days:
        return []
    rows = conn.execute(text("""
        UPDATE public.cabinet_schedule_day_approvals
        SET approved=false,mode=0,grid_revision=:revision,updated_by=:actor,updated_at=now()
        WHERE grid_id=:grid AND work_date=ANY(CAST(:days AS date[])) AND approved=true
        RETURNING work_date
    """), {"grid": grid_id, "days": days, "revision": revision, "actor": actor}).scalars().all()
    return sorted(day.isoformat() for day in rows)


def _bump(conn, grid_id: int, actor: int) -> int:
    return int(conn.execute(text("""
        UPDATE public.cabinet_month_grids SET revision=revision+1,
            updated_by=:actor,updated_at=now() WHERE grid_id=:grid RETURNING revision
    """), {"grid": grid_id, "actor": actor}).scalar_one())


def _check_revision(grid, expected: int) -> None:
    if (int(grid["revision"]) if grid else 0) != expected:
        raise HTTPException(409, "График изменился. Откройте предпросмотр заново.")


def _candidate(conn, unit: int, first: date, last: date, employee_id: int | None,
               assignment_id: int | None, position_id: int | None, rate: Decimal | None,
               start_date: date | None, draft_name: str | None) -> dict[str, Any]:
    if assignment_id is not None:
        assignment = next((row for row in _assignments(conn, unit, first, last)
                           if int(row["assignment_id"]) == assignment_id
                           and int(row["employee_id"]) == employee_id), None)
        if assignment is None:
            raise HTTPException(422, "Назначение не относится к сотруднику, отделению и месяцу.")
        return {"employee_id": int(assignment["employee_id"]),
                "employee_name": assignment["employee_name"], "draft_name": None,
                "assignment_id": assignment_id, "position_id": int(assignment["position_id"]),
                "position_name": assignment["position_name"], "rate": assignment["rate"],
                "start_date": assignment["start_date"], "end_date": assignment["end_date"],
                "is_draft": False, "row_key": f"a:{assignment_id}"}
    if position_id is None or start_date is None or rate is None or not (Decimal("0") < rate <= Decimal("2")):
        raise HTTPException(422, "Для черновой строки укажите должность, ставку и дату начала.")
    if not first <= start_date <= last:
        raise HTTPException(422, "Дата начала черновой строки вне месяца.")
    position = conn.execute(text("""
        SELECT position_id,name FROM public.position_directory WHERE position_id=:position
    """), {"position": position_id}).mappings().first()
    if position is None:
        raise HTTPException(422, "Должность не найдена в справочнике.")
    if employee_id is not None:
        person = conn.execute(text("""
            SELECT e.employee_id,e.full_name FROM public.employees e WHERE e.employee_id=:employee
              AND (e.org_unit_id=:unit OR EXISTS (
                SELECT 1 FROM public.person_assignments pa
                WHERE pa.person_id=e.person_id AND pa.org_unit_id=:unit))
        """), {"employee": employee_id, "unit": unit}).mappings().first()
        if not person or employee_id in excluded_for_month(conn, unit, first):
            raise HTTPException(403, "Карточка недоступна табельщику для этого отделения и месяца.")
        name = str(person["full_name"])
        clean_draft_name = None
    else:
        name = _draft_name(draft_name)
        clean_draft_name = name
    return {"employee_id": employee_id, "employee_name": name,
            "draft_name": clean_draft_name, "assignment_id": None,
            "position_id": int(position_id), "position_name": position["name"],
            "rate": rate, "start_date": start_date, "end_date": None,
            "is_draft": True, "row_key": None}


def preview_roster(user: dict[str, Any], month: str) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule")
        grid_id = int(grid["grid_id"]) if grid else None
        assignments = _assignments(conn, unit, first, last)
        visible_employees = {row["employee_id"] for row in _roster(conn, unit, first, last)}
        overrides = _overrides(conn, grid_id)
        by_key = {row["row_key"]: row for row in overrides}
        seen = {int(row["assignment_id"]) for row in assignments}
        arriving = []
        departing = []
        for row in assignments:
            aid = int(row["assignment_id"])
            key = f"a:{aid}"
            record = {**row, "row_key": key,
                      "start_date": row["start_date"].isoformat(),
                      "end_date": row["end_date"].isoformat() if row["end_date"] else None,
                      "manually_removed": bool(by_key.get(key, {}).get("removed"))}
            if not record["manually_removed"] and (
                    row["start_date"] >= first or
                    (int(row["employee_id"]) not in visible_employees and key not in by_key)):
                arriving.append(record)
            if not record["manually_removed"] and row["end_date"] is not None and row["end_date"] <= last:
                later = [day.isoformat() for day in _cell_dates(conn, grid_id, int(row["employee_id"]), aid)
                         if day > row["end_date"]]
                departing.append({**record, "filled_after_end": later,
                                  "last_working_day": row["end_date"].isoformat()})
        for row in overrides:
            aid = row["assignment_id"]
            if aid is not None and int(aid) not in seen and not row["removed"]:
                departing.append({**row, "start_date": row["start_date"].isoformat() if row["start_date"] else None,
                                  "end_date": row["end_date"].isoformat() if row["end_date"] else None,
                                  "filled_after_end": [day.isoformat() for day in _cell_dates(
                                      conn, grid_id, int(row["employee_id"]), int(aid))]})
        people = sorted({int(row["employee_id"]): {
            "employee_id": int(row["employee_id"]), "employee_name": row["employee_name"]}
            for row in assignments}.values(), key=lambda row: (row["employee_name"].casefold(), row["employee_id"]))
        positions = conn.execute(text("""
            SELECT position_id,name FROM public.position_directory
            ORDER BY name,position_id
        """)).mappings().all()
        from app.services.cabinet_schedule_view_service import get_schedule_view
        current = get_schedule_view(user, month)
        added_assignments = {int(row["assignment_id"]) for row in current["display_rows"]
                             if row.get("assignment_id") is not None and not row.get("repeat_display_only")}
        return {"month": month, "unit_id": unit, "unit_name": name,
                "revision": int(grid["revision"]) if grid else 0,
                "arriving": arriving, "departing": departing,
                "assignments": [{**row, "start_date": row["start_date"].isoformat(),
                                 "end_date": row["end_date"].isoformat() if row["end_date"] else None,
                                 "already_added": int(row["assignment_id"]) in added_assignments}
                                for row in assignments],
                "people": people,
                "positions": [dict(row) for row in positions],
                "overrides": [{**row, "start_date": row["start_date"].isoformat() if row["start_date"] else None,
                               "end_date": row["end_date"].isoformat() if row["end_date"] else None}
                              for row in overrides]}


def preview_add_roster_row(user: dict[str, Any], month: str,
                           employee_id: int | None, assignment_id: int | None,
                           position_id: int | None, rate: Decimal | None,
                           start_date: date | None, draft_name: str | None) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user)
        candidate = _candidate(conn, unit, first, last, employee_id, assignment_id,
                               position_id, rate, start_date, draft_name)
        grid = _grid_row(conn, unit, first, "schedule")
        overrides = _overrides(conn, int(grid["grid_id"]) if grid else None)
    from app.services.cabinet_schedule_view_service import get_schedule_view
    from app.services.cabinet_august_reference_view_service import order_schedule_display_rows
    current = get_schedule_view(user, month)
    existing = current["display_rows"]
    if assignment_id is not None:
        already_added = any(row.get("assignment_id") == assignment_id
                            and not row.get("repeat_display_only") for row in existing)
    else:
        already_added = any(row["is_draft"] and not row["removed"]
                            and row["employee_id"] == candidate["employee_id"]
                            and (row["draft_name"] or "") == (candidate["draft_name"] or "")
                            and row["position_id"] == candidate["position_id"]
                            and row["rate"] == candidate["rate"]
                            and row["start_date"] == candidate["start_date"]
                            for row in overrides)
    trial = {"employee_id": candidate["employee_id"],
             "employee_name": candidate["employee_name"],
             "assignment_id": assignment_id, "position_id": candidate["position_id"],
             "position_name": candidate["position_name"],
             "rate_raw": str(candidate["rate"]), "row_number": 1000000,
             "row_key": "__preview__", "is_draft": candidate["is_draft"],
             "is_reference": candidate["is_draft"], "block": "Основной"}
    ordered = order_schedule_display_rows([dict(row) for row in existing] + [trial])
    index = next(i for i, row in enumerate(ordered) if row.get("row_key") == "__preview__")
    def neighbor(row):
        return ({"employee_name": row["employee_name"], "position_name": row.get("position_name"),
                 "rate": row.get("rate_raw"), "row_key": row.get("row_key")}
                if row else None)
    return {"month": month, "unit_id": unit, "unit_name": name,
            "revision": current["revision"], "already_added": already_added,
            "group": ordered[index]["position_group"],
            "before": neighbor(ordered[index - 1] if index > 0 else None),
            "after": neighbor(ordered[index + 1] if index + 1 < len(ordered) else None),
            "candidate": {"employee_name": candidate["employee_name"],
                          "position_name": candidate["position_name"],
                          "rate": float(candidate["rate"]),
                          "start_date": candidate["start_date"].isoformat(),
                          "end_date": candidate["end_date"].isoformat() if candidate["end_date"] else None,
                          "is_draft": candidate["is_draft"]}}


def refresh_roster(user: dict[str, Any], month: str, expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        _check_revision(grid, expected_revision)
        grid_id = int(grid["grid_id"])
        assignments = _assignments(conn, unit, first, last)
        existing_by_key = {row["row_key"]: row for row in _overrides(conn, grid_id)}
        visible_employees = {row["employee_id"] for row in _roster(conn, unit, first, last)}
        changes = 0
        affected: set[date] = set()
        for row in assignments:
            key = f"a:{row['assignment_id']}"
            # A timekeeper's explicit month-scoped removal is only reversed by
            # an explicit add, never by a personnel refresh.
            if existing_by_key.get(key, {}).get("removed"):
                continue
            if key not in existing_by_key and int(row["employee_id"]) in visible_employees:
                continue
            result = conn.execute(text("""
                INSERT INTO public.cabinet_schedule_roster_rows
                    (grid_id,row_key,employee_id,assignment_id,position_id,rate,
                     start_date,end_date,is_draft,removed,updated_by)
                VALUES (:grid,:key,:employee,:assignment,:position,:rate,
                        :start,:end,false,false,:actor)
                ON CONFLICT (grid_id,row_key) DO UPDATE SET
                    position_id=EXCLUDED.position_id,rate=EXCLUDED.rate,
                    start_date=EXCLUDED.start_date,end_date=EXCLUDED.end_date,
                    removed=false,updated_by=EXCLUDED.updated_by,updated_at=now()
                WHERE public.cabinet_schedule_roster_rows.position_id IS DISTINCT FROM EXCLUDED.position_id
                   OR public.cabinet_schedule_roster_rows.rate IS DISTINCT FROM EXCLUDED.rate
                   OR public.cabinet_schedule_roster_rows.start_date IS DISTINCT FROM EXCLUDED.start_date
                   OR public.cabinet_schedule_roster_rows.end_date IS DISTINCT FROM EXCLUDED.end_date
                RETURNING row_key
            """), {"grid": grid_id, "key": key,
                   "employee": row["employee_id"], "assignment": row["assignment_id"],
                   "position": row["position_id"], "rate": row["rate"],
                   "start": row["start_date"], "end": row["end_date"], "actor": actor}).first()
            if result:
                changes += 1
                affected.update(_day_range(first, last, row["start_date"], row["end_date"]))
        departed = conn.execute(text("""
            UPDATE public.cabinet_schedule_roster_rows SET removed=true,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND assignment_id IS NOT NULL AND removed=false
              AND assignment_id NOT IN (
                SELECT pa.assignment_id FROM public.person_assignments pa
                WHERE pa.org_unit_id=:unit
                  AND COALESCE(pa.lifecycle_status,'active') NOT IN ('cancelled','void','draft')
                  AND pa.start_date<=:last
                  AND (pa.end_date IS NULL OR pa.end_date>=:first))
            RETURNING start_date,end_date
        """), {"grid": grid_id, "unit": unit, "first": first, "last": last,
               "actor": actor}).mappings().all()
        for row in departed:
            changes += 1
            affected.update(_day_range(first, last, row["start_date"], row["end_date"]))
        excluded_ids = list(excluded_for_month(conn, unit, first))
        if excluded_ids:
            blocked = conn.execute(text("""
                UPDATE public.cabinet_schedule_roster_rows
                SET removed=true,updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid AND employee_id=ANY(CAST(:ids AS bigint[])) AND removed=false
                RETURNING start_date,end_date
            """), {"grid": grid_id, "ids": excluded_ids, "actor": actor}).mappings().all()
            for row in blocked:
                changes += 1
                affected.update(_day_range(first, last, row["start_date"], row["end_date"]))
        if not changes:
            return {"revision": expected_revision, "changed_rows": 0, "reset_days": []}
        revision = _bump(conn, grid_id, actor)
        reset = _reset_approvals(conn, grid_id, sorted(affected), revision, actor)
        return {"revision": revision, "changed_rows": changes, "reset_days": reset}


def add_roster_row(user: dict[str, Any], month: str, expected_revision: int,
                   employee_id: int | None, assignment_id: int | None, position_id: int | None,
                   rate: Decimal | None, start_date: date | None,
                   draft_name: str | None = None) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        _check_revision(grid, expected_revision)
        grid_id = int(grid["grid_id"])
        candidate = _candidate(conn, unit, first, last, employee_id, assignment_id,
                               position_id, rate, start_date, draft_name)
        employee_id, position_id, rate = candidate["employee_id"], candidate["position_id"], candidate["rate"]
        start_date, end_date = candidate["start_date"], candidate["end_date"]
        is_draft, clean_name = candidate["is_draft"], candidate["draft_name"]
        if is_draft:
            duplicate = conn.execute(text("""
                SELECT row_key FROM public.cabinet_schedule_roster_rows
                WHERE grid_id=:grid AND employee_id IS NOT DISTINCT FROM :employee
                  AND COALESCE(draft_name,'')=:draft_name AND position_id=:position
                  AND rate=:rate AND start_date=:start AND is_draft=true AND removed=false
            """), {"grid": grid_id, "employee": employee_id, "position": position_id,
                   "draft_name": clean_name or "", "rate": rate, "start": start_date}).scalar()
            if duplicate:
                return {"revision": expected_revision, "row_key": duplicate,
                        "changed": False, "reset_days": []}
            key = f"d:{uuid4().hex}"
        else:
            key = candidate["row_key"]
        existing = conn.execute(text("""
            SELECT removed FROM public.cabinet_schedule_roster_rows
            WHERE grid_id=:grid AND row_key=:key FOR UPDATE
        """), {"grid": grid_id, "key": key}).mappings().first()
        if assignment_id is not None and existing is None and employee_id in {
                row["employee_id"] for row in _roster(conn, unit, first, last)}:
            linked = conn.execute(text("""
                UPDATE public.cabinet_schedule_roster_rows
                SET removed=true,updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid AND employee_id=:employee AND is_draft=true
                  AND position_id=:position AND removed=false
                RETURNING row_key
            """), {"grid": grid_id, "employee": employee_id,
                   "position": position_id, "actor": actor}).scalars().all()
            if not linked:
                return {"revision": expected_revision, "row_key": key, "changed": False, "reset_days": []}
            revision = _bump(conn, grid_id, actor)
            reset = _reset_approvals(conn, grid_id, _day_range(first, last, start_date, end_date), revision, actor)
            return {"revision": revision, "row_key": key, "changed": True,
                    "linked_draft_rows": linked, "reset_days": reset}
        if existing and not existing["removed"]:
            return {"revision": expected_revision, "row_key": key, "changed": False, "reset_days": []}
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_roster_rows
              (grid_id,row_key,employee_id,draft_name,assignment_id,position_id,rate,
               start_date,end_date,is_draft,removed,updated_by)
            VALUES (:grid,:key,:employee,:draft_name,:assignment,:position,:rate,
                    :start,:end,:draft,false,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET removed=false,updated_by=:actor,updated_at=now()
        """), {"grid": grid_id, "key": key, "employee": employee_id,
               "draft_name": clean_name,
               "assignment": assignment_id, "position": position_id, "rate": rate,
               "start": start_date, "end": end_date, "draft": is_draft, "actor": actor})
        if assignment_id is not None:
            conn.execute(text("""
                UPDATE public.cabinet_schedule_roster_rows SET removed=true,updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid AND employee_id=:employee AND is_draft=true
                  AND position_id=:position AND removed=false
            """), {"grid": grid_id, "employee": employee_id, "position": position_id,
                   "actor": actor})
        revision = _bump(conn, grid_id, actor)
        reset = _reset_approvals(conn, grid_id, _day_range(first, last, start_date, end_date), revision, actor)
        return {"revision": revision, "row_key": key, "changed": True, "reset_days": reset}


def preview_remove_row(user: dict[str, Any], month: str, row_key: str) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule")
        grid_id = int(grid["grid_id"]) if grid else None
        overrides = {row["row_key"]: row for row in _overrides(conn, grid_id)}
        row = overrides.get(row_key)
        if row is None and row_key.startswith("a:"):
            try:
                aid = int(row_key[2:])
            except ValueError as exc:
                raise HTTPException(422, "Некорректная строка графика.") from exc
            row = next((r for r in _assignments(conn, unit, first, last) if r["assignment_id"] == aid), None)
        if not row or row.get("removed"):
            raise HTTPException(404, "Строка не найдена в графике выбранного месяца.")
        eid = int(row["employee_id"]) if row["employee_id"] is not None else None
        aid = int(row["assignment_id"]) if row.get("assignment_id") is not None else None
        filled = [day.isoformat() for day in _cell_dates(conn, grid_id, eid, aid)] if eid is not None else []
        affected = [day.isoformat() for day in _day_range(first, last, row.get("start_date"), row.get("end_date"))]
        timesheet = _grid_row(conn, unit, first, "timesheet")
        transferred = []
        if timesheet and filled and eid is not None:
            transferred = [day.isoformat() for day in conn.execute(text("""
                SELECT work_date FROM public.cabinet_grid_cells
                WHERE grid_id=:grid AND employee_id=:employee
                  AND work_date=ANY(CAST(:days AS date[])) ORDER BY work_date
            """), {"grid": int(timesheet["grid_id"]), "employee": eid,
                   "days": [date.fromisoformat(day) for day in filled]}).scalars().all()]
        return {"month": month, "unit_id": unit, "unit_name": name,
                "revision": int(grid["revision"]) if grid else 0,
                "row_key": row_key, "employee_id": eid, "employee_name": row["employee_name"],
                "position_name": row.get("position_name") or "", "filled_dates": filled,
                "affected_dates": affected, "transferred_dates": transferred}


def remove_roster_row(user: dict[str, Any], month: str, row_key: str,
                      expected_revision: int) -> dict[str, Any]:
    # Revalidate against the same month and revision inside the write transaction.
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        _check_revision(grid, expected_revision)
        grid_id = int(grid["grid_id"])
        row = next((r for r in _overrides(conn, grid_id) if r["row_key"] == row_key), None)
        if row is None and row_key.startswith("a:"):
            row = next((r for r in _assignments(conn, unit, first, last)
                        if f"a:{r['assignment_id']}" == row_key), None)
        if not row or row.get("removed"):
            raise HTTPException(404, "Строка не найдена в графике выбранного месяца.")
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_roster_rows
              (grid_id,row_key,employee_id,draft_name,assignment_id,position_id,rate,
               start_date,end_date,is_draft,removed,updated_by)
            VALUES (:grid,:key,:employee,:draft_name,:assignment,:position,:rate,
                    :start,:end,:draft,true,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET removed=true,updated_by=:actor,updated_at=now()
        """), {"grid": grid_id, "key": row_key, "employee": row["employee_id"],
               "draft_name": row.get("draft_name"),
               "assignment": row.get("assignment_id"), "position": row.get("position_id"),
               "rate": row.get("rate"), "start": row.get("start_date"),
               "end": row.get("end_date"), "draft": bool(row.get("is_draft")), "actor": actor})
        revision = _bump(conn, grid_id, actor)
        # Removing an empty row changes no approved day's content.  For a
        # filled row, reset only dates that actually contained its marks.
        affected = (_cell_dates(conn, grid_id, int(row["employee_id"]),
                                int(row["assignment_id"]) if row.get("assignment_id") is not None else None)
                    if row.get("employee_id") is not None else [])
        reset = _reset_approvals(conn, grid_id, affected, revision, actor)
        return {"revision": revision, "removed": True, "reset_days": reset}
