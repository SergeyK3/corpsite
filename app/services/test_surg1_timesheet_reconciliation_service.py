"""TEST-only November 2026 Surgery 1 reference timesheet.

The reference is intentionally independent of HR employees and the editable
cabinet grid.  Night confirmations record evidence without changing Excel data.
"""
from __future__ import annotations

import csv
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import StringIO
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_shift_math import full_shift_totals, month_fragment


DATASET = "TEST-SURG1-NOV2026-REFERENCE"
DATABASE = "corpsite_hire_accept_20261120_test"
MONTH = date(2026, 11, 1)
UNIT_ID = 30
NIGHT_ROWS = {40, 41, 42, 43, 44, 45, 47}
AMBIGUOUS_HOURS = {Decimal("10"), Decimal("13.2"), Decimal("14")}


def _authorize(conn, user: dict[str, Any]) -> None:
    if conn.execute(text("SELECT current_database()"), {}).scalar_one() != DATABASE:
        raise HTTPException(404, "Тестовый эталон недоступен на этом сервере.")
    if int(user.get("role_id") or 0) == 2 and user.get("is_active"):
        return
    user_id = int(user.get("user_id") or 0)
    if not user_id or int(user.get("unit_id") or 0) != UNIT_ID:
        raise HTTPException(403, "Нет доступа к табелю «Хирургии 1».")
    authorized = conn.execute(text("""
        SELECT EXISTS (
          SELECT 1 FROM public.users u
          JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
          JOIN public.person_assignments pa ON pa.person_id=e.person_id
            AND pa.org_unit_id=u.unit_id AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
            AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
            AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
          JOIN public.position_directory pd ON pd.position_id=pa.position_id
            AND pd.job_code='SENIOR_NURSE'
          WHERE u.user_id=:uid AND u.unit_id=:unit_id AND u.is_active IS TRUE
        )
    """), {"uid": user_id, "unit_id": UNIT_ID}).scalar_one()
    if not authorized:
        raise HTTPException(403, "Нет доступа к табелю «Хирургии 1».")


def is_available(user: dict[str, Any]) -> bool:
    try:
        with engine.connect() as conn:
            _authorize(conn, user)
        return True
    except HTTPException:
        return False


def _rows(conn) -> list[dict[str, Any]]:
    source = conn.execute(text("""
        SELECT excel_row,section,employee_name,position_name,rate_raw,row_kind,
          source_days,excel_totals,corpsite_totals,notes
        FROM public.test_surg1_nov2026_reference
        WHERE dataset_key=:dataset ORDER BY excel_row
    """), {"dataset": DATASET}).mappings().all()
    confirmations = conn.execute(text("""
        SELECT excel_row,work_day,start_at,end_at,night_hours,basis,updated_at
        FROM public.test_surg1_nov2026_night_confirmations
        WHERE dataset_key=:dataset ORDER BY excel_row,work_day
    """), {"dataset": DATASET}).mappings().all()
    by_row: dict[int, list[dict[str, Any]]] = {}
    for confirmation in confirmations:
        item = dict(confirmation)
        item["night_hours"] = float(item["night_hours"])
        for name in ("start_at", "end_at", "updated_at"):
            if item[name] is not None:
                item[name] = item[name].isoformat(timespec="minutes")
        by_row.setdefault(int(item["excel_row"]), []).append(item)
    result = []
    for record in source:
        row = int(record["excel_row"])
        excel = dict(record["excel_totals"])
        calculated = dict(record["corpsite_totals"])
        evidence = by_row.get(row, [])
        notes = list(record["notes"])
        hour_adjustment = Decimal(0)
        for item in evidence:
            if item["start_at"] and item["end_at"]:
                start = datetime.fromisoformat(item["start_at"])
                end = datetime.fromisoformat(item["end_at"])
                fragment = month_fragment(start, end, MONTH)
                if fragment is not None:
                    full_hours, _ = full_shift_totals(start, end)
                    hour_adjustment += fragment[1] - full_hours
                    if fragment[1] != full_hours:
                        notes.append(
                            f"Смена {item['work_day']}.11 пересекает границу месяца: "
                            f"в ноябре {fragment[1]} из {full_hours} общих часов; "
                            "сверьте исходную ячейку Excel.")
        calculated["hours"] = str(Decimal(str(calculated["hours"])) + hour_adjustment)
        calculated_night = Decimal(str(calculated["night"])) + sum(
            (Decimal(str(item["night_hours"])) for item in evidence), Decimal(0))
        excel_night = Decimal(str(excel["night"]))
        candidate_days = [cell for cell in record["source_days"]
                          if row in NIGHT_ROWS and cell.get("day", 32) <= 30
                          and cell.get("kind") == "work_hours"
                          and Decimal(str(cell["raw"])) in AMBIGUOUS_HOURS]
        result.append({
            "excel_row": row, "section": record["section"],
            "employee_name": record["employee_name"], "position_name": record["position_name"],
            "rate_raw": record["rate_raw"], "row_kind": record["row_kind"],
            "source_days": record["source_days"], "excel": excel, "calculated": calculated,
            "calculated_night": float(calculated_night),
            "night_difference": float(calculated_night - excel_night),
            "night_status": "Требуется уточнить время смены" if row in NIGHT_ROWS and calculated_night != excel_night
                            else "Проверить границу месяца" if hour_adjustment else "Сверено",
            "candidate_days": candidate_days, "confirmations": evidence, "notes": notes,
        })
    return result


