"""Shared schedule column order, confirmed totals and XLSX row layout."""
from __future__ import annotations

from typing import Any

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.services.cabinet_excel_grid_borders import apply_calendar_grid_borders
from app.services.schedule_absence_codes import DISPLAY_CODES, display_absence_code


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
def calculate_totals(day_cells: list[dict[str, Any] | None], *, days: list[str],
                     holidays: set[str] | None) -> dict[str, int | float | None]:
    """Use the same dated-mark algorithm as both timesheets and their exports."""
    from app.services.cabinet_timesheet_totals_service import calculate_row_totals
    return calculate_row_totals(days, day_cells, holidays=holidays)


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
    apply_calendar_grid_borders(
        sheet, first_row=min(header_rows), last_row=sheet.max_row,
        last_column=day_count + 15, header_rows=header_rows,
        totals_start=day_count + 5, totals_end=day_count + 12,
    )
