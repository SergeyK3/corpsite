"""TEST schedule drafts keyed by personnel assignment, with date approvals."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import (
    _binding, _ensure_grid, _grid_row, _month, _production_calendar, _roster,
)
from app.services.cabinet_shift_math import full_shift_totals
from app.services.schedule_absence_codes import normalize_absence_input
from app.services.schedule_confirmed_absences import confirmed_periods
from app.services.test_surg1_timesheet_reconciliation_service import _authorize

PILOT_DATASET = "TEST-SURG1-AUG2026-SCHEDULE"


def _scope(conn, user: dict[str, Any], requested_unit: int | None = None) -> tuple[int, str, int]:
    if requested_unit is not None:
        if requested_unit != 30:
            raise HTTPException(403, "Пилотный доступ ограничен Хирургией 1 на TEST.")
        _authorize(conn, user)
        name = conn.execute(text("SELECT name FROM public.org_units WHERE unit_id=30")).scalar_one()
        return 30, name, int(user["user_id"])
    return _binding(conn, user)


def _assignments(conn, unit: int, first: date, last: date) -> list[dict[str, Any]]:
    roster = {row["employee_id"] for row in _roster(conn, unit, first, last)}
    rows = conn.execute(text("""
        SELECT pa.assignment_id,e.employee_id,e.full_name,pa.position_id,pa.rate,
               pa.is_primary,pa.start_date,pa.end_date,pd.name AS position_name
        FROM public.person_assignments pa
        JOIN public.employees e ON e.person_id=pa.person_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE pa.org_unit_id=:unit
          AND COALESCE(pa.lifecycle_status,'active') NOT IN ('cancelled','void','draft')
          AND pa.start_date<=:last
          AND (pa.end_date IS NULL OR pa.end_date>=:first)
        ORDER BY e.full_name,e.employee_id,pa.is_primary DESC,pa.assignment_id
    """), {"unit": unit, "first": first, "last": last}).mappings().all()
    return [dict(row) for row in rows if int(row["employee_id"]) in roster]


def _assignment_cells(conn, grid_id: int | None) -> dict[tuple[int, date], dict[str, Any]]:
    if grid_id is None:
        return {}
    rows = conn.execute(text("""
        SELECT assignment_id,employee_id,work_date,shift_code,hours,night_hours,
               absence_code,shift_start_at,shift_end_at,entry_source
        FROM public.cabinet_schedule_assignment_cells WHERE grid_id=:grid
    """), {"grid": grid_id}).mappings().all()
    return {(int(row["assignment_id"]), row["work_date"]): dict(row) for row in rows}


def _calendar_days(conn, first: date, last: date) -> list[date]:
    calendar = _production_calendar(conn, first.year)
    if calendar is None:
        raise HTTPException(409, f"Нет производственного календаря на {first.year} год.")
    holidays = {date.fromisoformat(row["date"]) for row in calendar["holidays"]
                if row.get("included") == 1 and row.get("date")}
    return [first + timedelta(days=offset) for offset in range((last - first).days + 1)
            if (first + timedelta(days=offset)).weekday() < 5
            and first + timedelta(days=offset) not in holidays]


def _previous_sources(conn, unit: int, previous: date,
                      assignments: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    grid = _grid_row(conn, unit, previous.replace(day=1), "schedule")
    source = {}
    if grid:
        rows = conn.execute(text("""
            SELECT assignment_id,hours,absence_code,shift_code,night_hours,
                   shift_start_at,shift_end_at FROM public.cabinet_schedule_assignment_cells
            WHERE grid_id=:grid AND work_date=:last
        """), {"grid": int(grid["grid_id"]), "last": previous}).mappings().all()
        source.update({int(row["assignment_id"]): dict(row) for row in rows})
    if unit == 30 and previous == date(2026, 8, 31):
        rows = conn.execute(text("""
            SELECT assignment_id,hours,absence_code FROM public.test_surg1_aug2026_schedule_cells
            WHERE dataset_key=:dataset AND work_date=:last
        """), {"dataset": PILOT_DATASET, "last": previous}).mappings().all()
        for row in rows:
            source.setdefault(int(row["assignment_id"]), dict(row))
    if grid:
        legacy = conn.execute(text("""
            SELECT employee_id,hours,absence_code,shift_code,night_hours,
                   shift_start_at,shift_end_at FROM public.cabinet_grid_cells
            WHERE grid_id=:grid AND work_date=:last
        """), {"grid": int(grid["grid_id"]), "last": previous}).mappings().all()
        by_employee: dict[int, list[dict[str, Any]]] = {}
        for assignment in assignments:
            by_employee.setdefault(int(assignment["employee_id"]), []).append(assignment)
        for row in legacy:
            candidates = by_employee.get(int(row["employee_id"]), [])
            if len(candidates) == 1:
                source.setdefault(int(candidates[0]["assignment_id"]), dict(row))
    return source


def _preview(conn, unit: int, month: str) -> dict[str, Any]:
    first, last = _month(month)
    previous = first - timedelta(days=1)
    current_grid = _grid_row(conn, unit, first, "schedule")
    previous_grid = _grid_row(conn, unit, previous.replace(day=1), "schedule")
    assignments = _assignments(conn, unit, first, last)
    sources = _previous_sources(conn, unit, previous, assignments)
    ambiguous_legacy = set()
    if previous_grid:
        previous_legacy = {int(row["employee_id"]) for row in conn.execute(text("""
            SELECT employee_id FROM public.cabinet_grid_cells
            WHERE grid_id=:grid AND work_date=:last
        """), {"grid": int(previous_grid["grid_id"]), "last": previous}).mappings()}
        counts: dict[int, int] = {}
        for assignment in assignments:
            eid = int(assignment["employee_id"])
            counts[eid] = counts.get(eid, 0) + 1
        ambiguous_legacy = {eid for eid in previous_legacy if counts.get(eid, 0) > 1}
    working_days = _calendar_days(conn, first, last)
    saved = _assignment_cells(conn, int(current_grid["grid_id"]) if current_grid else None)
    legacy = set()
    if current_grid:
        legacy = {(int(row["employee_id"]), row["work_date"]) for row in conn.execute(text("""
            SELECT employee_id,work_date FROM public.cabinet_grid_cells WHERE grid_id=:grid
        """), {"grid": int(current_grid["grid_id"])}).mappings()}
    changes = []
    skipped = []
    source_rows = []
    period_codes: dict[tuple[int, date], tuple[str, int, date, date] | None] = {}
    for period in confirmed_periods(conn, unit, first, last):
        day = max(first, period["start"])
        while day <= min(last, period["end"]):
            key = (period["employee_id"], day)
            value = (period["code"], period["event_id"], period["start"], period["end"])
            if key in period_codes and period_codes[key] is not None and period_codes[key][0] != value[0]:
                period_codes[key] = None  # Overlapping source periods need a manual decision.
            elif key not in period_codes:
                period_codes[key] = value
            day += timedelta(days=1)
    for assignment in assignments:
        aid = int(assignment["assignment_id"])
        eid = int(assignment["employee_id"])
        source = sources.get(aid)
        source_value = ({"hours": float(source["hours"]) if source.get("hours") is not None else None,
                         "absence_code": source.get("absence_code"),
                         "shift_code": source.get("shift_code")}
                        if source is not None else None)
        first_days = []
        for day in working_days[:3]:
            if day < assignment["start_date"] or (assignment["end_date"] and day > assignment["end_date"]):
                continue
            already_saved = saved.get((aid, day))
            occupied = (eid, day) in legacy and assignment["is_primary"]
            period = period_codes.get((eid, day))
            propose = (period is None and (eid, day) not in period_codes and source is not None and not source.get("absence_code")
                       and source.get("hours") is not None and 0 < Decimal(str(source["hours"])) <= 24)
            first_days.append({"date": day.isoformat(),
                               "status": "saved" if already_saved or occupied else "proposed" if propose or period else "manual",
                               "hours": (float(already_saved["hours"]) if already_saved and already_saved.get("hours") is not None
                                         else float(source["hours"]) if propose and not occupied else None),
                               "absence_code": already_saved.get("absence_code") if already_saved else period[0] if period and not occupied else None,
                               "shift_code": already_saved.get("shift_code") if already_saved else None})
        source_rows.append({"assignment_id": aid, "employee_id": eid,
                            "employee_name": assignment["full_name"],
                            "position_name": assignment["position_name"],
                            "source_date": previous.isoformat(), "source": source_value,
                            "first_days": first_days})
        for (period_employee, day), period in period_codes.items():
            if period_employee != eid or period is None:
                continue
            if day < assignment["start_date"] or (assignment["end_date"] and day > assignment["end_date"]):
                continue
            if (aid, day) in saved or ((eid, day) in legacy and assignment["is_primary"]):
                continue
            code, event_id, period_start, period_end = period
            changes.append({"key": f"{aid}:{day.isoformat()}", "assignment_id": aid,
                            "employee_id": eid, "employee_name": assignment["full_name"],
                            "position_name": assignment["position_name"],
                            "date": day.isoformat(), "hours": None, "absence_code": code,
                            "source_date": period_start.isoformat(), "period_end": period_end.isoformat(),
                            "source_event_id": event_id})
        if source is None:
            skipped.append({"assignment_id": aid, "employee_id": eid,
                            "employee_name": assignment["full_name"],
                            "source_date": previous.isoformat(), "source": None,
                            "reason_code": "ambiguous" if eid in ambiguous_legacy else "empty",
                            "reason": ("Предыдущая клетка сохранена без ID назначения при нескольких назначениях."
                                       if eid in ambiguous_legacy else
                                       "Клетка последнего календарного дня предыдущего месяца пуста.")})
            continue
        if source.get("absence_code") or source.get("hours") is None:
            skipped.append({"assignment_id": aid, "employee_id": eid,
                            "employee_name": assignment["full_name"],
                            "source_date": previous.isoformat(), "source": source_value,
                            "reason_code": "absence_or_empty",
                            "reason": "В исходной клетке только код отсутствия или нет подтверждённых часов."})
            continue
        hours = Decimal(str(source["hours"]))
        if not 0 < hours <= 24:
            skipped.append({"assignment_id": aid, "employee_id": eid,
                            "employee_name": assignment["full_name"],
                            "source_date": previous.isoformat(), "source": source_value,
                            "reason_code": "invalid_hours",
                            "reason": "Исходные часы не подходят для дневной клетки."})
            continue
        for day in working_days:
            if day < assignment["start_date"] or (assignment["end_date"] and day > assignment["end_date"]):
                continue
            if (eid, day) in period_codes:
                continue
            if (aid, day) in saved or ((eid, day) in legacy and assignment["is_primary"]):
                continue
            changes.append({"key": f"{aid}:{day.isoformat()}", "assignment_id": aid,
                            "employee_id": eid, "employee_name": assignment["full_name"],
                            "position_name": assignment["position_name"],
                            "date": day.isoformat(), "hours": float(hours),
                            "source_date": previous.isoformat()})
    return {"month": month, "unit_id": unit,
            "revision": int(current_grid["revision"]) if current_grid else 0,
            "previous_revision": int(previous_grid["revision"]) if previous_grid else 0,
            "working_days": [day.isoformat() for day in working_days],
            "changes": changes, "skipped": skipped, "source_rows": source_rows}


def preview_draft(user: dict[str, Any], month: str, requested_unit: int | None = None) -> dict[str, Any]:
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user, requested_unit)
        return {**_preview(conn, unit, month), "unit_name": name}


def apply_draft(user: dict[str, Any], month: str, expected_revision: int,
                previous_revision: int, requested_unit: int | None = None) -> dict[str, Any]:
    first, _ = _month(month)
    previous = (first - timedelta(days=1)).replace(day=1)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user, requested_unit)
        prior = _grid_row(conn, unit, previous, "schedule", lock=True)
        if (int(prior["revision"]) if prior else 0) != previous_revision:
            raise HTTPException(409, "Исходный график изменился. Обновите предпросмотр.")
        current = _grid_row(conn, unit, first, "schedule", lock=True)
        if (int(current["revision"]) if current else 0) != expected_revision:
            raise HTTPException(409, "График изменился. Обновите предпросмотр.")
        preview = _preview(conn, unit, month)
        if not preview["changes"]:
            return {"revision": expected_revision, "written_cells": 0}
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        written = 0
        for change in preview["changes"]:
            result = conn.execute(text("""
                INSERT INTO public.cabinet_schedule_assignment_cells
                  (grid_id,assignment_id,employee_id,work_date,hours,absence_code,entry_source,updated_by)
                VALUES (:grid,:assignment,:employee,:day,:hours,:absence,'DRAFT',:actor)
                ON CONFLICT (grid_id,assignment_id,work_date) DO NOTHING
            """), {"grid": int(grid["grid_id"]), "assignment": change["assignment_id"],
                   "employee": change["employee_id"], "day": date.fromisoformat(change["date"]),
                   "hours": change["hours"], "absence": change.get("absence_code"), "actor": actor})
            written += result.rowcount
        if written:
            conn.execute(text("""
                UPDATE public.cabinet_month_grids SET revision=revision+1,updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid
            """), {"actor": actor, "grid": int(grid["grid_id"])})
        return {"revision": expected_revision + (1 if written else 0), "written_cells": written}


def get_day_approvals(user: dict[str, Any], month: str,
                      requested_unit: int | None = None) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user, requested_unit)
        grid = _grid_row(conn, unit, first, "schedule")
        rows = conn.execute(text("""
            SELECT work_date,approved,grid_revision,updated_at
            FROM public.cabinet_schedule_day_approvals WHERE grid_id=:grid
        """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
    by_date = {row["work_date"]: row for row in rows}
    return {"month": month, "unit_id": unit, "unit_name": name,
            "revision": int(grid["revision"]) if grid else 0,
            "days": [{"date": (first + timedelta(days=offset)).isoformat(),
                      "approved": bool(by_date[first + timedelta(days=offset)]["approved"])
                      if first + timedelta(days=offset) in by_date else False,
                      "grid_revision": int(by_date[first + timedelta(days=offset)]["grid_revision"])
                      if first + timedelta(days=offset) in by_date else None}
                     for offset in range((last - first).days + 1)]}


def set_day_approval(user: dict[str, Any], month: str, work_date: date,
                     approved: bool, expected_revision: int,
                     requested_unit: int | None = None) -> dict[str, Any]:
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне месяца.")
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user, requested_unit)
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "График изменился. Обновите страницу.")
        current = conn.execute(text("""
            SELECT approved FROM public.cabinet_schedule_day_approvals
            WHERE grid_id=:grid AND work_date=:day FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "day": work_date}).scalar_one_or_none()
        if bool(current) == approved:
            return {"revision": expected_revision, "approved": approved}
        next_revision = expected_revision + 1
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_day_approvals
              (grid_id,work_date,approved,grid_revision,updated_by)
            VALUES (:grid,:day,:approved,:revision,:actor)
            ON CONFLICT (grid_id,work_date) DO UPDATE SET
              approved=EXCLUDED.approved,grid_revision=EXCLUDED.grid_revision,
              updated_by=EXCLUDED.updated_by,updated_at=now()
        """), {"grid": int(grid["grid_id"]), "day": work_date,
               "approved": approved, "revision": next_revision, "actor": actor})
        conn.execute(text("""
            UPDATE public.cabinet_month_grids SET revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid
        """), {"grid": int(grid["grid_id"]), "revision": next_revision, "actor": actor})
        return {"revision": next_revision, "approved": approved}


def approve_all_days(user: dict[str, Any], month: str, expected_revision: int,
                     expected_pending_count: int,
                     requested_unit: int | None = None,
                     approved: bool = True) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, name, actor = _scope(conn, user, requested_unit)
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        grid_id = int(grid["grid_id"])
        revision = conn.execute(text("""
            SELECT revision FROM public.cabinet_month_grids
            WHERE grid_id=:grid FOR UPDATE
        """), {"grid": grid_id}).scalar_one()
        if int(revision) != expected_revision:
            raise HTTPException(409, "График изменился. Обновите страницу и проверьте дни перед утверждением.")
        approved_count = conn.execute(text("""
            SELECT count(*) FROM public.cabinet_schedule_day_approvals
            WHERE grid_id=:grid AND work_date BETWEEN :first AND :last AND approved=true
        """), {"grid": grid_id, "first": first, "last": last}).scalar_one()
        pending_count = (last - first).days + 1 - int(approved_count)
        if pending_count != expected_pending_count:
            raise HTTPException(409, "Метки дней изменились. Обновите страницу и проверьте количество дней.")
        changed_count = pending_count if approved else int(approved_count)
        if changed_count == 0:
            return {"month": month, "unit_id": unit, "unit_name": name,
                    "revision": expected_revision, "changed_days": 0}
        next_revision = expected_revision + 1
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_day_approvals
              (grid_id,work_date,approved,grid_revision,updated_by)
            SELECT :grid, day::date, :approved, :revision, :actor
            FROM generate_series(CAST(:first AS date),CAST(:last AS date),interval '1 day') AS day
            ON CONFLICT (grid_id,work_date) DO UPDATE SET
              approved=EXCLUDED.approved,grid_revision=EXCLUDED.grid_revision,
              updated_by=EXCLUDED.updated_by,updated_at=now()
            WHERE public.cabinet_schedule_day_approvals.approved IS DISTINCT FROM EXCLUDED.approved
        """), {"grid": grid_id, "first": first, "last": last,
               "revision": next_revision, "actor": actor, "approved": approved})
        conn.execute(text("""
            UPDATE public.cabinet_month_grids
            SET revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid
        """), {"revision": next_revision, "actor": actor, "grid": grid_id})
        return {"month": month, "unit_id": unit, "unit_name": name,
                "revision": next_revision, "changed_days": changed_count}


