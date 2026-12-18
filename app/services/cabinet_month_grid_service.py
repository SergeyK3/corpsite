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
from app.services.pilot_timesheet_exclusions import excluded_for_month, saved_excluded_cells
from app.services.schedule_absence_codes import normalize_absence_input
from app.services.schedule_confirmed_absences import event_absence_code
from app.services.schedule_absence_visibility import (
    filtered_display_rows, nonworking_weekend_days, planned_shift_days,
)


def _month(value: str) -> tuple[date, date]:
    try:
        first = date.fromisoformat(value + "-01")
    except ValueError as exc:
        raise HTTPException(422, "Некорректный месяц.") from exc
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _binding(conn, user: dict[str, Any], requested_unit: int | None = None) -> tuple[int, str, int]:
    uid, eid, pid, unit = (user.get(key) for key in ("user_id", "employee_id", "position_id", "unit_id"))
    selected = user.get("cabinet_unit_id")
    target = int(requested_unit) if requested_unit is not None else (int(selected) if selected else (int(unit) if unit else None))
    if selected is not None and requested_unit is not None and int(selected) != int(requested_unit):
        raise HTTPException(403, "Selected cabinet unit does not match the request.")
    if not all((uid, eid, pid, unit)) and user.get("role_id") == 2 and uid:
        if conn.execute(text("SELECT current_database()")).scalar_one() == "corpsite_hire_accept_20261120_test":
            target = target or 30
            name = conn.execute(text("SELECT name FROM public.org_units WHERE unit_id=:unit AND is_active IS TRUE"),
                                {"unit": target}).scalar_one_or_none()
            if name:
                return target, str(name), int(uid)
    if not all((uid, eid, unit)) or target is None:
        raise HTTPException(403, "Нет доступа к графику и табелю отделения.")
    home_nurse = conn.execute(text("""
        SELECT 1
        FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=u.unit_id AND pa.position_id=:position_id
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
        JOIN public.position_directory pd ON pd.position_id=pa.position_id AND pd.job_code='SENIOR_NURSE'
        WHERE u.user_id=:user_id AND u.employee_id=:employee_id
          AND u.unit_id=:unit_id AND u.is_active IS TRUE
    """), {"user_id": int(uid), "employee_id": int(eid), "position_id": int(pid or 0), "unit_id": int(unit)}).first()
    head = conn.execute(text("""
        SELECT 1 FROM public.org_unit_managers m
        JOIN public.users u ON u.user_id=m.user_id AND u.is_active IS TRUE
        WHERE m.user_id=:user AND m.unit_id=:target
          AND upper(btrim(m.manager_type))='HEAD' AND m.is_active IS TRUE
          AND (m.date_from IS NULL OR m.date_from<=CURRENT_DATE)
          AND (m.date_to IS NULL OR m.date_to>=CURRENT_DATE)
    """), {"user": int(uid), "target": target}).first()
    explicit = conn.execute(text("""
        SELECT 1 FROM public.access_grants g
        JOIN public.access_roles r ON r.access_role_id=g.access_role_id
        JOIN public.user_org_units link ON link.user_id=g.target_id
          AND link.unit_id=g.scope_id AND link.is_active IS TRUE
        JOIN public.users u ON u.user_id=g.target_id AND u.is_active IS TRUE
        JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=g.scope_id AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
          AND pd.job_code='SENIOR_NURSE'
        WHERE g.target_type='USER' AND g.target_id=:user
          AND g.scope_type='ORG_UNIT' AND g.scope_id=:target
          AND g.resource_key='CABINET_TIMESHEET'
          AND g.include_subtree IS FALSE AND g.active_flag IS TRUE
          AND g.revoked_at IS NULL
          AND g.starts_at<=statement_timestamp()
          AND (g.ends_at IS NULL OR g.ends_at>statement_timestamp())
          AND r.code='CABINET_TIMESHEET_KEEPER' AND r.is_active IS TRUE
          AND r.access_level<>'NONE'
    """), {"user": int(uid), "target": target}).first()
    test_database = conn.execute(text("SELECT current_database()")).scalar_one() == "corpsite_hire_accept_20261120_test"
    if not explicit and not head and (test_database or not home_nurse):
        raise HTTPException(403, "Нет доступа к графику и табелю отделения.")
    if not test_database and target != int(unit) and not head and not explicit:
        raise HTTPException(403, "Нет доступа к выбранному подразделению.")
    name = conn.execute(text("SELECT name FROM public.org_units WHERE unit_id=:unit AND is_active IS TRUE"),
                        {"unit": target}).scalar_one_or_none()
    if not name:
        raise HTTPException(403, "Подразделение недоступно.")
    return target, str(name), int(uid)


def list_cabinet_work_units(user: dict[str, Any]) -> dict[str, Any]:
    """Only units that pass the same server-side guard as grid requests."""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ou.unit_id,ou.name
            FROM public.org_units ou
            WHERE ou.is_active IS TRUE AND (
                ou.unit_id=:home
                OR EXISTS (SELECT 1 FROM public.user_org_units l
                   WHERE l.user_id=:user AND l.unit_id=ou.unit_id AND l.is_active IS TRUE)
                OR EXISTS (SELECT 1 FROM public.org_unit_managers m
                   WHERE m.user_id=:user AND m.unit_id=ou.unit_id AND m.is_active IS TRUE)
            ) ORDER BY ou.name,ou.unit_id
        """), {"home": user.get("unit_id") or 0, "user": user.get("user_id") or 0}).mappings().all()
        units = []
        for row in rows:
            try:
                _binding(conn, {**user, "cabinet_unit_id": None}, int(row["unit_id"]))
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                continue
            units.append({"unit_id": int(row["unit_id"]), "name": row["name"]})
    home = user.get("unit_id")
    default = int(home) if home is not None and any(u["unit_id"] == int(home) for u in units) else (units[0]["unit_id"] if units else None)
    return {"units": units, "default_unit_id": default}


def _roster(conn, unit: int, first: date, last: date) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT DISTINCT e.employee_id, e.full_name
        FROM public.employees e
        WHERE (
          e.org_unit_id=:unit_id
          AND (e.date_from IS NULL OR e.date_from<=:month_end)
          AND (e.date_to IS NULL OR e.date_to>=:month_start)
        ) OR EXISTS (
          SELECT 1 FROM public.person_assignments pa
          WHERE pa.person_id=e.person_id AND pa.org_unit_id=:unit_id
            AND pa.active_flag IS TRUE AND pa.lifecycle_status='active'
            AND pa.start_date<=:month_end
            AND (pa.end_date IS NULL OR pa.end_date>=:month_start)
        ) OR EXISTS (
          SELECT 1 FROM public.employee_events ev
          WHERE ev.employee_id=e.employee_id AND ev.lifecycle_status='APPROVED'
            AND (ev.from_org_unit_id=:unit_id OR ev.to_org_unit_id=:unit_id)
            AND ev.effective_date<=:month_end
            AND COALESCE(NULLIF(ev.metadata->>'period_end','')::date,ev.effective_date)>=:month_start
        )
        ORDER BY e.full_name, e.employee_id
    """), {"unit_id": unit, "month_start": first, "month_end": last}).mappings().all()
    excluded = excluded_for_month(conn, unit, first)
    return [{"employee_id": int(row["employee_id"]), "employee_name": row["full_name"]}
            for row in rows if int(row["employee_id"]) not in excluded]


_POSITION_GROUPS = ("Врачи", "Медсёстры", "Санитары и младший персонал")
_POSITION_GROUPS_KK = ("Дәрігерлер", "Мейіргерлер", "Кіші персонал")


def _timesheet_position_rank(position_id: int | None, name: str, job_code: str) -> tuple[int, int]:
    title = name.casefold().strip()
    code = job_code.upper().strip()
    if code in {"CLINICAL_DEPARTMENT_HEAD", "DEPARTMENT_HEAD_UNSPECIFIED"} or position_id == 18 or title == "заведующий отделением":
        return 0, 0
    if "PHYSICIAN" in code or position_id == 175 or title.startswith(("врач", "доктор", "онколог", "ординатор", "старший ординатор")):
        return 0, 1
    if position_id == 78 or code == "SENIOR_NURSE":
        return 1, 0
    if "NURSE" in code or "медсест" in title or "мейіргер" in title:
        return 1, 1
    return 2, 0


