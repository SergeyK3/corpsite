"""TEST-only preview and safe restoration of explicit August source absence cells."""
from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

from fastapi import HTTPException
from openpyxl.utils import get_column_letter
from sqlalchemy import text

from app.db.engine import engine
from app.services.schedule_absence_codes import (
    LEGACY_ADMIN_TOTAL_ONLY, absence_kind, normalize_absence_input,
)
from app.services.test_surg1_aug2026_schedule_service import (
    MONTH, PROTECTED_IDS, UNIT_ID, _rate, _source_rows,
)
from app.services.test_surg1_timesheet_reconciliation_service import _authorize

SOURCE_FILE = "табель август.xlsx"
SOURCE_SHEET = " Хир 1"


def _preview_tx(conn) -> dict[str, Any]:
    grid = conn.execute(text("""
        SELECT grid_id,revision FROM public.cabinet_month_grids
        WHERE org_unit_id=:unit AND month_start=:month AND kind='schedule'
    """), {"unit": UNIT_ID, "month": MONTH}).mappings().one()
    people = conn.execute(text("""
        SELECT e.employee_id,e.full_name,pa.assignment_id,pa.position_id,pa.rate,
               pa.is_primary,pa.start_date,pa.end_date
        FROM public.employees e
        LEFT JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=:unit AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=:last
          AND (pa.end_date IS NULL OR pa.end_date>=:first)
        WHERE e.org_unit_id=:unit AND e.is_active IS TRUE
          AND (e.date_from IS NULL OR e.date_from<=:last)
          AND (e.date_to IS NULL OR e.date_to>=:first)
    """), {"unit": UNIT_ID, "first": MONTH, "last": date(2026, 8, 31)}).mappings().all()
    by_name: dict[str, dict[int, list]] = {}
    for person in people:
        by_name.setdefault(person["full_name"], {}).setdefault(int(person["employee_id"]), []).append(person)
    saved = {(int(row["assignment_id"]), row["work_date"]): dict(row) for row in conn.execute(text("""
        SELECT assignment_id,employee_id,work_date,shift_code,hours,night_hours,
               absence_code,shift_start_at,shift_end_at
        FROM public.cabinet_schedule_assignment_cells WHERE grid_id=:grid
    """), {"grid": int(grid["grid_id"])}).mappings()}
    legacy = {(int(row["employee_id"]), row["work_date"]): dict(row) for row in conn.execute(text("""
        SELECT employee_id,work_date,shift_code,hours,night_hours,absence_code,
               shift_start_at,shift_end_at FROM public.cabinet_grid_cells WHERE grid_id=:grid
    """), {"grid": int(grid["grid_id"])}).mappings()}
    visual = {(int(row["source_row"]), row["work_date"]): dict(row) for row in conn.execute(text("""
        SELECT source_row,work_date,hours,absence_code,value_kind
        FROM public.test_surg1_aug2026_visual_marks WHERE dataset_key=:dataset
    """), {"dataset": "TEST-SURG1-AUG2026-SCHEDULE"}).mappings()}
    source = _source_rows()
    matched: dict[int, tuple[int | None, int | None, str]] = {}
    assignment_usage: Counter[int] = Counter()
    for row in source:
        employees = by_name.get(row["final_name"], {})
        if len(employees) != 1:
            matched[row["excel_row"]] = (None, None, "Сотрудник не найден однозначно")
            continue
        eid = next(iter(employees))
        if eid in PROTECTED_IDS:
            matched[row["excel_row"]] = (eid, None, "Защищённая тестовая карточка")
            continue
        if row["repeat_display_only"] or row["primary_source_row"] != row["excel_row"]:
            matched[row["excel_row"]] = (eid, None, "Связанная строка без повторной записи")
            continue
        candidates = [person for person in employees[eid]
                      if person["assignment_id"] is not None
                      and person["position_id"] == row["position_id"]
                      and _rate(person["rate"]) == _rate(row["rate_raw"])
                      and _rate(row["rate_raw"]) is not None]
        if len(candidates) != 1:
            matched[row["excel_row"]] = (eid, None, "Назначение по должности и ставке не найдено однозначно")
            continue
        aid = int(candidates[0]["assignment_id"])
        matched[row["excel_row"]] = (eid, aid, "")
        assignment_usage[aid] += 1
    holidays = conn.execute(text("SELECT holidays FROM public.production_calendars WHERE year=2026")).scalar_one()
    holiday_dates = {item["date"] for item in holidays if item.get("included") == 1}
    rows = []
    for row in source:
        eid, aid, reason = matched[row["excel_row"]]
        for index, raw in enumerate(row["manual_days"], start=1):
            if raw is None or not str(raw).strip():
                continue
            normalized = str(raw).strip().upper()
            kind = absence_kind(normalized)
            if kind is None:
                continue
            work_date = date(2026, 8, index)
            current = saved.get((aid, work_date)) if aid is not None else None
            legacy_cell = legacy.get((eid, work_date)) if eid is not None else None
            visual_cell = visual.get((row["excel_row"], work_date))
            code = normalize_absence_input(normalized)
            legacy_subtype = normalized in LEGACY_ADMIN_TOTAL_ONLY
            visual_same = bool(visual_cell and visual_cell["absence_code"] and
                (visual_cell["absence_code"].strip().upper() == code if legacy_subtype else
                 absence_kind(visual_cell["absence_code"]) == kind))
            current_same = bool(current and current["absence_code"] and
                (current["absence_code"].strip().upper() == code if legacy_subtype else
                 absence_kind(current["absence_code"]) == kind))
            if aid is None and visual_same:
                status = "same"
                detail = "Справочная строка уже показывает код; повторной записи нет"
            elif aid is None or assignment_usage[aid] != 1:
                status = "no_assignment"
                detail = reason or "Несколько исходных строк относятся к одному назначению"
            elif current is None and legacy_cell is None:
                status = "fill"
                detail = ""
            elif current_same \
                    and not any(current[key] is not None for key in ("hours", "shift_code", "shift_start_at", "shift_end_at")):
                status = "same"
                detail = ""
            else:
                status = "conflict"
                detail = "Сохранённая ячейка занята другим значением"
            before = current or legacy_cell or visual_cell
            current_value = (before.get("absence_code") or before.get("shift_code") or
                             (str(before["hours"]) if before.get("hours") is not None else None)) if before else None
            rows.append({"key": f"{row['excel_row']}:{work_date.isoformat()}",
                         "source_file": SOURCE_FILE, "source_sheet": SOURCE_SHEET,
                         "source_cell": f"{get_column_letter(index + 4)}{row['excel_row']}",
                         "source_row": row["excel_row"], "block": row["block"],
                         "employee_id": eid, "employee_name": row["final_name"],
                         "assignment_id": aid, "position_name": row["position_name"],
                         "date": work_date.isoformat(), "day_type": "holiday" if work_date.isoformat() in holiday_dates
                         else "weekend" if work_date.weekday() >= 5 else "working",
                         "source_code": raw, "absence_kind": kind, "code": code,
                         "current_value": current_value, "status": status, "reason": detail})
    focus = [row for row in rows if row["day_type"] in ("weekend", "holiday")
             and row["absence_kind"] in ("leave", "sick") and row["status"] != "same"]
    return {"month": "2026-08", "unit_id": UNIT_ID, "source_file": SOURCE_FILE,
            "source_sheet": SOURCE_SHEET, "revision": int(grid["revision"]),
            "counts": dict(Counter(row["status"] for row in rows)),
            "focus_count": len(focus), "focus_counts": dict(Counter(row["status"] for row in focus)),
            "rows": rows}


