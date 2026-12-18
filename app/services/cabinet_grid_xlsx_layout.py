"""Layout shared by the cabinet's four schedule/timesheet downloads."""
from __future__ import annotations

from copy import copy
from datetime import date
import re

from openpyxl.styles import Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins

from app.services.cabinet_excel_grid_borders import apply_calendar_grid_borders

NAME_WIDTH = 19
POSITION_WIDTH = 20
RATE_WIDTH = 5
HOURS_WIDTH = 6.2
HOLIDAY_WIDTH = 7
ORDER_WIDTH = 26
NOTE_WIDTH = 36
_MARGIN = dict(left=0.1, right=0.1, top=0.25, bottom=0.25, header=0.1, footer=0.1)
_GRID = Side(style="thin", color="FFBFBFBF")
_HEAVY = Side(style="medium", color="FFBFBFBF")


def filename_unit(unit_name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', unit_name)[:100].strip(' .') or "Подразделение"


def apply_grid_layout(sheet, *, rate_col: int, first_day_col: int, days: int,
                      order_col: int, note_col: int, header_rows, grid_rows,
                      repeat_header: bool = False) -> None:
    """Size visible columns and style grid rows without changing values or merges."""
    hours_col, holiday_col = first_day_col + days + 1, first_day_col + days + 3
    widths = {1: 4, 2: NAME_WIDTH, 3: POSITION_WIDTH, rate_col: RATE_WIDTH,
              hours_col: HOURS_WIDTH, holiday_col: HOLIDAY_WIDTH,
              order_col: ORDER_WIDTH, note_col: NOTE_WIDTH}
    widths.update((column, 4.7) for column in range(first_day_col, first_day_col + days))
    for column in range(first_day_col + days, order_col):
        widths.setdefault(column, 6.2)
    for column, width in widths.items():
        sheet.column_dimensions[get_column_letter(column)].width = width
    headers = set(header_rows)
    for row_number in set(grid_rows) | headers:
        for column in range(1, note_col + 1):
            cell = sheet.cell(row_number, column)
            alignment = copy(cell.alignment)
            alignment.wrap_text = column in (rate_col, holiday_col)
            if column in (2, 3, order_col, note_col) or first_day_col <= column < first_day_col + days:
                # Keep the original value readable without multiline cell expansion.
                alignment.shrink_to_fit = True
            if row_number in headers:
                alignment.text_rotation = (90 if isinstance(
                    sheet.cell(row_number, first_day_col).value, int)
                    and first_day_col + days <= column < order_col else 0)
                cell.fill = PatternFill("solid", fgColor="FFFFFFFF")
                font = copy(cell.font)
                font.color, font.bold = "FF000000", True
                cell.font = font
            cell.alignment = alignment
            if column == note_col and cell.data_type == "f":
                cell.data_type = "s"  # Notes are text, never spreadsheet formulas.
            border = copy(cell.border)
            for edge in ("left", "right", "top", "bottom"):
                current = getattr(border, edge)
                if current is None or not current.style:
                    setattr(border, edge, _HEAVY if row_number in headers and edge in ("top", "bottom") else _GRID)
            cell.border = border
        if row_number in headers:
            sheet.row_dimensions[row_number].height = (55 if isinstance(
                sheet.cell(row_number, first_day_col).value, int) else 15)
    if headers and grid_rows:
        apply_calendar_grid_borders(
            sheet, first_row=min(headers), last_row=max(grid_rows),
            last_column=note_col, header_rows=headers,
            totals_start=first_day_col + days,
            totals_end=order_col - 1,
        )
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins = PageMargins(**_MARGIN)
    sheet.print_area = f"A1:{get_column_letter(order_col - 1)}{sheet.max_row}"
    if repeat_header and headers:
        first = min(headers)
        sheet.print_title_rows = f"{first}:{first}"


def order_label(number: str, order_date: date, language: str, *, external: bool = False) -> str:
    label = (f"№ {number} от {order_date:%d.%m.%Y}" if language == "ru"
             else f"№ {number}, {order_date:%d.%m.%Y}")
    if external:
        label += " (внешний)" if language == "ru" else " (сыртқы)"
    return label


def attach_order_link(cell, url: str | None) -> None:
    if url:
        cell.hyperlink = url
        cell.font = Font(color="FF0563C1", underline="single")