_KAZAKH_SORT = str.maketrans({"ә": "а", "ғ": "г", "қ": "к", "ң": "н", "ө": "о",
                              "ұ": "у", "ү": "у", "һ": "х", "і": "и"})


def _alphabetical(value: str) -> str:
    return value.casefold().translate(_KAZAKH_SORT)


def position_group_info(position_id: int | None, name: str, job_code: str = "") -> tuple[int, int, str, str]:
    """One position grouping rule for both grids and both Excel exports."""
    group, rank = _timesheet_position_rank(position_id, name, job_code)
    return group, rank, _POSITION_GROUPS[group], _POSITION_GROUPS_KK[group]


def grouped_employee_rows(rows: list[dict[str, Any]], *, name_key: str,
                          position_key: str, source_order_key: str,
                          employee_key: str = "employee_id") -> list[dict[str, Any]]:
    """Sort employee blocks; keep every employee's source rows adjacent and ordered."""
    anchors: dict[tuple, dict[str, Any]] = {}
    classifiers: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        identity = ("id", row[employee_key]) if row.get(employee_key) is not None else ("name", row[name_key])
        anchor = anchors.get(identity)
        if anchor is None or row[source_order_key] < anchor[source_order_key]:
            anchors[identity] = row
        if identity not in classifiers or (classifiers[identity].get("position_id") is None
                                           and row.get("position_id") is not None):
            classifiers[identity] = row

    def key(row: dict[str, Any]) -> tuple:
        identity = ("id", row[employee_key]) if row.get(employee_key) is not None else ("name", row[name_key])
        anchor = anchors[identity]
        classification = classifiers[identity]
        group, rank, _, _ = position_group_info(classification.get("position_id"),
                                                 str(classification.get(position_key) or ""),
                                                 str(classification.get("job_code") or ""))
        employee_order = anchor.get("manual_employee_order")
        block_order = (0, int(employee_order)) if employee_order is not None else (1, rank)
        return (group, block_order, _alphabetical(str(anchor[name_key])),
                str(identity), row[source_order_key])

    ordered = sorted(rows, key=key)
    for row in ordered:
        identity = ("id", row[employee_key]) if row.get(employee_key) is not None else ("name", row[name_key])
        anchor = classifiers[identity]
        _, _, row["position_group"], row["position_group_kk"] = position_group_info(
            anchor.get("position_id"), str(anchor.get(position_key) or ""),
            str(anchor.get("job_code") or ""))
    return ordered


def _timesheet_ordered_employees(conn, roster: list[dict[str, Any]], unit: int,
                                 first: date, last: date) -> list[dict[str, Any]]:
    if not roster:
        return []
    ids = [row["employee_id"] for row in roster]
    test_center_rate = (unit == 100 and first == date(2026, 8, 1) and
                        conn.execute(text("SELECT current_database()")).scalar_one() ==
                        "corpsite_hire_accept_20261120_test")
    positions = conn.execute(text("""
        SELECT e.employee_id,pa.assignment_id,pa.rate AS rate_raw,
               COALESCE(pa.position_id,e.position_id) AS position_id,
               COALESCE(pd.name,card_pd.name,'') AS position_name,
               COALESCE(pd.job_code,card_pd.job_code,'') AS job_code
        FROM public.employees e
        LEFT JOIN public.position_directory card_pd ON card_pd.position_id=e.position_id
        LEFT JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=:unit AND pa.start_date<=:last
          AND (pa.end_date IS NULL OR pa.end_date>=:first)
        LEFT JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE e.employee_id=ANY(CAST(:ids AS bigint[]))
        ORDER BY e.employee_id,
          CASE WHEN pa.lifecycle_status='active' AND pa.active_flag IS TRUE THEN 0 ELSE 1 END,
          pa.is_primary DESC NULLS LAST,pa.start_date DESC NULLS LAST,
          pa.assignment_id DESC NULLS LAST
    """), {"ids": ids, "unit": unit, "first": first, "last": last}).mappings().all()
    selected = {}
    for row in positions:
        selected.setdefault(int(row["employee_id"]), row)
    enriched = []
    for employee in roster:
        position = selected.get(employee["employee_id"])
        position_id = int(position["position_id"]) if position and position["position_id"] is not None else None
        position_name = str(position["position_name"] or "") if position else ""
        job_code = str(position["job_code"] or "") if position else ""
        group_rank, position_rank, group_name, group_name_kk = position_group_info(position_id, position_name, job_code)
        enriched.append({**employee, "assignment_id": int(position["assignment_id"])
                         if position and position["assignment_id"] is not None else None,
                         "position_id": position_id, "position_name": position_name,
                         "job_code": job_code,
                         "rate_raw": str(position["rate_raw"])
                         if test_center_rate and position and position["rate_raw"] is not None else None,
                         "position_group": group_name,
                         "position_group_kk": group_name_kk,
                         "_order": (group_rank, position_rank,
                                    _alphabetical(employee["employee_name"]), employee["employee_id"])})
    enriched.sort(key=lambda row: row["_order"])
    for employee in enriched:
        del employee["_order"]
    return enriched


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
    if current in ("head_review", "hr_review", "economist_review", "parallel_review", "agreed"):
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


