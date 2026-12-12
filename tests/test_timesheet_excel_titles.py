"""Month names in exported timesheet titles match the selected language."""

from calendar import monthrange
from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.services.timesheet_excel_layout import render_timesheet_xlsx


RU_MONTH_NAMES = (
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
)
KK_MONTH_NAMES = (
    "қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым",
    "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан",
)


@pytest.mark.parametrize("month", range(1, 13))
@pytest.mark.parametrize("language", ("ru", "kk"))
def test_exported_title_uses_month_name_in_selected_language(language: str, month: int) -> None:
    first = date(2027, month, 1)
    last = date(2027, month, monthrange(2027, month)[1])
    content, _ = render_timesheet_xlsx(
        unit=30, unit_name="Хирургия 1", first=first, last=last,
        month=f"2027-{month:02d}", language=language, status="draft",
        version=None, frozen=False, employees=[], cells=[], positions={},
        holidays=[], mark=lambda cell, lang: None, group_rank=lambda position: (3, 0),
        signatories={}, service_titles={},
    )
    workbook = load_workbook(BytesIO(content), read_only=True)
    try:
        expected = (
            f"Табель учёта рабочего времени за {RU_MONTH_NAMES[month - 1]} 2027 года"
            if language == "ru" else
            f"2027 жылғы {KK_MONTH_NAMES[month - 1]} айының жұмыс уақытының табелі"
        )
        assert workbook.active["A1"].value == expected
    finally:
        workbook.close()
