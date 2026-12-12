"""TEST pilot: department-scoped month schedule and editable timesheet."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.hr_event_registry import get_event_label
from app.services.cabinet_shift_math import full_shift_totals, month_fragment


def _month(value: str) -> tuple[date, date]:
    try:
        first = date.fromisoformat(value + "-01")
    except ValueError as exc:
        raise HTTPException(422, "Некорректный месяц.") from exc
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _binding(conn, user: dict[str, Any]) -> tuple[int, str, int]:
    uid, eid, pid, unit = (user.get(key) for key in ("user_id", "employee_id", "position_id", "unit_id"))
    if not all((uid, eid, pid, unit)):
        raise HTTPException(403, "Нет доступа к графику и табелю отделения.")
    rows = conn.execute(text("""
        SELECT u.unit_id, ou.name
        FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=u.unit_id AND pa.position_id=:position_id
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
        JOIN public.position_directory pd ON pd.position_id=pa.position_id AND pd.job_code='SENIOR_NURSE'
        JOIN public.org_units ou ON ou.unit_id=u.unit_id
        WHERE u.user_id=:user_id AND u.employee_id=:employee_id
          AND u.unit_id=:unit_id AND u.is_active IS TRUE
    """), {"user_id": int(uid), "employee_id": int(eid), "position_id": int(pid), "unit_id": int(unit)}).mappings().all()
    if len(rows) != 1:
        raise HTTPException(403, "Нет доступа к графику и табелю отделения.")
    return int(rows[0]["unit_id"]), str(rows[0]["name"]), int(uid)


def _roster(conn, unit: int, first: date, last: date) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT DISTINCT e.employee_id, e.full_name
        FROM public.employees e
        WHERE (
          e.org_unit_id=:unit_id
          AND (e.date_from IS NULL OR e.date_from<=:month_end)
          AND (e.date_to IS NULL OR e.date_to>=:month_start)
        ) OR EXISTS (
          SELECT 1 FROM public.employee_events ev
          WHERE ev.employee_id=e.employee_id AND ev.lifecycle_status='APPROVED'
            AND (ev.from_org_unit_id=:unit_id OR ev.to_org_unit_id=:unit_id)
            AND ev.effective_date<=:month_end
            AND COALESCE(NULLIF(ev.metadata->>'period_end','')::date,ev.effective_date)>=:month_start
        )
        ORDER BY e.full_name, e.employee_id
    """), {"unit_id": unit, "month_start": first, "month_end": last}).mappings().all()
    return [{"employee_id": int(row["employee_id"]), "employee_name": row["full_name"]} for row in rows]


def _grid_row(conn, unit: int, first: date, kind: str, lock: bool = False):
    return conn.execute(text("""
        SELECT grid_id, revision, calendar_year FROM public.cabinet_month_grids
        WHERE org_unit_id=:unit_id AND month_start=:month_start AND kind=:kind
    """ + (" FOR UPDATE" if lock else "")), {"unit_id": unit, "month_start": first, "kind": kind}).mappings().first()


def _production_calendar(conn, year: int):
    return conn.execute(text("""
        SELECT year, holidays FROM public.production_calendars WHERE year=:year
    """), {"year": year}).mappings().first()


def _ensure_grid(conn, unit: int, first: date, kind: str, actor: int):
    if _production_calendar(conn, first.year) is None:
        raise HTTPException(409, f"Производственный календарь за {first.year} год не создан. Создайте его в кабинете системного администратора.")
    conn.execute(text("""
        INSERT INTO public.cabinet_month_grids(org_unit_id,month_start,kind,calendar_year,updated_by)
        VALUES (:unit_id,:month_start,:kind,:calendar_year,:actor)
        ON CONFLICT (org_unit_id,month_start,kind) DO NOTHING
    """), {"unit_id": unit, "month_start": first, "kind": kind,
           "calendar_year": first.year, "actor": actor})
    grid = _grid_row(conn, unit, first, kind, lock=True)
    if grid["calendar_year"] is None:
        conn.execute(text("""
            UPDATE public.cabinet_month_grids SET calendar_year=:calendar_year
            WHERE grid_id=:grid_id
        """), {"calendar_year": first.year, "grid_id": int(grid["grid_id"])})
    elif int(grid["calendar_year"]) != first.year:
        raise HTTPException(409, "Год производственного календаря не совпадает с месяцем сетки.")
    return grid


