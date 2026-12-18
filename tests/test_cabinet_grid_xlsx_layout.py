"""Exercise the four real router endpoints with synthetic cabinet data."""
from copy import deepcopy
from datetime import date
from io import BytesIO
import os
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
import pytest

from app.directory import personnel_demo_routes as routes
from app.services import cabinet_extra_schedule_service as extra_schedule
from app.services import cabinet_schedule_view_service as schedule
from app.services import cabinet_timesheet_export_service as timesheet
from app.services import cabinet_timesheet_order_basis as order_basis


PATHS = {
    "schedule": "/cabinet-schedule-view/export.xlsx",
    "schedule_extra": "/cabinet-schedule-extra/export.xlsx",
    "timesheet": "/cabinet-timesheet/export",
    "timesheet_extra": "/cabinet-timesheet-extra/export",
}
MONTH = "2026-08"
DAYS = [f"{MONTH}-{day:02d}" for day in range(1, 32)]
UNIT = {"ru": "Тест/Отделение", "kk": "Сынақ/Бөлімше"}
ORDER = order_basis.OrderLink(41, "TEST-41", date(2026, 8, 2))
SECOND = order_basis.OrderLink(42, "TEST-42", date(2026, 8, 3))


@pytest.fixture
def export_fixture(monkeypatch):
    monkeypatch.setenv("CORPSITE_PUBLIC_BASE_URL", "https://test.example.invalid")
    test_unit = lambda unit_id, language, fallback: UNIT[language]
    monkeypatch.setattr(schedule, "_localized_unit_name", test_unit)
    monkeypatch.setattr(timesheet, "_localized_unit_name", test_unit)
    bases = lambda data: [order_basis.RowBasis((ORDER, SECOND)), order_basis.RowBasis(missing=True)]
    monkeypatch.setattr(timesheet, "timesheet_row_bases", bases)
    monkeypatch.setattr(schedule, "timesheet_row_bases", bases)
    monkeypatch.setattr(timesheet, "get_timesheet_approval", lambda *a, **kw: {
        "status": "head_review", "versions": [{"version_number": 2, "grid_revision": 7}],
        "signers": {key: None for key in ("head", "executor", "economic_planning", "hr")},
    })

    class OrderConnection:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, statement, params):
            assert (1, 41) in list(zip(params["employees"], params["orders"]))
            return self

        def mappings(self):
            return self

        def all(self):
            return [dict(employee_id=1, order_id=41, order_number="TEST-41",
                         item_type_code="LEAVE.ANNUAL.GRANT", payload={"assignment_id": 7},
                         start_date=date(2026, 8, 2), end_date=date(2026, 8, 4),
                         rate="0.5", allowance_percent="50", allowance_amount=None)]

    class OrderEngine:
        def connect(self):
            return OrderConnection()

    monkeypatch.setattr(order_basis, "engine", OrderEngine())

    def data(user, month, kind, requested_unit=None):
        if requested_unit not in (None, 30):
            raise HTTPException(403, "Synthetic cabinet scope")
        total = {key: 0 for key in schedule.TOTAL_KEYS}
        total.update(days=1, hours=7.2, leave=1)
        prefix = "Дополнительный-" if kind == "timesheet_extra" else ""
        block = "Дополнительный табель" if kind == "timesheet_extra" else "Основной"
        employee = dict(row_number=1, display_number=1, employee_id=1, assignment_id=7,
                        position_id=None, short_name=prefix + "Синтетический А.",
                        position_name="Врач", position_name_kk="Дәрігер", position_group="Врачи",
                        position_group_kk="Дәрігерлер", rate_raw="0.5", rate_display=0.5,
                        block=block, is_reference=True, days_display=[7.2, "ОТ", *([None]*29)],
                        totals=total, totals_display=total, note=None,
                        basis_order_id=41, basis_order_number="TEST-41", basis_order_date="2026-08-02")
        other = {**employee, "employee_id": 2, "assignment_id": 8, "row_number": 2, "display_number": 2,
                 "short_name": prefix + "Без документа А.", "position_group": "Медсёстры",
                 "position_group_kk": "Мейіргерлер", "basis_order_id": None, "basis_order_number": None,
                 "basis_order_date": None}
        return deepcopy(dict(unit_id=30, unit_name=UNIT["ru"], display_rows=[employee, other],
                             included_holidays=[DAYS[0]], days=DAYS, revision=7, month=month,
                             kind=kind, cells=[], extra_timesheet_available=True))

    monkeypatch.setattr(schedule, "get_schedule_view", lambda u, m, kind="schedule", requested_unit=None:
                        data(u, m, kind, requested_unit))
    monkeypatch.setattr(extra_schedule, "get_extra_schedule_view", lambda u, m: data(u, m, "schedule_extra"))
    monkeypatch.setattr(timesheet, "get_month_grid", data)
    app = FastAPI()
    app.dependency_overrides[routes.get_current_user] = lambda: {"user_id": 1}
    app.include_router(routes.router)
    return TestClient(app)


