"""A month-scoped, manually selected second schedule on TEST."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import json
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _assert_timesheet_editable, _binding, _ensure_grid, _grid_row, _month
from app.services.cabinet_schedule_roster_service import (
    TEST_DATABASE, _bump, _check_revision, _day_range, _overrides, _reset_approvals,
)
from app.services.cabinet_shift_math import full_shift_totals
from app.services.schedule_absence_codes import normalize_absence_input


def _scope(conn, user: dict[str, Any]) -> tuple[int, str, int]:
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        raise HTTPException(403, "Дополнительный табель доступен только на TEST.")
    return _binding(conn, user)


def search_extra_positions(user: dict[str, Any], month: str, query: str) -> dict[str, Any]:
    """A scope-checked prefix search over the existing position directory."""
    _month(month)
    prefix = query.strip()
    if len(prefix) > 100:
        raise HTTPException(422, "Слишком длинный поисковый запрос.")
    with engine.connect() as conn:
        unit, _, _ = _scope(conn, user)
        if len(prefix) < 2:
            return {"unit_id": unit, "items": []}
        rows = conn.execute(text("""
            SELECT position_id,name,name_kk
            FROM public.position_directory
            WHERE record_kind <> 'search_synonym'
              AND (lower(name) LIKE lower(:prefix) || '%'
                   OR lower(name_kk) LIKE lower(:prefix) || '%')
            ORDER BY lower(name),position_id LIMIT 50
        """), {"prefix": prefix}).mappings().all()
    return {"unit_id": unit, "items": [dict(row) for row in rows]}


def _replacement_captions(row: dict[str, Any]) -> dict[str, str | None]:
    """Use the employee card for the same short identity in UI and XLSX."""
    if row.get("replacement_employee_id") is None and not row.get("replacement_row_key"):
        return {"replacement_caption_ru": None, "replacement_caption_kk": None}
    from app.services.cabinet_timesheet_totals_service import _short_name

    full_name = str(row.get("replacement_employee_name") or "")
    parts = full_name.split()
    last = str(row.get("replacement_last_name") or (parts[0] if parts else ""))
    first = str(row.get("replacement_first_name") or (parts[1] if len(parts) > 1 else ""))
    middle = str(row.get("replacement_middle_name") or (parts[2] if len(parts) > 2 else ""))
    short = _short_name(last, first, middle, full_name)
    if last.endswith(("ов", "ев", "ин", "ын")):
        after_za = last + "а"
    elif last.endswith(("ова", "ева", "ина", "ына")):
        after_za = last[:-1] + "у"
    else:
        after_za = last
    short_after_za = _short_name(after_za, first, middle, full_name)
    return {"replacement_caption_ru": f"за {short_after_za}",
            "replacement_caption_kk": f"{short} орнына"}


def extra_assignments(conn, unit: int, first: date, last: date) -> list[dict[str, Any]]:
    """Only explicitly added rows with a Personnel appointment effective on the day."""
    grid = _grid_row(conn, unit, first.replace(day=1), "schedule_extra")
    if not grid:
        return []
    rows = conn.execute(text("""
        SELECT pa.assignment_id,e.employee_id,e.full_name,pa.position_id,pa.rate,
               pa.is_primary,pa.start_date,pa.end_date,pd.name AS position_name,
               pa.org_unit_id,ou.name AS source_unit_name
        FROM public.cabinet_schedule_roster_rows r
        JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
        JOIN public.employees e ON e.person_id=pa.person_id AND e.employee_id=r.employee_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
        WHERE r.grid_id=:grid AND r.removed=false
          AND pa.active_flag=true AND pa.lifecycle_status='active'
          AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
        ORDER BY e.full_name,pa.assignment_id
    """), {"grid": int(grid["grid_id"]), "first": first, "last": last}).mappings().all()
    return [dict(row) for row in rows]


def get_extra_schedule_view(user: dict[str, Any], month: str) -> dict[str, Any]:
    from app.services.cabinet_schedule_view_service import get_schedule_view
    from app.services.cabinet_schedule_view_service import _add_short_names, _display_cell
    from app.services.cabinet_month_grid_service import grouped_employee_rows
    from app.services.cabinet_august_reference_view_service import order_schedule_display_rows
    from app.services.cabinet_position_titles import confirmed_kazakh_titles
    from app.services.cabinet_month_grid_service import position_group_info
    from app.services.schedule_grid_layout import calculate_totals
    with engine.connect() as conn:
        _scope(conn, user)
    view = get_schedule_view(user, month, kind="schedule_extra")
    first, last = _month(month)
    with engine.connect() as conn:
        sources = {int(row["assignment_id"]): row["source_unit_name"] for row in
                   extra_assignments(conn, view["unit_id"], first, last)}
        grid = _grid_row(conn, view["unit_id"], first, "schedule_extra")
        lines = conn.execute(text("""
            SELECT l.row_key,l.employee_id,COALESCE(e.full_name,l.manual_employee_name) AS employee_name,
                   l.assignment_id,l.source_row_key,l.position_name,l.rate_display,
                   l.replacement_employee_id,l.replacement_row_key,
                   re.full_name AS replacement_employee_name,
                   rp.last_name AS replacement_last_name,
                   rp.first_name AS replacement_first_name,
                   rp.middle_name AS replacement_middle_name,
                   l.start_date,l.end_date,
                   pa.position_id,pd.job_code,ou.name AS source_unit_name
            FROM public.cabinet_schedule_extra_lines l
            LEFT JOIN public.employees e ON e.employee_id=l.employee_id
            LEFT JOIN public.person_assignments pa ON pa.assignment_id=l.assignment_id
            LEFT JOIN public.position_directory pd ON pd.position_id=pa.position_id
            LEFT JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
            LEFT JOIN public.employees re ON re.employee_id=l.replacement_employee_id
            LEFT JOIN public.persons rp ON rp.person_id=re.person_id
            WHERE l.grid_id=:grid AND l.removed=false
            ORDER BY l.updated_at,l.row_key
        """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
        line_cells = conn.execute(text("""
            SELECT row_key,work_date,hours,night_hours,shift_code,absence_code,
                   shift_start_at,shift_end_at
            FROM public.cabinet_schedule_extra_line_cells WHERE grid_id=:grid
        """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
        preferences = conn.execute(text("""
            SELECT p.row_key,p.employee_id,p.sort_index,p.position_name_override,
                   p.rate_display_override,p.replacement_employee_id,
                   e.full_name AS replacement_employee_name,
                   rp.last_name AS replacement_last_name,
                   rp.first_name AS replacement_first_name,
                   rp.middle_name AS replacement_middle_name
            FROM public.cabinet_schedule_extra_row_preferences p
            LEFT JOIN public.employees e ON e.employee_id=p.replacement_employee_id
            LEFT JOIN public.persons rp ON rp.person_id=e.person_id
            WHERE p.grid_id=:grid
        """), {"grid": int(grid["grid_id"])}).mappings().all() if grid else []
    for row in view.get("display_rows") or []:
        if row.get("assignment_id") is not None:
            row["source_unit_name"] = sources.get(int(row["assignment_id"]))
    cell_map = {(row["row_key"], row["work_date"]): row for row in line_cells}
    manual_replacements = {}
    if any(line["replacement_row_key"] for line in lines):
        _, manual_replacements = _manual_source_view(user, month)
    for record in lines:
        line = dict(record)
        if line["replacement_row_key"]:
            referenced = manual_replacements.get(line["replacement_row_key"])
            if referenced:
                line["replacement_employee_name"] = referenced["employee_name"]
                line["replacement_position_name"] = referenced.get("position_name")
        day_cells = []
        for day_text in view["days"]:
            cell = cell_map.get((line["row_key"], date.fromisoformat(day_text)))
            if cell:
                value = {"row_key": line["row_key"], "assignment_id": int(line["assignment_id"]) if line["assignment_id"] is not None else None,
                         "employee_id": int(line["employee_id"]) if line["employee_id"] is not None else None, "date": day_text,
                         "hours": float(cell["hours"]) if cell["hours"] is not None else None,
                         "night_hours": float(cell["night_hours"]) if cell["night_hours"] is not None else None,
                         "shift_code": cell["shift_code"], "absence_code": cell["absence_code"],
                         "shift_start_at": cell["shift_start_at"].isoformat() if cell["shift_start_at"] else None,
                         "shift_end_at": cell["shift_end_at"].isoformat() if cell["shift_end_at"] else None}
                view["cells"].append(value)
                day_cells.append(value)
            else:
                day_cells.append(None)
        _, _, group, group_kk = position_group_info(line["position_id"], line["position_name"], line["job_code"] or "")
        note = (f"Замещение: {line['replacement_employee_name']}" if line["replacement_employee_name"] else None)
        view["display_rows"].append({
            "employee_id": int(line["employee_id"]) if line["employee_id"] is not None else None,
            "employee_name": line["employee_name"],
            "row_number": len(view["display_rows"]) + 1,
            "assignment_id": int(line["assignment_id"]) if line["assignment_id"] is not None else None,
            "source_row_key": line["source_row_key"],
            "source_row": int(line["source_row_key"].split(":", 1)[1]) if line["source_row_key"] else None,
            "row_key": line["row_key"],
            "position_id": int(line["position_id"]) if line["position_id"] is not None else None,
            "position_name": line["position_name"],
            "job_code": line["job_code"], "position_group": group, "position_group_kk": group_kk,
            "rate_raw": line["rate_display"], "start_date": line["start_date"].isoformat(),
            "end_date": line["end_date"].isoformat() if line["end_date"] else None,
            "source_unit_name": line["source_unit_name"] or view["unit_name"],
            "replacement_employee_id": line["replacement_employee_id"],
            "replacement_row_key": line["replacement_row_key"],
            "replacement_employee_name": line["replacement_employee_name"],
            "replacement_position_name": line.get("replacement_position_name"),
            **_replacement_captions(line),
            "basis_index": None, "status": "Ручная строка" if line["source_row_key"] else "Действующее назначение", "note": note,
            "days_display": [_display_cell(cell) for cell in day_cells],
            "totals": calculate_totals(day_cells, days=view["days"],
                                       holidays=set(view.get("included_holidays") or [])),
            "norm_hours": None, "deviation_hours": None,
        })
    if lines or preferences:
        by_key = {row["row_key"]: row for row in preferences}
        for row in view["display_rows"]:
            pref = by_key.get(row.get("row_key"))
            if not pref:
                continue
            row["manual_order"] = pref["sort_index"]
            if pref["position_name_override"] is not None:
                row["position_name"] = pref["position_name_override"]
                row["position_name_kk"] = pref["position_name_override"]
                row["manual_position_override"] = True
                row["rate_raw"] = pref["rate_display_override"]
                row["replacement_employee_id"] = pref["replacement_employee_id"]
                row["replacement_employee_name"] = pref["replacement_employee_name"]
                row.update(_replacement_captions(pref))
                row["note"] = (f"Замещение: {pref['replacement_employee_name']}"
                               if pref["replacement_employee_name"] else None)
        ordered = order_schedule_display_rows(grouped_employee_rows(
            view["display_rows"], name_key="employee_name", position_key="position_name",
            source_order_key="row_number"))
        for row in ordered:
            group_pref = by_key.get(row.get("employee_order_key"))
            if group_pref and group_pref.get("sort_index") is not None:
                row["manual_employee_order"] = group_pref["sort_index"]
        view["display_rows"] = order_schedule_display_rows(ordered)
        for index, row in enumerate(view["display_rows"], 1):
            row["row_number"] = index
        titles = confirmed_kazakh_titles({int(row["position_id"]) for row in view["display_rows"]
                                           if row.get("position_id") is not None})
        custom_names = {str(row["position_name"]) for row in view["display_rows"]
                        if str(row.get("row_key") or "").startswith("x:")
                        or by_key.get(row.get("row_key"), {}).get("position_name_override") is not None}
        with engine.connect() as title_conn:
            translated_rows = title_conn.execute(text("""
                SELECT name,min(name_kk) AS name_kk FROM public.position_directory
                WHERE name = ANY(:names) AND record_kind <> 'search_synonym'
                GROUP BY name HAVING count(*)=1
                  AND bool_and(translation_status='confirmed')
                  AND bool_and(nullif(btrim(name_kk),'') IS NOT NULL)
            """), {"names": list(custom_names)}).mappings().all() if custom_names else []
        custom_titles = {row["name"]: row["name_kk"] for row in translated_rows}
        for row in view["display_rows"]:
            row["position_name_kk"] = (custom_titles.get(row["position_name"], row["position_name"])
                                       if str(row.get("row_key") or "").startswith("x:")
                                       or by_key.get(row.get("row_key"), {}).get("position_name_override") is not None
                                       else titles.get(int(row["position_id"])) if row.get("position_id") else None)
        _add_short_names(view["display_rows"])
    from app.services.cabinet_row_exclusion_service import filter_excluded_rows
    filter_excluded_rows(view)
    from app.services.cabinet_main_row_service import annotate_timesheet_movements
    return annotate_timesheet_movements(view)


def create_extra_schedule(user: dict[str, Any], month: str) -> dict[str, Any]:
    first, _ = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule_extra", actor)
        return {"grid_id": int(grid["grid_id"]), "revision": int(grid["revision"]),
                "month": month, "unit_id": unit}


def search_extra_candidates(user: dict[str, Any], month: str, query: str = "") -> dict[str, Any]:
    first, last = _month(month)
    query = query.strip()
    if len(query) > 100:
        raise HTTPException(422, "Слишком длинный поисковый запрос.")
    with engine.connect() as conn:
        unit, name, _ = _scope(conn, user)
        rows = conn.execute(text("""
            SELECT DISTINCT ON (pa.assignment_id)
              pa.assignment_id,e.employee_id,e.full_name AS employee_name,
              pa.org_unit_id,ou.name AS unit_name,pa.position_id,pd.name AS position_name,
              pa.rate,pa.employment_type,pa.is_primary,pa.start_date,pa.end_date
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id AND e.is_active=true
            JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
            WHERE pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
              AND (pa.org_unit_id=:unit OR (:has_query=true AND position(lower(:query) in lower(e.full_name))>0))
            ORDER BY pa.assignment_id,e.employee_id
        """), {"first": first, "last": last, "unit": unit,
               "has_query": len(query) >= 2, "query": query}).mappings().all()
        grid = _grid_row(conn, unit, first, "schedule_extra")
        selected = {int(row["assignment_id"]) for row in _overrides(conn, int(grid["grid_id"]) if grid else None)
                    if row["assignment_id"] is not None and not row["removed"]}
        selected_manual = set(conn.execute(text("""
            SELECT source_row_key FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND source_row_key IS NOT NULL AND removed=false
        """), {"grid": int(grid["grid_id"])}).scalars()) if grid else set()
        roster_employees = conn.execute(text("""
            SELECT e.employee_id,e.full_name AS employee_name,e.org_unit_id,
                   ou.name AS unit_name,e.position_id,p.name AS position_name
            FROM public.employees e
            JOIN public.org_units ou ON ou.unit_id=e.org_unit_id
            LEFT JOIN public.positions p ON p.position_id=e.position_id
            WHERE e.org_unit_id=:unit AND e.is_active=true
              AND (e.date_from IS NULL OR e.date_from<=:last)
              AND (e.date_to IS NULL OR e.date_to>=:first)
            ORDER BY e.full_name,e.employee_id
        """), {"unit": unit, "first": first, "last": last}).mappings().all()
    own, other, matches = [], [], []
    for row in rows:
        item = {**dict(row), "rate": float(row["rate"]) if row["rate"] is not None else None,
                "start_date": row["start_date"].isoformat(),
                "end_date": row["end_date"].isoformat() if row["end_date"] else None,
                "already_added": int(row["assignment_id"]) in selected}
        (own if int(row["org_unit_id"]) == unit else other).append(item)
        if len(query) >= 2 and query.casefold() in str(row["employee_name"]).casefold():
            matches.append(item)
    own.sort(key=lambda row: (row["employee_name"].casefold(), row["position_name"].casefold()))
    other.sort(key=lambda row: (row["employee_name"].casefold(), row["unit_name"].casefold()))
    matches.sort(key=lambda row: (row["employee_name"].casefold(), row["unit_name"].casefold(),
                                  row["assignment_id"]))
    from app.services.cabinet_month_grid_service import get_month_grid
    main = get_month_grid(user, kind="timesheet", month=month)
    source_revision = int(main["revision"])
    manual_sources = [{"source_row_key": row["row_key"], "source_row": row.get("source_row"),
                       "employee_name": row["employee_name"],
                       "position_name": row.get("position_name") or "",
                       "rate_display": str(row.get("rate_raw") or row.get("rate_display") or ""),
                       "unit_name": name, "already_added": row["row_key"] in selected_manual}
                      for row in main.get("display_rows") or []
                      if row.get("is_reference") and row.get("assignment_id") is None
                      and row.get("row_key", "").startswith("s:")
                      and row.get("block") not in {"Дополнительный", "Дополнительный график"}]
    sources_by_name: dict[str, list[dict[str, Any]]] = {}
    for source in manual_sources:
        sources_by_name.setdefault(" ".join(source["employee_name"].split()).casefold(), []).append(source)
    assigned_ids = {int(item["employee_id"]) for item in own}
    manual_employees = [{"employee_id": int(employee["employee_id"]),
                         "employee_name": employee["employee_name"],
                         "unit_name": employee["unit_name"],
                         "position_name": employee["position_name"] or "",
                         "source_rows": sources_by_name[" ".join(employee["employee_name"].split()).casefold()]}
                        for employee in roster_employees
                        if int(employee["employee_id"]) not in assigned_ids
                        and " ".join(employee["employee_name"].split()).casefold() in sources_by_name]
    backed_names = {" ".join(item["employee_name"].split()).casefold() for item in manual_employees}
    manual_matches = [source for source in manual_sources
                      if len(query) >= 2 and source["employee_name"].casefold().startswith(query.casefold())
                      and " ".join(source["employee_name"].split()).casefold() not in backed_names]
    return {"month": month, "unit_id": unit, "unit_name": name,
            "own": own[:200], "other": other[:50], "matches": matches[:100],
            "manual_matches": manual_matches[:100], "manual_employees": manual_employees[:200],
            "source_revision": source_revision}


def add_extra_row(user: dict[str, Any], month: str, assignment_id: int,
                  expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, "schedule_extra", actor)
        _check_revision(grid, expected_revision)
        row = conn.execute(text("""
            SELECT pa.assignment_id,e.employee_id,pa.position_id,pa.rate,
                   pa.start_date,pa.end_date
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id AND e.is_active=true
            WHERE pa.assignment_id=:assignment AND pa.active_flag=true
              AND pa.lifecycle_status='active' AND pa.start_date<=:last
              AND (pa.end_date IS NULL OR pa.end_date>=:first)
            ORDER BY e.employee_id LIMIT 1
        """), {"assignment": assignment_id, "first": first, "last": last}).mappings().first()
        if row is None:
            raise HTTPException(422, "Действующее назначение за выбранный месяц не найдено.")
        key = f"a:{assignment_id}"
        existing = conn.execute(text("""
            SELECT removed FROM public.cabinet_schedule_roster_rows
            WHERE grid_id=:grid AND row_key=:key FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "key": key}).mappings().first()
        if existing and not existing["removed"]:
            return {"revision": expected_revision, "row_key": key, "changed": False}
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_roster_rows
              (grid_id,row_key,employee_id,assignment_id,position_id,rate,
               start_date,end_date,is_draft,removed,updated_by)
            VALUES (:grid,:key,:employee,:assignment,:position,:rate,
                    :start,:end,false,false,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              employee_id=EXCLUDED.employee_id,position_id=EXCLUDED.position_id,
              rate=EXCLUDED.rate,start_date=EXCLUDED.start_date,end_date=EXCLUDED.end_date,
              removed=false,updated_by=:actor,updated_at=now()
        """), {"grid": int(grid["grid_id"]), "key": key,
               "employee": int(row["employee_id"]), "assignment": assignment_id,
               "position": int(row["position_id"]), "rate": row["rate"],
               "start": row["start_date"], "end": row["end_date"], "actor": actor})
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]),
                                 _day_range(first, last, row["start_date"], row["end_date"]),
                                 revision, actor)
        return {"revision": revision, "row_key": key, "changed": True, "reset_days": reset}


def _rate(raw: str) -> tuple[Decimal | None, str]:
    label = raw.strip().replace(" ", "")
    if label.casefold() == "факт":
        return None, "Факт"
    percent = label.endswith("%")
    number = label[:-1] if percent else label
    try:
        value = Decimal(number.replace(",", "."))
    except InvalidOperation:
        raise HTTPException(422, "Укажите ставку, например 1,0 или 0,25, либо процент 25%.")
    if percent:
        value /= 100
    if not value.is_finite() or value <= 0 or value > 2 or len(label) > 16:
        raise HTTPException(422, "Ставка должна быть больше 0 и не выше 2,0.")
    return value, label


def _manual_source_view(user: dict[str, Any], month: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    from app.services.cabinet_month_grid_service import get_month_grid
    view = get_month_grid(user, kind="timesheet", month=month)
    rows = {str(row["row_key"]): row for row in view.get("display_rows") or []
            if row.get("is_reference") and row.get("assignment_id") is None
            and str(row.get("row_key") or "").startswith("s:")
            and row.get("block") not in {"Дополнительный", "Дополнительный график"}}
    return view, rows


def _replacement_choice(conn, *, unit: int, first: date, last: date,
                        employee_id: int | None, source_row_key: str | None,
                        replacement_employee_id: int | None, replacement_row_key: str | None,
                        manual_rows: dict[str, dict[str, Any]]) -> tuple[int | None, str | None]:
    if replacement_employee_id is not None and replacement_row_key is not None:
        raise HTTPException(422, "Выберите одного замещаемого сотрудника.")
    if replacement_row_key is not None:
        if (replacement_row_key == source_row_key or replacement_row_key not in manual_rows):
            raise HTTPException(422, "Выберите действующую ручную строку состава за этот месяц.")
        return None, replacement_row_key
    if replacement_employee_id is not None:
        valid = conn.execute(text("""
            SELECT 1 FROM public.employees e
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
            WHERE e.employee_id=:replacement AND (:employee IS NULL OR e.employee_id<>:employee)
              AND pa.org_unit_id=:unit AND pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
            LIMIT 1
        """), {"replacement": replacement_employee_id, "employee": employee_id,
               "unit": unit, "first": first, "last": last}).scalar_one_or_none()
        if not valid:
            raise HTTPException(422, "Выберите замещаемого из состава своего подразделения за этот месяц.")
    return replacement_employee_id, None


def _manual_rate(raw: str, source_rate: str) -> tuple[Decimal | None, str]:
    try:
        return _rate(raw)
    except HTTPException:
        if raw.strip() == source_rate.strip() and raw.strip():
            return None, raw.strip()
        raise


def add_extra_lines(user: dict[str, Any], month: str, employee_id: int,
                    lines: list[dict[str, Any]], expected_revision: int,
                    request_id: str, *, kind: str = "schedule_extra") -> dict[str, Any]:
    """Save all requested lines atomically; assignment identity does not identify a line."""
    if kind not in {"schedule_extra", "timesheet_extra"}:
        raise HTTPException(422, "Некорректная сетка для добавления строк.")
    first, last = _month(month)
    if not 1 <= len(lines) <= 20:
        raise HTTPException(422, "Укажите от одной до 20 строк.")
    canonical_lines = [{key: value for key, value in line.items()
                        if key != "replacement_row_key" or value is not None} for line in lines]
    fingerprint = hashlib.sha256(json.dumps(
        {"month": month, "employee_id": employee_id, "lines": canonical_lines},
        sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _ensure_grid(conn, unit, first, kind, actor)
        grid = conn.execute(text("""
            SELECT grid_id,revision FROM public.cabinet_month_grids
            WHERE grid_id=:grid FOR UPDATE
        """), {"grid": int(grid["grid_id"])}).mappings().one()
        previous = conn.execute(text("""
            SELECT row_key,request_line_index,request_fingerprint
            FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND request_id=CAST(:request AS uuid)
            ORDER BY request_line_index
        """), {"grid": int(grid["grid_id"]), "request": request_id}).mappings().all()
        if previous:
            if (len(previous) != len(lines) or
                    any(row["request_fingerprint"] != fingerprint or
                        row["request_line_index"] != index for index, row in enumerate(previous))):
                raise HTTPException(409, "Этот запрос уже сохранён с другим составом строк. Обновите график.")
            return {"revision": int(grid["revision"]),
                    "row_keys": [row["row_key"] for row in previous],
                    "reset_days": [], "replayed": True}
        _check_revision(grid, expected_revision)
        if kind == "timesheet_extra":
            _assert_timesheet_editable(conn, int(grid["grid_id"]))
        assignments = conn.execute(text("""
            SELECT pa.assignment_id,pa.start_date,pa.end_date,pd.name AS position_name
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
            WHERE e.employee_id=:employee AND e.is_active=true
              AND pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
        """), {"employee": employee_id, "first": first, "last": last}).mappings().all()
        by_assignment = {int(row["assignment_id"]): row for row in assignments}
        if not by_assignment:
            raise HTTPException(422, "Действующее назначение сотрудника за месяц не найдено.")
        source_view, manual_rows = _manual_source_view(user, month)
        source_grid = _grid_row(conn, unit, first, "timesheet")
        if source_grid and int(source_grid["revision"]) != int(source_view["revision"]):
            raise HTTPException(409, "Основной табель изменился. Повторите выбор замещаемого сотрудника.")
        replacements = {int(row["employee_id"]) for row in conn.execute(text("""
            SELECT DISTINCT e.employee_id FROM public.employees e
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
            WHERE pa.org_unit_id=:unit AND pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
        """), {"unit": unit, "first": first, "last": last}).mappings()}
        existing_lines = conn.execute(text("""
            SELECT assignment_id,position_name,rate_display,replacement_employee_id,replacement_row_key
            FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND employee_id=:employee AND removed=false
        """), {"grid": int(grid["grid_id"]), "employee": employee_id}).mappings().all() if kind == "timesheet_extra" else []
        next_line_order = len(existing_lines)
        if kind == "timesheet_extra":
            from app.services.cabinet_main_row_service import _put_pref
            saved_order = conn.execute(text("""
                SELECT MAX(p.sort_index) FROM public.cabinet_schedule_extra_row_preferences p
                JOIN public.cabinet_schedule_extra_lines l
                  ON l.grid_id=p.grid_id AND l.row_key=p.row_key
                WHERE p.grid_id=:grid AND l.employee_id=:employee AND l.removed=false
            """), {"grid": int(grid["grid_id"]), "employee": employee_id}).scalar_one()
            if saved_order is not None:
                next_line_order = max(next_line_order, int(saved_order) + 1)
        keys = []
        for index, line in enumerate(lines):
            assignment = by_assignment.get(int(line["assignment_id"]))
            if assignment is None:
                raise HTTPException(422, {"line_index": index, "field": "assignment_id",
                                          "message": "Назначение строки не принадлежит выбранному сотруднику или месяцу."})
            position = " ".join(str(line.get("position_name") or assignment["position_name"]).split())
            if not position or len(position) > 200:
                raise HTTPException(422, {"line_index": index, "field": "position_name",
                                          "message": "Укажите должность или основание длиной до 200 символов."})
            rate_input = str(line["rate_display"] or "")
            if not rate_input.strip() and position.casefold() == "факт":
                rate_input = "Факт"
            try:
                value, display = _rate(rate_input)
            except HTTPException as exc:
                raise HTTPException(422, {"line_index": index, "field": "rate_display",
                                          "message": str(exc.detail)}) from exc
            replacement = line.get("replacement_employee_id")
            replacement_key = line.get("replacement_row_key")
            if replacement is not None and (int(replacement) not in replacements or int(replacement) == employee_id):
                raise HTTPException(422, {"line_index": index, "field": "replacement_employee_id",
                                          "message": "Выберите замещаемого сотрудника своего подразделения."})
            if replacement_key is not None and (replacement is not None or replacement_key not in manual_rows):
                raise HTTPException(422, {"line_index": index, "field": "replacement_row_key",
                                          "message": "Выберите ручную строку замещаемого из основного табеля за этот месяц."})
            signature = (int(assignment["assignment_id"]), position.casefold(), display.casefold(),
                         int(replacement) if replacement is not None else None, replacement_key)
            if kind == "timesheet_extra" and any(
                (int(item["assignment_id"]), str(item["position_name"]).casefold(),
                 str(item["rate_display"]).casefold(),
                 int(item["replacement_employee_id"]) if item["replacement_employee_id"] is not None else None,
                 item["replacement_row_key"]) == signature for item in existing_lines
            ):
                raise HTTPException(409, {"line_index": index, "field": "position_name",
                                          "message": "Такая строка уже есть в дополнительном табеле."})
            key = f"x:{uuid4().hex}"
            conn.execute(text("""
                INSERT INTO public.cabinet_schedule_extra_lines
                  (grid_id,row_key,employee_id,assignment_id,position_name,rate_value,
                   rate_display,replacement_employee_id,replacement_row_key,start_date,end_date,updated_by,
                   request_id,request_line_index,request_fingerprint)
                VALUES (:grid,:key,:employee,:assignment,:position,:rate,:display,
                        :replacement,:replacement_key,:start,:end,:actor,CAST(:request AS uuid),:index,:fingerprint)
            """), {"grid": int(grid["grid_id"]), "key": key, "employee": employee_id,
                   "assignment": int(assignment["assignment_id"]), "position": position,
                   "rate": value, "display": display, "replacement": replacement,
                   "replacement_key": replacement_key,
                   "start": assignment["start_date"], "end": assignment["end_date"], "actor": actor,
                   "request": request_id, "index": index, "fingerprint": fingerprint})
            if kind == "timesheet_extra":
                existing_lines.append({"assignment_id": int(assignment["assignment_id"]),
                                       "position_name": position, "rate_display": display,
                                       "replacement_employee_id": replacement,
                                       "replacement_row_key": replacement_key})
                _put_pref(conn, int(grid["grid_id"]), key, employee_id, actor,
                          sort_index=next_line_order + index)
            keys.append(key)
        revision = _bump(conn, int(grid["grid_id"]), actor)
        return {"revision": revision, "row_keys": keys, "reset_days": []}


def add_manual_extra_line(user: dict[str, Any], month: str, source_row_key: str,
                          source_revision: int, position_name: str, rate_display: str,
                          replacement_employee_id: int | None, replacement_row_key: str | None,
                          expected_revision: int, request_id: str) -> dict[str, Any]:
    """Add an independent x: line linked to one existing manual timesheet row."""
    first, last = _month(month)
    source_view, manual_rows = _manual_source_view(user, month)
    source = manual_rows.get(source_row_key)
    if source is None:
        raise HTTPException(404, "Ручная строка не найдена в основном табеле выбранного месяца.")
    if int(source_view["revision"]) != source_revision:
        raise HTTPException(409, "Основной табель изменился. Выберите исходную строку заново.")
    position = " ".join(position_name.split())
    if not position or len(position) > 200:
        raise HTTPException(422, "Укажите должность или основание длиной до 200 символов.")
    source_rate = str(source.get("rate_raw") or source.get("rate_display") or "")
    value, display = _manual_rate(rate_display, source_rate)
    payload = {"month": month, "source_row_key": source_row_key, "position_name": position,
               "rate_display": display, "replacement_employee_id": replacement_employee_id,
               "replacement_row_key": replacement_row_key}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        if int(source_view["unit_id"]) != unit:
            raise HTTPException(403, "Ручная строка относится к другому подразделению.")
        main = _grid_row(conn, unit, first, "timesheet")
        if (int(main["revision"]) if main else 0) != source_revision:
            raise HTTPException(409, "Основной табель изменился. Выберите исходную строку заново.")
        grid = _ensure_grid(conn, unit, first, "schedule_extra", actor)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        prior = conn.execute(text("""
            SELECT row_key,request_fingerprint FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND request_id=CAST(:request AS uuid)
        """), {"grid": int(grid["grid_id"]), "request": request_id}).mappings().all()
        if prior:
            if len(prior) != 1 or prior[0]["request_fingerprint"] != fingerprint:
                raise HTTPException(409, "Запрос уже сохранён с другими данными.")
            return {"revision": int(grid["revision"]), "row_key": prior[0]["row_key"], "replayed": True}
        _check_revision(grid, expected_revision)
        replacement_employee_id, replacement_row_key = _replacement_choice(
            conn, unit=unit, first=first, last=last, employee_id=None,
            source_row_key=source_row_key, replacement_employee_id=replacement_employee_id,
            replacement_row_key=replacement_row_key, manual_rows=manual_rows)
        key = f"x:{uuid4().hex}"
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_extra_lines
              (grid_id,row_key,employee_id,assignment_id,manual_employee_name,source_row_key,
               position_name,rate_value,rate_display,replacement_employee_id,replacement_row_key,
               start_date,end_date,updated_by,request_id,request_line_index,request_fingerprint)
            VALUES (:grid,:key,NULL,NULL,:name,:source,:position,:rate,:display,:replacement,
                    :replacement_key,:first,:last,:actor,CAST(:request AS uuid),0,:fingerprint)
        """), {"grid": int(grid["grid_id"]), "key": key, "name": source["employee_name"],
               "source": source_row_key, "position": position, "rate": value,
               "display": display, "replacement": replacement_employee_id,
               "replacement_key": replacement_row_key, "first": first, "last": last,
               "actor": actor, "request": request_id, "fingerprint": fingerprint})
        return {"revision": _bump(conn, int(grid["grid_id"]), actor),
                "row_key": key, "reset_days": []}


