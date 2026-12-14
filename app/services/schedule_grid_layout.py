"""Shared schedule column order, confirmed totals and XLSX row layout."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.schedule_absence_codes import DISPLAY_CODES, absence_kind, display_absence_code


TOTAL_KEYS = ("days", "hours", "night", "holiday_weekend", "admin_leave", "leave", "sick", "trip")
TOTAL_HEADERS = (
    "Всего дней", "Всего часов", "Ночные часы", "Часы в праздники и выходные",
    "Административное разрешение / отпуск без содержания", "Трудовой отпуск", "Больничный", "Командировка",
)
PREFIX_HEADERS = ("№ строки", "Сотрудник", "Должность", "Ставка / доля")
SUFFIX_HEADERS = ("Индекс", "Статус", "Примечание")
TOTAL_SHORT = {
    "ru": ("Дни", "Часы", "Ночные", "Празд./вых.", "Обс", "О", "Б", "К"),
    "kk": ("Күн", "Сағ.", "Түнгі", "Мер./дем.", "ЖСД", "ЕД", "ЕЖ", "ІС"),
}
TOTAL_EXPLANATIONS = {
    "ru": ("Всего дней", "Всего часов", "Ночные часы", "Часы в праздники и выходные",
           "Отпуск без содержания / административное разрешение", "Трудовой отпуск", "Больничный", "Командировка"),
    "kk": ("Барлық күн", "Барлық сағат", "Түнгі сағаттар", "Мереке және демалыс күндеріндегі сағаттар",
           "Жалақы сақталмайтын демалыс / әкімшілік рұқсат", "Еңбек демалысы", "Еңбекке жарамсыздық", "Іссапар"),
}
PREFIX_LABELS = {
    "ru": PREFIX_HEADERS,
    "kk": ("№ жол", "Қызметкер", "Лауазым", "Мөлшерлеме / үлес"),
}
SUFFIX_LABELS = {
    "ru": SUFFIX_HEADERS,
    "kk": ("Индекс", "Мәртебе", "Ескертпе"),
}
def _decimal(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _holiday_shift_hours(cell: dict[str, Any], holidays: set[str]) -> Decimal:
    start = datetime.fromisoformat(str(cell["shift_start_at"]))
    end = datetime.fromisoformat(str(cell["shift_end_at"]))
    total = Decimal(0)
    day = start.date()
    while day <= end.date():
        if day.weekday() >= 5 or day.isoformat() in holidays:
            left = max(start, datetime.combine(day, time.min))
            right = min(end, datetime.combine(day + timedelta(days=1), time.min))
            if right > left:
                total += Decimal(str((right - left).total_seconds())) / Decimal(3600)
        day += timedelta(days=1)
    return total.quantize(Decimal("0.01"))


def calculate_totals(day_cells: list[dict[str, Any] | None], *, holidays: set[str] | None) -> dict[str, int | float | None]:
    """Keep night/holiday totals blank when worked shifts lack confirming detail."""
    worked = [cell for cell in day_cells if cell and cell.get("hours") is not None and _decimal(cell["hours"]) > 0]
    hours = sum((_decimal(cell["hours"]) or Decimal(0) for cell in day_cells if cell), Decimal(0))
    codes = [str(cell["absence_code"]).strip() for cell in day_cells if cell and cell.get("absence_code")]
    night = (sum((_decimal(cell["night_hours"]) or Decimal(0) for cell in worked), Decimal(0))
             if all(cell.get("night_hours") is not None for cell in worked) else None)
    holiday_weekend = (sum((_holiday_shift_hours(cell, holidays or set()) for cell in worked), Decimal(0))
                       if holidays is not None and all(cell.get("shift_start_at") and cell.get("shift_end_at") for cell in worked)
                       else None)
    return {
        "days": len(worked), "hours": float(hours),
        "night": float(night) if night is not None else None,
        "holiday_weekend": float(holiday_weekend) if holiday_weekend is not None else None,
        "admin_leave": sum(absence_kind(code) == "admin_leave" for code in codes),
        "leave": sum(absence_kind(code) == "leave" for code in codes),
        "sick": sum(absence_kind(code) == "sick" for code in codes),
        "trip": sum(absence_kind(code) == "trip" for code in codes),
    }


def schedule_headers(day_count: int, language: str = "ru") -> list[str | int]:
    if language not in TOTAL_SHORT:
        raise ValueError("Unsupported schedule language")
    return [*PREFIX_LABELS[language], *range(1, day_count + 1), *TOTAL_SHORT[language],
            *SUFFIX_LABELS[language], "ID сотрудника" if language == "ru" else "Қызметкер ID"]


def append_schedule_header(sheet, day_count: int, language: str = "ru") -> None:
    sheet.append(schedule_headers(day_count, language))


def append_schedule_group_header(sheet, name: str, day_count: int) -> None:
    """One visible group row shared by regular and pilot schedule exports."""
    sheet.append([name])
    row = sheet.max_row
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=day_count + 15)
    cell = sheet.cell(row, 1)
    cell.fill = PatternFill("solid", fgColor="1E4A72")
    cell.font = Font(bold=True, color="FFFFFF")


def append_schedule_legend(sheet, language: str = "ru") -> None:
    if language not in TOTAL_SHORT:
        raise ValueError("Unsupported schedule language")
    sheet.append([])
    sheet.append(["Расшифровка итогов" if language == "ru" else "Қорытындылардың түсіндірмесі"])
    sheet.append(["Сокращение" if language == "ru" else "Қысқарту",
                  "Значение" if language == "ru" else "Мағынасы"])
    for short, explanation in zip(TOTAL_SHORT[language], TOTAL_EXPLANATIONS[language]):
        sheet.append([short, explanation])
    sheet.append([])
    sheet.append(["Коды дневных клеток" if language == "ru" else "Күндік ұяшық кодтары"])
    for kind, meaning in (("leave", "Трудовой отпуск" if language == "ru" else "Еңбек демалысы"),
                          ("sick", "Больничный" if language == "ru" else "Еңбекке жарамсыздық"),
                          ("admin_leave", "Отпуск без содержания" if language == "ru" else "Жалақы сақталмайтын демалыс"),
                          ("trip", "Командировка" if language == "ru" else "Іссапар")):
        sheet.append([DISPLAY_CODES[language][kind], meaning])


def append_schedule_row(sheet, row: dict[str, Any], language: str = "ru") -> None:
    totals = row.get("totals") or {}
    sheet.append([
        row["row_number"], row["employee_name"], row.get("position_name"), row.get("rate_raw"),
        *(display_absence_code(value, language) if isinstance(value, str) else value for value in row["days"]),
        *(totals.get(key) for key in TOTAL_KEYS),
        row.get("basis_index"), row.get("status"), row.get("note"), row.get("employee_id"),
    ])


def style_schedule_sheet(sheet, *, day_count: int, header_rows: list[int], freeze_row: int) -> None:
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = f"E{freeze_row}"
    sheet.column_dimensions["A"].width = 14
    sheet.column_dimensions["B"].width = 40
    sheet.column_dimensions["C"].width = 32
    sheet.column_dimensions["D"].width = 16
    for col in range(5, 5 + day_count):
        sheet.column_dimensions[get_column_letter(col)].width = 6
    for col in range(5 + day_count, 13 + day_count):
        sheet.column_dimensions[get_column_letter(col)].width = 14 if col == 8 + day_count else 11
    for col, width in ((13 + day_count, 24), (14 + day_count, 28), (15 + day_count, 62)):
        sheet.column_dimensions[get_column_letter(col)].width = width
    sheet.column_dimensions[get_column_letter(16 + day_count)].hidden = True
    for row_num in header_rows:
        for cell in sheet[row_num]:
            cell.fill = PatternFill("solid", fgColor="193B5B")
            cell.font = Font(bold=True, color="FFFFFF")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.row_dimensions[row_num].height = 40
    for row in sheet:
        for cell in row:
            if cell.column <= 4 or cell.column >= 13 + day_count:
                cell.alignment = Alignment(vertical="center", wrap_text=True)
