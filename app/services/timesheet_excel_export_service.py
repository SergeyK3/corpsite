"""Read-only, editable Excel copy of one department timesheet month."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import (
    _binding, _cells, _grid_row, _month, _production_calendar, _roster,
)
from app.services.personnel_position_ordering import normalize_position_name
from app.services.timesheet_excel_layout import render_timesheet_xlsx
from app.services.timesheet_excel_signatories import resolve_signatories, service_titles

# Explicit reason-code correspondence used by the UI. Legacy ОТ is annual leave.
ABSENCE = {"Б": ("Б", "Ж/П"), "О": ("О", "Е/Д"), "ОТ": ("О", "Е/Д"), "А": ("А", "Ә"), "К": ("К", "І/С")}

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _text(value: Any) -> str:
    result = str(value or "")
    return "'" + result if result.startswith(("=", "+", "-", "@")) else result


def _positions(conn, unit: int, first, last, employee_ids: list[int], frozen_at=None) -> dict[int, dict]:
    if not employee_ids:
        return {}
    rows = conn.execute(text("""
        SELECT e.employee_id, pa.assignment_id, pa.rate, pa.updated_at,
               pd.name AS position_ru, pd.name_kk AS position_kk, pd.job_code,
               fallback.name AS fallback_ru, fallback.name_kk AS fallback_kk
        FROM public.employees e
        LEFT JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=:unit_id AND pa.start_date<=:month_end
          AND (pa.end_date IS NULL OR pa.end_date>=:month_start)
          AND pa.lifecycle_status='active'
        LEFT JOIN public.position_directory pd ON pd.position_id=pa.position_id
        LEFT JOIN public.position_directory fallback ON fallback.position_id=e.position_id
        WHERE e.employee_id=ANY(CAST(:employee_ids AS bigint[]))
        ORDER BY e.employee_id, pa.is_primary DESC, pa.start_date DESC, pa.assignment_id
    """), {"unit_id": unit, "month_start": first, "month_end": last,
           "employee_ids": employee_ids}).mappings().all()
    grouped: dict[int, list[dict]] = {}
    for row in rows:
        grouped.setdefault(int(row["employee_id"]), []).append(dict(row))
    result = {}
    for employee_id, matches in grouped.items():
        assignments = [item for item in matches if item["assignment_id"] is not None]
        item = assignments[0] if len(assignments) == 1 else matches[0]
        reliable_rate = len(assignments) == 1 and (frozen_at is None or
            (item["updated_at"] is not None and item["updated_at"] <= frozen_at))
        result[employee_id] = {
            "ru": item["position_ru"] or item["fallback_ru"] or "",
            "kk": item["position_kk"] or item["fallback_kk"] or "",
            "job": item["job_code"] or "",
            "rate": float(item["rate"]) if reliable_rate and item["rate"] is not None else None,
        }
    return result


def _group_rank(position: dict) -> tuple[int, int]:
    name = normalize_position_name(position.get("ru"))
    job = str(position.get("job") or "").casefold()
    if "заведующ" in name or job in {"department_head", "head_of_department"}:
        return 0, 0
    if "врач" in name or "doctor" in job:
        return 0, 1
    if "сестра хозяй" in name:
        return 2, 0
    if any(stem in name for stem in ("санитар", "буфет", "раздатч")):
        if "процедур" in name: return 2, 1
        if "перевяз" in name: return 2, 2
        if "буфет" in name or "раздатч" in name: return 2, 3
        if "палат" in name: return 2, 4
        if "уборщ" in name: return 2, 5
        return 2, 6
    is_nurse = ("медсестр" in name or "медбрат" in name or
                re.search(r"медицинск\w*\s+(?:сестр|брат)\w*", name) is not None or
                "nurse" in job)
    if is_nurse:
        if "старш" in name: return 1, 0
        if "процедур" in name: return 1, 1
        if "перевяз" in name: return 1, 2
        if "постов" in name: return 1, 3
        if "палат" in name: return 1, 4
        return 1, 5
    return 3, 0


def _mark(cell: dict[str, Any] | None, language: str) -> str | float | int | None:
    if not cell:
        return None
    if cell.get("absence_code"):
        raw_code = str(cell["absence_code"])
        mapping = ABSENCE.get(raw_code.upper())
        return _text(mapping[0 if language == "ru" else 1] if mapping else raw_code)
    if cell.get("hours") is not None:
        hours = cell["hours"]
        night = cell.get("night_hours")
        return f"{hours:g}/{night:g}" if night and isinstance(hours, (int, float)) else hours
    return _text(cell.get("shift_code")) or None


def export_timesheet_xlsx(user: dict[str, Any], month: str, language: str = "ru") -> tuple[bytes, str]:
    if language not in {"ru", "kk"}:
        raise HTTPException(422, "Неизвестный язык табеля.")
    first, last = _month(month)
    with engine.connect() as conn:
        unit, unit_name, _ = _binding(conn, user)
        unit_name_kk = conn.execute(text("SELECT name_kk FROM public.org_units WHERE unit_id=:unit"),
                                    {"unit": unit}).scalar_one_or_none()
        grid = _grid_row(conn, unit, first, "timesheet")
        grid_id = int(grid["grid_id"]) if grid else None
        version = None
        if grid_id is not None:
            version = conn.execute(text("""
                SELECT version_number,status,snapshot,sent_at,sent_by
                FROM public.timesheet_versions WHERE grid_id=:grid_id
                ORDER BY version_number DESC LIMIT 1
            """), {"grid_id": grid_id}).mappings().first()
        status = str(version["status"]) if version else "draft"
        frozen = version is not None and status not in {"draft", "returned"}
        if frozen:
            snapshot = version["snapshot"]
            employees = snapshot["employees"]
            cells = snapshot["cells"]
            holidays = snapshot.get("holidays") or []
        else:
            employees = _roster(conn, unit, first, last)
            cells = list(_cells(conn, grid_id).values())
            calendar = _production_calendar(conn, first.year)
            holidays = calendar["holidays"] if calendar else []
        positions = _positions(conn, unit, first, last,
                               [int(employee["employee_id"]) for employee in employees],
                               version["sent_at"] if frozen else None)
        signatories = resolve_signatories(conn, unit=unit, day=first,
                                           version=version, snapshot=version["snapshot"] if frozen else None)
        titles = service_titles(conn)

    if language == "kk":
        unit_name = str(unit_name_kk or unit_name)

    return render_timesheet_xlsx(
        unit=unit, unit_name=unit_name, first=first, last=last, month=month,
        language=language, status=status, version=int(version["version_number"]) if version else None,
        frozen=frozen, employees=employees, cells=cells, positions=positions,
        holidays=holidays, mark=_mark, group_rank=_group_rank,
        signatories=signatories, service_titles=titles,
    )