def get_reference_timesheet(user: dict[str, Any]) -> dict[str, Any]:
    with engine.connect() as conn:
        _authorize(conn, user)
        rows = _rows(conn)
    metrics = ("days", "hours", "leave", "sick", "admin", "trip")
    totals = {
        metric: {
            "excel": float(sum((Decimal(str(row["excel"][metric])) for row in rows), Decimal(0))),
            "calculated": float(sum((Decimal(str(row["calculated"][metric])) for row in rows), Decimal(0))),
        } for metric in metrics
    }
    totals["night"] = {
        "excel": float(sum((Decimal(str(row["excel"]["night"])) for row in rows), Decimal(0))),
        "calculated": float(sum((Decimal(str(row["calculated_night"])) for row in rows), Decimal(0))),
    }
    return {
        "dataset_key": DATASET, "month": "2026-11", "unit_id": UNIT_ID,
        "unit_name": "Хирургия 1", "rows_count": len(rows),
        "employees_count": len({row["employee_name"] for row in rows}),
        "doctors_count": len({row["employee_name"] for row in rows if row["section"] == "Врачи"}),
        "totals": totals, "rows": rows,
        "source_warnings": [
            "В строках 22 и 23 — 28 отметок командировки при итоге AQ=29.",
            "Колонка AI «31 ноября» исключена из ноябрьского расчёта.",
            "Единственная формула A2 =+AA2:AQ59 имеет сохранённую ошибку #VALUE!.",
        ],
    }


