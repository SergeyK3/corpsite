"""Day approval modes and previewed copies from the previous working day."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import (
    _assert_timesheet_editable, _binding, _ensure_grid, _grid_row, _month,
    _production_calendar, _roster,
)
from app.services.cabinet_schedule_draft_service import _assignments

FIELDS = ("shift_code", "hours", "night_hours", "absence_code", "shift_start_at", "shift_end_at")


def day_modes(conn, grid_id: int | None, first: date, last: date) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT work_date, mode, grid_revision FROM public.cabinet_schedule_day_approvals
        WHERE grid_id=:grid
    """), {"grid": grid_id}).mappings().all() if grid_id else []
    indexed = {row["work_date"]: row for row in rows}
    result = []
    day = first
    while day <= last:
        row = indexed.get(day)
        mode = int(row["mode"]) if row else 0
        result.append({"date": day.isoformat(), "mode": mode, "approved": mode > 0,
                       "grid_revision": int(row["grid_revision"]) if row else None})
        day += timedelta(days=1)
    return result


def set_day_mode(user: dict[str, Any], kind: str, month: str, work_date: date,
                 mode: int, expected_revision: int) -> dict[str, Any]:
    if kind not in ("schedule", "schedule_extra", "timesheet", "timesheet_extra") or mode not in (0, 1):
        raise HTTPException(422, "Выберите режим 0 или 1. Для режима 2 нужен предпросмотр.")
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне выбранного месяца.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user)
        if kind == "timesheet_extra" and conn.execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
            raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
        grid = _ensure_grid(conn, unit, first, kind, actor)
        grid_id = int(grid["grid_id"])
        if kind in ("timesheet", "timesheet_extra"):
            _assert_timesheet_editable(conn, grid_id)
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "Сетка изменилась. Обновите страницу.")
        current = conn.execute(text("""
            SELECT mode FROM public.cabinet_schedule_day_approvals
            WHERE grid_id=:grid AND work_date=:day
        """), {"grid": grid_id, "day": work_date}).scalar_one_or_none()
        if (int(current) if current is not None else 0) == mode:
            return {"revision": expected_revision, "mode": mode}
        revision = expected_revision + 1
        _write_mode(conn, grid_id, work_date, mode, revision, actor)
        _bump(conn, grid_id, revision, actor)
        return {"revision": revision, "mode": mode}


def _write_mode(conn, grid_id: int, day: date, mode: int, revision: int, actor: int) -> None:
    conn.execute(text("""
        INSERT INTO public.cabinet_schedule_day_approvals
          (grid_id,work_date,approved,mode,grid_revision,updated_by)
        VALUES (:grid,:day,:approved,:mode,:revision,:actor)
        ON CONFLICT (grid_id,work_date) DO UPDATE SET
          approved=EXCLUDED.approved,mode=EXCLUDED.mode,
          grid_revision=EXCLUDED.grid_revision,updated_by=EXCLUDED.updated_by,updated_at=now()
    """), {"grid": grid_id, "day": day, "approved": mode > 0,
           "mode": mode, "revision": revision, "actor": actor})


def _bump(conn, grid_id: int, revision: int, actor: int) -> None:
    conn.execute(text("""
        UPDATE public.cabinet_month_grids SET revision=:revision,updated_by=:actor,
          updated_at=now() WHERE grid_id=:grid
    """), {"grid": grid_id, "revision": revision, "actor": actor})


def _previous_workday(conn, target: date) -> tuple[date | None, str | None]:
    candidate = target - timedelta(days=1)
    # Search across year boundaries, but do not silently use an unavailable calendar.
    for _ in range(370):
        calendar = _production_calendar(conn, candidate.year)
        if calendar is None:
            return None, f"Нет производственного календаря за {candidate.year} год."
        entries = {row.get("date"): row for row in (calendar["holidays"] or [])}
        entry = entries.get(candidate.isoformat()) or {}
        if entry.get("working_day") is True or entry.get("day_type") == "working":
            return candidate, None
        if candidate.weekday() < 5 and entry.get("included") != 1:
            return candidate, None
        candidate -= timedelta(days=1)
    return None, "Предыдущий рабочий день не найден."


def _active_assignments(conn, unit: int, day: date) -> dict[int, dict[str, Any]]:
    return {int(row["assignment_id"]): row for row in _assignments(conn, unit, day, day)}


