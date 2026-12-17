"""Server-side timesheet Excel using the same scoped rows as the screen."""
from __future__ import annotations

from copy import copy
from datetime import date
from io import BytesIO
import os
import re

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.page import PageMargins
from openpyxl.worksheet.pagebreak import Break
from sqlalchemy import text
from app.db.engine import engine
from app.services.cabinet_month_grid_service import get_month_grid, get_timesheet_approval
from app.services.schedule_absence_codes import display_absence_code
from app.services.cabinet_timesheet_totals_service import TOTAL_KEYS, TOTAL_LABELS
from app.services.cabinet_position_titles import confirmed_kazakh_titles
from app.services.cabinet_timesheet_order_basis import OrderLink, RowBasis, timesheet_row_bases


_RU_MONTHS = (
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
)
_KK_MONTHS = (
    "қаңтар", "ақпан", "наурыз", "сәуір", "мамыр", "маусым",
    "шілде", "тамыз", "қыркүйек", "қазан", "қараша", "желтоқсан",
)


def _main_title(month: str, language: str) -> str:
    period = date.fromisoformat(f"{month}-01")
    if language == "kk":
        return f"{period.year} жылғы {_KK_MONTHS[period.month - 1]} айының жұмыс уақытының табелі"
    return f"Табель учёта рабочего времени за {_RU_MONTHS[period.month - 1]} {period.year} года"


def _localized_unit_name(unit_id: int, language: str, fallback_name: str) -> str:
    """Read the name of the already authorized unit from the directory."""
    with engine.connect() as connection:
        row = connection.execute(text("""
            SELECT name, NULLIF(BTRIM(to_jsonb(ou)->>'name_kk'), '') AS name_kk
            FROM public.org_units ou WHERE unit_id=:unit_id AND is_active IS TRUE
        """), {"unit_id": unit_id}).mappings().one_or_none()
    if not row:
        raise HTTPException(403, "Подразделение недоступно.")
    return str((row["name_kk"] if language == "kk" else row["name"]) or row["name"] or fallback_name)


def _export_filename(unit_name: str, month: str, approval: dict, revision: int,
                     language: str) -> str:
    clean_unit = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', unit_name).strip(' .')[:100] or 'Подразделение'
    latest = next(iter(approval.get("versions") or []), None)
    version = (f"v{int(latest['version_number'])}" if latest
               and int(latest["grid_revision"]) == revision else "черновик")
    return f"{clean_unit} — Табель — {month} — {version} — {language.upper()}.xlsx"


def _style_heading_cells(cells) -> None:
    """Keep printed column headings and section labels legible on white paper."""
    for cell in cells:
        cell.fill = PatternFill(fill_type="solid", fgColor="FFFFFFFF")
        font = copy(cell.font)
        font.color = "FF000000"
        font.bold = True
        cell.font = font


_PRINT_TOTAL_LABELS = {
    "ru": ("Отработано дней", "Всего часов", "Ночные часы", "Часы вых. и праздн.",
           "Админ. дни", "Трудовой отпуск", "Больничный", "Командировка"),
    "kk": ("Барлық күні", "Барлық сағат", "Түнгі сағат", "Мереке/демалыс сағат",
           "Әкімшілік күн", "Еңбек демалысы", "Ауру парағы", "Іссапар"),
}

_GRID_SIDE = Side(style="thin", color="FF555555")
_GRID_BORDER = Border(left=_GRID_SIDE, right=_GRID_SIDE,
                      top=_GRID_SIDE, bottom=_GRID_SIDE)
_WEEKEND_FILL = PatternFill(fill_type="solid", fgColor="FFE5E5E5")
_HOLIDAY_FILL = PatternFill(fill_type="solid", fgColor="FFB7B7B7")


def _border_row(sheet, row_number: int, last_column: int) -> None:
    for column in range(1, last_column + 1):
        sheet.cell(row_number, column).border = _GRID_BORDER