def _assert_timesheet_editable(conn, grid_id: int) -> None:
    current = conn.execute(text("""
        SELECT status FROM public.timesheet_versions
        WHERE grid_id=:grid_id ORDER BY version_number DESC LIMIT 1
    """), {"grid_id": grid_id}).scalar_one_or_none()
    if current in ("head_review", "parallel_review", "agreed"):
        raise HTTPException(409, "Отправленный табель нельзя менять. Дождитесь возврата на доработку.")


def _cells(conn, grid_id: int | None) -> dict[tuple[int, date], dict[str, Any]]:
    if grid_id is None:
        return {}
    rows = conn.execute(text("""
        SELECT employee_id,work_date,shift_code,hours,night_hours,absence_code,
          shift_start_at,shift_end_at,entry_source,source_event_id
        FROM public.cabinet_grid_cells WHERE grid_id=:grid_id
    """), {"grid_id": grid_id}).mappings().all()
    return {(int(row["employee_id"]), row["work_date"]): {
        "employee_id": int(row["employee_id"]), "date": row["work_date"].isoformat(),
        "shift_code": row["shift_code"],
        "hours": float(row["hours"]) if row["hours"] is not None else None,
        "night_hours": float(row["night_hours"]) if row["night_hours"] is not None else None,
        "absence_code": row["absence_code"], "source": row["entry_source"],
        "shift_start_at": row["shift_start_at"].isoformat(timespec="minutes") if row["shift_start_at"] else None,
        "shift_end_at": row["shift_end_at"].isoformat(timespec="minutes") if row["shift_end_at"] else None,
        "source_event_id": int(row["source_event_id"]) if row["source_event_id"] is not None else None,
    } for row in rows}


def get_month_grid(user: dict[str, Any], *, kind: str, month: str) -> dict[str, Any]:
    if kind not in {"schedule", "timesheet"}:
        raise HTTPException(422, "Некорректный вид сетки.")
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user)
        grid = _grid_row(conn, unit, first, kind)
        cells = _cells(conn, int(grid["grid_id"]) if grid else None)
        employees = _roster(conn, unit, first, last)
        production_calendar = _production_calendar(conn, first.year)
    calendar_year = int(grid["calendar_year"]) if grid and grid["calendar_year"] is not None else None
    included_holidays = sorted(
        row["date"] for row in production_calendar["holidays"]
        if row.get("included") == 1 and row.get("date", "").startswith(f"{first.year}-")
    ) if production_calendar else []
    return {"kind": kind, "month": month, "unit_id": unit, "unit_name": name,
            "revision": int(grid["revision"]) if grid else 0,
            "calendar_year": calendar_year,
            "available_calendar_year": first.year if production_calendar else None,
            "included_holidays": included_holidays,
            "calendar_message": None if production_calendar else
                f"Производственный календарь за {first.year} год не создан. Создайте его в кабинете системного администратора.",
            "days": [first.replace(day=day).isoformat() for day in range(1, last.day + 1)],
            "employees": employees, "cells": list(cells.values())}