def _records(conn, grid_id: int | None, day: date, table: str) -> dict[int, dict[str, Any]]:
    if grid_id is None:
        return {}
    key = "employee_id" if table == "cabinet_grid_cells" else "assignment_id"
    columns = ",shift_start_at,shift_end_at" if table != "cabinet_timesheet_assignment_cells" else ""
    identity_columns = "employee_id" if key == "employee_id" else "assignment_id,employee_id"
    rows = conn.execute(text(f"""
        SELECT {identity_columns},shift_code,hours,night_hours,absence_code{columns}
        FROM public.{table} WHERE grid_id=:grid AND work_date=:day
    """), {"grid": grid_id, "day": day}).mappings().all()
    return {int(row[key]): dict(row) for row in rows}


def _values(row: dict[str, Any] | None, delta: timedelta = timedelta()) -> dict[str, Any] | None:
    if row is None:
        return None
    result = {field: row.get(field) for field in FIELDS}
    for field in ("shift_start_at", "shift_end_at"):
        if result[field] is not None:
            result[field] += delta
    return result


def _public_values(values: dict[str, Any] | None) -> dict[str, Any] | None:
    if values is None:
        return None
    return {key: float(value) if isinstance(value, Decimal) else value.isoformat(timespec="minutes")
            if isinstance(value, datetime) else value for key, value in values.items()}


def _copy_plan(conn, unit: int, kind: str, target: date, source: date,
               target_grid, source_grid) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str | None]:
    if kind == "schedule_extra":
        from app.services.cabinet_extra_schedule_service import extra_assignments
        source_assignments = {int(row["assignment_id"]): row for row in
                              extra_assignments(conn, unit, source, source)}
        target_assignments = {int(row["assignment_id"]): row for row in
                              extra_assignments(conn, unit, target, target)}
    elif kind == "timesheet_extra":
        from app.services.cabinet_extra_timesheet_service import extra_timesheet_assignments
        source_assignments = {int(row["assignment_id"]): row for row in
                              extra_timesheet_assignments(conn, unit, source)}
        target_assignments = {int(row["assignment_id"]): row for row in
                              extra_timesheet_assignments(conn, unit, target)}
    else:
        source_assignments = _active_assignments(conn, unit, source)
        target_assignments = _active_assignments(conn, unit, target)
    both = source_assignments.keys() & target_assignments.keys()
    unmatched = []
    for aid in sorted(source_assignments.keys() ^ target_assignments.keys()):
        row = source_assignments.get(aid) or target_assignments[aid]
        unmatched.append({"employee_id": int(row["employee_id"]), "employee_name": row["full_name"],
                          "assignment_id": aid, "position_name": row["position_name"],
                          "reason": "Назначение действует только на исходную дату." if aid in source_assignments
                          else "Назначение действует только на выбранную дату."})
    if kind not in ("schedule_extra", "timesheet_extra"):
        for day, assignments in ((source, source_assignments), (target, target_assignments)):
            assigned = {int(row["employee_id"]) for row in assignments.values()}
            for row in _roster(conn, unit, day, day):
                if int(row["employee_id"]) not in assigned:
                    unmatched.append({"employee_id": int(row["employee_id"]),
                                      "employee_name": row["employee_name"], "assignment_id": None,
                                      "position_name": row.get("position_name"),
                                      "reason": f"Нет назначения на {day.isoformat()}."})
    if source_grid is None:
        return [], unmatched, "На предыдущий рабочий день нет сохранённой сетки."
    sid, tid = int(source_grid["grid_id"]), int(target_grid["grid_id"]) if target_grid else None
    delta = target - source
    changes = []
    if kind in ("schedule", "schedule_extra"):
        source_cells = _records(conn, sid, source, "cabinet_schedule_assignment_cells")
        target_cells = _records(conn, tid, target, "cabinet_schedule_assignment_cells")
        # Old schedule cells were keyed by employee. They are displayed for a primary
        # appointment when no assignment cell exists.
        source_legacy = (_records(conn, sid, source, "cabinet_grid_cells") if kind == "schedule" else {})
        target_legacy = (_records(conn, tid, target, "cabinet_grid_cells") if kind == "schedule" else {})
        if not source_cells and not source_legacy:
            return [], unmatched, "В предыдущий рабочий день нет сохранённых данных графика."
        for aid in sorted(both):
            row = target_assignments[aid]
            eid = int(row["employee_id"])
            primary = bool(row["is_primary"]) and bool(source_assignments[aid]["is_primary"])
            before = target_cells.get(aid) or (target_legacy.get(eid) if primary else None)
            raw_after = source_cells.get(aid) or (source_legacy.get(eid) if primary else None)
            change = _change(aid, eid, row, "cabinet_schedule_assignment_cells", before,
                             _values(raw_after, delta))
            change["_delete_legacy"] = primary and eid in target_legacy and change["status"] != "unchanged"
            changes.append(change)
        if not any(row["_after"] is not None for row in changes):
            return [], unmatched, "Для подходящих назначений нет данных графика за предыдущий рабочий день."
    elif kind == "timesheet_extra":
        source_extra = _records(conn, sid, source, "cabinet_timesheet_assignment_cells")
        target_extra = _records(conn, tid, target, "cabinet_timesheet_assignment_cells")
        if not source_extra:
            return [], unmatched, "В предыдущий рабочий день нет сохранённых данных дополнительного табеля."
        for aid in sorted(both):
            row = target_assignments[aid]
            changes.append(_change(aid, int(row["employee_id"]), row,
                                   "cabinet_timesheet_assignment_cells",
                                   target_extra.get(aid), _values(source_extra.get(aid))))
        if not any(row["_after"] is not None for row in changes):
            return [], unmatched, "Для подходящих назначений нет данных дополнительного табеля за предыдущий рабочий день."
    else:
        source_basic = _records(conn, sid, source, "cabinet_grid_cells")
        target_basic = _records(conn, tid, target, "cabinet_grid_cells")
        source_extra = _records(conn, sid, source, "cabinet_timesheet_assignment_cells")
        target_extra = _records(conn, tid, target, "cabinet_timesheet_assignment_cells")
        if not source_basic and not source_extra:
            return [], unmatched, "В предыдущий рабочий день нет сохранённых данных табеля."
        for aid in sorted(both):
            row = target_assignments[aid]
            eid = int(row["employee_id"])
            if aid in source_extra or aid in target_extra:
                table = "cabinet_timesheet_assignment_cells"
                before, raw_after = target_extra.get(aid), source_extra.get(aid)
            elif bool(row["is_primary"]) and bool(source_assignments[aid]["is_primary"]):
                table = "cabinet_grid_cells"
                before, raw_after = target_basic.get(eid), source_basic.get(eid)
            else:
                continue
            changes.append(_change(aid, eid, row, table, before, _values(raw_after, delta)))
        if not any(row["_after"] is not None for row in changes):
            return [], unmatched, "Для подходящих назначений нет данных табеля за предыдущий рабочий день."
    return changes, unmatched, None