def _retain_excluded_row(conn, grid_id: int, row_key: str,
                         employee_id: int | None, actor: int) -> None:
    """Keep a month-scoped tombstone when a displayed source line is removed."""
    conn.execute(text("""
        INSERT INTO public.cabinet_schedule_extra_row_preferences
          (grid_id,row_key,employee_id,excluded_from_grid,updated_by)
        VALUES (:grid,:key,:employee,true,:actor)
        ON CONFLICT (grid_id,row_key) DO UPDATE SET
          excluded_from_grid=true,updated_by=EXCLUDED.updated_by,updated_at=now()
    """), {"grid": grid_id, "key": row_key, "employee": employee_id, "actor": actor})


def remove_extra_line(user: dict[str, Any], month: str, row_key: str,
                      expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный график не найден.")
        row = conn.execute(text("""
            UPDATE public.cabinet_schedule_extra_lines SET removed=true,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND row_key=:key AND removed=false
            RETURNING employee_id,start_date,end_date
        """), {"grid": int(grid["grid_id"]), "key": row_key, "actor": actor}).mappings().first()
        if row is None:
            raise HTTPException(404, "Строка не найдена.")
        _retain_excluded_row(conn, int(grid["grid_id"]), row_key, row["employee_id"], actor)
        marked_days = conn.execute(text("""
            SELECT work_date FROM public.cabinet_schedule_extra_line_cells
            WHERE grid_id=:grid AND row_key=:key
              AND (hours IS NOT NULL OR shift_code IS NOT NULL OR absence_code IS NOT NULL
                   OR shift_start_at IS NOT NULL)
            ORDER BY work_date
        """), {"grid": int(grid["grid_id"]), "key": row_key}).scalars().all()
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]), marked_days, revision, actor)
        return {"revision": revision, "removed": True, "reset_days": reset}


