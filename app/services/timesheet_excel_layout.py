"""Printable monthly timesheet layout and live Excel totals."""

from __future__ import annotations

from io import BytesIO
from typing import Any, Callable

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties

RU_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
KK_MONTHS = ("қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым", "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан")
HEADERS = {
    "ru": ("№", "Ф.И.О.", "Табельный номер", "Должность", "Ставка", "Отработано дней", "Всего часов", "Ночные часы", "Часы работы в праздничные и выходные дни", "Административный отпуск", "Очередной трудовой отпуск", "Больничный", "Командировка"),
    "kk": ("№", "Т.А.Ә.", "Табельдік нөмір", "Лауазымы", "Мөлшерлеме", "Барлық күні", "Барлық сағаттар", "Түнгі сағаттар", "Мереке және демалыс сағаттары", "Әкімшілік рұқсаты", "Кезекті еңбек демалысы", "Еңбекке жарамсыздық парағы", "Іссапар"),
}
GROUPS = {"ru": ("Врачи", "Медсёстры", "Санитарки", "Прочие"), "kk": ("Дәрігерлер", "Мейіргерлер", "Тазалықшылар", "Басқалар")}
STATUS = {
    "ru": {"draft": "Черновик", "returned": "Возвращён на доработку", "agreed": "Согласован", "head_review": "У руководителя", "parallel_review": "На проверке кадровика и экономиста"},
    "kk": {"draft": "Жоба", "returned": "Түзетуге қайтарылды", "agreed": "Келісілді", "head_review": "Бөлім басшысында", "parallel_review": "Кадр маманы мен экономист тексеруде"},
}


def _safe(value: Any) -> str:
    text = str(value or "")
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def _hours(cell: str) -> str:
    return f'IFERROR(VALUE(LEFT({cell},FIND("/",{cell}&"/")-1)),0)'


def _night(cell: str) -> str:
    return f'IFERROR(VALUE(MID({cell},FIND("/",{cell}&"/")+1,99)),0)'


def _totals(ws, row: int, days: int, language: str) -> None:
    begin, end = "F", get_column_letter(5 + days)
    values = f"{begin}{row}:{end}{row}"
    day_cells = [f"{get_column_letter(col)}{row}" for col in range(6, days + 6)]
    hours = [_hours(cell) for cell in day_cells]
    nights = [_night(cell) for cell in day_cells]
    flags = [f'{get_column_letter(col)}$8' for col in range(6, days + 6)]
    formulas = [
        "=SUM(" + ",".join(f"--({part}>0)" for part in hours) + ")",
        "=SUM(" + ",".join(hours) + ")",
        "=SUM(" + ",".join(nights) + ")",
        "=SUM(" + ",".join(f'IF({flag}<>"",{part},0)' for flag, part in zip(flags, hours)) + ")",
    ]
    codes = ("А", "О", "Б", "К") if language == "ru" else ("Ә", "Е/Д", "Ж/П", "І/С")
    formulas += [f'=COUNTIF({values},"{code}")' for code in codes]
    for offset, formula in enumerate(formulas):
        ws.cell(row, 6 + days + offset, formula)


