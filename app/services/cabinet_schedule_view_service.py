"""Department-agnostic schedule view and server-authorized Excel export."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import get_month_grid, grouped_employee_rows
from app.services.cabinet_august_reference_view_service import order_schedule_display_rows, with_august_reference_rows
from app.services.cabinet_schedule_draft_service import _assignment_cells, _calendar_days, _previous_sources, get_day_approvals
from app.services.cabinet_schedule_roster_service import _overrides, TEST_DATABASE
from app.services.pilot_timesheet_exclusions import excluded_for_month
from app.services.schedule_grid_layout import (
    TOTAL_KEYS, append_schedule_header, append_schedule_group_header, append_schedule_legend, append_schedule_row,
    calculate_totals, style_schedule_sheet,
)


def _display_cell(cell: dict[str, Any] | None) -> str | float | None:
    if not cell:
        return None
    if cell.get("shift_start_at") and cell.get("shift_end_at"):
        return f"{cell['shift_start_at'][11:16]}-{cell['shift_end_at'][11:16]}"
    if cell.get("hours") is not None:
        if cell.get("night_hours") is not None and float(cell["night_hours"]) > 0:
            return f"{cell['hours']}/{cell['night_hours']}"
        return float(cell["hours"])
    return cell.get("absence_code") or cell.get("shift_code")


def get_schedule_view(user: dict[str, Any], month: str) -> dict[str, Any]:
    grid = get_month_grid(user, kind="schedule", month=month)
    first = date.fromisoformat(month + "-01")
    last = date.fromisoformat(grid["days"][-1])
    ids = [int(item["employee_id"]) for item in grid["employees"]]
    assignments: dict[int, list[dict[str, Any]]] = defaultdict(list)
    saved: dict[tuple[int, date], dict[str, Any]] = {}
    baselines: dict[int, dict[str, Any]] = {}
    working_days = []
    grid_row = None
    if ids:
        with engine.connect() as conn:
            records = conn.execute(text("""
                SELECT e.employee_id,e.position_id AS card_position_id,e.employment_rate,
                       card_pos.name AS card_position_name,
                       pa.assignment_id,pa.position_id AS assignment_position_id,pa.rate,pa.is_primary,
                       pa.start_date AS assignment_start_date,pa.end_date AS assignment_end_date,
                       pd.name AS assignment_position_name
                FROM public.employees e
                LEFT JOIN public.position_directory card_pos ON card_pos.position_id=e.position_id
                LEFT JOIN public.person_assignments pa ON pa.person_id=e.person_id
                  AND pa.org_unit_id=:unit_id
                  AND COALESCE(pa.lifecycle_status,'active') NOT IN ('cancelled','void','draft')
                  AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
                LEFT JOIN public.position_directory pd ON pd.position_id=pa.position_id
                WHERE e.employee_id=ANY(:ids)
            """), {"unit_id": grid["unit_id"], "first": first, "last": last, "ids": ids}).mappings().all()
            grid_row = conn.execute(text("""
                SELECT grid_id FROM public.cabinet_month_grids
                WHERE org_unit_id=:unit AND month_start=:month AND kind='schedule'
            """), {"unit": grid["unit_id"], "month": first}).mappings().first()
            saved = _assignment_cells(conn, int(grid_row["grid_id"]) if grid_row else None)
            working_days = _calendar_days(conn, first, last) if grid.get("available_calendar_year") else []
            baselines = _previous_sources(conn, grid["unit_id"], first - timedelta(days=1),
                                          [dict(record) for record in records if record["assignment_id"] is not None])
        for record in records:
            assignments[int(record["employee_id"])].append(dict(record))
    legacy_cells = {(int(item["employee_id"]), item["date"]): item for item in grid["cells"]}
    holiday_set = set(grid.get("included_holidays") or []) if grid.get("available_calendar_year") else None
    employees = []
    displayed_cells = []
    for employee in grid["employees"]:
        eid = int(employee["employee_id"])
        records = assignments.get(eid, [])
        active = [record for record in records if record["assignment_id"] is not None]
        active.sort(key=lambda record: (not bool(record.get("is_primary")), int(record["assignment_id"])))
        for record in active or [records[0] if records else {}]:
            aid = int(record["assignment_id"]) if record.get("assignment_id") else None
            item = dict(employee)
            item.update({"row_number": len(employees) + 1, "assignment_id": aid,
                         "position_id": int(record["assignment_position_id"]) if aid else record.get("card_position_id"),
                         "position_name": record["assignment_position_name"] if aid else record.get("card_position_name"),
                         "rate_raw": str(record["rate"]) if aid and record.get("rate") is not None else None,
                         "basis_index": None, "row_key": f"a:{aid}" if aid else f"e:{eid}",
                         "start_date": record.get("assignment_start_date").isoformat() if record.get("assignment_start_date") else None,
                         "end_date": record.get("assignment_end_date").isoformat() if record.get("assignment_end_date") else None,
                         "status": "Действующее назначение" if aid else "Требуется уточнение",
                         "note": None if aid else "Нет действующего назначения за месяц."})
            row_cells = []
            for day_text in grid["days"]:
                day = date.fromisoformat(day_text)
                fresh = saved.get((aid, day)) if aid else None
                if fresh:
                    cell = {"employee_id": eid, "assignment_id": aid, "date": day_text,
                            "shift_code": fresh["shift_code"], "absence_code": fresh["absence_code"],
                            "hours": float(fresh["hours"]) if fresh["hours"] is not None else None,
                            "night_hours": float(fresh["night_hours"]) if fresh["night_hours"] is not None else None,
                            "shift_start_at": fresh["shift_start_at"].isoformat() if fresh["shift_start_at"] else None,
                            "shift_end_at": fresh["shift_end_at"].isoformat() if fresh["shift_end_at"] else None}
                elif aid and record.get("is_primary"):
                    cell = legacy_cells.get((eid, day_text))
                    if cell:
                        cell = {**cell, "assignment_id": aid}
                else:
                    cell = None
                row_cells.append(cell)
                if cell:
                    displayed_cells.append(cell)
            item["days_display"] = [_display_cell(cell) for cell in row_cells]
            item["totals"] = calculate_totals(row_cells, holidays=holiday_set)
            baseline = baselines.get(aid) if aid else None
            item["norm_hours"] = (round(float(baseline["hours"]) * len(working_days), 2)
                                  if baseline and baseline.get("hours") is not None and not baseline.get("absence_code") else None)
            item["deviation_hours"] = (round(item["totals"]["hours"] - item["norm_hours"], 2)
                                       if item["norm_hours"] is not None else None)
            employees.append(item)
    with engine.connect() as conn:
        roster_edit_available = conn.execute(text("SELECT current_database()")).scalar_one() == TEST_DATABASE
        overrides = (_overrides(conn, int(grid_row["grid_id"]) if grid_row else None)
                     if roster_edit_available else [])
        excluded_ids = set(excluded_for_month(conn, grid["unit_id"], first))
    override_by_key = {row["row_key"]: row for row in overrides}
    employees = [row for row in employees if not override_by_key.get(row["row_key"], {}).get("removed")]
    present_keys = {row["row_key"] for row in employees}
    for override in overrides:
        if (override["removed"] or override["row_key"] in present_keys
                or (override["employee_id"] is not None and int(override["employee_id"]) in excluded_ids)):
            continue
        aid = int(override["assignment_id"]) if override["assignment_id"] is not None else None
        eid = int(override["employee_id"]) if override["employee_id"] is not None else None
        row_cells = []
        for day_text in grid["days"]:
            fresh = saved.get((aid, date.fromisoformat(day_text))) if aid else None
            row_cells.append({"hours": float(fresh["hours"]) if fresh["hours"] is not None else None,
                              "night_hours": float(fresh["night_hours"]) if fresh["night_hours"] is not None else None,
                              "absence_code": fresh["absence_code"], "shift_code": fresh["shift_code"],
                              "shift_start_at": fresh["shift_start_at"].isoformat() if fresh["shift_start_at"] else None,
                              "shift_end_at": fresh["shift_end_at"].isoformat() if fresh["shift_end_at"] else None}
                             if fresh else None)
        employees.append({
            "employee_id": eid, "employee_name": override["employee_name"],
            "assignment_id": aid, "row_key": override["row_key"],
            "position_id": override["position_id"], "position_name": override["position_name"],
            "rate_raw": str(override["rate"]) if override["rate"] is not None else None,
            "start_date": override["start_date"].isoformat() if override["start_date"] else None,
            "end_date": override["end_date"].isoformat() if override["end_date"] else None,
            "row_number": 100000 + len(employees), "basis_index": None,
            "status": "Черновая строка" if override["is_draft"] else "Действующее назначение",
            "note": "Ожидает привязки назначения" if override["is_draft"] else None,
            "is_reference": bool(override["is_draft"]),
            "is_draft": bool(override["is_draft"]),
            "days_display": [_display_cell(cell) for cell in row_cells],
            "totals": calculate_totals(row_cells, holidays=holiday_set),
            "norm_hours": None, "deviation_hours": None,
        })
        present_keys.add(override["row_key"])
    employees = grouped_employee_rows(employees, name_key="employee_name",
                                      position_key="position_name", source_order_key="row_number")
    for index, employee in enumerate(employees, 1):
        employee["row_number"] = index
    approval = get_day_approvals(user, month)
    display_rows = with_august_reference_rows(user, month, grid["unit_id"], employees, kind="schedule")
    visible_rows = order_schedule_display_rows(display_rows if display_rows is not None else employees)
    return {**grid, "employees": employees, "cells": displayed_cells,
            "display_rows": visible_rows,
            "suppressed_absence_keys": [],
            "day_approvals": approval["days"],
            "roster_edit_available": roster_edit_available}


def export_schedule_view_xlsx(user: dict[str, Any], month: str, language: str = "ru") -> bytes:
    view = get_schedule_view(user, month)
    if language not in ("ru", "kk"):
        raise ValueError("Unsupported schedule language")
    wb = Workbook()
    sheet = wb.active
    sheet.title = f"График {month}" if language == "ru" else f"Кесте {month}"
    sheet.append([f"{view['unit_name']} — график за {month}" if language == "ru" else
                  f"{view['unit_name']} — {month} айының жұмыс кестесі"])
    append_schedule_header(sheet, len(view["days"]), language)
    previous_group = None
    previous_block = "Основной"
    for employee in view["display_rows"]:
        block = employee.get("block", "Основной")
        if block != previous_block:
            sheet.append(["Дополнительный блок — для сверки" if language == "ru" else "Қосымша блок — салыстыру үшін"])
            previous_group = None
            previous_block = block
        group = employee["position_group"] if language == "ru" else employee["position_group_kk"]
        if group != previous_group:
            append_schedule_group_header(sheet, group, len(view["days"]))
            previous_group = group
        append_schedule_row(sheet, {
            "row_number": employee["row_number"], "employee_name": employee["employee_name"],
            "position_name": employee["position_name"], "rate_raw": employee["rate_raw"],
            "days": employee["days_display"], "totals": employee["totals"],
            "basis_index": employee["basis_index"], "status": employee["status"],
            "note": employee["note"], "employee_id": employee["employee_id"],
        }, language)
    style_schedule_sheet(sheet, day_count=len(view["days"]), header_rows=[2], freeze_row=3)
    append_schedule_legend(sheet, language)
    check = wb.create_sheet("Сверка с данными" if language == "ru" else "Деректерді салыстыру")
    check.append(["№ строки", "Сотрудник", "ID сотрудника", "ID назначения", "ID должности",
                  "Должность", "Ставка / доля", "Статус", "Примечание", "Ревизия графика", "Год календаря"] if language == "ru" else
                 ["№ жол", "Қызметкер", "Қызметкер ID", "Тағайындау ID", "Лауазым ID",
                  "Лауазым", "Мөлшерлеме / үлес", "Мәртебе", "Ескертпе", "Кесте нұсқасы", "Күнтізбе жылы"])
    for employee in view["display_rows"]:
        check.append([employee["row_number"], employee["employee_name"], employee["employee_id"],
                      employee["assignment_id"], employee["position_id"], employee["position_name"],
                      employee["rate_raw"], employee["status"], employee["note"],
                      view["revision"], view.get("calendar_year")])
    check.freeze_panes = "C2"
    for letter, width in {"A": 14, "B": 40, "C": 18, "D": 18, "E": 18, "F": 36, "G": 18, "H": 28, "I": 60}.items():
        check.column_dimensions[letter].width = width
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