def _repeat_main_header(sheet, visible_columns: int) -> None:
    """Add a physical header row on a continuation page of the main grid."""
    row_number = sheet.max_row + 1
    for original in sheet[4][:visible_columns]:
        target = sheet.cell(row_number, original.column, original.value)
        if original.has_style:
            target.font = copy(original.font)
            target.fill = copy(original.fill)
            target.border = copy(original.border)
            target.alignment = copy(original.alignment)
            target.protection = copy(original.protection)
            target.number_format = original.number_format
        if original.comment:
            target.comment = copy(original.comment)
    sheet.row_dimensions[row_number].height = sheet.row_dimensions[4].height


def _order_base_url() -> str:
    configured = os.getenv("CORPSITE_PUBLIC_BASE_URL", "").strip().rstrip("/")
    if configured.startswith("https://"):
        return configured
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() == "corpsite_hire_accept_20261120_test":
            return "https://test.mmc.004.kz"
    raise RuntimeError("CORPSITE_PUBLIC_BASE_URL is required for order hyperlinks")


def _order_href(base: str, order: OrderLink) -> str:
    return f"{base}/directory/personnel/orders?order_id={order.order_id}"


def _basis_text(orders: tuple[OrderLink, ...], missing: bool, language: str) -> str | None:
    references = [f"№ {order.number} от {order.order_date:%d.%m.%Y}" if language == "ru"
                  else f"№ {order.number}, {order.order_date:%d.%m.%Y}"
                  for order in orders]
    if missing:
        references.append("Нет ссылки на приказ" if language == "ru"
                          else "Бұйрыққа сілтеме жоқ")
    return "\n".join(references) if references else None


def _append_additional_timesheet(sheet, user: dict, month: str, language: str,
                                 requested_unit: int | None, printable_columns: int,
                                 visible_columns: int) -> tuple[int, list[tuple[int, str, OrderLink]]]:
    """Copy the extra grid, its approval header and signers to a new print page."""
    extra = get_month_grid(user, kind="timesheet_extra", month=month,
                           requested_unit=requested_unit)
    if not extra.get("display_rows"):
        return 0, []
    content, _ = export_timesheet_xlsx_with_filename(
        user, month, language, requested_unit, kind="timesheet_extra")
    source_book = load_workbook(BytesIO(content))
    source = source_book.active
    missing_count = int(source.cell(2, visible_columns).value or 0)
    signer_row = next((row for row in range(5, source.max_row + 1)
                       if str(source.cell(row, 1).value or "").startswith(
                           "\u0411\u04e9\u043b\u0456\u043c \u043c\u0435\u04a3\u0433\u0435\u0440\u0443\u0448\u0456\u0441\u0456")), None)
    if signer_row is None:
        raise RuntimeError("Additional timesheet signatures are missing from the export template")
    title_row = sheet.max_row + 1
    offset = title_row - 1
    for source_row in range(1, source.max_row + 1):
        target_row = source_row + offset
        sheet.row_dimensions[target_row].height = source.row_dimensions[source_row].height
        for column in range(1, visible_columns + 3):
            if column == visible_columns and source_row in (1, 2):
                continue
            original = source.cell(source_row, column)
            target = sheet.cell(target_row, column, original.value)
            if original.has_style:
                target.font = copy(original.font)
                target.fill = copy(original.fill)
                target.border = copy(original.border)
                target.alignment = copy(original.alignment)
                target.protection = copy(original.protection)
                target.number_format = original.number_format
            if original.comment:
                target.comment = copy(original.comment)
            if original.hyperlink:
                target.hyperlink = copy(original.hyperlink)
    for merged in source.merged_cells.ranges:
        sheet.merge_cells(start_row=merged.min_row + offset,
                          end_row=merged.max_row + offset,
                          start_column=merged.min_col, end_column=merged.max_col)
    title = "Дополнительный табель" if language == "ru" else "Қосымша табель"
    unit_name = _localized_unit_name(extra["unit_id"], language, extra["unit_name"])
    sheet.cell(title_row, 1).value = f"{title} · {unit_name} · {month}"
    # Keep the main signers intact; present HR before economic planning below the extra grid.
    economic = sheet.cell(signer_row + offset + 2, 1)
    hr = sheet.cell(signer_row + offset + 3, 1)
    economic.value, hr.value = hr.value, economic.value
    sheet.row_breaks.append(Break(id=title_row - 1))
    links = []
    if len(source_book.worksheets) > 2:
        for values in source_book.worksheets[2].iter_rows(min_row=2, values_only=True):
            if values[0] is not None:
                links.append((int(values[0]) + offset, str(values[1]),
                              OrderLink(int(values[2]), str(values[3]), values[4])))
    return missing_count, links