def update_extra_line(user: dict[str, Any], month: str, row_key: str,
                      line: dict[str, Any], expected_revision: int) -> dict[str, Any]:
    if row_key.startswith("a:"):
        return _update_legacy_extra_row(user, month, row_key, line, expected_revision)
    first, last = _month(month)
    visible_order = get_extra_schedule_view(user, month)["display_rows"]
    source_view, manual_rows = _manual_source_view(user, month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный график не найден.")
        old = conn.execute(text("""
            SELECT employee_id,assignment_id,position_name,rate_display,
                   replacement_employee_id,replacement_row_key,start_date,end_date
            FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND row_key=:key AND removed=false FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "key": row_key}).mappings().first()
        if old is None:
            raise HTTPException(404, "Строка не найдена.")
        assignment = conn.execute(text("""
            SELECT pa.start_date,pa.end_date,pd.name AS position_name
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
            WHERE pa.assignment_id=:assignment AND e.employee_id=:employee
              AND pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
        """), {"assignment": int(line["assignment_id"]), "employee": int(old["employee_id"]),
               "first": first, "last": last}).mappings().first()
        if assignment is None:
            raise HTTPException(422, "Назначение строки не принадлежит сотруднику или месяцу.")
        position = " ".join(str(line.get("position_name") or assignment["position_name"]).split())
        if not position or len(position) > 200:
            raise HTTPException(422, "Укажите должность или основание длиной до 200 символов.")
        rate_input = str(line["rate_display"] or "")
        if not rate_input.strip() and position.casefold() == "факт":
            rate_input = "Факт"
        rate, display = _rate(rate_input)
        source_grid = _grid_row(conn, unit, first, "timesheet")
        if line.get("replacement_row_key") and source_grid and int(source_grid["revision"]) != int(source_view["revision"]):
            raise HTTPException(409, "Основной табель изменился. Повторите выбор замещаемого сотрудника.")
        replacement, replacement_key = _replacement_choice(
            conn, unit=unit, first=first, last=last, employee_id=int(old["employee_id"]),
            source_row_key=None, replacement_employee_id=line.get("replacement_employee_id"),
            replacement_row_key=line.get("replacement_row_key"), manual_rows=manual_rows)
        if (int(old["assignment_id"]) == int(line["assignment_id"])
                and old["position_name"] == position and old["rate_display"] == display
                and old["replacement_employee_id"] == replacement
                and old["replacement_row_key"] == replacement_key):
            return {"revision": expected_revision, "row_key": row_key, "reset_days": []}
        _remember_extra_order(conn, int(grid["grid_id"]), int(old["employee_id"]),
                              visible_order, actor)
        conn.execute(text("""
            UPDATE public.cabinet_schedule_extra_lines SET
              assignment_id=:assignment,position_name=:position,rate_value=:rate,
              rate_display=:display,replacement_employee_id=:replacement,
              replacement_row_key=:replacement_key,
              start_date=:start,end_date=:end,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND row_key=:key
        """), {"grid": int(grid["grid_id"]), "key": row_key,
               "assignment": int(line["assignment_id"]), "position": position,
               "rate": rate, "display": display, "replacement": replacement,
               "replacement_key": replacement_key,
               "start": assignment["start_date"], "end": assignment["end_date"], "actor": actor})
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = []
        if (int(old["assignment_id"]) != int(line["assignment_id"])
                or old["start_date"] != assignment["start_date"]
                or old["end_date"] != assignment["end_date"]):
            affected = set(_day_range(first, last, old["start_date"], old["end_date"]))
            affected.update(_day_range(first, last, assignment["start_date"], assignment["end_date"]))
            reset = _reset_approvals(conn, int(grid["grid_id"]), sorted(affected), revision, actor)
        return {"revision": revision, "row_key": row_key, "reset_days": reset}


def update_manual_extra_line(user: dict[str, Any], month: str, row_key: str,
                             position_name: str, rate_display: str,
                             replacement_employee_id: int | None,
                             replacement_row_key: str | None,
                             expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    source_view, manual_rows = _manual_source_view(user, month)
    position = " ".join(position_name.split())
    if not position or len(position) > 200:
        raise HTTPException(422, "Укажите должность или основание длиной до 200 символов.")
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный график не найден.")
        old = conn.execute(text("""
            SELECT source_row_key,position_name,rate_display,
                   replacement_employee_id,replacement_row_key
            FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND row_key=:key AND source_row_key IS NOT NULL AND removed=false
            FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "key": row_key}).mappings().first()
        if old is None:
            raise HTTPException(404, "Ручная строка дополнительного графика не найдена.")
        source = manual_rows.get(old["source_row_key"])
        if source is None:
            raise HTTPException(409, "Исходная ручная строка больше не видна в основном табеле.")
        main = _grid_row(conn, unit, first, "timesheet")
        if (int(main["revision"]) if main else 0) != int(source_view["revision"]):
            raise HTTPException(409, "Основной табель изменился. Повторите редактирование.")
        source_rate = str(source.get("rate_raw") or source.get("rate_display") or "")
        value, display = _manual_rate(rate_display, source_rate)
        replacement_employee_id, replacement_row_key = _replacement_choice(
            conn, unit=unit, first=first, last=last, employee_id=None,
            source_row_key=old["source_row_key"], replacement_employee_id=replacement_employee_id,
            replacement_row_key=replacement_row_key, manual_rows=manual_rows)
        if (old["position_name"] == position and old["rate_display"] == display
                and old["replacement_employee_id"] == replacement_employee_id
                and old["replacement_row_key"] == replacement_row_key):
            return {"revision": expected_revision, "row_key": row_key, "reset_days": []}
        conn.execute(text("""
            UPDATE public.cabinet_schedule_extra_lines SET position_name=:position,
              rate_value=:rate,rate_display=:display,replacement_employee_id=:replacement,
              replacement_row_key=:replacement_key,updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND row_key=:key
        """), {"grid": int(grid["grid_id"]), "key": row_key, "position": position,
               "rate": value, "display": display, "replacement": replacement_employee_id,
               "replacement_key": replacement_row_key, "actor": actor})
        return {"revision": _bump(conn, int(grid["grid_id"]), actor),
                "row_key": row_key, "reset_days": []}


def _remember_extra_order(conn, grid_id: int, employee_id: int,
                          display_rows: list[dict[str, Any]], actor: int) -> None:
    """Keep an edit of an unnumbered line from moving it by updated_at."""
    keys = list(dict.fromkeys(str(row["row_key"]) for row in display_rows
                              if row.get("employee_id") == employee_id
                              and row.get("row_key") and not row.get("is_reference")))
    for index, key in enumerate(keys):
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_extra_row_preferences
              (grid_id,row_key,employee_id,sort_index,updated_by)
            VALUES (:grid,:key,:employee,:index,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              sort_index=EXCLUDED.sort_index,updated_by=EXCLUDED.updated_by,
              updated_at=now()
        """), {"grid": grid_id, "key": key, "employee": employee_id,
               "index": index, "actor": actor})


def _update_legacy_extra_row(user: dict[str, Any], month: str, row_key: str,
                             line: dict[str, Any], expected_revision: int) -> dict[str, Any]:
    """Store editable labels for an a: row without changing its assignment or cells."""
    first, last = _month(month)
    visible_order = get_extra_schedule_view(user, month)["display_rows"]
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный график не найден.")
        old = conn.execute(text("""
            SELECT r.employee_id,r.assignment_id,pd.name AS assignment_position_name,
                   pa.rate AS assignment_rate,p.position_name_override,
                   p.rate_display_override,p.replacement_employee_id
            FROM public.cabinet_schedule_roster_rows r
            JOIN public.person_assignments pa ON pa.assignment_id=r.assignment_id
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
            LEFT JOIN public.cabinet_schedule_extra_row_preferences p
              ON p.grid_id=r.grid_id AND p.row_key=r.row_key
            WHERE r.grid_id=:grid AND r.row_key=:key AND r.removed=false
              AND pa.active_flag=true AND pa.lifecycle_status='active'
              AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
            FOR UPDATE OF r
        """), {"grid": int(grid["grid_id"]), "key": row_key,
               "first": first, "last": last}).mappings().first()
        if old is None:
            raise HTTPException(404, "Строка дополнительного графика не найдена.")
        if int(line["assignment_id"]) != int(old["assignment_id"]):
            raise HTTPException(422, "Кадровое назначение исходной строки изменять нельзя.")
        position = " ".join(str(line.get("position_name") or "").split())
        if not position or len(position) > 200:
            raise HTTPException(422, "Укажите должность или основание длиной до 200 символов.")
        _, display = _rate(str(line.get("rate_display") or ""))
        replacement = line.get("replacement_employee_id")
        if replacement is not None:
            valid = conn.execute(text("""
                SELECT 1 FROM public.employees e
                JOIN public.person_assignments pa ON pa.person_id=e.person_id
                WHERE e.employee_id=:replacement AND e.employee_id<>:employee
                  AND pa.org_unit_id=:unit AND pa.active_flag=true AND pa.lifecycle_status='active'
                  AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first)
                LIMIT 1
            """), {"replacement": replacement, "employee": int(old["employee_id"]),
                   "unit": unit, "first": first, "last": last}).scalar_one_or_none()
            if not valid:
                raise HTTPException(422, "Выберите замещаемого сотрудника своего подразделения.")
        current_position = old["position_name_override"] or old["assignment_position_name"]
        current_rate = old["rate_display_override"] or str(old["assignment_rate"])
        if (position == current_position and display == current_rate
                and replacement == old["replacement_employee_id"]):
            return {"revision": expected_revision, "row_key": row_key, "reset_days": []}
        _remember_extra_order(conn, int(grid["grid_id"]), int(old["employee_id"]),
                              visible_order, actor)
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_extra_row_preferences
              (grid_id,row_key,employee_id,position_name_override,rate_display_override,
               replacement_employee_id,updated_by)
            VALUES (:grid,:key,:employee,:position,:rate,:replacement,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              position_name_override=EXCLUDED.position_name_override,
              rate_display_override=EXCLUDED.rate_display_override,
              replacement_employee_id=EXCLUDED.replacement_employee_id,
              updated_by=EXCLUDED.updated_by,updated_at=now()
        """), {"grid": int(grid["grid_id"]), "key": row_key,
               "employee": int(old["employee_id"]), "position": position,
               "rate": display, "replacement": replacement, "actor": actor})
        return {"revision": _bump(conn, int(grid["grid_id"]), actor),
                "row_key": row_key, "reset_days": []}


