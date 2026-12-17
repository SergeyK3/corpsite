"""Immutable economist review export contract."""

from io import BytesIO
from unittest import TestCase

from openpyxl import load_workbook

from app.services.timesheet_review_export import build_review_snapshot_xlsx


class EconomistWorkspaceExportTest(TestCase):
    def test_review_export_reads_the_sent_snapshot(self):
        card = {
            "version_number": 3,
            "sent_at": "2026-08-31T10:30:00+05:00",
            "snapshot": {
                "month": "2026-08", "unit_name": "Хирургия 1",
                "employees": [{"employee_id": 12, "employee_name": "Сотрудник 1"}],
                "cells": [
                    {"employee_id": 12, "date": "2026-08-01", "hours": 8,
                     "night_hours": 2, "absence_code": None, "shift_code": None},
                    {"employee_id": 12, "date": "2026-08-02", "hours": None,
                     "night_hours": None, "absence_code": "О", "shift_code": None},
                ],
            },
        }
        content, filename = build_review_snapshot_xlsx(card)
        self.assertEqual(filename, "timesheet-2026-08-v3.xlsx")
        sheet = load_workbook(BytesIO(content), data_only=True).active
        self.assertEqual(sheet["A1"].value, "Табель · Хирургия 1 · 2026-08 · версия №3")
        self.assertEqual(sheet["B2"].value.year, 2026)
        self.assertEqual([sheet.cell(4, col).value for col in (1, 2, 3, 33, 34, 35)], [
            "Сотрудник 1", 8, "О", 1, 8, 2,
        ])