def export_timesheet_xlsx_with_filename(user: dict, month: str,
                                        language: str = "ru",
                                        requested_unit: int | None = None,
                                        kind: str = "timesheet") -> tuple[bytes, str]:
    if language not in {"ru", "kk"}:
        raise HTTPException(422, "Некорректный язык выгрузки.")
    if kind not in {"timesheet", "timesheet_extra"}:
        raise HTTPException(422, "Некорректный вид табеля.")
    data = get_month_grid(user, kind=kind, month=month, requested_unit=requested_unit)
    row_bases = timesheet_row_bases(data)
    has_extra_rows = (kind == "timesheet" and data.get("extra_timesheet_available")
                      and bool(get_month_grid(user, kind="timesheet_extra", month=month,
                                              requested_unit=requested_unit).get("display_rows")))
    approval = get_timesheet_approval(user, month=month, requested_unit=requested_unit)
    if kind == "timesheet_extra":
        approval = {**approval, "status": "draft", "versions": []}
    titles_kk = (confirmed_kazakh_titles({int(row["position_id"])
                  for row in data["display_rows"] if row.get("position_id") is not None})
                 if language == "kk" else {})
    days = data["days"]
    cells = {(cell["employee_id"], cell["date"]): cell for cell in data["cells"]}
    assignment_cells = {(cell.get("row_key") or f'a:{cell["assignment_id"]}', cell["date"]): cell
                        for cell in data.get("assignment_cells", [])}
    suppressed = set(data.get("suppressed_absence_keys") or [])
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Табель" if language == "ru" else "Табель"
    visible_columns = 5 + len(days) + len(TOTAL_KEYS) + 1
    printable_columns = visible_columns - 1  # Personnel-order basis remains outside print area.
    day_columns = range(6, 6 + len(days))
    holiday_days = set(data.get("included_holidays") or [])
    localized_unit = _localized_unit_name(data["unit_id"], language, data["unit_name"])
    main_title = kind == "timesheet"
    left_end_column = 16 if main_title else 5
    approval_start_column = left_end_column + 1
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=left_end_column)
    if main_title:
        title_text = _main_title(month, language)
    else:
        title_label = "Дополнительный табель" if language == "ru" else "Қосымша табель"
        title_text = f"{localized_unit} · {month} · {title_label}"
    title = sheet.cell(1, 1, title_text)
    title.font = Font(bold=True, size=12)
    title.alignment = Alignment(horizontal="left", vertical="center")
    sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=left_end_column)
    second_line = localized_unit if main_title else (
        ("Статус" if language == "ru" else "Мәртебе") + f": {approval['status']}")
    sheet.cell(2, 1, second_line)
    if main_title:
        sheet.cell(2, 1).font = Font(bold=True, size=11)
        sheet.merge_cells(start_row=3, start_column=1, end_row=3, end_column=left_end_column)
        sheet.cell(3, 1, ("Статус" if language == "ru" else "Мәртебе") + f": {approval['status']}")
    for row_number, value in (
        (1, "БЕКІТЕМІН"),
        (2, 'Астана қаласы әкімдігінің "Көпсалалы медицина орталығы" ШЖҚ МКК'),
        (3, "Директор _________________________________ М.Е.Тулеутаев"),
    ):
        sheet.merge_cells(start_row=row_number, start_column=approval_start_column,
                          end_row=row_number, end_column=printable_columns)
        cell = sheet.cell(row_number, approval_start_column, value)
        cell.alignment = Alignment(horizontal="right", vertical="center")
        cell.font = Font(bold=row_number == 1, size=11)
        sheet.row_dimensions[row_number].height = 20
    headers = (["№", "Сотрудник", "Должность", "Таб. №", "Ставка"] if language == "ru"
               else ["№", "Қызметкер", "Лауазым", "Таб. №", "Мөлш."])
    headers += [int(day[-2:]) for day in days]
    headers += list(_PRINT_TOTAL_LABELS[language])
    headers += ["Основание" if language == "ru" else "Негіздеме", "ID сотрудника", "ID назначения"]
    sheet.append(headers)
    header_cells = sheet[sheet.max_row]
    _style_heading_cells(header_cells)
    for cell in header_cells:
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    _border_row(sheet, 4, visible_columns)
    for column in day_columns:
        day = days[column - 6]
        if day in holiday_days:
            sheet.cell(4, column).fill = _HOLIDAY_FILL
        elif date.fromisoformat(day).weekday() >= 5:
            sheet.cell(4, column).fill = _WEEKEND_FILL
    for index, label in enumerate(TOTAL_LABELS[language], start=6 + len(days)):
        cell = sheet.cell(4, index)
        cell.comment = Comment(label, "Corpsite")
        cell.alignment = Alignment(horizontal="center", vertical="bottom", text_rotation=90)
    sheet.row_dimensions[4].height = 155
    manual_page_headers = bool(has_extra_rows)
    width_units = 4 + 19 + 20 + 5 + len(days) * 4.7 + len(TOTAL_KEYS) * 6.2
    august_width_units = 4 + 19 + 20 + 5 + 31 * 4.7 + len(TOTAL_KEYS) * 6.2
    page_height_budget = 950 * width_units / august_width_units
    page_height_used = 20 + 20 + 20 + 155
    previous_group = None
    previous_block = "Дополнительный табель" if kind == "timesheet_extra" else "Основной"
    audit_rows = []
    missing_basis_count = 0
    basis_link_rows: list[tuple[int, str, OrderLink]] = []
    order_base: str | None = None
    for employee_index, employee in enumerate(data["display_rows"]):
        audit = data["totals_audit"][employee_index * len(TOTAL_KEYS):
                                     (employee_index + 1) * len(TOTAL_KEYS)]
        if kind == "timesheet" and employee.get("block") == "Дополнительный":
            audit_rows.extend(audit)
            continue
        source_row = employee.get("source_row")
        rate = employee.get("rate_display")
        block = employee.get("block", "Основной")
        if block != previous_block and kind != "timesheet":
            sheet.append(["Дополнительный блок — для сверки" if language == "ru" else "Қосымша блок — салыстыру үшін"])
            block_row = sheet.max_row
            sheet.merge_cells(start_row=block_row, start_column=1,
                              end_row=block_row, end_column=printable_columns)
            _style_heading_cells(sheet[block_row][:visible_columns])
            _border_row(sheet, block_row, visible_columns)
            previous_group = None
            previous_block = block
        if employee.get("is_reference"):
            values = [display_absence_code(value, language) if isinstance(value, str) else value
                      for value in employee["days_display"]]
        else:
            row_key = employee.get("row_key") or f"a:{employee['assignment_id']}"
            row_cells = ([assignment_cells.get((row_key, day)) for day in days]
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
                                  else cell["absence_code"] if kind == "timesheet_extra"
                                  else display_absence_code(cell["absence_code"], language))
                else:
                    values.append(cell["shift_code"])
        shown = employee["totals_display"]
        position_title = (employee.get("position_name_kk") or employee["position_name"]
                          if language == "kk" and (str(employee.get("row_key") or "").startswith("x:")
                                                   or employee.get("manual_position_override"))
                          else titles_kk.get(int(employee["position_id"]), employee["position_name"])
                          if employee.get("position_id") is not None else employee["position_name"])
        caption = employee.get("replacement_caption_kk" if language == "kk" else "replacement_caption_ru")
        if caption:
            position_title = f"{position_title}\n{caption}"
        position_length = len(position_title or "")
        row_height = (
            42 if position_length > 35 else
            29 if position_length > 19 or len(employee["short_name"]) > 20
            or employee.get("is_reference")
            or any(isinstance(value, str) and "/" in value for value in values)
            else 19
        )
        group = employee["position_group"] if language == "ru" else employee["position_group_kk"]
        group_height = 15 if group != previous_group else 0
        if manual_page_headers and page_height_used + group_height + row_height > page_height_budget:
            sheet.row_breaks.append(Break(id=sheet.max_row))
            _repeat_main_header(sheet, visible_columns)
            page_height_used = 155
        if group != previous_group:
            sheet.append([group])
            group_row = sheet.max_row
            sheet.merge_cells(start_row=group_row, start_column=1,
                              end_row=group_row, end_column=printable_columns)
            _style_heading_cells(sheet[group_row][:visible_columns])
            _border_row(sheet, group_row, visible_columns)
            previous_group = group
            page_height_used += 15
        basis = row_bases[employee_index]
        if employee.get("basis_order_id") and employee.get("basis_order_number") and employee.get("basis_order_date"):
            manual_order = OrderLink(int(employee["basis_order_id"]),
                                     str(employee["basis_order_number"]),
                                     date.fromisoformat(str(employee["basis_order_date"])))
            orders = {order.order_id: order for order in basis.orders}
            orders[manual_order.order_id] = manual_order
            basis = RowBasis(tuple(sorted(orders.values(), key=lambda item: (item.order_date, item.order_id))), False)
        external_basis = None
        if employee.get("basis_external_number") and employee.get("basis_external_date"):
            external_date = date.fromisoformat(str(employee["basis_external_date"]))
            external_basis = (f"№ {employee['basis_external_number']} от {external_date:%d.%m.%Y} (внешний)"
                              if language == "ru" else
                              f"№ {employee['basis_external_number']}, {external_date:%d.%m.%Y} (сыртқы)")
            basis = RowBasis(basis.orders, False)
        basis_text = _basis_text(basis.orders, basis.missing, language)
        if external_basis:
            basis_text = "\n".join(part for part in (basis_text, external_basis) if part)
        sheet.append([employee.get("display_number"), employee["short_name"], position_title,
                      None, rate, *values, *(shown[key] for key in TOTAL_KEYS),
                      basis_text,
                      employee["employee_id"], employee["assignment_id"]])
        sheet_row = sheet.max_row
        missing_basis_count += int(basis.missing)
        if basis.orders:
            if order_base is None:
                order_base = _order_base_url()
            basis_cell = sheet.cell(sheet_row, visible_columns)
            basis_cell.hyperlink = _order_href(order_base, basis.orders[0])
            basis_cell.font = Font(color="FF0563C1", underline="single")
            if len(basis.orders) > 1:
                basis_link_rows.extend((sheet_row, employee["short_name"], order)
                                       for order in basis.orders)
                basis_cell.comment = Comment(
                    "Ссылки на каждый приказ приведены на отдельном листе книги.", "Corpsite")
        _border_row(sheet, sheet_row, visible_columns)
        sheet.cell(sheet_row, 4).number_format = "@"
        for column in (2, 3):
            sheet.cell(sheet_row, column).alignment = Alignment(vertical="center", wrap_text=True)
        sheet.row_dimensions[sheet_row].height = row_height
        page_height_used += row_height
        for column in day_columns:
            day_cell = sheet.cell(sheet_row, column)
            day_cell.alignment = Alignment(horizontal="center", vertical="center",
                                           wrap_text=isinstance(day_cell.value, str) and "/" in day_cell.value)
            day = days[column - 6]
            if day in holiday_days:
                day_cell.fill = _HOLIDAY_FILL
            elif date.fromisoformat(day).weekday() >= 5:
                day_cell.fill = _WEEKEND_FILL
            if isinstance(day_cell.value, (int, float)) and not isinstance(day_cell.value, bool):
                day_cell.number_format = "0.##"
        sheet.cell(sheet_row, visible_columns).alignment = Alignment(horizontal="center",
                                                                    vertical="center", wrap_text=True)
        if isinstance(rate, float):
            sheet.cell(sheet_row, 5).number_format = "0.0" if kind == "timesheet_extra" else "0.##"
        for offset, item in enumerate(audit):
            if item["status"] in {"manual_fallback", "discrepancy", "percentage_no_hours"}:
                sheet.cell(sheet_row, 6 + len(days) + offset).comment = Comment(
                    f"Расчёт: {item['calculated']}; ручной итог: {item['manual']}; "
                    f"источник: {item['manual_file'] or 'нет'}, {item['manual_cell'] or 'нет'}. "
                    f"{item['reason']}", "Corpsite")
            audit_rows.append(item)
    audit_rows.extend(data.get("source_only_audit") or [])
    if manual_page_headers and page_height_used + 15 + 4 * 24 > page_height_budget:
        sheet.row_breaks.append(Break(id=sheet.max_row))
        _repeat_main_header(sheet, visible_columns)
    signers = approval["signers"]
    sheet.cell(sheet.max_row + 1, 1, "")
    for label, key in (
        ("Бөлім меңгерушісі ____________________", "head"),
        ("Орындаушы: ___________________________", "executor"),
        ("Экономикалық жоспарлау бөлімі: ________", "economic_planning"),
        ("АРБ бөлімі: __________________________", "hr"),
    ):
        row_number = sheet.max_row + 1
        sheet.merge_cells(start_row=row_number, start_column=1,
                          end_row=row_number, end_column=printable_columns)
        sheet.cell(row_number, 1, label + (f" {signers[key]}" if signers[key] else ""))
        sheet.cell(row_number, 1).alignment = Alignment(horizontal="left", vertical="center")
        sheet.row_dimensions[row_number].height = 24
    sheet.column_dimensions["A"].width = 4
    sheet.column_dimensions["B"].width = 19
    sheet.column_dimensions["C"].width = 20
    sheet.column_dimensions["D"].width = 5
    sheet.column_dimensions["D"].hidden = True
    sheet.column_dimensions["E"].width = 5
    for index in range(6, 6 + len(days)):
        sheet.column_dimensions[get_column_letter(index)].width = 4.7
    for index in range(6 + len(days), printable_columns + 1):
        sheet.column_dimensions[get_column_letter(index)].width = 6.2
    sheet.column_dimensions[get_column_letter(visible_columns)].width = 75
    sheet.column_dimensions[get_column_letter(visible_columns + 1)].hidden = True
    sheet.column_dimensions[get_column_letter(visible_columns + 2)].hidden = True
    sheet.freeze_panes = "F5"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    if not manual_page_headers:
        sheet.print_title_rows = "4:4"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins = PageMargins(left=0.1, right=0.1, top=0.25, bottom=0.25,
                                     header=0.1, footer=0.1)
    if has_extra_rows:
        extra_missing, extra_links = _append_additional_timesheet(
            sheet, user, month, language, requested_unit,
            printable_columns, visible_columns)
        missing_basis_count += extra_missing
        basis_link_rows.extend(extra_links)
    sheet.cell(1, visible_columns, "Строк без ссылки на приказ" if language == "ru"
               else "Бұйрыққа сілтемесі жоқ жолдар")
    sheet.cell(2, visible_columns, missing_basis_count)
    sheet.print_area = f"A1:{get_column_letter(printable_columns)}{sheet.max_row}"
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
    if basis_link_rows:
        links_sheet = wb.create_sheet("Ссылки на приказы" if language == "ru" else "Бұйрық сілтемелері")
        links_sheet.append(["Строка табеля", "Сотрудник", "ID приказа", "Номер приказа", "Дата приказа"])
        _style_heading_cells(links_sheet[1])
        links_sheet.column_dimensions["A"].width = 18
        links_sheet.column_dimensions["B"].width = 34
        links_sheet.column_dimensions["C"].hidden = True
        links_sheet.column_dimensions["D"].width = 24
        links_sheet.column_dimensions["E"].width = 20
        base = order_base or _order_base_url()
        for sheet_row, employee_name, order in basis_link_rows:
            links_sheet.append([sheet_row, employee_name, order.order_id,
                                order.number, order.order_date])
            link_cell = links_sheet.cell(links_sheet.max_row, 4)
            link_cell.hyperlink = _order_href(base, order)
            link_cell.font = Font(color="FF0563C1", underline="single")
            links_sheet.cell(links_sheet.max_row, 5).number_format = "DD.MM.YYYY"
    out = BytesIO()
    wb.save(out)
    filename = _export_filename(data["unit_name"], month, approval, data["revision"], language)
    if kind == "timesheet_extra":
        filename = filename.replace(" — Табель — ", " — Дополнительный табель — ")
    return out.getvalue(), filename


def export_timesheet_xlsx(user: dict, month: str, language: str = "ru",
                          requested_unit: int | None = None) -> bytes:
    return export_timesheet_xlsx_with_filename(user, month, language, requested_unit)[0]