def reorder_extra_rows(user: dict[str, Any], month: str, employee_id: int,
                       row_keys: list[str], expected_revision: int) -> dict[str, Any]:
    first, _ = _month(month)
    if not row_keys or len(row_keys) > 100 or len(set(row_keys)) != len(row_keys):
        raise HTTPException(422, "Некорректный порядок строк.")
    visible = [str(row["row_key"]) for row in get_extra_schedule_view(user, month)["display_rows"]
               if row.get("employee_id") == employee_id and row.get("row_key")
               and not row.get("is_reference")]
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный график не найден.")
        if set(row_keys) != set(visible) or len(row_keys) != len(visible):
            raise HTTPException(409, "Состав строк изменился. Обновите график.")
        existing = {row["row_key"]: row["sort_index"] for row in conn.execute(text("""
            SELECT row_key,sort_index FROM public.cabinet_schedule_extra_row_preferences
            WHERE grid_id=:grid AND employee_id=:employee
        """), {"grid": int(grid["grid_id"]), "employee": employee_id}).mappings()}
        if all(existing.get(key) == index for index, key in enumerate(row_keys)):
            return {"revision": expected_revision, "row_keys": row_keys, "changed": False}
        for index, row_key in enumerate(row_keys):
            conn.execute(text("""
                INSERT INTO public.cabinet_schedule_extra_row_preferences
                  (grid_id,row_key,employee_id,sort_index,updated_by)
                VALUES (:grid,:key,:employee,:index,:actor)
                ON CONFLICT (grid_id,row_key) DO UPDATE SET
                  sort_index=EXCLUDED.sort_index,updated_by=EXCLUDED.updated_by,
                  updated_at=now()
            """), {"grid": int(grid["grid_id"]), "key": row_key,
                   "employee": employee_id, "index": index, "actor": actor})
        return {"revision": _bump(conn, int(grid["grid_id"]), actor),
                "row_keys": row_keys, "changed": True}