def _change(aid: int, eid: int, row: dict[str, Any], table: str,
            before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any]:
    old = _values(before)
    status = "unchanged" if old == after else "clear" if after is None else "replace" if old else "fill"
    return {"assignment_id": aid, "employee_id": eid, "employee_name": row["full_name"],
            "position_name": row["position_name"], "table": table,
            "before": _public_values(old), "after": _public_values(after), "status": status,
            "_after": after}


def _plan(conn, user: dict[str, Any], kind: str, month: str, work_date: date):
    if kind not in ("schedule", "schedule_extra", "timesheet", "timesheet_extra"):
        raise HTTPException(422, "Некорректный вид сетки.")
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне выбранного месяца.")
    unit, name, actor = _binding(conn, user)
    if kind == "timesheet_extra" and conn.execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
        raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
    source, reason = _previous_workday(conn, work_date)
    target_grid = _grid_row(conn, unit, first, kind)
    source_grid = _grid_row(conn, unit, source.replace(day=1), kind) if source else None
    if reason:
        return unit, name, actor, target_grid, source_grid, source, [], [], reason
    changes, unmatched, reason = _copy_plan(conn, unit, kind, work_date, source,
                                             target_grid, source_grid)
    if not changes and not reason:
        reason = "Нет назначений, подходящих для обеих дат."
    return unit, name, actor, target_grid, source_grid, source, changes, unmatched, reason