def save_manual_cell(user: dict[str, Any], *, kind: str, month: str, employee_id: int,
                     work_date: date, shift_code: str | None, hours: Decimal | None,
                     night_hours: Decimal | None, absence_code: str | None,
                     shift_start_at: datetime | None, shift_end_at: datetime | None,
                     expected_revision: int) -> dict[str, Any]:
    if kind not in {"schedule", "timesheet"}:
        raise HTTPException(422, "Некорректный вид сетки.")
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне выбранного месяца.")
    shift = (shift_code or "").strip() or None
    absence = (absence_code or "").strip().upper() or None
    allowed_absence = {"О", "ОТ", "Б", "А", "К", "ДО", "Н", "ПР"}
    if shift_start_at is not None or shift_end_at is not None:
        if kind != "schedule" or shift_start_at is None or shift_end_at is None \
                or shift_start_at.tzinfo is not None or shift_end_at.tzinfo is not None \
                or shift_start_at.date() != work_date or not shift_start_at < shift_end_at \
                or shift_end_at - shift_start_at > timedelta(hours=24) \
                or shift is not None or absence is not None:
            raise HTTPException(422, "Укажите начало и конец плановой смены без перерыва, не более 24 часов.")
        calculated_hours, calculated_night = full_shift_totals(shift_start_at, shift_end_at)
        if hours is not None and hours != calculated_hours:
            raise HTTPException(422, "Общие часы не совпадают со временем смены.")
        if night_hours is not None and night_hours != calculated_night:
            raise HTTPException(422, "Ночные часы не совпадают со временем смены.")
        hours, night_hours = calculated_hours, calculated_night
    if (shift and len(shift) > 12) or (hours is not None and not (0 <= hours <= 24)) \
            or (night_hours is not None and (hours is None or not (0 <= night_hours <= hours))) \
            or (absence and absence not in allowed_absence) \
            or sum(value is not None for value in (shift, hours, absence)) > 1:
        raise HTTPException(422, "Укажите часы, код смены или код отсутствия в одной ячейке.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user)
        if employee_id not in {row["employee_id"] for row in _roster(conn, unit, first, last)}:
            raise HTTPException(403, "Сотрудник не относится к доступному отделению за этот месяц.")
        grid = _ensure_grid(conn, unit, first, kind, actor)
        if kind == "timesheet":
            _assert_timesheet_editable(conn, int(grid["grid_id"]))
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "Сетка изменилась. Обновите страницу.")
        grid_id = int(grid["grid_id"])
        params = {"grid_id": grid_id, "employee_id": employee_id, "work_date": work_date,
                  "shift_code": shift, "hours": hours, "night_hours": night_hours,
                  "absence_code": absence, "shift_start_at": shift_start_at,
                  "shift_end_at": shift_end_at, "actor": actor}
        if shift is None and hours is None and absence is None:
            conn.execute(text("""
                DELETE FROM public.cabinet_grid_cells
                WHERE grid_id=:grid_id AND employee_id=:employee_id AND work_date=:work_date
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO public.cabinet_grid_cells
                  (grid_id,employee_id,work_date,shift_code,hours,night_hours,absence_code,
                   shift_start_at,shift_end_at,entry_source,updated_by)
                VALUES (:grid_id,:employee_id,:work_date,:shift_code,:hours,:night_hours,:absence_code,
                        :shift_start_at,:shift_end_at,'MANUAL',:actor)
                ON CONFLICT (grid_id,employee_id,work_date) DO UPDATE SET
                  shift_code=EXCLUDED.shift_code,hours=EXCLUDED.hours,
                  night_hours=EXCLUDED.night_hours,absence_code=EXCLUDED.absence_code,
                  shift_start_at=EXCLUDED.shift_start_at,shift_end_at=EXCLUDED.shift_end_at,
                  entry_source='MANUAL',
                  source_event_id=NULL,updated_by=EXCLUDED.updated_by,updated_at=now()
            """), params)
        conn.execute(text("""
            UPDATE public.cabinet_month_grids SET revision=revision+1,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid_id
        """), {"grid_id": grid_id, "actor": actor})
        revision = expected_revision + 1
    return {"revision": revision}