def confirm_night_hours(user: dict[str, Any], *, excel_row: int, work_day: int,
                        start_at: datetime | None, end_at: datetime | None,
                        night_hours: Decimal | None, basis: str) -> dict[str, Any]:
    if excel_row not in NIGHT_ROWS or work_day not in range(1, 31):
        raise HTTPException(422, "Выберите строку и дату с неуточнёнными ночными часами.")
    basis = basis.strip()
    if not 3 <= len(basis) <= 500:
        raise HTTPException(422, "Укажите основание уточнения (3–500 символов).")
    if (start_at is None) != (end_at is None) or (start_at is not None) == (night_hours is not None):
        raise HTTPException(422, "Укажите время начала и окончания либо ночные часы.")
    with engine.begin() as conn:
        _authorize(conn, user)
        record = conn.execute(text("""
            SELECT source_days FROM public.test_surg1_nov2026_reference
            WHERE dataset_key=:dataset AND excel_row=:row
        """), {"dataset": DATASET, "row": excel_row}).mappings().first()
        if not record:
            raise HTTPException(404, "Строка эталона не найдена.")
        source_day = next((cell for cell in record["source_days"]
                           if cell.get("day") == work_day and cell.get("kind") == "work_hours"), None)
        if source_day is None or Decimal(str(source_day["raw"])) not in AMBIGUOUS_HOURS:
            raise HTTPException(422, "На эту дату нет смены с неуточнёнными ночными часами.")
        source_hours = Decimal(str(source_day["raw"]))
        if start_at is not None and end_at is not None:
            if start_at.tzinfo is not None or end_at.tzinfo is not None:
                raise HTTPException(422, "Укажите местное время без часового пояса.")
            if start_at.date() != date(2026, 11, work_day) or end_at <= start_at \
                    or end_at - start_at > timedelta(hours=24):
                raise HTTPException(422, "Время начала должно приходиться на дату строки; длительность — не более 24 часов.")
            total, _ = full_shift_totals(start_at, end_at)
            fragment = month_fragment(start_at, end_at, MONTH)
            if total != source_hours or fragment is None:
                raise HTTPException(422, "Длительность смены не совпадает с часами исходной ячейки.")
            confirmed_night = fragment[2]
        else:
            confirmed_night = night_hours
            if confirmed_night is None or confirmed_night < 0 or confirmed_night > source_hours:
                raise HTTPException(422, "Ночные часы должны быть от 0 до общей длительности смены.")
        conn.execute(text("""
            INSERT INTO public.test_surg1_nov2026_night_confirmations
              (dataset_key,excel_row,work_day,start_at,end_at,night_hours,basis,updated_by)
            VALUES (:dataset,:row,:day,:start_at,:end_at,:night,:basis,:actor)
            ON CONFLICT (dataset_key,excel_row,work_day) DO UPDATE SET
              start_at=EXCLUDED.start_at,end_at=EXCLUDED.end_at,
              night_hours=EXCLUDED.night_hours,basis=EXCLUDED.basis,
              updated_by=EXCLUDED.updated_by,updated_at=now()
        """), {"dataset": DATASET, "row": excel_row, "day": work_day,
               "start_at": start_at, "end_at": end_at, "night": confirmed_night,
               "basis": basis, "actor": int(user["user_id"])})
    return get_reference_timesheet(user)


def delete_night_confirmation(user: dict[str, Any], *, excel_row: int, work_day: int) -> dict[str, Any]:
    if excel_row not in NIGHT_ROWS or work_day not in range(1, 31):
        raise HTTPException(422, "Выберите строку и дату уточнения ночных часов.")
    with engine.begin() as conn:
        _authorize(conn, user)
        conn.execute(text("""
            DELETE FROM public.test_surg1_nov2026_night_confirmations
            WHERE dataset_key=:dataset AND excel_row=:row AND work_day=:day
        """), {"dataset": DATASET, "row": excel_row, "day": work_day})
    return get_reference_timesheet(user)


def export_reference_csv(user: dict[str, Any]) -> str:
    data = get_reference_timesheet(user)
    buffer = StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["Строка Excel", "Группа", "Сотрудник", "Должность", "Ставка",
                     "Дни Excel", "Дни TEST", "Часы Excel", "Часы TEST",
                     "Ночные Excel", "Ночные TEST", "Разница ночных",
                     "Отпуск Excel", "Отпуск TEST", "Больничный Excel", "Больничный TEST",
                     "Командировка Excel", "Командировка TEST", "Статус", "Подтверждения"])
    for row in data["rows"]:
        writer.writerow([row["excel_row"], row["section"], row["employee_name"],
                         row["position_name"], row["rate_raw"],
                         row["excel"]["days"], row["calculated"]["days"],
                         row["excel"]["hours"], row["calculated"]["hours"],
                         row["excel"]["night"], row["calculated_night"],
                         row["night_difference"], row["excel"]["leave"],
                         row["calculated"]["leave"], row["excel"]["sick"],
                         row["calculated"]["sick"], row["excel"]["trip"],
                         row["calculated"]["trip"], row["night_status"],
                         ", ".join(f"{item['work_day']}: {item['night_hours']} ч ({item['basis']})"
                                   for item in row["confirmations"])])
    return "\ufeff" + buffer.getvalue()
