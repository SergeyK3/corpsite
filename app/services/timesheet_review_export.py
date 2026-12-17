"""Format an already authorized immutable timesheet review snapshot as XLSX."""

import calendar
from datetime import datetime
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def build_review_snapshot_xlsx(card: dict[str, Any]) -> tuple[bytes, str]:
    snapshot = card["snapshot"]
    month = str(snapshot["month"])
    days = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    book = Workbook()
    sheet = book.active
    sheet.title = "Табель"
    sheet.append([f"Табель · {snapshot.get('unit_name') or ''} · {month} · версия №{card['version_number']}"])
    sheet.append(["Дата отправки", datetime.fromisoformat(card["sent_at"]).replace(tzinfo=None)])
    sheet["B2"].number_format = "DD.MM.YYYY HH:MM"
    sheet.append(["Сотрудник", *range(1, days + 1), "Дни", "Часы", "Ночные"])
    cells = {(int(c["employee_id"]), str(c["date"])[-2:]): c
             for c in snapshot.get("cells") or []}
    for employee in snapshot.get("employees") or []:
        employee_id = int(employee["employee_id"])
        values = [cells.get((employee_id, f"{day:02d}")) for day in range(1, days + 1)]
        displayed = [c.get("absence_code") or (c.get("hours") if c.get("hours") is not None
                     else c.get("shift_code") or "") if c else "" for c in values]
        sheet.append([employee.get("employee_name") or "", *displayed,
                      sum(1 for c in values if c and (c.get("hours") or 0) > 0),
                      round(sum((c.get("hours") or 0) for c in values if c), 2),
                      round(sum((c.get("night_hours") or 0) for c in values if c), 2)])
    sheet.freeze_panes = "B4"
    sheet.column_dimensions["A"].width = 38
    for cell in sheet[3]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1D4ED8")
        cell.alignment = Alignment(horizontal="center")
    for column in range(2, days + 5):
        sheet.column_dimensions[get_column_letter(column)].width = 7
    output = BytesIO()
    book.save(output)
    return output.getvalue(), f"timesheet-{month}-v{card['version_number']}.xlsx"