def _selected_events(conn, unit: int, first: date, last: date, event_ids: list[int]):
    if not event_ids or len(event_ids) > 50 or len(set(event_ids)) != len(event_ids):
        raise HTTPException(422, "Выберите от 1 до 50 разных событий.")
    rows = conn.execute(text("""
        SELECT ev.event_id,ev.employee_id,e.full_name AS employee_name,ev.event_type,
          ev.effective_date,poi.item_type_code,
          COALESCE(poi.period_start,NULLIF(ev.metadata->>'leave_start','')::date,
                   NULLIF(ev.metadata->>'period_start','')::date) AS period_start,
          COALESCE(poi.period_end,NULLIF(ev.metadata->>'leave_end','')::date,
                   NULLIF(ev.metadata->>'period_end','')::date) AS period_end
        FROM public.employee_events ev
        JOIN public.employees e ON e.employee_id=ev.employee_id
        LEFT JOIN public.personnel_orders po ON po.order_id=ev.order_id
        LEFT JOIN public.personnel_order_items poi ON poi.item_id=ev.order_item_id
        WHERE ev.event_id=ANY(CAST(:ids AS bigint[]))
          AND ev.lifecycle_status='APPROVED'
          AND (po.order_id IS NULL OR po.status IN ('SIGNED','REGISTERED'))
          AND (poi.item_id IS NULL OR poi.item_status='ACTIVE')
          AND (ev.from_org_unit_id=:unit_id OR ev.to_org_unit_id=:unit_id)
          AND (
            (COALESCE(poi.period_start,NULLIF(ev.metadata->>'leave_start','')::date,
                      NULLIF(ev.metadata->>'period_start','')::date) IS NOT NULL
             AND COALESCE(poi.period_start,NULLIF(ev.metadata->>'leave_start','')::date,
                          NULLIF(ev.metadata->>'period_start','')::date)<=:month_end
             AND COALESCE(poi.period_end,NULLIF(ev.metadata->>'leave_end','')::date,
                          NULLIF(ev.metadata->>'period_end','')::date,'infinity'::date)>=:month_start)
            OR (COALESCE(poi.period_start,NULLIF(ev.metadata->>'leave_start','')::date,
                         NULLIF(ev.metadata->>'period_start','')::date) IS NULL
                AND ev.effective_date BETWEEN :month_start AND :month_end)
          )
        ORDER BY e.full_name,ev.event_id
    """), {"ids": event_ids, "unit_id": unit, "month_start": first, "month_end": last}).mappings().all()
    if {int(row["event_id"]) for row in rows} != set(event_ids):
        raise HTTPException(403, "Одно из событий недоступно в выбранном табеле.")
    return rows


def _preview_tx(conn, unit: int, first: date, last: date, event_ids: list[int], grid):
    grid_id = int(grid["grid_id"]) if grid else None
    cells = _cells(conn, grid_id)
    applied = set()
    if grid_id is not None:
        applied = set(conn.execute(text("""
            SELECT event_id FROM public.cabinet_grid_applied_events WHERE grid_id=:grid_id
        """), {"grid_id": grid_id}).scalars().all())
    events = []
    for row in _selected_events(conn, unit, first, last, event_ids):
        event_id, employee_id = int(row["event_id"]), int(row["employee_id"])
        kind = str(row["event_type"])
        changes = []
        note = "Событие учтено без автоматического изменения фактических часов."
        if kind == "ANNUAL_LEAVE" and row["period_start"] is not None:
            start = max(first, row["period_start"])
            end = min(last, row["period_end"] or last)
            day = start
            while day <= end:
                before = cells.get((employee_id, day))
                unchanged = bool(before and before["hours"] == 0 and before["absence_code"] == "ОТ")
                occupied = bool(before and (before["hours"] is not None or before["absence_code"] or before["shift_code"]))
                changes.append({"key": f"{event_id}:{employee_id}:{day.isoformat()}",
                                "employee_id": employee_id, "date": day.isoformat(),
                                "before": before, "after": {"hours": 0, "absence_code": "ОТ"},
                                "conflict": occupied and not unchanged,
                                "unchanged": unchanged})
                day += timedelta(days=1)
            note = "Трудовой отпуск: проставить ОТ и 0 часов только за дни выбранного месяца."
        elif kind in {"RATE_CHANGE", "TRANSFER"}:
            note = "Изменение ставки или перевод не определяет фактически отработанные часы."
        events.append({"event_id": event_id, "employee_id": employee_id,
                       "employee_name": row["employee_name"], "event_type": kind,
                       "event_label": get_event_label(kind),
                       "effective_date": row["effective_date"].isoformat(),
                       "period_start": row["period_start"].isoformat() if row["period_start"] else None,
                       "period_end": row["period_end"].isoformat() if row["period_end"] else None,
                       "already_applied": event_id in applied, "note": note, "changes": changes})
    return events


