"""Server-side timesheet Excel using the same scoped rows as the screen."""
from __future__ import annotations

from copy import copy
from io import BytesIO
import re

from fastapi import HTTPException
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from app.services.cabinet_month_grid_service import get_month_grid, get_timesheet_approval
from app.services.schedule_absence_codes import display_absence_code
from app.services.cabinet_timesheet_totals_service import TOTAL_KEYS, TOTAL_LABELS


def _export_filename(unit_name: str, month: str, approval: dict, revision: int) -> str:
    clean_unit = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', unit_name).strip(' .')[:100] or 'Подразделение'
    latest = next(iter(approval.get("versions") or []), None)
    version = (f"v{int(latest['version_number'])}" if latest
               and int(latest["grid_revision"]) == revision else "черновик")
    return f"{clean_unit} — Табель — {month} — {version}.xlsx"


def _style_heading_cells(cells) -> None:
    """Keep printed column headings and section labels legible on white paper."""
    for cell in cells:
        cell.fill = PatternFill(fill_type="solid", fgColor="FFFFFFFF")
        font = copy(cell.font)
        font.color = "FF000000"
        font.bold = True
        cell.font = font


def export_timesheet_xlsx_with_filename(user: dict, month: str,
                                        language: str = "ru") -> tuple[bytes, str]:
    if language not in {"ru", "kk"}:
        raise HTTPException(422, "Некорректный язык выгрузки.")
    data = get_month_grid(user, kind="timesheet", month=month)
    approval = get_timesheet_approval(user, month=month)
    days = data["days"]
    cells = {(cell["employee_id"], cell["date"]): cell for cell in data["cells"]}
    assignment_cells = {(cell["assignment_id"], cell["date"]): cell
                        for cell in data.get("assignment_cells", [])}
    suppressed = set(data.get("suppressed_absence_keys") or [])
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Табель" if language == "ru" else "Табель"
    visible_columns = 5 + len(days) + len(TOTAL_KEYS) + 1
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=visible_columns)
    sheet.cell(1, 1, f"{data['unit_name']} · {month} · " +
               ("Табель" if language == "ru" else "Табель"))
    sheet.cell(1, 1).font = Font(bold=True, size=14)
    sheet.cell(2, 1, ("Статус" if language == "ru" else "Мәртебе") + f": {approval['status']}")
    headers = (["№", "Сотрудник", "Должность", "Табельный номер", "Ставка"] if language == "ru"
               else ["№", "Қызметкер", "Лауазым", "Табельдік нөмір", "Мөлшерлеме"])
    headers += [int(day[-2:]) for day in days]
    headers += list(TOTAL_LABELS[language])
    headers += ["Статус" if language == "ru" else "Мәртебе", "ID сотрудника", "ID назначения"]
    sheet.append(headers)
    header_cells = sheet[sheet.max_row]
    _style_heading_cells(header_cells)
    for cell in header_cells:
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.row_dimensions[3].height = 58
    previous_group = None
    previous_block = "Основной"
    audit_rows = []
    for employee in data["display_rows"]:
        source_row = employee.get("source_row")
        rate = employee.get("rate_display")
        block = employee.get("block", "Основной")
        if block != previous_block:
            sheet.append(["Дополнительный блок — для сверки" if language == "ru" else "Қосымша блок — салыстыру үшін"])
            _style_heading_cells(sheet[sheet.max_row][:visible_columns])
            previous_group = None
            previous_block = block
        group = employee["position_group"] if language == "ru" else employee["position_group_kk"]
        if group != previous_group:
            sheet.append([group])
            group_row = sheet.max_row
            sheet.merge_cells(start_row=group_row, start_column=1,
                              end_row=group_row, end_column=visible_columns)
            _style_heading_cells(sheet[group_row][:visible_columns])
            previous_group = group
        if employee.get("is_reference"):
            values = [display_absence_code(value, language) if isinstance(value, str) else value
                      for value in employee["days_display"]]
        else:
            row_cells = ([assignment_cells.get((employee["assignment_id"], day)) for day in days]
                         if employee.get("is_secondary_timesheet") else
                         [cells.get((employee["employee_id"], day)) for day in days])
            values = []
            for day, cell in zip(days, row_cells):
                if not cell:
                    values.append(None)
                elif cell["hours"] is not None and cell["night_hours"] is not None and cell["night_hours"] > 0:
                    values.append(f"{cell['hours']:g}/{cell['night_hours']:g}")
                elif cell["hours"] is not None:
                    values.append(cell["hours"])
                elif cell["absence_code"]:
                    values.append(None if f"{employee['employee_id']}:{day}" in suppressed
                                  else display_absence_code(cell["absence_code"], language))
                else:
                    values.append(cell["shift_code"])
        shown = employee["totals_display"]
        sheet.append([employee.get("display_number"), employee["short_name"], employee["position_name"],
                      None, rate, *values, *(shown[key] for key in TOTAL_KEYS),
                      "Для сверки" if employee.get("is_reference") else "Учтено",
                      employee["employee_id"], employee["assignment_id"]])
        sheet_row = sheet.max_row
        sheet.cell(sheet_row, 4).number_format = "@"
        if isinstance(rate, float):
            sheet.cell(sheet_row, 5).number_format = "0.##"
        audit = data["totals_audit"][(len(audit_rows)):(len(audit_rows) + len(TOTAL_KEYS))]
        for offset, item in enumerate(audit):
            if item["status"] in {"manual_fallback", "discrepancy", "percentage_no_hours"}:
                sheet.cell(sheet_row, 6 + len(days) + offset).comment = Comment(
                    f"Расчёт: {item['calculated']}; ручной итог: {item['manual']}; "
                    f"источник: {item['manual_file'] or 'нет'}, {item['manual_cell'] or 'нет'}. "
                    f"{item['reason']}", "Corpsite")
            audit_rows.append(item)
    audit_rows.extend(data.get("source_only_audit") or [])
    sheet.column_dimensions["A"].width = 8
    sheet.column_dimensions["B"].width = 37
    sheet.column_dimensions["C"].width = 32
    sheet.column_dimensions["D"].width = 20
    sheet.column_dimensions["E"].width = 13
    for index in range(6, 6 + len(days)):
        sheet.column_dimensions[get_column_letter(index)].width = 6
    for index in range(6 + len(days), visible_columns + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 22 if index != 9 + len(days) else 34
    sheet.column_dimensions[get_column_letter(visible_columns + 1)].hidden = True
    sheet.column_dimensions[get_column_letter(visible_columns + 2)].hidden = True
    sheet.freeze_panes = "F4"
    sheet.sheet_view.showGridLines = False
    audit_sheet = wb.create_sheet("Сверка итогов" if language == "ru" else "Жиынтықтарды салыстыру")
    audit_sheet.append(["Строка источника", "Сотрудник", "Должность", "Ставка / доля",
                        "Показатель", "Расчёт", "Ручной итог", "В выгрузке",
                        "Файл", "Лист", "Ячейка", "Основание", "Причина",
                        "Повторная строка: исключить из общей суммы", "Проблема сопоставления"])
    _style_heading_cells(audit_sheet[1])
    for item in audit_rows:
        audit_sheet.append([item["source_row"], item["employee_name"], item["position_name"],
                            item["rate"], item["metric"], item["calculated"], item["manual"],
                            item["shown"], item["manual_file"], item["manual_sheet"],
                            item["manual_cell"], item["status"], item["reason"],
                            item["repeat_display_only"], item["mapping_issue"]])
    audit_sheet.freeze_panes = "E2"
    for column, width in {"A":18,"B":37,"C":32,"D":17,"E":22,"F":14,"G":16,"H":16,
                          "I":28,"J":16,"K":12,"L":22,"M":74,"N":28,"O":25}.items():
        audit_sheet.column_dimensions[column].width = width
    out = BytesIO()
    wb.save(out)
    return out.getvalue(), _export_filename(data["unit_name"], month, approval, data["revision"])


def export_timesheet_xlsx(user: dict, month: str, language: str = "ru") -> bytes:
    return export_timesheet_xlsx_with_filename(user, month, language)[0]