def save_assignment_cell(user: dict[str, Any], month: str, assignment_id: int,
                         work_date: date, expected_revision: int, *,
                         hours: Decimal | None, night_hours: Decimal | None,
                         shift_code: str | None, absence_code: str | None,
                         shift_start_at: datetime | None, shift_end_at: datetime | None,
                         requested_unit: int | None = None) -> dict[str, Any]:
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне месяца.")
    shift = (shift_code or "").strip() or None
    absence = normalize_absence_input(absence_code)
    if shift_start_at is not None or shift_end_at is not None:
        if shift_start_at is None or shift_end_at is None or shift_start_at.tzinfo or shift_end_at.tzinfo \
                or shift_start_at.date() != work_date or not shift_start_at < shift_end_at \
                or shift_end_at - shift_start_at > timedelta(hours=24) or shift or absence:
            raise HTTPException(422, "Некорректное время смены.")
        hours, night_hours = full_shift_totals(shift_start_at, shift_end_at)
    if (shift and len(shift) > 12) or (hours is not None and not 0 <= hours <= 24) \
            or (night_hours is not None and (hours is None or not 0 <= night_hours <= hours)) \
            or (absence and absence not in {"О", "ОТ", "Б", "А", "К", "ДО", "Д", "Ә", "Ә/Р", "ОБС", "Н", "ПР"}) \
            or sum(value is not None for value in (shift, hours, absence)) > 1:
        raise HTTPException(422, "Укажите часы, код смены или код отсутствия.")
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user, requested_unit)
        matches = [row for row in _assignments(conn, unit, work_date, work_date)
                   if int(row["assignment_id"]) == assignment_id]
        if len(matches) != 1:
            raise HTTPException(403, "Назначение не действует в отделении на эту дату.")
        eid = int(matches[0]["employee_id"])
        grid = _ensure_grid(conn, unit, first, "schedule", actor)
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "График изменился. Обновите страницу.")
        prior = _assignment_cells(conn, int(grid["grid_id"])).get((assignment_id, work_date))
        fields = {"hours": hours, "night_hours": night_hours, "shift_code": shift,
                  "absence_code": absence, "shift_start_at": shift_start_at,
                  "shift_end_at": shift_end_at}
        if prior and all(prior[key] == value for key, value in fields.items()):
            return {"revision": expected_revision, "approved_reset": False}
        if prior is None and all(value is None for value in fields.values()):
            return {"revision": expected_revision, "approved_reset": False}
        params = {"grid": int(grid["grid_id"]), "assignment": assignment_id,
                  "employee": eid, "day": work_date, "actor": actor, **fields}
        if all(value is None for value in fields.values()):
            conn.execute(text("""
                DELETE FROM public.cabinet_schedule_assignment_cells
                WHERE grid_id=:grid AND assignment_id=:assignment AND work_date=:day
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO public.cabinet_schedule_assignment_cells
                  (grid_id,assignment_id,employee_id,work_date,hours,night_hours,
                   shift_code,absence_code,shift_start_at,shift_end_at,entry_source,updated_by)
                VALUES (:grid,:assignment,:employee,:day,:hours,:night_hours,
                        :shift_code,:absence_code,:shift_start_at,:shift_end_at,'MANUAL',:actor)
                ON CONFLICT (grid_id,assignment_id,work_date) DO UPDATE SET
                  hours=EXCLUDED.hours,night_hours=EXCLUDED.night_hours,
                  shift_code=EXCLUDED.shift_code,absence_code=EXCLUDED.absence_code,
                  shift_start_at=EXCLUDED.shift_start_at,shift_end_at=EXCLUDED.shift_end_at,
                  entry_source='MANUAL',updated_by=EXCLUDED.updated_by,updated_at=now()
            """), params)
        next_revision = expected_revision + 1
        result = conn.execute(text("""
            UPDATE public.cabinet_schedule_day_approvals SET approved=false,
              grid_revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND work_date=:day AND approved=true
        """), {"grid": int(grid["grid_id"]), "day": work_date,
               "revision": next_revision, "actor": actor})
        conn.execute(text("""
            UPDATE public.cabinet_month_grids SET revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid
        """), {"grid": int(grid["grid_id"]), "revision": next_revision, "actor": actor})
        return {"revision": next_revision, "approved_reset": result.rowcount > 0}