def preview_timesheet_events(user: dict[str, Any], *, month: str, event_ids: list[int]) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user)
        grid = _grid_row(conn, unit, first, "timesheet")
        events = _preview_tx(conn, unit, first, last, event_ids, grid)
    return {"month": month, "unit_id": unit, "unit_name": name,
            "revision": int(grid["revision"]) if grid else 0, "events": events}


def apply_timesheet_events(user: dict[str, Any], *, month: str, event_ids: list[int],
                           expected_revision: int, choices: dict[str, str]) -> dict[str, Any]:
    first, last = _month(month)
    if any(value not in {"keep", "replace"} for value in choices.values()):
        raise HTTPException(422, "Для конфликта выберите сохранить или заменить.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user)
        grid = _ensure_grid(conn, unit, first, "timesheet", actor)
        _assert_timesheet_editable(conn, int(grid["grid_id"]))
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "Табель изменился. Откройте предварительный просмотр заново.")
        events = _preview_tx(conn, unit, first, last, event_ids, grid)
        grid_id = int(grid["grid_id"])
        written = kept = 0
        applied_ids, prior_ids = [], []
        for event in events:
            if event["already_applied"]:
                prior_ids.append(event["event_id"])
                continue
            for change in event["changes"]:
                if change["unchanged"]:
                    continue
                decision = choices.get(change["key"])
                if change["conflict"] and decision not in {"keep", "replace"}:
                    raise HTTPException(422, "Укажите решение для каждой заполненной ячейки.")
                if decision == "keep":
                    kept += 1
                    continue
                conn.execute(text("""
                    INSERT INTO public.cabinet_grid_cells
                      (grid_id,employee_id,work_date,hours,absence_code,entry_source,source_event_id,updated_by)
                    VALUES (:grid_id,:employee_id,:work_date,0,'ОТ','HR_EVENT',:event_id,:actor)
                    ON CONFLICT (grid_id,employee_id,work_date) DO UPDATE SET
                      shift_code=NULL,hours=0,night_hours=NULL,absence_code='ОТ',
                      shift_start_at=NULL,shift_end_at=NULL,entry_source='HR_EVENT',
                      source_event_id=EXCLUDED.source_event_id,
                      updated_by=EXCLUDED.updated_by,updated_at=now()
                """), {"grid_id": grid_id, "employee_id": change["employee_id"],
                        "work_date": date.fromisoformat(change["date"]),
                        "event_id": event["event_id"], "actor": actor})
                written += 1
            conn.execute(text("""
                INSERT INTO public.cabinet_grid_applied_events(grid_id,event_id,choices,applied_by)
                VALUES (:grid_id,:event_id,CAST(:choices AS jsonb),:actor)
            """), {"grid_id": grid_id, "event_id": event["event_id"],
                    "choices": __import__("json").dumps({key: value for key, value in choices.items()
                                                      if key.startswith(str(event["event_id"]) + ":")}),
                    "actor": actor})
            applied_ids.append(event["event_id"])
        revision = expected_revision
        if applied_ids:
            conn.execute(text("""
                UPDATE public.cabinet_month_grids SET revision=revision+1,updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid_id
            """), {"grid_id": grid_id, "actor": actor})
            revision += 1
    return {"revision": revision, "applied_event_ids": applied_ids,
            "already_applied_event_ids": prior_ids, "written_cells": written,
            "kept_cells": kept}


