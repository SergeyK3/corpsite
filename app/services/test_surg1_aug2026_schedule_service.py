"""TEST-only Surgery 1 schedule layout and native Excel export.

Unposted visual marks retain the manual row and value kind. They never enter
the assignment-cell transfer or payroll calculation.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date
import calendar
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import grouped_employee_rows
from app.services.test_surg1_timesheet_reconciliation_service import _authorize
from app.services.schedule_grid_layout import (
    TOTAL_HEADERS, TOTAL_EXPLANATIONS, TOTAL_KEYS, append_schedule_header, append_schedule_group_header, append_schedule_legend, append_schedule_row,
    calculate_totals, style_schedule_sheet,
)


UNIT_ID = 30
MONTH = date(2026, 8, 1)
PROTECTED_IDS = {114, 115, 116, 119}
DATASET = "TEST-SURG1-AUG2026-SCHEDULE"
SOURCE = Path(__file__).resolve().parents[1] / "resources/pilots/hir1_aug2026_rows.json"
PENDING_REASONS = {
    64: "Дополнительное назначение санитарки перевязочной 0,5 и основание не подтверждены.",
    65: "Для «н.і.у.» не подтверждены числовая ставка и способ учёта часов.",
    66: "Нет подтверждённого основания и периода замещения на 25%.",
    67: "Нет подтверждённого основания и периода замещения на 0,5.",
    68: "Карточка не оформлена: «н.і.у.» не задаёт числовую ставку.",
    69: "Нет оформленной карточки получателя и подтверждённого основания замещения.",
    70: "Карточка не оформлена: «н.і.у.» не задаёт числовую ставку.",
    71: "Нет оформленной карточки получателя и подтверждённого основания замещения.",
    72: "Карточка не оформлена: «н.і.у.» не задаёт числовую ставку.",
    73: "Нет оформленной карточки получателя и подтверждённого основания замещения.",
    74: "Нет оформленной карточки получателя и подтверждённого основания замещения.",
    75: "Нет подтверждённого ИИН получателя и основания замещения.",
    96: "Нет доли ставки, основания и точного периода замещения; строка не связана с верхним начислением.",
    101: "Нет подтверждённого ИИН; не согласованы самостоятельность 0,5, основание и период замещения.",
}


def _source_rows() -> list[dict[str, Any]]:
    if not SOURCE.is_file():
        raise HTTPException(404, "Surgery 1 pilot source is not installed on this environment")
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    rows = data["rows"]
    if data["month"] != "2026-08" or data["unit_id"] != UNIT_ID or len(rows) != 79:
        raise RuntimeError("Invalid Surgery 1 pilot source")
    if Counter(row["block"] for row in rows) != {"Основной": 66, "Дополнительный": 13}:
        raise RuntimeError("Invalid Surgery 1 source blocks")
    if sum(bool(row["repeat_display_only"]) for row in rows) != 11:
        raise RuntimeError("Invalid Surgery 1 linked rows")
    return rows


def _rate(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        return None


def get_schedule(user: dict[str, Any], month: str = "2026-08") -> dict[str, Any]:
    if month not in {"2026-08", "2026-09"}:
        raise HTTPException(422, "Для пилотного порядка доступны август и сентябрь 2026.")
    first = date.fromisoformat(month + "-01")
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    is_august = month == "2026-08"
    with engine.connect() as conn:
        _authorize(conn, user)
        unit = conn.execute(text("SELECT name FROM public.org_units WHERE unit_id=:id"), {"id": UNIT_ID}).scalar_one_or_none()
        if not unit or "Хирург" not in unit:
            raise HTTPException(409, "Подразделение ID 30 не совпадает с Хирургией 1.")
        calendar_row = conn.execute(text("SELECT holidays FROM public.production_calendars WHERE year=:year"),
                                    {"year": first.year}).mappings().first()
        calendar_entries = calendar_row["holidays"] if calendar_row else []
        people = conn.execute(text("""
            SELECT e.employee_id,e.person_id,e.full_name,e.org_unit_id,
                   pa.assignment_id,pa.position_id,pa.rate,pa.is_primary
            FROM public.employees e
            LEFT JOIN public.person_assignments pa ON pa.person_id=e.person_id
              AND pa.org_unit_id=:unit AND pa.active_flag IS TRUE
              AND pa.lifecycle_status='active' AND pa.start_date<=:month_end
              AND (pa.end_date IS NULL OR pa.end_date>=:month_start)
            WHERE e.org_unit_id=:unit AND e.is_active IS TRUE
              AND (e.date_from IS NULL OR e.date_from<=:month_end)
              AND (e.date_to IS NULL OR e.date_to>=:month_start)
        """), {"unit": UNIT_ID, "month_start": first, "month_end": last}).mappings().all()
        if is_august:
            grid = conn.execute(text("""
                SELECT grid_id,revision FROM public.cabinet_month_grids
                WHERE org_unit_id=:unit AND month_start=:month AND kind='schedule'
            """), {"unit": UNIT_ID, "month": first}).mappings().first()
            if grid:
                saved = conn.execute(text("""
                    SELECT work_date,employee_id,assignment_id,hours,absence_code,shift_code,
                           night_hours,shift_start_at,shift_end_at
                    FROM public.cabinet_schedule_assignment_cells WHERE grid_id=:grid
                """), {"grid": int(grid["grid_id"])}).mappings().all()
            else:
                saved = conn.execute(text("""
                    SELECT source_row,work_date,employee_id,assignment_id,hours,absence_code
                    FROM public.test_surg1_aug2026_schedule_cells
                    WHERE dataset_key=:dataset ORDER BY source_row,work_date
                """), {"dataset": DATASET}).mappings().all()
            visual = conn.execute(text("""
                SELECT source_row,work_date,employee_id,value_kind,hours,absence_code,percent,
                       source_value,source_cell
                FROM public.test_surg1_aug2026_visual_marks
                WHERE dataset_key=:dataset ORDER BY source_row,work_date
            """), {"dataset": DATASET}).mappings().all()
            revision = int(grid["revision"]) if grid else 0
            approved = {row["work_date"].day: bool(row["approved"]) for row in conn.execute(text("""
                SELECT work_date,approved FROM public.cabinet_schedule_day_approvals WHERE grid_id=:grid
            """), {"grid": int(grid["grid_id"])}).mappings()} if grid else {}
            legacy_saved = []
        else:
            visual = []
            grid = conn.execute(text("""
                SELECT grid_id,revision FROM public.cabinet_month_grids
                WHERE org_unit_id=:unit AND month_start=:month AND kind='schedule'
            """), {"unit": UNIT_ID, "month": first}).mappings().first()
            saved = conn.execute(text("""
                SELECT work_date,employee_id,assignment_id,hours,absence_code,shift_code,
                       night_hours,shift_start_at,shift_end_at
                FROM public.cabinet_schedule_assignment_cells WHERE grid_id=:grid
            """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
            legacy_saved = conn.execute(text("""
                SELECT work_date,employee_id,hours,absence_code,shift_code,night_hours,
                       shift_start_at,shift_end_at FROM public.cabinet_grid_cells WHERE grid_id=:grid
            """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
            revision = int(grid["revision"]) if grid else 0
            approved = {row["work_date"].day: bool(row["approved"]) for row in conn.execute(text("""
                SELECT work_date,approved FROM public.cabinet_schedule_day_approvals WHERE grid_id=:grid
            """), {"grid": int(grid["grid_id"])}).mappings()} if grid else {}
            baseline = {int(row["assignment_id"]): Decimal(str(row["hours"])) for row in conn.execute(text("""
                SELECT assignment_id,hours FROM public.test_surg1_aug2026_schedule_cells
                WHERE dataset_key=:dataset AND work_date='2026-08-31' AND hours>0
            """), {"dataset": DATASET}).mappings()}
            holidays = {item["date"] for item in calendar_entries if item.get("included") == 1}
            working_count = sum((first.replace(day=day).weekday() < 5 and
                                 first.replace(day=day).isoformat() not in holidays)
                                for day in range(1, last.day + 1))
    cells: dict[int, dict[int, dict[str, Any]]] = defaultdict(dict)
    saved_by_assignment: dict[int, dict[int, dict[str, Any]]] = defaultdict(dict)
    visual_cells: dict[int, dict[int, dict[str, Any]]] = defaultdict(dict)
    if is_august:
        for item in saved:
            if grid:
                saved_by_assignment[int(item["assignment_id"])][item["work_date"].day] = dict(item)
            else:
                cells[int(item["source_row"])][item["work_date"].day] = dict(item)
        for item in visual:
            visual_cells[int(item["source_row"])][item["work_date"].day] = dict(item)
    employees: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for item in people:
        row = dict(item)
        employees[row["full_name"]][int(row["employee_id"])].append(row)

    result = []
    for source in _source_rows():
        row = {key: value for key, value in source.items() if key != "manual_days"}
        matches = employees.get(row["final_name"], {})
        employee_id = next(iter(matches)) if len(matches) == 1 else None
        if employee_id in PROTECTED_IDS:
            raise HTTPException(409, "Защищённая тестовая карточка попала в состав графика.")
        assignments = matches.get(employee_id, []) if employee_id else []
        confirmed = None
        if row["block"] == "Основной" and row["excel_row"] == row["primary_source_row"]:
            found = [a for a in assignments if a["is_primary"] and a["position_id"] == row["position_id"]
                     and _rate(a["rate"]) == _rate(row["rate_raw"]) and _rate(row["rate_raw"]) is not None]
            if len(found) == 1:
                confirmed = found[0]
        row["employee_id"] = employee_id
        row["assignment_id"] = int(confirmed["assignment_id"]) if confirmed else None
        if is_august and grid and confirmed:
            cells[row["excel_row"]] = saved_by_assignment.get(int(confirmed["assignment_id"]), {})
        row["visual_only"] = False
        if row["repeat_display_only"]:
            row["status"] = "Повторное отображение — без повторного начисления"
            row["note"] = f"Основание верхнего блока {row['basis_index']}; строка {row['linked_main_source_row']}."
        elif confirmed:
            row["status"] = "Основное назначение TEST"
            row["note"] = ("Дата 01.08.2026 — техническая дата пилота TEST. Дневные отметки перенесены; основания начислений не создавались."
                           if is_august else "Черновик сентября TEST; исходная клетка — 31.08.2026. Основания начислений не создавались.")
        elif len(matches) > 1:
            row["status"] = "Требуется уточнение"
            row["note"] = "Неоднозначное совпадение карточек; начисление не выполняется."
        elif not employee_id:
            row["status"] = "Требуется уточнение"
            row["note"] = "Карточка не загружена; требуется кадровое решение."
        else:
            row["status"] = "Требуется уточнение"
            row["note"] = "Назначение или основание для этой строки не подтверждено; начисление не выполняется."
        if row["basis_index"] == "пс_хирургия1_09":
            row["note"] += " 25%: августовская отметка 31.08.2026, межмесячная 11.09.2026; окончание неизвестно."
        if row["excel_row"] in PENDING_REASONS and not row["repeat_display_only"]:
            row["status"] = "Требуется уточнение"
            row["note"] = PENDING_REASONS[row["excel_row"]]
        row_visual = visual_cells.get(row["excel_row"], {}) if is_august else {}
        if row_visual:
            if confirmed or row["repeat_display_only"] or not employee_id:
                raise HTTPException(409, "Визуальная отметка попала в подтверждённое или несопоставленное назначение.")
            if any(int(cell["employee_id"]) != employee_id for cell in row_visual.values()):
                raise HTTPException(409, "Визуальная отметка относится к другой карточке.")
            row["visual_only"] = True
            kinds = {cell["value_kind"] for cell in row_visual.values()}
            if kinds == {"PERCENT"}:
                row["status"] = "Процент из табеля — без начисления"
                row["note"] = "Отметки сохранены отдельно от часов; основание и вид доплаты требуют согласования. В табель не переносится."
            else:
                row["status"] = "Отметки для сверки — назначение не оформлено"
                row["note"] = "Часы/коды видны в графике TEST по исходной строке. До оформления назначения в табель не переносится."
        if not is_august and confirmed:
            for item in saved:
                if int(item["assignment_id"]) == int(confirmed["assignment_id"]):
                    cells[row["excel_row"]][item["work_date"].day] = dict(item)
            for item in legacy_saved:
                if int(item["employee_id"]) == employee_id:
                    cells[row["excel_row"]].setdefault(item["work_date"].day,
                        {**dict(item), "assignment_id": int(confirmed["assignment_id"])})
        row["days"] = [None] * last.day
        row["hours_total"] = None
        row["night_hours_total"] = None
        row["norm_hours"] = (float(baseline[int(confirmed["assignment_id"])] * working_count)
                             if not is_august and confirmed and int(confirmed["assignment_id"]) in baseline else None)
        row["deviation_hours"] = None
        row["totals"] = {key: None for key in TOTAL_KEYS}
        if confirmed or row_visual:
            total = Decimal(0)
            selected = cells.get(row["excel_row"], {}) if confirmed else row_visual
            for day, cell in selected.items():
                if confirmed and (int(cell["employee_id"]) != employee_id or int(cell["assignment_id"]) != row["assignment_id"]):
                    raise HTTPException(409, "Сохранённая клетка не соответствует назначению сотрудника.")
                if cell["hours"] is not None:
                    total += Decimal(str(cell["hours"]))
                    row["days"][day - 1] = float(cell["hours"])
                elif cell.get("value_kind") == "PERCENT":
                    row["days"][day - 1] = f"{Decimal(str(cell['percent'])).normalize():f}%"
                else:
                    row["days"][day - 1] = cell["absence_code"] or cell.get("shift_code")
            percent_only = bool(row_visual) and all(cell["value_kind"] == "PERCENT" for cell in selected.values())
            row["hours_total"] = None if percent_only else float(total)
            if row["norm_hours"] is not None:
                row["deviation_hours"] = float(total - Decimal(str(row["norm_hours"])))
            day_cells = []
            for day in range(1, last.day + 1):
                saved_cell = selected.get(day)
                day_cells.append({"hours": saved_cell["hours"], "absence_code": saved_cell["absence_code"],
                                  "night_hours": saved_cell.get("night_hours"),
                                  "shift_start_at": saved_cell.get("shift_start_at"),
                                  "shift_end_at": saved_cell.get("shift_end_at")}
                                 if saved_cell else None)
            row["totals"] = calculate_totals(day_cells, holidays=None)
            if percent_only:
                row["totals"]["days"] = source["manual_totals"].get("days")
                row["totals"]["hours"] = None
            row["night_hours_total"] = row["totals"]["night"]
            if is_august and not percent_only:
                manual_totals = source["manual_totals"]
                changed = [key for key in ("days", "hours", "admin_leave", "leave", "sick", "trip")
                           if Decimal(str(row["totals"][key] or 0)) != (_rate(manual_totals[key]) or Decimal(0))]
                if changed:
                    row["note"] += " Отличается от ручного табеля: " + ", ".join(changed) + "."
        result.append(row)
    main_rows = [row for row in result if row["block"] == "Основной"]
    extra_rows = [row for row in result if row["block"] == "Дополнительный"]
    for row in result:
        row["group_position_name"] = row["position_name"] or row["source_title"]
    result = (grouped_employee_rows(main_rows, name_key="final_name", position_key="group_position_name",
                                    source_order_key="excel_row") +
              grouped_employee_rows(extra_rows, name_key="final_name", position_key="group_position_name",
                                    source_order_key="excel_row"))
    if any(row["employee_id"] in PROTECTED_IDS for row in result):
        raise HTTPException(409, "Защищённая тестовая карточка попала в состав графика.")
    filled = [row for row in result if any(value is not None for value in row["days"])]
    unresolved = []
    if is_august:
        by_source_row = {row["excel_row"]: row for row in result}
        for source in _source_rows():
            if source["repeat_display_only"]:
                continue
            target = by_source_row[source["excel_row"]]
            for day, raw in enumerate(source["manual_days"], 1):
                if raw is None or str(raw).strip() == "" or target["days"][day - 1] is not None:
                    continue
                reason = ("Нет действующей карточки сотрудника в TEST." if target["employee_id"] is None else
                          "Не подтверждены числовая ставка и способ учёта «н.і.у.»." if _rate(source["rate_raw"]) is None else
                          "Для строки не установлен однозначный вид часов или процента." if source["excel_row"] == 52 else
                          "Неизвестное обозначение «Ауыстырылды»." if str(raw).strip() == "Ауыстырылды" else
                          target["note"])
                unresolved.append({"block": source["block"], "source_row": source["excel_row"],
                                   "source_cell": f"{get_column_letter(day + 4)}{source['excel_row']}",
                                   "employee_name": source["final_name"], "source_title": source["source_title"],
                                   "source_value": raw, "reason": reason})
    return {"month": month, "unit_id": UNIT_ID, "unit_name": unit, "rows": result,
            "included_holidays": sorted(item["date"] for item in calendar_entries if item.get("included") == 1),
            "working_weekend_dates": sorted(item["date"] for item in calendar_entries
                                            if item.get("working_day") is True or item.get("day_type") == "working"),
            "revision": revision, "day_approvals": [approved.get(day, False) for day in range(1, last.day + 1)],
            "main_count": 66, "additional_count": 13, "linked_count": 11,
            "filled_rows": len(filled), "filled_cells": sum(sum(v is not None for v in row["days"]) for row in filled),
            "hours_total": float(sum((Decimal(str(row["hours_total"])) for row in filled if row["hours_total"] is not None), Decimal(0))),
            "posted_hours_total": float(sum((Decimal(str(row["hours_total"])) for row in filled
                                             if row["assignment_id"] is not None and row["hours_total"] is not None), Decimal(0))),
            "unresolved": unresolved,
            "unknown_marks": [],
            "saved_grid": bool(saved), "timesheet_created": False}


def export_schedule_xlsx(user: dict[str, Any], language: str = "ru", month: str = "2026-08") -> bytes:
    data = get_schedule(user, month)
    if language not in ("ru", "kk"):
        raise ValueError("Unsupported schedule language")
    wb = Workbook()
    sheet = wb.active
    day_count = len(data["day_approvals"])
    sheet.title = ("График август 2026" if language == "ru" else "Кесте тамыз 2026") if month == "2026-08" else (
        "График сентябрь 2026" if language == "ru" else "Кесте қыркүйек 2026")
    sheet.append([("Хирургия 1 — август 2026, TEST. Визуальные отметки без назначения и проценты не переносятся в табель; зарплата не рассчитана."
                   if language == "ru" else "Хирургия 1 — 2026 жылғы тамыз, TEST. Тағайындаусыз белгілер мен пайыздар табельге көшірілмейді; жалақы есептелмеген.")
                  if month == "2026-08" else ("Хирургия 1 — черновик сентября 2026, TEST. Утверждённые дни отмечены ниже."
                                              if language == "ru" else "Хирургия 1 — 2026 жылғы қыркүйек жобасы, TEST. Бекітілген күндер төменде көрсетілген.")])
    sheet.append(["Основной блок — 66 строк" if language == "ru" else "Негізгі блок — 66 жол"])
    append_schedule_header(sheet, day_count, language)
    previous_group = None
    header_rows = [3]
    for i, row in enumerate(data["rows"]):
        if i == 66:
            sheet.append([])
            sheet.append(["Дополнительный блок — 13 строк; 11 ссылок на верхний блок без повторного начисления"
                          if language == "ru" else "Қосымша блок — 13 жол; жоғарғы блокқа 11 сілтеме, қайта есептелмейді"])
            append_schedule_header(sheet, day_count, language)
            header_rows.append(sheet.max_row)
            previous_group = None
        group = row["position_group"] if language == "ru" else row["position_group_kk"]
        if group != previous_group:
            append_schedule_group_header(sheet, group, day_count)
            previous_group = group
        append_schedule_row(sheet, {
            "row_number": row["excel_row"], "employee_name": row["final_name"],
            "position_name": row["position_name"] or row["source_title"],
            "rate_raw": row["rate_raw"], "days": row["days"], "totals": row["totals"],
            "basis_index": row["basis_index"], "status": row["status"], "note": row["note"],
            "employee_id": row["employee_id"],
        }, language)
    style_schedule_sheet(sheet, day_count=day_count, header_rows=header_rows, freeze_row=4)
    sheet.append([])
    sheet.append(["День утверждён" if language == "ru" else "Күн бекітілді", None, None, None,
                  *[1 if approved else 0 for approved in data["day_approvals"]]])
    append_schedule_legend(sheet, language)

    if month != "2026-08":
        source = wb.create_sheet("Источники черновика" if language == "ru" else "Жоба дереккөздері")
        source.append(["№ строки", "Сотрудник", "ID сотрудника", "ID назначения", "Источник", "Статус", "Примечание"]
                      if language == "ru" else ["№ жол", "Қызметкер", "Қызметкер ID", "Тағайындау ID", "Дереккөз", "Мәртебе", "Ескертпе"])
        for row in data["rows"]:
            source.append([row["excel_row"], row["final_name"], row["employee_id"], row["assignment_id"],
                           "31.08.2026 / табель август.xlsx", row["status"], row["note"]])
        out = BytesIO()
        wb.save(out)
        return out.getvalue()

    source_rows = _source_rows()
    manual = wb.create_sheet("Сверка с источником" if language == "ru" else "Дереккөзбен салыстыру")
    manual.append(["Источник: табель август.xlsx → вкладка « Хир 1»; исходные отметки и итоги не являются начислениями Corpsite."
                   if language == "ru" else "Дереккөз: табель август.xlsx → « Хир 1» парағы; бастапқы белгілер мен қорытындылар Corpsite есептеулері емес."])
    manual.append((["Блок", "№ строки", "ФИО в табеле", "Итоговое ФИО", "Должность в табеле", "Должность Corpsite",
                    "Ставка / доля", "ID должности", "ID сотрудника", "ID назначения", "Связь с верхней строкой",
                    "Индекс", "Статус", "Примечание"] if language == "ru" else
                   ["Блок", "№ жол", "Табельдегі аты-жөні", "Қорытынды аты-жөні", "Табельдегі лауазым", "Corpsite лауазымы",
                    "Мөлшерлеме / үлес", "Лауазым ID", "Қызметкер ID", "Тағайындау ID", "Жоғарғы жолмен байланыс",
                    "Индекс", "Мәртебе", "Ескертпе"]) + list(range(1, 32)) + list(TOTAL_HEADERS if language == "ru" else TOTAL_EXPLANATIONS["kk"]))
    by_row = {row["excel_row"]: row for row in data["rows"]}
    for source in source_rows:
        row = by_row[source["excel_row"]]
        manual.append([source["block"], source["excel_row"], source["source_name"], source["final_name"],
                       source["source_title"], source["position_name"], source["rate_raw"], source["position_id"],
                       row["employee_id"], row["assignment_id"], source["linked_main_source_row"],
                       source["basis_index"], row["status"], row["note"]] + source["manual_days"]
                      + [source["manual_totals"].get(key) for key in TOTAL_KEYS])
    unresolved_sheet = wb.create_sheet("Не перенесено" if language == "ru" else "Көшірілмегендер")
    unresolved_sheet.append(["Блок", "№ строки", "Ячейка источника", "Сотрудник", "Строка табеля",
                             "Исходная отметка", "Причина"] if language == "ru" else
                            ["Блок", "№ жол", "Бастапқы ұяшық", "Қызметкер", "Табель жолы",
                             "Бастапқы белгі", "Себеп"])
    for item in data["unresolved"]:
        unresolved_sheet.append([item["block"], item["source_row"], item["source_cell"],
                                 item["employee_name"], item["source_title"], item["source_value"],
                                 item["reason"]])
    check = wb.create_sheet("Сверка итогов" if language == "ru" else "Қорытындыларды салыстыру")
    check.append(["№ строки", "Сотрудник", "ID назначения", "Часы Corpsite", "Часы ручного табеля", "Разница",
                  "Ночные ручного табеля", "Часы праздников и выходных вручную", "Примечание"] if language == "ru" else
                 ["№ жол", "Қызметкер", "Тағайындау ID", "Corpsite сағаттары", "Қол табелінің сағаттары", "Айырма",
                  "Қол табеліндегі түнгі сағаттар", "Мереке және демалыс сағаттары", "Ескертпе"])
    source_by_row = {row["excel_row"]: row for row in source_rows}
    for row in data["rows"]:
        if row["assignment_id"] is None and not row["visual_only"]:
            continue
        manual_total = source_by_row[row["excel_row"]]["manual_total_hours"]
        manual_night = source_by_row[row["excel_row"]]["manual_night_hours"]
        check.append([row["excel_row"], row["final_name"], row["assignment_id"],
                      row["hours_total"], manual_total,
                      (float(Decimal(str(row["hours_total"])) - (_rate(manual_total) or Decimal(0)))
                       if row["hours_total"] is not None else None),
                      manual_night, source_by_row[row["excel_row"]]["manual_totals"]["holiday_weekend"],
                      ("Визуальная строка без назначения: в табель и начисление не переносится. " if row["visual_only"] else "")
                      + "Ночные и праздничные часы по датам не выводятся без подтверждённой разбивки смен."])
    check.append(["ИТОГО", None, None, data["hours_total"],
                  float(sum((_rate(source_by_row[row["excel_row"]]["manual_total_hours"]) or Decimal(0))
                            for row in data["rows"] if row["assignment_id"] is not None or row["visual_only"])), 0, None, None,
                  f"Строк: {data['filled_rows']}; клеток: {data['filled_cells']}; из них подтверждённые часы: {data['posted_hours_total']}; нижний блок не суммируется повторно."])
    for tab in (manual, check, unresolved_sheet):
        tab.sheet_view.showGridLines = False
        tab.freeze_panes = "E3" if tab == manual else "A2"
        tab.column_dimensions["A"].width = 22
        tab.column_dimensions["B"].width = 15
        tab.column_dimensions["C"].width = 37
        tab.column_dimensions["D"].width = 37
        tab.column_dimensions["E"].width = 32
        tab.column_dimensions["F"].width = 16
        for col in range(7, tab.max_column + 1):
            tab.column_dimensions[get_column_letter(col)].width = 14 if col <= 13 else 5
        header_rows = (2,) if tab == manual else (1,)
        for r in header_rows:
            for cell in tab[r]:
                cell.fill = PatternFill("solid", fgColor="193B5B")
                cell.font = Font(bold=True, color="FFFFFF")
                cell.alignment = Alignment(wrap_text=True)
        for row in tab:
            for cell in row:
                if cell.column <= 13:
                    cell.alignment = Alignment(vertical="center", wrap_text=True)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()