def save_extra_line_cell(user: dict[str, Any], month: str, row_key: str,
                         work_date: date, expected_revision: int, *,
                         hours: Decimal | None, night_hours: Decimal | None,
                         shift_code: str | None, absence_code: str | None,
                         shift_start_at: datetime | None, shift_end_at: datetime | None,
                         kind: str = "schedule_extra") -> dict[str, Any]:
    first, last = _month(month)
    if not first <= work_date <= last:
        raise HTTPException(422, "Дата вне месяца.")
    shift = (shift_code or "").strip() or None
    absence = normalize_absence_input(absence_code)
    if shift_start_at is not None or shift_end_at is not None:
        if (shift_start_at is None or shift_end_at is None or shift_start_at.tzinfo or shift_end_at.tzinfo
                or shift_start_at.date() != work_date or not shift_start_at < shift_end_at
                or shift_end_at - shift_start_at > timedelta(hours=24) or shift or absence):
            raise HTTPException(422, "Некорректное время смены.")
        hours, night_hours = full_shift_totals(shift_start_at, shift_end_at)
    if ((shift and len(shift) > 12) or (hours is not None and not 0 <= hours <= 24)
            or (night_hours is not None and (hours is None or not 0 <= night_hours <= hours))
            or (absence and absence not in {"О", "ОТ", "Б", "А", "К", "ДО", "Д", "Ә", "Ә/Р", "ОБС", "Н", "ПР"})
            or sum(value is not None for value in (shift, hours, absence)) > 1):
        raise HTTPException(422, "Укажите часы, код смены или код отсутствия.")
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        if kind not in {"schedule_extra", "timesheet_extra"}:
            raise HTTPException(422, "Unsupported grid kind.")
        grid = _grid_row(conn, unit, first, kind, lock=True)
        if kind == "timesheet_extra" and grid is not None:
            from app.services.cabinet_month_grid_service import _assert_timesheet_editable
            _assert_timesheet_editable(conn, int(grid["grid_id"]))
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный график не найден.")
        line = conn.execute(text("""
            SELECT start_date,end_date FROM public.cabinet_schedule_extra_lines
            WHERE grid_id=:grid AND row_key=:key AND removed=false
        """), {"grid": int(grid["grid_id"]), "key": row_key}).mappings().first()
        if line is None or work_date < line["start_date"] or (line["end_date"] and work_date > line["end_date"]):
            raise HTTPException(403, "Строка не действует на эту дату.")
        fields = {"hours": hours, "night_hours": night_hours, "shift_code": shift,
                  "absence_code": absence, "shift_start_at": shift_start_at, "shift_end_at": shift_end_at}
        prior = conn.execute(text("""
            SELECT hours,night_hours,shift_code,absence_code,shift_start_at,shift_end_at
            FROM public.cabinet_schedule_extra_line_cells
            WHERE grid_id=:grid AND row_key=:key AND work_date=:day
        """), {"grid": int(grid["grid_id"]), "key": row_key, "day": work_date}).mappings().first()
        if (prior and all(prior[key] == value for key, value in fields.items())) or (
                prior is None and all(value is None for value in fields.values())):
            return {"revision": expected_revision, "approved_reset": False}
        params = {"grid": int(grid["grid_id"]), "key": row_key, "day": work_date,
                  "actor": actor, **fields}
        if all(value is None for value in fields.values()):
            conn.execute(text("""
                DELETE FROM public.cabinet_schedule_extra_line_cells
                WHERE grid_id=:grid AND row_key=:key AND work_date=:day
            """), params)
        else:
            conn.execute(text("""
                INSERT INTO public.cabinet_schedule_extra_line_cells
                  (grid_id,row_key,work_date,hours,night_hours,shift_code,absence_code,
                   shift_start_at,shift_end_at,updated_by)
                VALUES (:grid,:key,:day,:hours,:night_hours,:shift_code,:absence_code,
                        :shift_start_at,:shift_end_at,:actor)
                ON CONFLICT (grid_id,row_key,work_date) DO UPDATE SET
                  hours=EXCLUDED.hours,night_hours=EXCLUDED.night_hours,
                  shift_code=EXCLUDED.shift_code,absence_code=EXCLUDED.absence_code,
                  shift_start_at=EXCLUDED.shift_start_at,shift_end_at=EXCLUDED.shift_end_at,
                  updated_by=EXCLUDED.updated_by,updated_at=now()
            """), params)
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]), [work_date], revision, actor)
        return {"revision": revision, "approved_reset": bool(reset)}