def render_timesheet_xlsx(*, unit: int, unit_name: str, first, last, month: str,
                          language: str, status: str, version: int | None, frozen: bool,
                          employees: list[dict], cells: list[dict], positions: dict[int, dict],
                          holidays: list[dict], mark: Callable, group_rank: Callable,
                          signatories: dict[str, str], service_titles: dict[str, dict[str, str]]) -> tuple[bytes, str]:
    wb = Workbook()
    wb.calculation = CalcProperties(calcMode="auto", fullCalcOnLoad=True, forceFullCalc=True)
    ws = wb.active
    ws.title = "Табель" if language == "ru" else "Табель (қаз)"
    days = last.day
    last_col = 13 + days
    title = (f"Табель учёта рабочего времени за {RU_MONTHS[first.month - 1]} {first.year} года" if language == "ru"
             else f"{first.year} жылғы {KK_MONTHS[first.month - 1]} айының жұмыс уақытының табелі")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_col)
    ws.cell(1, 1, title).font = Font(size=16, bold=True)
    labels = ("Отделение", "Месяц", "Статус", "Версия", "Источник") if language == "ru" else ("Бөлімше", "Ай", "Мәртебе", "Нұсқа", "Дереккөз")
    source = ("Зафиксированная версия" if frozen else "Текущая сохранённая сетка") if language == "ru" else ("Бекітілген нұсқа" if frozen else "Ағымдағы сақталған кесте")
    for row, label, value in zip(range(2, 7), labels, (unit_name, month, STATUS[language][status], version or "", source)):
        ws.cell(row, 1, label).font = Font(bold=True)
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        ws.cell(row, 4, _safe(value) if isinstance(value, str) else value)
        ws.merge_cells(start_row=row, start_column=4, end_row=row, end_column=18)
    ws.cell(7, 1, "Копия для редактирования в Excel" if language == "ru" else "Excel-де өңдеуге арналған көшірме")
    ws.cell(7, 1).font = Font(italic=True, color="666666")

    included = {item.get("date") for item in holidays if item.get("included") == 1}
    for day in range(1, days + 1):
        current = first.replace(day=day)
        cell = ws.cell(8, day + 5)
        cell.value = ("П" if language == "ru" else "М") if current.isoformat() in included else (("В" if language == "ru" else "Д") if current.weekday() >= 5 else None)
        cell.alignment = Alignment(horizontal="center")
        if cell.value: cell.fill = PatternFill("solid", fgColor="FDE9B7")
    for col, label in enumerate(HEADERS[language][:5], 1): ws.cell(9, col, label)
    for day in range(1, days + 1): ws.cell(9, day + 5, day)
    for offset, label in enumerate(HEADERS[language][5:]): ws.cell(9, days + 6 + offset, label)
    for cell in ws[9][:last_col]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="24476A")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[9].height = 64
    for col, width in (("A", 5), ("B", 34), ("C", 17), ("D", 32), ("E", 11)):
        ws.column_dimensions[col].width = width
    ws.column_dimensions["C"].hidden = True
    for col in range(6, days + 6): ws.column_dimensions[get_column_letter(col)].width = 6
    for col in range(days + 6, last_col + 1): ws.column_dimensions[get_column_letter(col)].width = 16
    ws.column_dimensions[get_column_letter(days + 9)].width = 22

    by_employee: dict[int, dict[str, dict]] = {}
    for cell in cells:
        by_employee.setdefault(int(cell["employee_id"]), {})[cell["date"]] = cell
    ordered = sorted(employees, key=lambda employee: (
        group_rank(positions.get(int(employee["employee_id"]), {})),
        str(employee.get("employee_name") or "").casefold(), int(employee["employee_id"])))
    row, serial, previous_group = 10, 0, None
    thin = Side(style="hair", color="CED4DA")
    for employee in ordered:
        eid = int(employee["employee_id"])
        group = group_rank(positions.get(eid, {}))[0]
        if group != previous_group:
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
            cell = ws.cell(row, 1, GROUPS[language][group])
            cell.font = Font(bold=True, color="173A57")
            cell.fill = PatternFill("solid", fgColor="DCE8F1")
            row += 1
            previous_group = group
        serial += 1
        info = positions.get(eid, {})
        ws.cell(row, 1, serial)
        ws.cell(row, 2, _safe(employee.get("employee_name")))
        ws.cell(row, 3, None).number_format = "@"  # Pending agreed personnel number source.
        ws.cell(row, 4, _safe(info.get(language) or info.get("ru") or ""))
        ws.cell(row, 5, info.get("rate"))  # No default rate.
        for day in range(1, days + 1):
            current = first.replace(day=day).isoformat()
            ws.cell(row, day + 5, mark(by_employee.get(eid, {}).get(current), language)).number_format = "@"
        _totals(ws, row, days, language)
        for cell in ws[row][:last_col]:
            cell.border = Border(bottom=thin)
            cell.alignment = Alignment(vertical="center", horizontal="left" if cell.column in (2, 4) else "center")
        row += 1

    signature_start = row + 2
    signatures = (
        (("Заведующий отделением", "Исполнитель"), ("Бөлім меңгерушісі", "Орындаушы"))[language == "kk"]
    )
    economy_default = "Отдел экономического планирования" if language == "ru" else "Экономикалық жоспарлау бөлімі"
    hr_default = "Отдел управления человеческими ресурсами" if language == "ru" else "АРБ бөлімі"
    economy_title = service_titles.get("ECON", {}).get(language) or economy_default
    hr_title = service_titles.get("HR", {}).get(language) or hr_default
    for offset, (left_label, right_label, left_role, right_role) in enumerate((
        (signatures[0], economy_title, "head", "economy"),
        (signatures[1], hr_title, "performer", "hr"),
    )):
        line = signature_start + offset * 2
        ws.cell(line, 1, left_label)
        ws.merge_cells(start_row=line, start_column=1, end_row=line, end_column=4)
        ws.cell(line, 6, "________________")
        ws.cell(line, 10, signatories.get(left_role) or "")
        ws.cell(line, 17, right_label)
        ws.merge_cells(start_row=line, start_column=17, end_row=line, end_column=27)
        ws.cell(line, 29, "________________")
        ws.cell(line, 34, signatories.get(right_role) or "")
        ws.row_dimensions[line].height = 22
    ws.freeze_panes = "F10"
    ws.sheet_view.zoomScale = 75
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "8:9"
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:{get_column_letter(last_col)}{signature_start + 2}"
    ws.page_margins.left = ws.page_margins.right = 0.25
    ws.page_margins.top = ws.page_margins.bottom = 0.45
    output = BytesIO()
    wb.save(output)
    suffix = f"v{version}" if frozen else status
    return output.getvalue(), f"timesheet-unit{unit}-{month}-{suffix}-{language}.xlsx"