@pytest.mark.parametrize("variant", PATHS)
@pytest.mark.parametrize("language", ("ru", "kk"))
def test_cabinet_grid_xlsx_endpoint(export_fixture, variant, language):
    response = export_fixture.get(PATHS[variant], params={"month": MONTH, "language": language})
    assert response.status_code == 200, response.text
    name = unquote(response.headers["content-disposition"].split("filename*=UTF-8''", 1)[1])
    assert name.startswith(UNIT[language].replace("/", " ")) and "Corpsite" not in name
    assert name.endswith(f"{language.upper()}.xlsx")
    wb = load_workbook(BytesIO(response.content))
    ws = wb.active
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 0
    assert ws.sheet_properties.pageSetUpPr.fitToPage
    assert ws.page_margins.left == ws.page_margins.right == 0.1
    is_ts = variant.startswith("timesheet")
    header = 4 if is_ts else 2
    rate, day = (5, 6) if is_ts else (4, 5)
    order_col = day + len(DAYS) + 8
    fields = {2: 19, 3: 20, rate: 5, day + 32: 6.2, day + 34: 7}
    assert {c: ws.column_dimensions[get_column_letter(c)].width for c in fields} == fields
    assert f"${get_column_letter(order_col - 1)}${ws.max_row}" in str(ws.print_area)
    assert ws.cell(header, order_col).value in {"Приказ", "Бұйрық"}
    assert ws.cell(header, order_col + 1).value in {"Примечание", "Ескертпе"}
    for total_column in range(day + len(DAYS), order_col):
        assert ws.cell(header, total_column).alignment.text_rotation == 90
    assert "Статус" not in [cell.value for cell in ws[header]]
    assert not any(str(cell.value or "").startswith(("Статус:", "Мәртебе:"))
                   for row_cells in ws for cell in row_cells)
    assert ws.cell(header, day).fill.fgColor.rgb == "FFFFFFFF"
    assert ws.cell(header + 1, 1).fill.fgColor.rgb == "FFFFFFFF"
    assert ws.cell(header + 1, 1).font.color.rgb == "FF000000"
    assert ws.cell(header, rate).alignment.wrap_text
    assert ws.cell(header, day + 34).alignment.wrap_text
    for other in (2, 3, day, order_col, order_col + 1):
        assert not ws.cell(header, other).alignment.wrap_text
    row = header + 2
    assert ws.cell(row, day).value == 7.2
    assert ws.cell(row, day + 1).value == ("О" if language == "ru" else "ЕД")
    assert ws.cell(row, day + len(DAYS) + 1).value == 7.2
    assert ws.cell(row, day + 2).value is None
    assert ws.cell(row, day + 2).border.left.style == "thin"
    cell = ws.cell(row, order_col)
    assert "TEST-41" in cell.value and "02.08.2026" in cell.value
    assert cell.hyperlink.target == "https://test.example.invalid/directory/personnel/orders?order_id=41"
    unlinked = next(index for index in range(row + 1, ws.max_row + 1)
                    if "Без документа" in str(ws.cell(index, 2).value))
    assert ws.cell(unlinked, order_col).value is None
    assert ws.cell(unlinked, order_col).hyperlink is None
    note = ws.cell(row, order_col + 1).value
    assert all(value in note for value in ("02.08.2026", "04.08.2026", "0.5", "50%"))
    assert all(not cell.comment for sheet in wb for cells in sheet for cell in cells)
    assert not any("Расшифровка" in str(cell.value) for cells in ws for cell in cells)
    if variant == "timesheet":
        assert sum("Бөлім меңгерушісі" in str(cell.value) for cell in ws["A"]) == 2
        assert any("Дополнительный-Синтетический" in str(cell.value) for cell in ws["B"])
        # Appended table keeps source-row hyperlinks from its own workbook.
        assert sum(cell.hyperlink is not None for cell in ws[get_column_letter(order_col)]) == 2
    if directory := os.getenv("CABINET_GRID_XLSX_SYNTHETIC_DIR"):
        Path(directory, f"{variant}-{language}.xlsx").write_bytes(response.content)


def test_existing_unit_scope_is_applied(export_fixture):
    response = export_fixture.get(PATHS["schedule"], params={"month": MONTH, "unit_id": 99})
    assert response.status_code == 403
