"""Shared timesheet row presentation and month-independent totals."""
from __future__ import annotations

import re
import json
from pathlib import Path
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from app.services.cabinet_shift_math import full_shift_totals
from app.services.cabinet_timesheet_schedule_evidence import (
    approved_individual_days_off, off_days_for_row,
)
from app.services.schedule_absence_codes import absence_kind
from app.services.schedule_grid_layout import TOTAL_KEYS
from app.db.engine import engine
from sqlalchemy import text

TOTAL_LABELS = {
    "ru": ("Отработано дней", "Всего часов", "Ночные часы",
           "Часы в праздничные и выходные дни", "Административные дни",
           "Трудовой отпуск", "Больничный", "Командировка"),
    "kk": ("Барлық күні", "Барлық сағаттар", "Түнгі сағаттар",
           "Мереке және демалыс сағаттары", "Әкімшілік рұқсаты",
           "Кезекті еңбек демалысы", "Еңбекке жарамсыздық парағы", "Іссапар"),
}

_SPLIT_HOURS = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)\s*$")


def _number(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        return None


def _excel_number(value: Decimal | int | None) -> int | float | None:
    if value is None:
        return None
    numeric = Decimal(value)
    if numeric == 0:
        return None
    return int(numeric) if numeric == numeric.to_integral_value() else float(numeric)


def _is_percentage_mark(value: Any, day_number: int, source_percent_days: set[int]) -> bool:
    if day_number in source_percent_days:
        return True
    code = value.get("shift_code") if isinstance(value, dict) else value
    return isinstance(code, str) and code.strip().endswith("%")


def is_percentage_row(values: Iterable[Any], *, source_percent_days: Iterable[int] = ()) -> bool:
    """Treat confirmed fractional percentage marks as percentages, not hours."""
    percent_days = set(source_percent_days)
    has_percent = False
    for day_number, value in enumerate(values, 1):
        if _is_percentage_mark(value, day_number, percent_days):
            has_percent = True
            continue
        if isinstance(value, dict):
            numeric = _number(value.get("hours"))
            if numeric is None:
                numeric = _number(value.get("shift_code"))
        else:
            numeric = _number(value)
        if numeric is not None or isinstance(value, str) and _SPLIT_HOURS.fullmatch(value):
            return False
    return has_percent


def _holiday_hours(start: datetime, end: datetime, eligible_days: set[str]) -> Decimal:
    total = Decimal(0)
    day = start.date()
    while day <= end.date():
        day_text = day.isoformat()
        if day_text in eligible_days:
            left = max(start, datetime.combine(day, time.min))
            right = min(end, datetime.combine(day + timedelta(days=1), time.min))
            if right > left:
                total += Decimal(str((right - left).total_seconds())) / Decimal(3600)
        day += timedelta(days=1)
    return total


def calculate_row_totals(days: list[str], values: list[Any], *,
                         holidays: Iterable[str] | None,
                         individual_days_off: Iterable[str] = (),
                         source_percent_days: Iterable[int] = (),
                         percentage: bool = False) -> dict[str, int | float | None]:
    """Calculate each row from its own dated marks and approved schedule evidence."""
    if len(days) != len(values):
        raise ValueError("Day and cell counts differ")
    holiday_set = set(holidays or [])
    eligible_days = holiday_set | set(individual_days_off)
    percent_days = set(source_percent_days)
    counts = {key: 0 for key in ("admin_leave", "leave", "sick", "trip")}
    worked_days = 0
    hours = night = holiday_weekend = Decimal(0)
    any_work = False
    any_mark = False

    for day_text, value in zip(days, values):
        if value is None or value == "" or isinstance(value, dict) and not any(
                value.get(field) is not None and str(value[field]).strip()
                for field in ("hours", "shift_code", "absence_code", "shift_start_at", "shift_end_at")):
            continue
        any_mark = True
        worked_days += 1
        cell = value if isinstance(value, dict) else None
        code = (cell.get("absence_code") or cell.get("shift_code")) if cell else value
        kind = absence_kind(code) if isinstance(code, str) else None
        if kind is not None:
            counts[kind] += 1
            continue

        if percentage or _is_percentage_mark(value, int(day_text[-2:]), percent_days):
            continue

        start = end = None
        if cell:
            work = _number(cell.get("hours"))
            if cell.get("shift_start_at") and cell.get("shift_end_at"):
                start = datetime.fromisoformat(str(cell["shift_start_at"]))
                end = datetime.fromisoformat(str(cell["shift_end_at"]))
                if work is None:
                    work, _ = full_shift_totals(start, end)
            if work is None:
                work = _number(cell.get("shift_code"))
        elif isinstance(value, str):
            split = _SPLIT_HOURS.fullmatch(value)
            if split:
                work = _number(split.group(1))
            else:
                work = _number(value)
        else:
            work = _number(value)

        if work is None or work <= 0:
            continue
        any_work = True
        hours += work
        if work >= 10:
            night += 8
        if holidays is not None:
            if start and end:
                holiday_weekend += min(work, _holiday_hours(start, end, eligible_days))
            elif day_text in eligible_days:
                holiday_weekend += work

    if not any_mark:
        return dict.fromkeys(TOTAL_KEYS)
    return {
        "days": worked_days,
        "hours": None if percentage or not any_work else _excel_number(hours),
        "night": None if percentage or not any_work else _excel_number(night) or 0,
        "holiday_weekend": (None if percentage or not any_work or holidays is None
                            else _excel_number(holiday_weekend) or 0),
        **{key: _excel_number(value) for key, value in counts.items()},
    }


def reconcile_row_totals(calculated: dict[str, int | float | None],
                         manual: dict[str, Any] | None, *,
                         percentage: bool, calculation_source: str,
                         source_cells: dict[str, str] | None = None) -> tuple[dict[str, int | float | None], list[dict[str, Any]]]:
    """Prefer an unambiguous daily result, then a matched manual row total."""
    shown = {}
    audit = []
    source_cells = source_cells or {}
    for key in TOTAL_KEYS:
        computed = calculated.get(key)
        source_value = (manual or {}).get(key)
        if percentage and key in {"hours", "night", "holiday_weekend"}:
            shown[key] = None
            status = "percentage_no_hours"
            reason = "Процентная отметка задаёт дни доплаты, а не рабочие часы."
        elif computed is not None:
            shown[key] = computed
            if source_value is not None and _number(computed) != _number(source_value):
                status = "discrepancy"
                origin = ("сохранённого табеля" if calculation_source == "saved_timesheet"
                          else "справочной строки")
                reason = (f"По дневным отметкам {origin} рассчитано {computed}, а в ручной "
                          f"ячейке {source_cells.get(key) or '?'} указано {source_value}; "
                          "дневные значения не изменялись.")
            else:
                status = "calculated"
                reason = "Рассчитано по дневным отметкам."
        elif source_value is not None and calculation_source not in {
                "saved_timesheet", "saved_assignment_timesheet"} and calculated.get("days") is None:
            shown[key] = source_value
            status = "manual_fallback"
            reason = "Дневная разбивка для этого показателя отсутствует; взят подтверждённый итог той же строки."
        else:
            shown[key] = None
            status = "justified_blank"
            if key == "night":
                reason = "Нет числовых отработанных часов в дневных ячейках."
            elif key == "holiday_weekend":
                reason = "Нет отработанных часов или производственного календаря."
            else:
                reason = "Нет соответствующих дневных отметок и ручного итога."
        audit.append({"metric": key, "calculated": computed, "manual": source_value,
                      "shown": shown[key], "manual_cell": source_cells.get(key),
                      "status": status, "reason": reason})
    return shown, audit


def _identity(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _manual_source(data: dict) -> tuple[dict[int, dict], dict]:
    """Use the verified pilot workbook only in its TEST database and month."""
    if data.get("kind") == "timesheet_extra":
        return {}, {}
    files = {"2026-08": "hir1_aug2026_manual_totals.json",
             "2026-09": "hir1_sep2026_manual_totals.json"}
    filename = files.get(data["month"])
    if filename is None or int(data["unit_id"]) != 30:
        return {}, {}
    path = Path(__file__).resolve().parents[1] / "resources/pilots" / filename
    if not path.is_file():
        return {}, {}
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
            return {}, {}
    source = json.loads(path.read_text(encoding="utf-8"))
    if source.get("month") != data["month"] or int(source.get("unit_id", -1)) != int(data["unit_id"]):
        return {}, {}
    return {int(row["source_row"]): row for row in source["rows"]}, source


def _matching_manual(row: dict, candidate: dict | None) -> dict | None:
    if not candidate or not candidate.get("mapping_valid"):
        return None
    if _identity(row.get("employee_name")) != _identity(candidate.get("employee_name")):
        return None
    if candidate.get("assignment_id") is not None:
        if row.get("assignment_id") != candidate["assignment_id"]:
            return None
    elif _identity(row.get("position_name")) not in {
            _identity(candidate.get("position_name")), _identity(candidate.get("source_title"))}:
        return None
    if _identity(row.get("block", "Основной")) != _identity(candidate.get("block")):
        return None
    rate = row.get("rate_raw")
    if rate is not None:
        actual_rate = _number(rate)
        source_rate = _number(candidate.get("rate_raw"))
        if (actual_rate != source_rate if actual_rate is not None and source_rate is not None
                else _identity(rate) != _identity(candidate.get("rate_raw"))):
            return None
    return candidate


def _short_name(last: str | None, first: str | None, middle: str | None,
                fallback: str) -> str:
    if not (last and first):
        parts = fallback.split()
        if len(parts) < 2:
            return fallback
        last, first = parts[:2]
        middle = parts[2] if len(parts) > 2 else None
    return f"{last} {first[0]}." + (f" {middle[0]}." if middle else "")


def enrich_timesheet_grid(data: dict) -> dict:
    """Put exactly the same identity, rate and totals on screen and in XLSX."""
    rows = data["display_rows"]
    manual_rows, source = _manual_source(data)
    manual_by_assignment = {int(item["assignment_id"]): item for item in manual_rows.values()
                            if item.get("assignment_id") is not None}
    ids = sorted({int(row["employee_id"]) for row in rows if row.get("employee_id") is not None})
    card_names = {}
    assignment_rates = {}
    if ids:
        with engine.connect() as conn:
            card_names = {int(item["employee_id"]): item for item in conn.execute(text("""
                SELECT e.employee_id,p.last_name,p.first_name,p.middle_name
                FROM public.employees e LEFT JOIN public.persons p ON p.person_id=e.person_id
                WHERE e.employee_id = ANY(:ids)
            """), {"ids": ids}).mappings()}
            assignment_ids = sorted({int(row["assignment_id"]) for row in rows
                                     if row.get("assignment_id") is not None})
            if assignment_ids:
                assignment_rates = {int(item["assignment_id"]): item["rate"] for item in conn.execute(text("""
                    SELECT assignment_id,rate FROM public.person_assignments
                    WHERE assignment_id = ANY(:ids)
                """), {"ids": assignment_ids}).mappings()}
    cells = {(cell["employee_id"], cell["date"]): cell for cell in data["cells"]}
    assignment_cells = {(cell.get("row_key") or f'a:{cell["assignment_id"]}', cell["date"]): cell
                        for cell in data.get("assignment_cells", [])}
    suppressed = set(data.get("suppressed_absence_keys") or [])
    holidays = (data.get("included_holidays") or []
                if data.get("available_calendar_year") else None)
    with engine.connect() as conn:
        schedule_off = approved_individual_days_off(conn, data)
    seen = set()
    number = 0
    audit_rows = []
    matched_source_rows = set()
    for row in rows:
        employee_id = row.get("employee_id")
        # Some source-only reference rows have no employee card on TEST.
        identity = ("id", employee_id) if employee_id is not None else ("source", _identity(row["employee_name"]))
        if identity not in seen:
            number += 1
            seen.add(identity)
            row["display_number"] = number
        else:
            row["display_number"] = None
        card = card_names.get(int(employee_id)) if employee_id is not None else None
        row["short_name"] = _short_name(card.get("last_name") if card else None,
                                         card.get("first_name") if card else None,
                                         card.get("middle_name") if card else None,
                                         row["employee_name"])
        row["name_source"] = "card" if card and card.get("last_name") and card.get("first_name") else "source"
        row["personnel_number"] = None
        source_row = row.get("source_row")
        assignment_id = row.get("assignment_id")
        candidate = (None if str(row.get("row_key") or "").startswith("x:") else
                     manual_rows.get(int(source_row)) if source_row is not None else
                     manual_by_assignment.get(int(assignment_id)) if assignment_id is not None else None)
        matched = _matching_manual(row, candidate)
        if matched and matched.get("assignment_id") is not None:
            actual_rate = assignment_rates.get(int(matched["assignment_id"]))
            try:
                if actual_rate is None or Decimal(str(actual_rate)) != Decimal(str(matched["rate_raw"])):
                    matched = None
            except (InvalidOperation, TypeError, ValueError):
                matched = None
        if matched:
            matched_source_rows.add(int(matched["source_row"]))
        rate = row.get("rate_raw") if row.get("rate_raw") is not None else (
            matched.get("rate_raw") if matched else None)
        if matched and matched.get("percentage_days"):
            try:
                rate = f"{float(matched['rate_raw']) * 100:g}%"
            except (TypeError, ValueError):
                pass
        elif rate is not None:
            try:
                rate = float(rate)
            except (TypeError, ValueError):
                pass
        row["rate_display"] = rate
        if row.get("is_reference"):
            daily = (matched["daily_values"] if matched and row.get("repeat_display_only")
                     else row.get("days_display") or [None] * len(data["days"]))
            calculation_source = "manual_daily" if matched and row.get("repeat_display_only") else "reference_day_values"
        else:
            if row.get("is_secondary_timesheet"):
                row_key = row.get("row_key") or f"a:{assignment_id}"
                daily = [assignment_cells.get((row_key, day)) for day in data["days"]]
                calculation_source = "saved_assignment_timesheet"
            else:
                daily = [None if f"{employee_id}:{day}" in suppressed else cells.get((employee_id, day))
                         for day in data["days"]]
                calculation_source = "saved_timesheet"
        # Source dates describe imported reference rows. Saved cells are the
        # current truth and may have changed from a source percentage to hours.
        percent_days = (matched.get("percentage_days", [])
                        if matched and row.get("is_reference") else ())
        percentage = is_percentage_row(daily, source_percent_days=percent_days)
        calculated = calculate_row_totals(data["days"], daily, holidays=holidays,
                                          individual_days_off=off_days_for_row(data, row, schedule_off),
                                          source_percent_days=percent_days,
                                          percentage=percentage)
        shown, audit = reconcile_row_totals(
            calculated, matched.get("totals") if matched else None,
            percentage=percentage, calculation_source=calculation_source,
            source_cells=matched.get("total_cells") if matched else None)
        row["totals_display"] = shown
        for item in audit:
            item.update({"source_row": matched["source_row"] if matched else source_row,
                         "employee_name": row["employee_name"],
                         "position_name": row.get("position_name"), "rate": rate,
                         "block": row.get("block", "Основной"),
                         "repeat_display_only": bool(row.get("repeat_display_only")),
                         "calculation_source": calculation_source,
                         "manual_file": source.get("filename") if matched else None,
                         "manual_sheet": source.get("sheet") if matched else None,
                         "mapping_issue": (candidate is not None and matched is None) or
                         (bool(source) and source.get("month") == "2026-09" and matched is None)})
            if source.get("month") == "2026-09" and matched is None:
                item["reason"] = "Нет подтверждённой исходной строки для назначения. " + item["reason"]
        audit_rows.extend(audit)
    data["totals_audit"] = audit_rows
    source_only_audit = []
    if source.get("month") == "2026-09":
        for manual in manual_rows.values():
            if int(manual["source_row"]) in matched_source_rows:
                continue
            percentage = is_percentage_row(manual["daily_values"],
                                           source_percent_days=manual.get("percentage_days", []))
            calculated = calculate_row_totals(
                data["days"], manual["daily_values"], holidays=holidays,
                source_percent_days=manual.get("percentage_days", []),
                percentage=percentage)
            _, items = reconcile_row_totals(
                calculated, manual.get("totals"), percentage=percentage,
                calculation_source="source_only_daily", source_cells=manual.get("total_cells"))
            for item in items:
                item.update({"source_row": manual["source_row"],
                             "employee_name": manual["employee_name"],
                             "position_name": manual["source_title"],
                             "rate": manual["rate_raw"], "block": manual["block"],
                             "repeat_display_only": False,
                             "calculation_source": "source_only_daily",
                             "manual_file": source["filename"],
                             "manual_sheet": source["sheet"],
                             "mapping_issue": True})
                item["reason"] = "Нет отдельного назначения и строки табеля TEST. " + item["reason"]
            source_only_audit.extend(items)
    data["source_only_audit"] = source_only_audit
    return data