def preview_source_absences(user: dict[str, Any]) -> dict[str, Any]:
    with engine.connect() as conn:
        _authorize(conn, user)
        return _preview_tx(conn)


def apply_source_absences(user: dict[str, Any], expected_revision: int) -> dict[str, Any]:
    with engine.begin() as conn:
        _authorize(conn, user)
        grid = conn.execute(text("""
            SELECT grid_id,revision FROM public.cabinet_month_grids
            WHERE org_unit_id=:unit AND month_start=:month AND kind='schedule' FOR UPDATE
        """), {"unit": UNIT_ID, "month": MONTH}).mappings().one()
        if int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "График изменился. Откройте сверку исходного файла заново.")
        preview = _preview_tx(conn)
        candidates = [row for row in preview["rows"] if row["status"] == "fill"]
        if not candidates:
            return {"revision": expected_revision, "written_cells": 0, "reset_approved_dates": []}
        actor = int(user["user_id"])
        for row in candidates:
            result = conn.execute(text("""
                INSERT INTO public.cabinet_schedule_assignment_cells
                  (grid_id,assignment_id,employee_id,work_date,absence_code,entry_source,updated_by)
                VALUES (:grid,:assignment,:employee,:day,:code,'MANUAL',:actor)
                ON CONFLICT (grid_id,assignment_id,work_date) DO NOTHING
            """), {"grid": int(grid["grid_id"]), "assignment": row["assignment_id"],
                   "employee": row["employee_id"], "day": date.fromisoformat(row["date"]),
                   "code": row["code"], "actor": actor})
            if result.rowcount != 1:
                raise HTTPException(409, "Ячейка графика изменилась. Откройте сверку заново.")
        next_revision = expected_revision + 1
        changed_dates = sorted({row["date"] for row in candidates})
        conn.execute(text("""
            UPDATE public.cabinet_schedule_day_approvals
            SET approved=false,grid_revision=:revision,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND approved=true AND work_date=ANY(CAST(:days AS date[]))
        """), {"grid": int(grid["grid_id"]), "revision": next_revision,
               "actor": actor, "days": changed_dates})
        conn.execute(text("""
            UPDATE public.cabinet_month_grids
            SET revision=:revision,updated_by=:actor,updated_at=now() WHERE grid_id=:grid
        """), {"grid": int(grid["grid_id"]), "revision": next_revision, "actor": actor})
        return {"revision": next_revision, "written_cells": len(candidates),
                "reset_approved_dates": changed_dates}