def preview_day_copy(user: dict[str, Any], kind: str, month: str,
                     work_date: date) -> dict[str, Any]:
    with engine.connect() as conn:
        unit, name, _, target_grid, source_grid, source, changes, unmatched, reason = _plan(
            conn, user, kind, month, work_date)
        if kind in ("timesheet", "timesheet_extra") and target_grid:
            _assert_timesheet_editable(conn, int(target_grid["grid_id"]))
        return {"kind": kind, "month": month, "work_date": work_date.isoformat(),
                "source_date": source.isoformat() if source else None,
                "unit_id": unit, "unit_name": name, "can_apply": reason is None, "reason": reason,
                "target_revision": int(target_grid["revision"]) if target_grid else 0,
                "source_revision": int(source_grid["revision"]) if source_grid else 0,
                "changes": [{key: value for key, value in row.items() if not key.startswith("_")}
                            for row in changes], "unmatched": unmatched}


def apply_day_copy(user: dict[str, Any], kind: str, month: str, work_date: date,
                   source_date: date, target_revision: int, source_revision: int) -> dict[str, Any]:
    with engine.begin() as conn:
        unit, _, actor, target_grid, source_grid, source, changes, _, reason = _plan(
            conn, user, kind, month, work_date)
        if reason:
            raise HTTPException(409, reason)
        first = _month(month)[0]
        locked_target = _grid_row(conn, unit, first, kind, lock=True)
        locked_source = (_grid_row(conn, unit, source.replace(day=1), kind, lock=True)
                         if source.replace(day=1) != first else locked_target)
        if source != source_date or (int(target_grid["revision"]) if target_grid else 0) != target_revision \
                or (int(source_grid["revision"]) if source_grid else 0) != source_revision \
                or (int(locked_target["revision"]) if locked_target else 0) != target_revision \
                or (int(locked_source["revision"]) if locked_source else 0) != source_revision:
            raise HTTPException(409, "Данные или календарь изменились. Откройте предпросмотр заново.")
        target_grid = _ensure_grid(conn, unit, first, kind, actor)
        grid_id = int(target_grid["grid_id"])
        if kind in ("timesheet", "timesheet_extra"):
            _assert_timesheet_editable(conn, grid_id)
        written = 0
        for row in changes:
            if row["status"] == "unchanged":
                continue
            table = row["table"]
            key = "employee_id" if table == "cabinet_grid_cells" else "assignment_id"
            params = {"grid": grid_id, "day": work_date, "actor": actor,
                      "employee": row["employee_id"], "assignment": row["assignment_id"],
                      **(row["_after"] or {field: None for field in FIELDS})}
            if row["_after"] is None:
                conn.execute(text(f"""
                    DELETE FROM public.{table} WHERE grid_id=:grid AND work_date=:day
                    AND {key}=:{'employee' if key == 'employee_id' else 'assignment'}
                """), params)
            else:
                columns = "shift_code,hours,night_hours,absence_code"
                values = ":shift_code,:hours,:night_hours,:absence_code"
                updates = "shift_code=EXCLUDED.shift_code,hours=EXCLUDED.hours,night_hours=EXCLUDED.night_hours,absence_code=EXCLUDED.absence_code"
                if table != "cabinet_timesheet_assignment_cells":
                    columns += ",shift_start_at,shift_end_at,entry_source"
                    values += ",:shift_start_at,:shift_end_at,'MANUAL'"
                    updates += ",shift_start_at=EXCLUDED.shift_start_at,shift_end_at=EXCLUDED.shift_end_at,entry_source='MANUAL'"
                if table == "cabinet_grid_cells":
                    updates += ",source_event_id=NULL"
                if key == "assignment_id":
                    columns = "assignment_id,employee_id," + columns
                    values = ":assignment,:employee," + values
                else:
                    columns = "employee_id," + columns
                    values = ":employee," + values
                conn.execute(text(f"""
                    INSERT INTO public.{table} (grid_id,work_date,{columns},updated_by)
                    VALUES (:grid,:day,{values},:actor)
                    ON CONFLICT (grid_id,{key},work_date) DO UPDATE SET
                      {updates},updated_by=EXCLUDED.updated_by,updated_at=now()
                """), params)
            if row.get("_delete_legacy"):
                conn.execute(text("""
                    DELETE FROM public.cabinet_grid_cells
                    WHERE grid_id=:grid AND work_date=:day AND employee_id=:employee
                """), params)
            written += 1
        revision = target_revision + 1
        _write_mode(conn, grid_id, work_date, 2, revision, actor)
        _bump(conn, grid_id, revision, actor)
        return {"revision": revision, "mode": 2, "written_cells": written,
                "source_date": source.isoformat()}