def remove_extra_row(user: dict[str, Any], month: str, row_key: str,
                     expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный табель не найден.")
        row = conn.execute(text("""
            SELECT row_key,employee_id,assignment_id,start_date,end_date FROM public.cabinet_schedule_roster_rows
            WHERE grid_id=:grid AND row_key=:key AND removed=false FOR UPDATE
        """), {"grid": int(grid["grid_id"]), "key": row_key}).mappings().first()
        if row is None:
            raise HTTPException(404, "Строка дополнительного табеля не найдена.")
        conn.execute(text("""
            UPDATE public.cabinet_schedule_roster_rows SET removed=true,
              updated_by=:actor,updated_at=now()
            WHERE grid_id=:grid AND row_key=:key
        """), {"grid": int(grid["grid_id"]), "key": row_key, "actor": actor})
        _retain_excluded_row(conn, int(grid["grid_id"]), row_key, row["employee_id"], actor)
        marked_days = conn.execute(text("""
            SELECT work_date FROM public.cabinet_schedule_assignment_cells
            WHERE grid_id=:grid AND assignment_id=:assignment
              AND (hours IS NOT NULL OR shift_code IS NOT NULL OR absence_code IS NOT NULL
                   OR shift_start_at IS NOT NULL)
            ORDER BY work_date
        """), {"grid": int(grid["grid_id"]),
               "assignment": int(row["assignment_id"])}).scalars().all()
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]), marked_days, revision, actor)
        return {"revision": revision, "removed": True, "reset_days": reset}


