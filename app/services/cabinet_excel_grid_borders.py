"""Visible, printable borders for the four cabinet calendar grids."""
from __future__ import annotations

from collections.abc import Collection

from openpyxl.styles import Border, Side
from openpyxl.worksheet.worksheet import Worksheet


GRID_SIDE = Side(style="thin", color="FFBFBFBF")
STRONG_SIDE = Side(style="medium", color="FFBFBFBF")
GRID_BORDER = Border(left=GRID_SIDE, right=GRID_SIDE, top=GRID_SIDE, bottom=GRID_SIDE)
HEADER_BORDER = Border(left=STRONG_SIDE, right=STRONG_SIDE,
                       top=STRONG_SIDE, bottom=STRONG_SIDE)
TOTAL_LEFT_BORDER = Border(left=STRONG_SIDE, right=GRID_SIDE,
                           top=GRID_SIDE, bottom=GRID_SIDE)
TOTAL_RIGHT_BORDER = Border(left=GRID_SIDE, right=STRONG_SIDE,
                            top=GRID_SIDE, bottom=GRID_SIDE)
TOTAL_ONLY_BORDER = Border(left=STRONG_SIDE, right=STRONG_SIDE,
                           top=GRID_SIDE, bottom=GRID_SIDE)


def apply_calendar_grid_borders(sheet: Worksheet, *, first_row: int, last_row: int,
                                last_column: int, header_rows: Collection[int],
                                totals_start: int, totals_end: int) -> None:
    """Border every table cell, including blanks, without changing its other styles."""
    if not (1 <= first_row <= last_row and 1 <= totals_start <= totals_end <= last_column):
        raise ValueError("Invalid calendar grid bounds")
    headers = set(header_rows)
    for row in range(first_row, last_row + 1):
        for column in range(1, last_column + 1):
            if row in headers:
                border = HEADER_BORDER
            elif column == totals_start == totals_end:
                border = TOTAL_ONLY_BORDER
            elif column == totals_start:
                border = TOTAL_LEFT_BORDER
            elif column == totals_end:
                border = TOTAL_RIGHT_BORDER
            else:
                border = GRID_BORDER
            sheet.cell(row, column).border = border