def _schedule_preview_tx(conn, unit: int, first: date, previous_grid, schedule_grid, timesheet_grid):
    previous_cells = _cells(conn, int(previous_grid["grid_id"]) if previous_grid else None)
    schedule_cells = _cells(conn, int(schedule_grid["grid_id"]) if schedule_grid else None)
    timesheet_cells = _cells(conn, int(timesheet_grid["grid_id"]) if timesheet_grid else None)
    _, last = _month(first.strftime("%Y-%m"))
    names = {row["employee_id"]: row["employee_name"] for row in
             _roster(conn, unit, first, last)}
    planned_by_day = {}
    for source in (previous_cells, schedule_cells):
        for (employee_id, work_date), planned in source.items():
            if employee_id not in names:
                continue
            start_at, end_at = planned["shift_start_at"], planned["shift_end_at"]
            if start_at and end_at:
                fragment = month_fragment(datetime.fromisoformat(start_at), datetime.fromisoformat(end_at), first)
                if fragment is None:
                    continue
                target_date, hours, night = fragment
                after = {"shift_code": None, "hours": float(hours),
                         "night_hours": float(night), "absence_code": None}
                source_times = f"{start_at}–{end_at}"
            elif first <= work_date <= last:
                target_date = work_date
                after = {field: planned[field] for field in
                         ("shift_code", "hours", "night_hours", "absence_code")}
                source_times = None
            else:
                continue
            key = (employee_id, target_date)
            if key in planned_by_day:
                existing = planned_by_day[key]
                prior = existing["after"]
                if any(part["shift_code"] or part["absence_code"] for part in (prior, after)):
                    raise HTTPException(422, "На одну дату попали несовместимые плановые смены.")
                total = round(float(prior["hours"] or 0) + float(after["hours"] or 0), 2)
                nights = round(float(prior["night_hours"] or 0) + float(after["night_hours"] or 0), 2)
                if total > 24 or nights > total:
                    raise HTTPException(422, "Сумма плановых смен за дату превышает 24 часа.")
                prior["hours"], prior["night_hours"] = total, nights
                existing["source_times"] = "; ".join(filter(None, (existing["source_times"], source_times))) or None
            else:
                planned_by_day[key] = {"after": after, "source_times": source_times}
    changes = []
    for (employee_id, work_date), planned in sorted(planned_by_day.items(), key=lambda entry: (entry[0][0], entry[0][1])):
        before = timesheet_cells.get((employee_id, work_date))
        after = planned["after"]
        unchanged = bool(before and all(before[field] == after[field] for field in after))
        occupied = bool(before and any(before[field] is not None for field in after))
        changes.append({"key": f"{employee_id}:{work_date.isoformat()}",
                        "employee_id": employee_id, "employee_name": names[employee_id],
                        "date": work_date.isoformat(), "before": before, "after": after,
                        "source_times": planned["source_times"],
                        "conflict": occupied and not unchanged, "unchanged": unchanged})
    return changes


def preview_schedule_transfer(user: dict[str, Any], *, month: str) -> dict[str, Any]:
    first, _ = _month(month)
    previous = (first - timedelta(days=1)).replace(day=1)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user)
        previous_grid = _grid_row(conn, unit, previous, "schedule")
        schedule_grid = _grid_row(conn, unit, first, "schedule")
        timesheet_grid = _grid_row(conn, unit, first, "timesheet")
        changes = _schedule_preview_tx(conn, unit, first, previous_grid, schedule_grid, timesheet_grid)
    return {"month": month, "unit_id": unit, "unit_name": name,
            "schedule_revision": int(schedule_grid["revision"]) if schedule_grid else 0,
            "previous_schedule_revision": int(previous_grid["revision"]) if previous_grid else 0,
            "timesheet_revision": int(timesheet_grid["revision"]) if timesheet_grid else 0,
            "changes": changes}