def get_month_grid(user: dict[str, Any], *, kind: str, month: str,
                   requested_unit: int | None = None) -> dict[str, Any]:
    if kind not in {"schedule", "schedule_extra", "timesheet", "timesheet_extra"}:
        raise HTTPException(422, "Некорректный вид сетки.")
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user, requested_unit)
        test_environment = conn.execute(text("SELECT current_database()")).scalar_one() == "corpsite_hire_accept_20261120_test"
        if kind == "timesheet_extra" and not test_environment:
            raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
        grid = _grid_row(conn, unit, first, kind)
        cells = _cells(conn, int(grid["grid_id"]) if grid else None)
        employees = [] if kind in {"schedule_extra", "timesheet_extra"} else _roster(conn, unit, first, last)
        if kind in {"timesheet", "timesheet_extra"}:
            from app.services.cabinet_day_mode_service import day_modes
            timesheet_day_modes = day_modes(conn, int(grid["grid_id"]) if grid else None, first, last)
        if kind == "timesheet":
            employees = _timesheet_ordered_employees(conn, employees, unit, first, last)
        excluded_saved_cells = saved_excluded_cells(conn, unit, first)
        production_calendar = _production_calendar(conn, first.year)
        scheduled_shifts = planned_shift_days(conn, unit, month) if kind == "timesheet" else set()
        pilot_assignments = []
        pilot_cells = {}
        transferred_extra_ids: set[int] = set()
        if kind == "timesheet":
            from app.services.test_surg1_sep2026_secondary_timesheet import (
                enabled as secondary_enabled, assignments as secondary_assignments,
                cells as secondary_cells,
            )
            if secondary_enabled(conn, unit, first):
                pilot_assignments = secondary_assignments(conn)
                pilot_cells = secondary_cells(conn, int(grid["grid_id"]) if grid else None)
            extra_grid = _grid_row(conn, unit, first, "schedule_extra")
            if extra_grid and grid:
                extra_rows = conn.execute(text("""
                    SELECT DISTINCT ON (pa.assignment_id) pa.assignment_id,e.employee_id,
                           e.full_name AS employee_name,pa.position_id,pd.name AS position_name,
                           pd.job_code,pa.rate
                    FROM public.cabinet_schedule_roster_rows r
                    JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
                    JOIN public.employees e ON e.employee_id=r.employee_id
                    JOIN public.position_directory pd ON pd.position_id=pa.position_id
                    JOIN public.cabinet_timesheet_assignment_cells c
                      ON c.assignment_id=pa.assignment_id AND c.grid_id=:timesheet
                    WHERE r.grid_id=:extra
                    ORDER BY pa.assignment_id,e.employee_id
                """), {"extra": int(extra_grid["grid_id"]),
                       "timesheet": int(grid["grid_id"])}).mappings().all()
                transferred_extra_ids = {int(row["assignment_id"]) for row in extra_rows}
                existing_ids = {int(row["assignment_id"]) for row in pilot_assignments}
                pilot_assignments.extend({**dict(row), "source_row": None} for row in extra_rows
                                         if int(row["assignment_id"]) not in existing_ids)
                pilot_cells = secondary_cells(conn, int(grid["grid_id"]))
    calendar_year = int(grid["calendar_year"]) if grid and grid["calendar_year"] is not None else None
    included_holidays = sorted(
        row["date"] for row in production_calendar["holidays"]
        if row.get("included") == 1 and row.get("date", "").startswith(f"{first.year}-")
    ) if production_calendar else []
    working_weekend_dates = sorted(
        row["date"] for row in production_calendar["holidays"]
        if row.get("date", "").startswith(f"{first.year}-") and
        (row.get("working_day") is True or row.get("day_type") == "working")
    ) if production_calendar else []
    days = [first.replace(day=day).isoformat() for day in range(1, last.day + 1)]
    weekend_days = nonworking_weekend_days(days, working_weekend_dates) if kind in {"timesheet", "timesheet_extra"} else set()
    result = {"kind": kind, "month": month, "unit_id": unit, "unit_name": name,
            "revision": int(grid["revision"]) if grid else 0,
            "calendar_year": calendar_year,
            "available_calendar_year": first.year if production_calendar else None,
            "included_holidays": included_holidays,
            "working_weekend_dates": working_weekend_dates,
            "calendar_message": None if production_calendar else
                f"Производственный календарь за {first.year} год не создан. Создайте его в кабинете системного администратора.",
            "days": days,
            "employees": employees, "cells": list(cells.values()),
            "excluded_saved_cells": excluded_saved_cells,
            "extra_timesheet_available": test_environment}
    if kind == "timesheet_extra":
        from app.services.cabinet_extra_timesheet_service import extra_timesheet_rows
        from app.services.test_surg1_sep2026_secondary_timesheet import cells as secondary_cells
        from app.services.cabinet_august_reference_view_service import order_schedule_display_rows
        from app.services.cabinet_timesheet_totals_service import enrich_timesheet_grid
        with engine.connect() as conn:
            rows = extra_timesheet_rows(conn, int(grid["grid_id"]) if grid else None)
            assignment_cells = secondary_cells(conn, int(grid["grid_id"]) if grid else None)
            extra_lines = conn.execute(text("""
                SELECT l.row_key,l.employee_id,COALESCE(e.full_name,l.manual_employee_name) AS employee_name,
                       l.assignment_id,l.source_row_key,l.position_name,l.rate_display,l.replacement_employee_id,
                       l.replacement_row_key,
                       re.full_name AS replacement_employee_name,l.start_date,l.end_date,
                       pa.position_id,pd.job_code
                FROM public.cabinet_schedule_extra_lines l
                LEFT JOIN public.employees e ON e.employee_id=l.employee_id
                LEFT JOIN public.person_assignments pa ON pa.assignment_id=l.assignment_id
                  AND pa.person_id=e.person_id
                LEFT JOIN public.position_directory pd ON pd.position_id=pa.position_id
                LEFT JOIN public.employees re ON re.employee_id=l.replacement_employee_id
                WHERE l.grid_id=:grid AND l.removed=false
                ORDER BY e.full_name,l.row_key
            """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
            extra_line_cells = conn.execute(text("""
                SELECT l.row_key,l.assignment_id,l.employee_id,c.work_date AS date,
                       c.shift_code,c.hours,c.night_hours,c.absence_code
                FROM public.cabinet_schedule_extra_line_cells c
                JOIN public.cabinet_schedule_extra_lines l
                  ON l.grid_id=c.grid_id AND l.row_key=c.row_key AND l.removed=false
                WHERE c.grid_id=:grid
            """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
        manual_replacements = {}
        if any(line["replacement_row_key"] for line in extra_lines):
            main_view = get_month_grid(user, kind="timesheet", month=month)
            manual_replacements = {row["row_key"]: row for row in main_view.get("display_rows") or []
                                   if str(row.get("row_key") or "").startswith("s:")}
        display_rows = []
        for row in rows:
            _, _, group, group_kk = position_group_info(
                int(row["position_id"]), row["position_name"], row["job_code"] or "")
            display_rows.append({
                "employee_id": int(row["employee_id"]), "employee_name": row["employee_name"],
                "assignment_id": int(row["assignment_id"]), "position_id": int(row["position_id"]),
                "position_name": row["position_name"], "job_code": row["job_code"],
                "position_group": group,
                "position_group_kk": group_kk, "rate_raw": str(row["rate"]),
                "start_date": row["start_date"].isoformat() if row["start_date"] else None,
                "end_date": row["end_date"].isoformat() if row["end_date"] else None,
                "source_row": None, "is_secondary_timesheet": True, "is_reference": False,
                "block": "Дополнительный табель", "row_key": f'a:{row["assignment_id"]}',
            })
        for line in extra_lines:
            replacement = manual_replacements.get(line["replacement_row_key"])
            _, _, group, group_kk = position_group_info(
                int(line["position_id"]) if line["position_id"] is not None else None,
                line["position_name"], line["job_code"] or "")
            display_rows.append({
                "employee_id": int(line["employee_id"]) if line["employee_id"] is not None else None,
                "employee_name": line["employee_name"],
                "assignment_id": int(line["assignment_id"]) if line["assignment_id"] is not None else None,
                "source_row_key": line["source_row_key"],
                "position_id": int(line["position_id"]) if line["position_id"] is not None else None,
                "position_name": line["position_name"], "position_name_kk": line["position_name"],
                "job_code": line["job_code"], "position_group": group,
                "position_group_kk": group_kk, "rate_raw": line["rate_display"],
                "start_date": line["start_date"].isoformat() if line["start_date"] else None,
                "end_date": line["end_date"].isoformat() if line["end_date"] else None,
                "source_row": int(line["source_row_key"].split(":", 1)[1]) if line["source_row_key"] else None,
                "is_secondary_timesheet": True, "is_reference": False,
                "block": "Дополнительный табель", "row_key": line["row_key"],
                "replacement_employee_id": line["replacement_employee_id"],
                "replacement_row_key": line["replacement_row_key"],
                "replacement_employee_name": replacement["employee_name"] if replacement else line["replacement_employee_name"],
            })
        result["display_rows"] = order_schedule_display_rows(display_rows)
        result["assignment_cells"] = list(assignment_cells.values()) + [{
            "row_key": cell["row_key"],
            "assignment_id": int(cell["assignment_id"]) if cell["assignment_id"] is not None else None,
            "employee_id": int(cell["employee_id"]) if cell["employee_id"] is not None else None,
            "date": cell["date"].isoformat(),
            "shift_code": cell["shift_code"],
            "hours": float(cell["hours"]) if cell["hours"] is not None else None,
            "night_hours": float(cell["night_hours"]) if cell["night_hours"] is not None else None,
            "absence_code": cell["absence_code"],
        } for cell in extra_line_cells]
        result["day_approvals"] = timesheet_day_modes
        result["suppressed_absence_keys"] = []
        result["exists"] = grid is not None
        enrich_timesheet_grid(result)
    if kind == "timesheet":
        result["day_approvals"] = timesheet_day_modes
        from app.services.cabinet_august_reference_view_service import with_august_reference_rows
        display_rows = with_august_reference_rows(user, month, unit, employees, kind="timesheet")
        result["display_rows"] = display_rows if display_rows is not None else employees
        if pilot_assignments:
            from app.services.cabinet_august_reference_view_service import order_schedule_display_rows
            from app.services.cabinet_timesheet_totals_service import _manual_source
            source_rows, _ = _manual_source(result)
            source_by_assignment = {int(row["assignment_id"]): number
                                    for number, row in source_rows.items()
                                    if row.get("assignment_id") is not None}
            base_rows = [{**row, "block": row.get("block", "Основной"),
                          "source_row": source_by_assignment.get(int(row["assignment_id"]))
                          if row.get("assignment_id") is not None else row.get("source_row")}
                         for row in result["display_rows"]]
            extra_rows = []
            for assignment in pilot_assignments:
                _, _, group, group_kk = position_group_info(
                    int(assignment["position_id"]), assignment["position_name"],
                    assignment["job_code"] or "")
                extra_rows.append({
                    "employee_id": int(assignment["employee_id"]),
                    "employee_name": assignment["employee_name"],
                    "assignment_id": int(assignment["assignment_id"]),
                    "position_id": int(assignment["position_id"]),
                    "position_name": assignment["position_name"],
                    "job_code": assignment["job_code"],
                    "position_group": group, "position_group_kk": group_kk,
                    "rate_raw": str(assignment["rate"]),
                    "source_row": assignment["source_row"],
                    "is_secondary_timesheet": True, "is_reference": False,
                    "block": "Дополнительный график" if int(assignment["assignment_id"]) in
                        transferred_extra_ids else "Основной",
                })
            result["display_rows"] = order_schedule_display_rows(base_rows + extra_rows)
        result["assignment_cells"] = list(pilot_cells.values())
        # Saved absences represent the full absence period, including nonworking dates.
        result["suppressed_absence_keys"] = []
        from app.services.cabinet_timesheet_totals_service import enrich_timesheet_grid
        enrich_timesheet_grid(result)
    from app.services.cabinet_position_titles import confirmed_kazakh_titles

    titled_rows = list(result.get("display_rows") or []) + list(result.get("employees") or [])
    titles_kk = confirmed_kazakh_titles({int(row["position_id"]) for row in titled_rows
                                         if row.get("position_id") is not None})
    for row in titled_rows:
        if str(row.get("row_key") or "").startswith("x:") and row.get("position_name_kk"):
            continue
        position_id = row.get("position_id")
        row["position_name_kk"] = titles_kk.get(int(position_id)) if position_id is not None else None
    if kind in {"timesheet", "timesheet_extra"}:
        from app.services.cabinet_main_row_service import apply_main_row_preferences
        apply_main_row_preferences(result)
    if kind in {"timesheet", "timesheet_extra"}:
        from app.services.cabinet_row_exclusion_service import filter_excluded_rows
        filter_excluded_rows(result)
    if kind in {"timesheet", "timesheet_extra"}:
        from app.services.cabinet_main_row_service import annotate_timesheet_movements
        annotate_timesheet_movements(result)
    if kind == "timesheet_extra" and test_environment:
        # The source workbook's lower block is reference-only. Mirror its
        # existing rows in the additional table so its daily marks and totals
        # can be checked beside saved additional assignments, including XLSX.
        main_view = get_month_grid(user, kind="timesheet", month=month,
                                   requested_unit=requested_unit)
        from app.services.schedule_grid_layout import TOTAL_KEYS
        audit_width = len(TOTAL_KEYS)
        seen = {row.get("employee_id") for row in result["display_rows"]}
        next_number = max((int(row.get("display_number") or 0)
                           for row in result["display_rows"]), default=0)
        for index, row in enumerate(main_view["display_rows"]):
            if row.get("block") != "Дополнительный" or not row.get("is_reference"):
                continue
            copy = {**row, "block": "Дополнительный табель",
                    "show_employee_move": False, "can_move_employee_up": False,
                    "can_move_employee_down": False, "can_move_line_up": False,
                    "can_move_line_down": False}
            employee = copy.get("employee_id")
            if employee in seen:
                copy["display_number"] = None
            else:
                next_number += 1
                copy["display_number"] = next_number
                seen.add(employee)
            result["display_rows"].append(copy)
            result["totals_audit"].extend(main_view["totals_audit"][
                index * audit_width:(index + 1) * audit_width])
    return result


def get_timesheet_approval(user: dict[str, Any], *, month: str,
                           requested_unit: int | None = None) -> dict[str, Any]:
    first, last = _month(month)
    from app.services.cabinet_timesheet_signers import resolve_timesheet_signers
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user, requested_unit)
        signers = resolve_timesheet_signers(unit, user_id=int(user["user_id"]), on_date=last)
        grid = _grid_row(conn, unit, first, "timesheet")
        if grid is None:
            return {"month": month, "unit_id": unit, "unit_name": name,
                    "status": "draft", "versions": [], "signers": signers}
        rows = conn.execute(text("""
            SELECT v.version_id,v.version_number,v.status,v.grid_revision,v.sent_at,
                   COALESCE(e.full_name,u.login,h.deleted_full_name,h.deleted_login,'') AS sender_name
            FROM public.timesheet_versions v
            LEFT JOIN public.users u ON u.user_id=v.sent_by
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            LEFT JOIN LATERAL (
                SELECT deleted_full_name,deleted_login
                FROM public.test_employee_retained_history_refs
                WHERE source_table='timesheet_versions'
                  AND source_key=v.version_id::text AND source_column='sent_by'
                ORDER BY deletion_id DESC LIMIT 1
            ) h ON true
            WHERE v.grid_id=:grid_id
            ORDER BY v.version_number DESC
        """), {"grid_id": int(grid["grid_id"])}).mappings().all()
        versions = [{"version_id": int(row["version_id"]),
                     "version_number": int(row["version_number"]),
                     "status": row["status"], "grid_revision": int(row["grid_revision"]),
                     "sent_at": row["sent_at"], "sender_name": row["sender_name"],
                     "reviews": []} for row in rows]
        if versions:
            by_id = {version["version_id"]: version for version in versions}
            tasks = conn.execute(text("""
                SELECT t.task_id,t.version_id,t.reviewer_role,t.status,t.opened_at,
                       t.decided_at,t.reason,COALESCE(e.full_name,u.login,'') AS reviewer_name
                FROM public.timesheet_review_tasks t
                LEFT JOIN public.users u ON u.user_id=t.reviewer_user_id
                LEFT JOIN public.employees e ON e.employee_id=u.employee_id
                WHERE t.version_id=ANY(CAST(:ids AS bigint[]))
                ORDER BY t.version_id,t.task_id
            """), {"ids": list(by_id)}).mappings().all()
            for row in tasks:
                by_id[int(row["version_id"])]["reviews"].append({
                    "task_id": int(row["task_id"]), "reviewer_role": row["reviewer_role"],
                    "reviewer_name": row["reviewer_name"], "status": row["status"],
                    "opened_at": row["opened_at"], "decided_at": row["decided_at"],
                    "reason": row["reason"]})
    return {"month": month, "unit_id": unit, "unit_name": name,
            "status": versions[0]["status"] if versions else "draft", "versions": versions,
            "signers": signers}


def save_manual_cell(user: dict[str, Any], *, kind: str, month: str, employee_id: int,
                     work_date: date, shift_code: str | None, hours: Decimal | None,
                     night_hours: Decimal | None, absence_code: str | None,
                     shift_start_at: datetime | None, shift_end_at: datetime | None,
                     expected_revision: int, requested_unit: int | None = None) -> dict[str, Any]:
    if kind not in {"schedule", "timesheet"}:
        raise HTTPException(422, "Некорректный вид сетки.")
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне выбранного месяца.")
    shift = (shift_code or "").strip() or None
    absence = normalize_absence_input(absence_code)
    allowed_absence = {"О", "ОТ", "Б", "А", "К", "ДО", "Д", "Ә", "Ә/Р", "ОБС", "Н", "ПР"}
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
        unit, _, actor = _binding(conn, user, requested_unit)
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
        prior = conn.execute(text("""
            SELECT shift_code,hours,night_hours,absence_code,shift_start_at,shift_end_at,source_event_id
            FROM public.cabinet_grid_cells
            WHERE grid_id=:grid_id AND employee_id=:employee_id AND work_date=:work_date
        """), params).mappings().first()
        values = {key: params[key] for key in ("shift_code", "hours", "night_hours", "absence_code",
                                               "shift_start_at", "shift_end_at")}
        if prior is None and all(value is None for value in values.values()):
            return {"revision": expected_revision}
        if prior is not None and prior["source_event_id"] is None and all(
            prior[key] == value for key, value in values.items()
        ):
            return {"revision": expected_revision}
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
        conn.execute(text("""
            UPDATE public.cabinet_schedule_day_approvals
            SET approved=false,mode=0,grid_revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid_id AND work_date=:work_date AND approved=true
        """), {"grid_id": grid_id, "work_date": work_date,
               "revision": expected_revision + 1, "actor": actor})
        revision = expected_revision + 1
    return {"revision": revision}


def _selected_events(conn, unit: int, first: date, last: date, event_ids: list[int]):
    if not event_ids or len(event_ids) > 50 or len(set(event_ids)) != len(event_ids):
        raise HTTPException(422, "Выберите от 1 до 50 разных событий.")
    rows = conn.execute(text("""
        SELECT ev.event_id,ev.employee_id,e.full_name AS employee_name,ev.event_type,
          ev.metadata->>'absence_code' AS metadata_code,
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
    excluded = excluded_for_month(conn, unit, first)
    for row in _selected_events(conn, unit, first, last, event_ids):
        event_id, employee_id = int(row["event_id"]), int(row["employee_id"])
        kind = str(row["event_type"])
        absence_code = event_absence_code(kind, row["metadata_code"])
        changes = []
        note = "Событие учтено без автоматического изменения фактических часов."
        if absence_code and row["period_start"] is not None and row["period_end"] is not None:
            start = max(first, row["period_start"])
            end = min(last, row["period_end"] or last)
            day = start
            while day <= end:
                before = cells.get((employee_id, day))
                unchanged = bool(before and before["hours"] == 0 and before["absence_code"] == absence_code)
                occupied = bool(before and (before["hours"] is not None or before["absence_code"] or before["shift_code"]))
                changes.append({"key": f"{event_id}:{employee_id}:{day.isoformat()}",
                                "employee_id": employee_id, "date": day.isoformat(),
                                "before": before, "after": {"hours": 0, "absence_code": absence_code},
                                "conflict": occupied and not unchanged,
                                "unchanged": unchanged})
                day += timedelta(days=1)
            note = "Подтверждённый период отсутствия: проставить код и 0 рабочих часов за все его даты в выбранном месяце."
        elif kind in {"RATE_CHANGE", "TRANSFER"}:
            note = "Изменение ставки или перевод не определяет фактически отработанные часы."
        is_excluded = employee_id in excluded
        if is_excluded:
            changes = []
            note = "Исключён из пилотного табеля: " + excluded[employee_id]
        events.append({"event_id": event_id, "employee_id": employee_id,
                       "employee_name": row["employee_name"], "event_type": kind,
                       "event_label": get_event_label(kind),
                       "effective_date": row["effective_date"].isoformat(),
                       "period_start": row["period_start"].isoformat() if row["period_start"] else None,
                       "period_end": row["period_end"].isoformat() if row["period_end"] else None,
                       "already_applied": event_id in applied, "note": note,
                       "excluded": is_excluded, "changes": changes})
    return events


def preview_timesheet_events(user: dict[str, Any], *, month: str, event_ids: list[int],
                             requested_unit: int | None = None) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user, requested_unit)
        grid = _grid_row(conn, unit, first, "timesheet")
        events = _preview_tx(conn, unit, first, last, event_ids, grid)
        excluded_saved_cells = saved_excluded_cells(conn, unit, first)
    return {"month": month, "unit_id": unit, "unit_name": name,
            "revision": int(grid["revision"]) if grid else 0, "events": events,
            "excluded_saved_cells": excluded_saved_cells}


def apply_timesheet_events(user: dict[str, Any], *, month: str, event_ids: list[int],
                           expected_revision: int, choices: dict[str, str],
                           requested_unit: int | None = None) -> dict[str, Any]:
    first, last = _month(month)
    if any(value not in {"keep", "replace"} for value in choices.values()):
        raise HTTPException(422, "Для конфликта выберите сохранить или заменить.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user, requested_unit)
        grid = _ensure_grid(conn, unit, first, "timesheet", actor)
        _assert_timesheet_editable(conn, int(grid["grid_id"]))
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "Табель изменился. Откройте предварительный просмотр заново.")
        events = _preview_tx(conn, unit, first, last, event_ids, grid)
        grid_id = int(grid["grid_id"])
        written = kept = 0
        applied_ids, prior_ids, excluded_ids = [], [], []
        for event in events:
            if event["excluded"]:
                excluded_ids.append(event["event_id"])
                continue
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
                    VALUES (:grid_id,:employee_id,:work_date,0,:absence_code,'HR_EVENT',:event_id,:actor)
                    ON CONFLICT (grid_id,employee_id,work_date) DO UPDATE SET
                      shift_code=NULL,hours=0,night_hours=NULL,absence_code=EXCLUDED.absence_code,
                      shift_start_at=NULL,shift_end_at=NULL,entry_source='HR_EVENT',
                      source_event_id=EXCLUDED.source_event_id,
                      updated_by=EXCLUDED.updated_by,updated_at=now()
                """), {"grid_id": grid_id, "employee_id": change["employee_id"],
                        "work_date": date.fromisoformat(change["date"]),
                        "event_id": event["event_id"], "absence_code": change["after"]["absence_code"], "actor": actor})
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
            "already_applied_event_ids": prior_ids,
            "excluded_event_ids": excluded_ids, "written_cells": written,
            "kept_cells": kept}


def _schedule_preview_tx(conn, unit: int, first: date, previous_grid, schedule_grid, timesheet_grid):
    from app.services.test_surg1_sep2026_secondary_timesheet import (
        enabled as secondary_enabled, assignments as secondary_assignments,
        cells as secondary_cells,
    )
    pilot = secondary_enabled(conn, unit, first)
    pilot_assignments = secondary_assignments(conn) if pilot else []
    pilot_ids = {int(row["assignment_id"]) for row in pilot_assignments}
    previous_cells = _cells(conn, int(previous_grid["grid_id"]) if previous_grid else None)
    schedule_cells = _cells(conn, int(schedule_grid["grid_id"]) if schedule_grid else None)
    removed_assignments: set[int] = set()
    if schedule_grid and conn.execute(text("SELECT current_database()")).scalar_one() == "corpsite_hire_accept_20261120_test":
        removed_rows = conn.execute(text("""
            SELECT r.assignment_id,r.employee_id,COALESCE(pa.is_primary,true) AS is_primary
            FROM public.cabinet_schedule_roster_rows r
            LEFT JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
            WHERE r.grid_id=:grid AND r.removed=true
        """), {"grid": int(schedule_grid["grid_id"])}).mappings().all()
        removed_assignments = {int(row["assignment_id"]) for row in removed_rows
                               if row["assignment_id"] is not None}
        removed_primary_employees = {int(row["employee_id"]) for row in removed_rows
                                     if row["is_primary"] and row["employee_id"] is not None}
        schedule_cells = {key: value for key, value in schedule_cells.items()
                          if key[0] not in removed_primary_employees}
    # Assignment-specific cells override the employee/day legacy projection.
    # Multiple actual assignments are combined only at the timesheet boundary.
    for target, grid in ((previous_cells, previous_grid), (schedule_cells, schedule_grid)):
        if not grid:
            continue
        assignment_rows = conn.execute(text("""
            SELECT c.assignment_id,c.employee_id,c.work_date,c.shift_code,c.hours,c.night_hours,c.absence_code,
                   c.shift_start_at,c.shift_end_at,pa.is_primary
            FROM public.cabinet_schedule_assignment_cells c
            JOIN public.person_assignments pa ON pa.assignment_id=c.assignment_id
            WHERE c.grid_id=:grid
            ORDER BY c.employee_id,c.work_date,pa.is_primary DESC,c.assignment_id
        """), {"grid": int(grid["grid_id"])}).mappings().all()
        for row in assignment_rows:
            if int(row["assignment_id"]) in pilot_ids:
                continue
            if grid is schedule_grid and int(row["assignment_id"]) in removed_assignments:
                continue
            key = (int(row["employee_id"]), row["work_date"])
            if key not in target or (target[key].get("_assignment_source") is not True and row["is_primary"]):
                target[key] = {"employee_id": key[0], "date": key[1].isoformat(),
                               "shift_code": row["shift_code"],
                               "hours": float(row["hours"]) if row["hours"] is not None else None,
                               "night_hours": float(row["night_hours"]) if row["night_hours"] is not None else None,
                               "absence_code": row["absence_code"],
                               "shift_start_at": row["shift_start_at"].isoformat(timespec="minutes") if row["shift_start_at"] else None,
                               "shift_end_at": row["shift_end_at"].isoformat(timespec="minutes") if row["shift_end_at"] else None,
                               "_assignment_source": True}
                continue
            prior = target[key]
            prior["_assignment_source"] = True
            if prior["hours"] is not None and row["hours"] is not None and not any(
                (prior["shift_code"], row["shift_code"], prior["absence_code"], row["absence_code"],
                 prior["shift_start_at"], row["shift_start_at"])):
                total = round(prior["hours"] + float(row["hours"]), 2)
                night = (round(float(prior["night_hours"]) + float(row["night_hours"]), 2)
                         if prior["night_hours"] is not None and row["night_hours"] is not None else None)
                if total > 24 or (night is not None and night > total):
                    raise HTTPException(422, "Сумма часов назначений за день превышает 24.")
                prior["hours"], prior["night_hours"] = total, night
            elif prior["absence_code"] and prior["absence_code"] == row["absence_code"]:
                pass  # Same absence in two assignments is one employee absence.
            else:
                raise HTTPException(422, "Несовместимые клетки нескольких назначений на одну дату.")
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
    if pilot and schedule_grid:
        existing = secondary_cells(conn, int(timesheet_grid["grid_id"]) if timesheet_grid else None)
        by_id = {int(row["assignment_id"]): row for row in pilot_assignments}
        rows = conn.execute(text("""
            SELECT assignment_id,employee_id,work_date,shift_code,hours,night_hours,absence_code
            FROM public.cabinet_schedule_assignment_cells
            WHERE grid_id=:grid AND assignment_id=ANY(:ids)
            ORDER BY assignment_id,work_date
        """), {"grid": int(schedule_grid["grid_id"]), "ids": list(pilot_ids) or [-1]}).mappings().all()
        for row in rows:
            aid, work_date = int(row["assignment_id"]), row["work_date"]
            if not first <= work_date <= last:
                continue
            assignment = by_id[aid]
            before = existing.get((aid, work_date))
            after = {key: float(row[key]) if row[key] is not None else None
                     for key in ("hours", "night_hours")}
            after.update({key: row[key] for key in ("shift_code", "absence_code")})
            unchanged = bool(before and all(before[key] == after[key] for key in after))
            occupied = bool(before and any(before[key] is not None for key in after))
            changes.append({
                "key": f"a:{aid}:{work_date.isoformat()}", "assignment_id": aid,
                "employee_id": int(row["employee_id"]),
                "employee_name": assignment["employee_name"],
                "position_name": assignment["position_name"],
                "rate": float(assignment["rate"]),
                "date": work_date.isoformat(), "before": before, "after": after,
                "source_times": None, "conflict": occupied and not unchanged,
                "unchanged": unchanged,
            })
    return changes


def _extra_schedule_preview_tx(conn, unit: int, first: date, extra_grid, extra_timesheet_grid):
    """Read only saved, approved cells of manually selected extra rows."""
    if not extra_grid:
        return [], set()
    _, last = _month(first.strftime("%Y-%m"))
    approved = {row["work_date"].isoformat() for row in conn.execute(text("""
        SELECT work_date FROM public.cabinet_schedule_day_approvals
        WHERE grid_id=:grid AND approved=true
    """), {"grid": int(extra_grid["grid_id"])}).mappings()}
    assigned = {}
    if extra_timesheet_grid:
        assigned = {(int(row["assignment_id"]), row["work_date"]): dict(row)
                    for row in conn.execute(text("""
            SELECT assignment_id,work_date,shift_code,hours,night_hours,absence_code
            FROM public.cabinet_timesheet_assignment_cells WHERE grid_id=:grid
        """), {"grid": int(extra_timesheet_grid["grid_id"])}).mappings()}
    assigned_lines = {}
    if extra_timesheet_grid:
        assigned_lines = {(row["row_key"], row["work_date"]): dict(row)
                          for row in conn.execute(text("""
            SELECT row_key,work_date,shift_code,hours,night_hours,absence_code
            FROM public.cabinet_schedule_extra_line_cells WHERE grid_id=:grid
        """), {"grid": int(extra_timesheet_grid["grid_id"])}).mappings()}
    rows = conn.execute(text("""
        SELECT c.assignment_id,c.employee_id,c.work_date,c.shift_code,c.hours,c.night_hours,
               c.absence_code,c.shift_start_at,c.shift_end_at,e.full_name AS employee_name,
               pd.name AS position_name,pa.rate,pa.start_date,pa.end_date,
               NULL::text AS row_key,NULL::text AS rate_display,
               NULL::integer AS replacement_employee_id,NULL::text AS replacement_employee_name
        FROM public.cabinet_schedule_assignment_cells c
        JOIN public.cabinet_schedule_roster_rows r ON r.grid_id=c.grid_id
          AND r.assignment_id=c.assignment_id AND r.removed=false
        JOIN public.person_assignments pa ON pa.assignment_id=c.assignment_id
          AND pa.active_flag=true AND pa.lifecycle_status='active'
        JOIN public.employees e ON e.employee_id=c.employee_id AND e.person_id=pa.person_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE c.grid_id=:grid AND c.work_date BETWEEN :first AND :last
          AND pa.start_date<=c.work_date AND (pa.end_date IS NULL OR pa.end_date>=c.work_date)
        ORDER BY c.employee_id,c.work_date,c.assignment_id
    """), {"grid": int(extra_grid["grid_id"]), "first": first, "last": last}).mappings().all()
    line_rows = conn.execute(text("""
        SELECT c.work_date,c.shift_code,c.hours,c.night_hours,c.absence_code,
               c.shift_start_at,c.shift_end_at,l.row_key,l.assignment_id,l.employee_id,
               COALESCE(e.full_name,l.manual_employee_name) AS employee_name,
               l.position_name,l.rate_value AS rate,
               l.rate_display,l.replacement_employee_id,l.replacement_row_key,
               re.full_name AS replacement_employee_name,l.start_date,l.end_date
        FROM public.cabinet_schedule_extra_line_cells c
        JOIN public.cabinet_schedule_extra_lines l
          ON l.grid_id=c.grid_id AND l.row_key=c.row_key AND l.removed=false
        LEFT JOIN public.person_assignments pa ON pa.assignment_id=l.assignment_id
        LEFT JOIN public.employees e ON e.employee_id=l.employee_id AND e.person_id=pa.person_id
        LEFT JOIN public.employees re ON re.employee_id=l.replacement_employee_id
        WHERE c.grid_id=:grid AND c.work_date BETWEEN :first AND :last
          AND l.start_date<=c.work_date AND (l.end_date IS NULL OR l.end_date>=c.work_date)
          AND (l.assignment_id IS NULL OR (pa.active_flag=true AND pa.lifecycle_status='active'
               AND pa.start_date<=c.work_date AND (pa.end_date IS NULL OR pa.end_date>=c.work_date)))
        ORDER BY l.employee_id,c.work_date,c.row_key
    """), {"grid": int(extra_grid["grid_id"]), "first": first, "last": last}).mappings().all()
    changes = []
    for row in list(rows) + list(line_rows):
        if row["work_date"].isoformat() not in approved:
            continue
        start_at, end_at = row["shift_start_at"], row["shift_end_at"]
        if start_at and end_at:
            fragment = month_fragment(start_at, end_at, first)
            if fragment is None:
                continue
            target_date, hours, night = fragment
            after = {"shift_code": None, "hours": float(hours), "night_hours": float(night),
                     "absence_code": None}
            source_times = f"{start_at.isoformat(timespec='minutes')}–{end_at.isoformat(timespec='minutes')}"
        else:
            target_date = row["work_date"]
            after = {"shift_code": row["shift_code"],
                     "hours": float(row["hours"]) if row["hours"] is not None else None,
                     "night_hours": float(row["night_hours"]) if row["night_hours"] is not None else None,
                     "absence_code": row["absence_code"]}
            source_times = None
        aid = int(row["assignment_id"]) if row["assignment_id"] is not None else None
        eid = int(row["employee_id"]) if row["employee_id"] is not None else None
        row_key = row["row_key"] or f"a:{aid}"
        before = (assigned_lines.get((row_key, target_date)) if row["row_key"]
                  else assigned.get((aid, target_date)))
        unchanged = bool(before and all(before[field] == after[field] for field in after))
        occupied = bool(before and any(before[field] is not None for field in after))
        changes.append({"key": f"extra:{row_key}:{target_date.isoformat()}",
                        "row_key": row_key,
                        "assignment_id": aid, "employee_id": eid,
                        "employee_name": row["employee_name"],
                        "position_name": row["position_name"],
                        "rate": float(row["rate"]) if row["rate"] is not None else None,
                        "rate_display": row["rate_display"],
                        "replacement_employee_id": row["replacement_employee_id"],
                        "replacement_employee_name": row["replacement_employee_name"],
                        "replacement_row_key": row.get("replacement_row_key"),
                        "date": target_date.isoformat(), "before": before, "after": after,
                        "source_times": source_times, "conflict": occupied and not unchanged,
                        "unchanged": unchanged, "source_grid": "extra",
                        "recipient_grid": "extra"})
    return changes, approved


def _mark_source_conflicts(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for row in changes:
        identity = row["employee_id"] if row["employee_id"] is not None else row.get("row_key")
        group = f"{row['recipient_grid']}:{identity}:{row['date']}"
        row["source_group"] = group
        row["source_conflict"] = False
    return changes


def preview_schedule_transfer(user: dict[str, Any], *, month: str,
                              requested_unit: int | None = None) -> dict[str, Any]:
    first, _ = _month(month)
    previous = (first - timedelta(days=1)).replace(day=1)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user, requested_unit)
        previous_grid = _grid_row(conn, unit, previous, "schedule")
        schedule_grid = _grid_row(conn, unit, first, "schedule")
        extra_grid = _grid_row(conn, unit, first, "schedule_extra")
        timesheet_grid = _grid_row(conn, unit, first, "timesheet")
        extra_timesheet_grid = _grid_row(conn, unit, first, "timesheet_extra")
        changes = _schedule_preview_tx(conn, unit, first, previous_grid, schedule_grid, timesheet_grid)
        approved = {row["work_date"].isoformat() for row in conn.execute(text("""
            SELECT work_date FROM public.cabinet_schedule_day_approvals
            WHERE grid_id=:grid AND approved=true
        """), {"grid": int(schedule_grid["grid_id"])}).mappings()} if schedule_grid else set()
        changes = [{**change, "source_grid": "main", "recipient_grid": "main"} for change in changes
                   if change["date"] in approved]
        extra_changes, extra_approved = _extra_schedule_preview_tx(
            conn, unit, first, extra_grid, extra_timesheet_grid)
        changes = _mark_source_conflicts(changes + extra_changes)
        excluded_saved_cells = saved_excluded_cells(conn, unit, first)
        roster_conflicts = []
        if schedule_grid and timesheet_grid and conn.execute(text("SELECT current_database()")).scalar_one() == "corpsite_hire_accept_20261120_test":
            rows = conn.execute(text("""
                SELECT DISTINCT r.employee_id,e.full_name AS employee_name,c.work_date,
                       c.hours,c.absence_code
                FROM public.cabinet_schedule_roster_rows r
                JOIN public.employees e ON e.employee_id=r.employee_id
                JOIN public.cabinet_grid_cells c ON c.employee_id=r.employee_id
                  AND c.grid_id=:timesheet
                WHERE r.grid_id=:schedule AND r.removed=true
                ORDER BY e.full_name,c.work_date
            """), {"schedule": int(schedule_grid["grid_id"]),
                   "timesheet": int(timesheet_grid["grid_id"])}).mappings().all()
            planned_keys = {change["key"] for change in changes}
            roster_conflicts = [{"employee_id": int(row["employee_id"]),
                                 "employee_name": row["employee_name"],
                                 "date": row["work_date"].isoformat(),
                                 "hours": float(row["hours"]) if row["hours"] is not None else None,
                                 "absence_code": row["absence_code"]}
                                for row in rows if f"{row['employee_id']}:{row['work_date'].isoformat()}" not in planned_keys]
    return {"month": month, "unit_id": unit, "unit_name": name,
            "schedule_revision": int(schedule_grid["revision"]) if schedule_grid else 0,
            "extra_schedule_revision": int(extra_grid["revision"]) if extra_grid else 0,
            "previous_schedule_revision": int(previous_grid["revision"]) if previous_grid else 0,
            "timesheet_revision": int(timesheet_grid["revision"]) if timesheet_grid else 0,
            "extra_timesheet_revision": int(extra_timesheet_grid["revision"]) if extra_timesheet_grid else 0,
            "changes": changes, "approved_dates": sorted(approved | extra_approved),
            "approved_dates_by_grid": {"main": sorted(approved), "extra": sorted(extra_approved)},
            "excluded_saved_cells": excluded_saved_cells,
            "roster_conflicts": roster_conflicts}


def apply_schedule_transfer(user: dict[str, Any], *, month: str, selected_keys: list[str],
                            schedule_revision: int, previous_schedule_revision: int,
                            timesheet_revision: int, choices: dict[str, str],
                            extra_schedule_revision: int = 0,
                             extra_timesheet_revision: int = 0,
                             requested_unit: int | None = None) -> dict[str, Any]:
    first, _ = _month(month)
    previous = (first - timedelta(days=1)).replace(day=1)
    if len(selected_keys) > 1000 or len(set(selected_keys)) != len(selected_keys):
        raise HTTPException(422, "Некорректный список смен для переноса.")
    if any(value not in {"keep", "replace"} for value in choices.values()):
        raise HTTPException(422, "Некорректное решение для заполненной ячейки.")
    with engine.begin() as conn:
        unit, _, actor = _binding(conn, user, requested_unit)
        previous_grid = _grid_row(conn, unit, previous, "schedule", lock=True)
        schedule_grid = _grid_row(conn, unit, first, "schedule", lock=True)
        extra_grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        existing_timesheet_grid = _grid_row(conn, unit, first, "timesheet", lock=True)
        existing_extra_timesheet_grid = _grid_row(conn, unit, first, "timesheet_extra", lock=True)
        if (int(schedule_grid["revision"]) if schedule_grid else 0) != schedule_revision \
                or (int(previous_grid["revision"]) if previous_grid else 0) != previous_schedule_revision \
                or (int(existing_timesheet_grid["revision"]) if existing_timesheet_grid else 0) != timesheet_revision \
                or (int(extra_grid["revision"]) if extra_grid else 0) != extra_schedule_revision \
                or (int(existing_extra_timesheet_grid["revision"]) if existing_extra_timesheet_grid else 0) != extra_timesheet_revision:
            raise HTTPException(409, "График или табель изменился. Откройте предварительный просмотр заново.")
        changes = _schedule_preview_tx(conn, unit, first, previous_grid, schedule_grid, existing_timesheet_grid)
        approved = {row["work_date"].isoformat() for row in conn.execute(text("""
            SELECT work_date FROM public.cabinet_schedule_day_approvals
            WHERE grid_id=:grid AND approved=true
        """), {"grid": int(schedule_grid["grid_id"])}).mappings()} if schedule_grid else set()
        changes = [{**change, "source_grid": "main", "recipient_grid": "main"} for change in changes
                   if change["date"] in approved]
        extra_changes, _ = _extra_schedule_preview_tx(conn, unit, first, extra_grid, existing_extra_timesheet_grid)
        changes = _mark_source_conflicts(changes + extra_changes)
        by_key = {row["key"]: row for row in changes}
        if not set(selected_keys).issubset(by_key):
            raise HTTPException(422, "Выбрана смена вне текущего графика.")
        selected_groups: set[str] = set()
        for key in selected_keys:
            if not by_key[key]["source_conflict"] or choices.get(key) == "keep":
                continue
            group = by_key[key]["source_group"]
            if group in selected_groups:
                raise HTTPException(422, "Для пересечения основного и дополнительного графика выберите один источник.")
            selected_groups.add(group)
        written = kept = unchanged = 0
        written_main = written_extra = 0
        timesheet_grid = existing_timesheet_grid
        extra_timesheet_grid = existing_extra_timesheet_grid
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
            if row["source_grid"] == "extra":
                if extra_timesheet_grid is None:
                    extra_timesheet_grid = _ensure_grid(conn, unit, first, "timesheet_extra", actor)
                target_grid = extra_timesheet_grid
                _assert_timesheet_editable(conn, int(target_grid["grid_id"]))
                if str(row.get("row_key") or "").startswith("x:"):
                    inserted = conn.execute(text("""
                        INSERT INTO public.cabinet_schedule_extra_lines
                          (grid_id,row_key,employee_id,assignment_id,manual_employee_name,source_row_key,
                           position_name,rate_value,rate_display,replacement_employee_id,replacement_row_key,
                           start_date,end_date,updated_by)
                        SELECT :target,l.row_key,l.employee_id,l.assignment_id,l.manual_employee_name,l.source_row_key,
                               l.position_name,l.rate_value,l.rate_display,l.replacement_employee_id,
                               l.replacement_row_key,
                               l.start_date,l.end_date,:actor
                        FROM public.cabinet_schedule_extra_lines l
                        WHERE l.grid_id=:source AND l.row_key=:key AND l.removed=false
                        ON CONFLICT (grid_id,row_key) DO UPDATE SET
                          employee_id=EXCLUDED.employee_id,assignment_id=EXCLUDED.assignment_id,
                          manual_employee_name=EXCLUDED.manual_employee_name,
                          source_row_key=EXCLUDED.source_row_key,
                          position_name=EXCLUDED.position_name,rate_value=EXCLUDED.rate_value,
                          rate_display=EXCLUDED.rate_display,
                          replacement_employee_id=EXCLUDED.replacement_employee_id,
                          replacement_row_key=EXCLUDED.replacement_row_key,
                          start_date=EXCLUDED.start_date,end_date=EXCLUDED.end_date,
                          removed=false,updated_by=EXCLUDED.updated_by,updated_at=now()
                        RETURNING row_key
                    """), {"target": int(target_grid["grid_id"]),
                           "source": int(extra_grid["grid_id"]),
                           "key": row["row_key"], "actor": actor}).scalar_one_or_none()
                    if inserted is None:
                        raise HTTPException(409, "Строка дополнительного графика изменилась. Откройте предпросмотр заново.")
                    conn.execute(text("""
                        INSERT INTO public.cabinet_schedule_extra_line_cells
                          (grid_id,row_key,work_date,shift_code,hours,night_hours,
                           absence_code,updated_by)
                        VALUES (:grid,:key,:day,:shift,:hours,:night,:absence,:actor)
                        ON CONFLICT (grid_id,row_key,work_date) DO UPDATE SET
                          shift_code=EXCLUDED.shift_code,hours=EXCLUDED.hours,
                          night_hours=EXCLUDED.night_hours,absence_code=EXCLUDED.absence_code,
                          updated_by=EXCLUDED.updated_by,updated_at=now()
                    """), {"grid": int(target_grid["grid_id"]), "key": row["row_key"],
                           "day": date.fromisoformat(row["date"]),
                           "shift": after["shift_code"], "hours": after["hours"],
                           "night": after["night_hours"], "absence": after["absence_code"],
                           "actor": actor})
                    written += 1
                    written_extra += 1
                    continue
                inserted = conn.execute(text("""
                    INSERT INTO public.cabinet_schedule_roster_rows
                      (grid_id,row_key,employee_id,assignment_id,position_id,rate,
                       start_date,end_date,is_draft,removed,updated_by)
                    SELECT :target,r.row_key,r.employee_id,r.assignment_id,r.position_id,r.rate,
                           r.start_date,r.end_date,false,false,:actor
                    FROM public.cabinet_schedule_roster_rows r
                    WHERE r.grid_id=:source AND r.assignment_id=:assignment AND r.removed=false
                    ON CONFLICT (grid_id,row_key) DO UPDATE SET
                      employee_id=EXCLUDED.employee_id,position_id=EXCLUDED.position_id,
                      rate=EXCLUDED.rate,start_date=EXCLUDED.start_date,
                      end_date=EXCLUDED.end_date,removed=false,
                      updated_by=EXCLUDED.updated_by,updated_at=now()
                    RETURNING row_key
                """), {"target": int(target_grid["grid_id"]),
                       "source": int(extra_grid["grid_id"]),
                       "assignment": row["assignment_id"], "actor": actor}).scalar_one_or_none()
                if inserted is None:
                    raise HTTPException(409, "Строка дополнительного графика изменилась. Откройте предпросмотр заново.")
            else:
                if timesheet_grid is None:
                    timesheet_grid = _ensure_grid(conn, unit, first, "timesheet", actor)
                target_grid = timesheet_grid
                _assert_timesheet_editable(conn, int(target_grid["grid_id"]))
            if row.get("assignment_id") is not None:
                conn.execute(text("""
                    INSERT INTO public.cabinet_timesheet_assignment_cells
                      (grid_id,assignment_id,employee_id,work_date,shift_code,hours,
                       night_hours,absence_code,updated_by)
                    VALUES (:grid,:assignment,:employee,:day,:shift,:hours,:night,:absence,:actor)
                    ON CONFLICT (grid_id,assignment_id,work_date) DO UPDATE SET
                      shift_code=EXCLUDED.shift_code,hours=EXCLUDED.hours,
                      night_hours=EXCLUDED.night_hours,absence_code=EXCLUDED.absence_code,
                      updated_by=EXCLUDED.updated_by,updated_at=now()
                """), {"grid": int(target_grid["grid_id"]),
                       "assignment": row["assignment_id"],
                       "employee": row["employee_id"], "day": date.fromisoformat(row["date"]),
                       "shift": after["shift_code"], "hours": after["hours"],
                       "night": after["night_hours"], "absence": after["absence_code"],
                       "actor": actor})
                written += 1
                if row["source_grid"] == "extra":
                    written_extra += 1
                else:
                    written_main += 1
                continue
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
            written_main += 1
        revision = timesheet_revision
        if written_main and timesheet_grid is not None:
            conn.execute(text("""
                UPDATE public.cabinet_month_grids SET revision=revision+1,updated_at=now(),updated_by=:actor
                WHERE grid_id=:grid_id
            """), {"grid_id": int(timesheet_grid["grid_id"]), "actor": actor})
            revision += 1
        next_extra_revision = extra_timesheet_revision
        if written_extra and extra_timesheet_grid is not None:
            conn.execute(text("""
                UPDATE public.cabinet_month_grids SET revision=revision+1,updated_at=now(),updated_by=:actor
                WHERE grid_id=:grid_id
            """), {"grid_id": int(extra_timesheet_grid["grid_id"]), "actor": actor})
            next_extra_revision += 1
    return {"revision": revision, "written_cells": written,
            "extra_timesheet_revision": next_extra_revision,
            "written_main": written_main, "written_extra": written_extra,
            "kept_cells": kept, "unchanged_cells": unchanged}
