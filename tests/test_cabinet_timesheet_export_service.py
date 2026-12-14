"""The Excel export keeps a secondary appointment separate from the main rate."""

from datetime import date, timedelta
from io import BytesIO
from unittest.mock import patch

from openpyxl import load_workbook

from app.services import cabinet_timesheet_export_service as export
from app.services.cabinet_timesheet_totals_service import TOTAL_KEYS


def test_secondary_rate_and_weekend_absence_in_ru_kk_export():
    days = [(date(2026, 9, 1) + timedelta(days=offset)).isoformat()
            for offset in range(30)]
    blank_totals = dict.fromkeys(TOTAL_KEYS)
    base = {"employee_id": 100, "employee_name": "Контрольный Сотрудник",
            "short_name": "Контрольный С.", "position_group": "Врачи",
            "position_group_kk": "Дәрігерлер", "block": "Основной",
            "personnel_number": None, "is_reference": False,
            "totals_display": blank_totals}
    rows = [
        {**base, "assignment_id": 1, "source_row": 12, "position_name": "Основная ставка",
         "display_number": 1, "rate_display": 1.0},
        {**base, "assignment_id": 2, "source_row": 13, "position_name": "Дополнительная ставка",
         "display_number": None, "rate_display": 0.5, "is_secondary_timesheet": True},
    ]
    data = {"month": "2026-09", "unit_name": "Контрольное отделение", "revision": 4,
            "days": days, "display_rows": rows,
            "cells": [{"employee_id": 100, "date": days[0], "hours": 7.2,
                       "night_hours": None, "absence_code": None, "shift_code": None}],
            "assignment_cells": [
                {"assignment_id": 2, "employee_id": 100, "date": days[0],
                 "hours": 3.6, "night_hours": None, "absence_code": None, "shift_code": None},
                {"assignment_id": 2, "employee_id": 100, "date": days[5],
                 "hours": None, "night_hours": None, "absence_code": "О", "shift_code": None},
            ],
            "suppressed_absence_keys": [], "totals_audit": [
                {"source_row": source_row, "employee_name": base["employee_name"],
                 "position_name": "Контрольная ставка", "rate": rate,
                 "metric": metric, "calculated": None, "manual": None, "shown": None,
                 "manual_file": None, "manual_sheet": None, "manual_cell": None,
                 "status": "calculated", "reason": "Контрольный пример",
                 "repeat_display_only": False, "mapping_issue": False}
                for source_row, rate in ((12, 1.0), (13, 0.5)) for metric in TOTAL_KEYS],
            "source_only_audit": []}
    approval = {"status": "draft", "versions": []}
    for language, leave_code in (("ru", "О"), ("kk", "ЕД")):
        with patch.object(export, "get_month_grid", return_value=data), \
             patch.object(export, "get_timesheet_approval", return_value=approval):
            content, filename = export.export_timesheet_xlsx_with_filename({}, "2026-09", language)
        workbook = load_workbook(BytesIO(content), data_only=False)
        try:
            sheet = workbook["Табель"]
            by_assignment = {sheet.cell(index, 46).value: index
                             for index in range(4, sheet.max_row + 1)
                             if isinstance(sheet.cell(index, 46).value, int)}
            assert set(by_assignment) == {1, 2}
            assert sheet.cell(by_assignment[1], 6).value == 7.2
            assert sheet.cell(by_assignment[2], 6).value == 3.6
            assert sheet.cell(by_assignment[2], 11).value == leave_code
            assert sheet["A3"].fill.fgColor.rgb == "FFFFFFFF"
            assert sheet["A3"].font.color.rgb == "FF000000"
            assert "черновик" in filename
            assert ("Сверка итогов" if language == "ru" else "Жиынтықтарды салыстыру") in workbook.sheetnames
        finally:
            workbook.close()