def apply_schedule_transfer(user: dict[str, Any], *, month: str, selected_keys: list[str],
                            schedule_revision: int, previous_schedule_revision: int,
                            timesheet_revision: int,
                            choices: dict[str, str]) -> dict[str, Any]:
    first, _ = _month(month)
    previous = (first - timedelta(days=1)).replace(day=1)
    if len(selected_keys) > 1000 or len(set(selected_keys)) != len(selected_keys):
        raise HTTPException(422, "Некорректный список смен для переноса.")
    if any(value not in {"keep", "replace"} for value in choices.values()):
        raise HTTPException(422, "Некорректное решение для заполненной ячейки.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user)
        previous_grid = _grid_row(conn, unit, previous, "schedule", lock=True)
        schedule_grid = _grid_row(conn, unit, first, "schedule", lock=True)
        timesheet_grid = _ensure_grid(conn, unit, first, "timesheet", actor)
        _assert_timesheet_editable(conn, int(timesheet_grid["grid_id"]))
        if (int(schedule_grid["revision"]) if schedule_grid else 0) != schedule_revision \
                or (int(previous_grid["revision"]) if previous_grid else 0) != previous_schedule_revision \
                or int(timesheet_grid["revision"]) != timesheet_revision:
            raise HTTPException(409, "График или табель изменился. Откройте предварительный просмотр заново.")
        changes = _schedule_preview_tx(conn, unit, first, previous_grid, schedule_grid, timesheet_grid)
        by_key = {row["key"]: row for row in changes}
        if not set(selected_keys).issubset(by_key):
            raise HTTPException(422, "Выбрана смена вне текущего графика.")
        written = kept = unchanged = 0
        for key in selected_keys:
            row = by_key[key]
            if row["unchanged"]:
                unchanged += 1
                continue
            if row["conflict"] and key not in choices:
                raise HTTPException(422, "Для каждой занятой ячейки выберите: сохранить введённое вручную или заменить сменой из графика.")
            if row["conflict"] and choices[key] == "keep":
                kept += 1
                continue
            after = row["after"]
            conn.execute(text("""
                INSERT INTO public.cabinet_grid_cells
                  (grid_id,employee_id,work_date,shift_code,hours,night_hours,absence_code,entry_source,updated_by)
                VALUES (:grid_id,:employee_id,:work_date,:shift_code,:hours,:night_hours,:absence_code,'MANUAL',:actor)
                ON CONFLICT (grid_id,employee_id,work_date) DO UPDATE SET
                  shift_code=EXCLUDED.shift_code,hours=EXCLUDED.hours,night_hours=EXCLUDED.night_hours,
                  absence_code=EXCLUDED.absence_code,entry_source='MANUAL',
                  source_event_id=NULL,shift_start_at=NULL,shift_end_at=NULL,
                  updated_by=EXCLUDED.updated_by,updated_at=now()
            """), {"grid_id": int(timesheet_grid["grid_id"]),
                    "employee_id": row["employee_id"], "work_date": date.fromisoformat(row["date"]),
                    "shift_code": after["shift_code"], "hours": after["hours"],
                    "night_hours": after["night_hours"],
                    "absence_code": after["absence_code"], "actor": actor})
            written += 1
        revision = timesheet_revision
        if written:
            conn.execute(text("""
                UPDATE public.cabinet_month_grids SET revision=revision+1,updated_at=now(),updated_by=:actor
                WHERE grid_id=:grid_id
            """), {"grid_id": int(timesheet_grid["grid_id"]), "actor": actor})
            revision += 1
    return {"revision": revision, "written_cells": written,
            "kept_cells": kept, "unchanged_cells": unchanged}