def refresh_extra_rows(user: dict[str, Any], month: str,
                       expected_revision: int) -> dict[str, Any]:
    first, last = _month(month)
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, "schedule_extra", lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Дополнительный табель не найден.")
        current = _overrides(conn, int(grid["grid_id"]))
        active = {int(row["assignment_id"]): row for row in
                  extra_assignments(conn, unit, first, last)}
        changed = 0
        stale = []
        affected: set[date] = set()
        for row in current:
            if row["removed"] or row["assignment_id"] is None:
                continue
            candidate = active.get(int(row["assignment_id"]))
            if candidate is None:
                stale.append({"row_key": row["row_key"], "employee_name": row["employee_name"]})
                continue
            fields = (("position_id", "position_id"), ("rate", "rate"),
                      ("start_date", "start_date"), ("end_date", "end_date"))
            if all(row[left] == candidate[right] for left, right in fields):
                continue
            conn.execute(text("""
                UPDATE public.cabinet_schedule_roster_rows SET
                  position_id=:position,rate=:rate,start_date=:start,end_date=:end,
                  updated_by=:actor,updated_at=now()
                WHERE grid_id=:grid AND row_key=:key
            """), {"grid": int(grid["grid_id"]), "key": row["row_key"],
                   "position": candidate["position_id"], "rate": candidate["rate"],
                   "start": candidate["start_date"], "end": candidate["end_date"],
                   "actor": actor})
            changed += 1
            affected.update(_day_range(first, last, row["start_date"], row["end_date"]))
            affected.update(_day_range(first, last, candidate["start_date"], candidate["end_date"]))
        if not changed:
            return {"revision": expected_revision, "changed_rows": 0, "stale": stale}
        revision = _bump(conn, int(grid["grid_id"]), actor)
        reset = _reset_approvals(conn, int(grid["grid_id"]), sorted(affected), revision, actor)
        return {"revision": revision, "changed_rows": changed,
                "stale": stale, "reset_days": reset}
