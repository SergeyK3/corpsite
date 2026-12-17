"""TEST-only presentation metadata for existing main schedule and timesheet rows.

Rows and their day cells stay in their original stores.  Source rows are keyed by
their August source row number, so several lines for one person remain distinct.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import (
    _assert_timesheet_editable, _binding, _grid_row, _month,
)
from app.services.cabinet_schedule_roster_service import TEST_DATABASE, _bump, _check_revision


def _scope(conn, user: dict[str, Any]) -> tuple[int, str, int]:
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        raise HTTPException(403, "Редактирование строк основного графика и табеля доступно только на TEST.")
    return _binding(conn, user)


def _key(row: dict[str, Any]) -> str:
    if row.get("source_row") is not None and row.get("is_reference"):
        return f"s:{int(row['source_row'])}"
    if row.get("row_key"):
        return str(row["row_key"])
    if row.get("assignment_id") is not None:
        return f"a:{int(row['assignment_id'])}"
    if row.get("source_row") is not None:
        return f"s:{int(row['source_row'])}"
    return f"e:{int(row['employee_id'])}"


def _employee_preference_key(row: dict[str, Any]) -> str:
    key = str(row.get("employee_order_key") or f"employee:{row['employee_id']}")
    return f"{key}:additional" if row.get("block") == "Дополнительный" else key


def apply_main_row_preferences(view: dict[str, Any]) -> dict[str, Any]:
    if view.get("kind") not in {"schedule", "timesheet", "timesheet_extra"}:
        return view
    first, last = _month(view["month"])
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
            return view
        grid = _grid_row(conn, int(view["unit_id"]), first, view["kind"])
        prefs = conn.execute(text("""
            SELECT p.row_key,p.sort_index,p.position_name_override,p.rate_display_override,
                   p.replacement_employee_id,p.replacement_row_key,
                   p.basis_order_id,p.basis_external_number,p.basis_external_date,
                   po.order_number AS basis_order_number,po.order_date AS basis_order_date,
                   re.full_name AS replacement_employee_name,
                   ri.position_name AS replacement_position_name,
                   ri.unit_name AS replacement_unit_name,
                   rp.last_name AS replacement_last_name,rp.first_name AS replacement_first_name,
                   rp.middle_name AS replacement_middle_name
            FROM public.cabinet_schedule_extra_row_preferences p
            LEFT JOIN public.personnel_orders po ON po.order_id=p.basis_order_id
            LEFT JOIN public.employees re ON re.employee_id=p.replacement_employee_id
            LEFT JOIN LATERAL (
                SELECT pd.name AS position_name,ou.name AS unit_name
                FROM public.person_assignments pa
                JOIN public.position_directory pd ON pd.position_id=pa.position_id
                JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
                WHERE pa.person_id=re.person_id AND pa.active_flag=true
                  AND pa.lifecycle_status='active' AND pa.start_date<=:last
                  AND (pa.end_date IS NULL OR pa.end_date>=:first)
                ORDER BY (pa.org_unit_id=:unit) DESC,pa.is_primary DESC,pa.assignment_id
                LIMIT 1
            ) ri ON TRUE
            LEFT JOIN public.persons rp ON rp.person_id=re.person_id
            WHERE p.grid_id=:grid
        """), {"grid": int(grid["grid_id"]), "first": first,
               "last": last, "unit": int(view["unit_id"])}).mappings().all() if grid else []
    by_key = {str(p["row_key"]): p for p in prefs}
    from app.services.cabinet_extra_schedule_service import _replacement_captions
    from app.services.cabinet_august_reference_view_service import order_schedule_display_rows

    source_rows = view.get("display_rows") or []
    audit = view.get("totals_audit")
    audit_by_key = None
    if isinstance(audit, list) and source_rows:
        from app.services.cabinet_timesheet_totals_service import TOTAL_KEYS
        width = len(TOTAL_KEYS)
        if len(audit) == len(source_rows) * width:
            audit_by_key = {_key(row): audit[index * width:(index + 1) * width]
                            for index, row in enumerate(source_rows)}
    rows = order_schedule_display_rows(source_rows)
    for row in rows:
        row["row_key"] = _key(row)
        pref = by_key.get(row["row_key"])
        if pref:
            row["basis_order_id"] = pref["basis_order_id"]
            row["basis_order_number"] = pref["basis_order_number"]
            row["basis_order_date"] = (pref["basis_order_date"].isoformat()
                                        if pref["basis_order_date"] else None)
            row["basis_external_number"] = pref["basis_external_number"]
            row["basis_external_date"] = (pref["basis_external_date"].isoformat()
                                           if pref["basis_external_date"] else None)
            row["manual_order"] = pref["sort_index"]
            if pref["position_name_override"] is not None:
                row["position_name"] = pref["position_name_override"]
                row["position_name_kk"] = None
                row["manual_position_override"] = True
            if pref["rate_display_override"] is not None:
                row["rate_raw"] = pref["rate_display_override"]
                row["rate_display"] = pref["rate_display_override"]
                row["manual_rate_override"] = True
            if pref["replacement_employee_id"] is not None:
                row["replacement_employee_id"] = int(pref["replacement_employee_id"])
                row["replacement_employee_name"] = pref["replacement_employee_name"]
                row["replacement_position_name"] = pref["replacement_position_name"]
                row["replacement_unit_name"] = pref["replacement_unit_name"]
                row.update(_replacement_captions(dict(pref)))
            if pref["replacement_row_key"]:
                row["replacement_row_key"] = str(pref["replacement_row_key"])
        group_pref = by_key.get(_employee_preference_key(row))
        if group_pref:
            row["manual_employee_order"] = group_pref["sort_index"]
    by_row_key = {row["row_key"]: row for row in rows}
    for row in rows:
        replacement_key = row.get("replacement_row_key")
        if replacement_key:
            candidate = by_row_key.get(replacement_key)
            if candidate:
                row["replacement_employee_name"] = candidate["employee_name"]
                row["replacement_position_name"] = candidate.get("position_name")
                row["replacement_unit_name"] = view["unit_name"]
                row.update(_replacement_captions(row))
    view["display_rows"] = order_schedule_display_rows(rows)
    if view.get("kind") == "timesheet_extra":
        seen_employees: set[str] = set()
        for row in view["display_rows"]:
            employee_key = str(row["employee_order_key"])
            if employee_key in seen_employees:
                row["display_number"] = None
            else:
                seen_employees.add(employee_key)
                row["display_number"] = len(seen_employees)
    if audit_by_key is not None:
        view["totals_audit"] = [item for row in view["display_rows"]
                                for item in audit_by_key[_key(row)]]
    return view


def _visible(user: dict[str, Any], month: str, kind: str) -> dict[str, Any]:
    if kind == "schedule":
        from app.services.cabinet_schedule_view_service import get_schedule_view
        return get_schedule_view(user, month)
    if kind == "schedule_extra":
        from app.services.cabinet_extra_schedule_service import get_extra_schedule_view
        return get_extra_schedule_view(user, month)
    from app.services.cabinet_month_grid_service import get_month_grid
    return get_month_grid(user, kind=kind, month=month)


def _movement_sequence(rows: list[dict[str, Any]], selected: dict[str, Any],
                       scope: str) -> list[str]:
    employee_key = selected.get("employee_order_key")
    block = selected.get("block", "Основной")
    if scope == "line":
        return [str(row["row_key"]) for row in rows
                if row.get("block", "Основной") == block
                and row.get("employee_order_key") == employee_key and row.get("row_key")]
    group = selected.get("position_group")
    return list(dict.fromkeys(str(row["employee_order_key"]) for row in rows
                              if row.get("block", "Основной") == block
                              and row.get("employee_order_key") and row.get("position_group") == group))


def annotate_timesheet_movements(view: dict[str, Any]) -> dict[str, Any]:
    """Expose move boundaries from the exact displayed order used by the command."""
    rows = view.get("display_rows") or []
    first_blocks: set[tuple[str, str]] = set()
    for row in rows:
        employee_key = row.get("employee_order_key")
        row_key = row.get("row_key")
        if not employee_key or not row_key:
            continue
        line_keys = _movement_sequence(rows, row, "line")
        line_index = line_keys.index(str(row_key))
        employee_keys = _movement_sequence(rows, row, "employee")
        block_index = employee_keys.index(str(employee_key))
        row["can_move_line_up"] = line_index > 0
        row["can_move_line_down"] = line_index < len(line_keys) - 1
        identity = (str(row.get("block", "Основной")), str(employee_key))
        row["show_employee_move"] = identity not in first_blocks
        row["can_move_employee_up"] = block_index > 0
        row["can_move_employee_down"] = block_index < len(employee_keys) - 1
        first_blocks.add(identity)
    return view


def _order_query(conn, unit: int, first: date, last: date, *, order_id: int | None = None,
                 query: str | None = None):
    """Only registered journal documents concerning the selected work unit."""
    return conn.execute(text("""
        SELECT po.order_id,po.order_number,po.order_date,po.source_title
        FROM public.personnel_orders po
        WHERE po.deleted_at IS NULL AND po.archived_at IS NULL
          AND po.status IN ('SIGNED','REGISTERED')
          AND po.order_number IS NOT NULL AND po.order_date IS NOT NULL
          AND (:order_id IS NULL OR po.order_id=:order_id)
          AND (:query IS NULL OR lower(po.order_number) LIKE '%' || lower(:query) || '%'
               OR to_char(po.order_date,'DD.MM.YYYY') LIKE '%' || :query || '%'
               OR to_char(po.order_date,'YYYY-MM-DD') LIKE '%' || :query || '%')
          AND (EXISTS (SELECT 1 FROM public.employee_events ev
                       WHERE ev.order_id=po.order_id
                         AND (ev.from_org_unit_id=:unit OR ev.to_org_unit_id=:unit))
               OR EXISTS (SELECT 1 FROM public.personnel_order_items poi
                          WHERE poi.order_id=po.order_id AND poi.item_status='ACTIVE'
                            AND (poi.payload->>'org_unit_id'=:unit_text
                              OR poi.payload->>'to_org_unit_id'=:unit_text
                              OR poi.payload->>'from_org_unit_id'=:unit_text
                              OR EXISTS (SELECT 1 FROM public.person_assignments pa
                                 JOIN public.employees e ON e.person_id=pa.person_id
                                 WHERE e.employee_id=poi.employee_id AND pa.org_unit_id=:unit
                                   AND pa.start_date<=:last
                                   AND (pa.end_date IS NULL OR pa.end_date>=:first)))))
        ORDER BY po.order_date DESC,po.order_id DESC LIMIT 50
    """), {"unit": unit, "unit_text": str(unit), "first": first, "last": last,
           "order_id": order_id, "query": query}).mappings().all()


def search_main_row_orders(user: dict[str, Any], month: str, query: str) -> dict[str, Any]:
    first, last = _month(month)
    query = query.strip()
    if len(query) > 100:
        raise HTTPException(422, "Слишком длинный запрос.")
    with engine.connect() as conn:
        unit, _, _ = _scope(conn, user)
        if len(query) < 2:
            return {"items": []}
        rows = _order_query(conn, unit, first, last, query=query)
    return {"items": [{**dict(row), "order_date": row["order_date"].isoformat()}
                      for row in rows]}


def _put_pref(conn, grid_id: int, row_key: str, employee_id: int | None, actor: int,
              *, sort_index: int | None = None, position: str | None = None,
              rate: str | None = None, replacement: int | None = None,
              replacement_row_key: str | None = None,
              basis_order_id: int | None = None, basis_external_number: str | None = None,
              basis_external_date: date | None = None,
              set_metadata: bool = False) -> None:
    if set_metadata:
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_extra_row_preferences
              (grid_id,row_key,employee_id,sort_index,position_name_override,
               rate_display_override,replacement_employee_id,replacement_row_key,
               basis_order_id,basis_external_number,basis_external_date,updated_by)
            VALUES (:grid,:key,:employee,:sort,:position,:rate,:replacement,:replacement_row_key,
                    :basis_order_id,:basis_external_number,:basis_external_date,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              position_name_override=EXCLUDED.position_name_override,
              rate_display_override=EXCLUDED.rate_display_override,
              replacement_employee_id=EXCLUDED.replacement_employee_id,
              replacement_row_key=EXCLUDED.replacement_row_key,
              basis_order_id=EXCLUDED.basis_order_id,
              basis_external_number=EXCLUDED.basis_external_number,
              basis_external_date=EXCLUDED.basis_external_date,
              updated_by=EXCLUDED.updated_by,updated_at=now()
        """), {"grid": grid_id, "key": row_key, "employee": employee_id, "sort": sort_index,
               "position": position, "rate": rate, "replacement": replacement,
               "replacement_row_key": replacement_row_key, "basis_order_id": basis_order_id,
               "basis_external_number": basis_external_number,
               "basis_external_date": basis_external_date, "actor": actor})
    else:
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_extra_row_preferences
              (grid_id,row_key,employee_id,sort_index,updated_by)
            VALUES (:grid,:key,:employee,:sort,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              sort_index=EXCLUDED.sort_index,updated_by=EXCLUDED.updated_by,updated_at=now()
        """), {"grid": grid_id, "key": row_key, "employee": employee_id,
               "sort": sort_index, "actor": actor})


def update_main_row(user: dict[str, Any], month: str, kind: str, row_key: str,
                    position_name: str, rate_display: str,
                    replacement_employee_id: int | None, expected_revision: int,
                    replacement_row_key: str | None = None,
                    basis_order_id: int | None = None,
                    basis_external_number: str | None = None,
                    basis_external_date: date | None = None) -> dict[str, Any]:
    if kind not in {"schedule", "timesheet"}:
        raise HTTPException(422, "Некорректный вид сетки.")
    first, last = _month(month)
    view = _visible(user, month, kind)
    row = next((r for r in view["display_rows"] if r.get("row_key") == row_key), None)
    if not row or row.get("block", "Основной") != "Основной":
        raise HTTPException(404, "Строка не найдена.")
    if replacement_employee_id is not None and replacement_row_key is not None:
        raise HTTPException(422, "Выберите одного замещаемого сотрудника.")
    external_number = (basis_external_number or "").strip() or None
    if basis_order_id is not None and (external_number or basis_external_date):
        raise HTTPException(422, "Выберите приказ Corpsite или укажите внешний документ.")
    if (external_number is None) != (basis_external_date is None):
        raise HTTPException(422, "Для внешнего приказа укажите номер и дату.")
    if replacement_row_key is not None:
        candidate = next((r for r in view["display_rows"]
                          if r.get("row_key") == replacement_row_key
                          and r.get("block", "Основной") == "Основной"), None)
        if (candidate is None or candidate.get("employee_id") is not None
                or candidate.get("employee_order_key") == row.get("employee_order_key")):
            raise HTTPException(422, "Выберите строку другого сотрудника из графика подразделения за этот месяц.")
    position = " ".join(position_name.split())
    if not position or len(position) > 200:
        raise HTTPException(422, "Укажите должность или основание длиной до 200 символов.")
    from app.services.cabinet_extra_schedule_service import _rate
    original_rate = str(row.get("rate_raw") or row.get("rate_display") or "").strip()
    rate_input = rate_display.strip() or ("Факт" if position.casefold() == "факт" else "")
    if row.get("is_reference") and rate_display.strip() == original_rate:
        # Manual source labels such as "н.і.у" are historical data.  Keep an
        # unchanged label and native display format without creating a rate
        # override.  Existing explicit overrides stay attached to the row.
        rate = original_rate if row.get("manual_rate_override") else None
    else:
        _, rate = _rate(rate_input)
    position_override = position
    if row.get("is_reference") and position_name.strip() == str(row.get("position_name") or "").strip():
        position_override = position if row.get("manual_position_override") else None
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, kind, lock=True)
        _check_revision(grid, expected_revision)
        if not grid:
            raise HTTPException(404, "Сетка не найдена.")
        if kind == "timesheet":
            _assert_timesheet_editable(conn, int(grid["grid_id"]))
        if replacement_employee_id is not None:
            if any(r.get("employee_id") == replacement_employee_id
                   and r.get("employee_order_key") == row.get("employee_order_key")
                   for r in view["display_rows"]):
                raise HTTPException(422, "Нельзя выбрать того же сотрудника для замещения.")
            visible_candidate = any(r.get("employee_id") == replacement_employee_id
                                    and r.get("employee_order_key") != row.get("employee_order_key")
                                    for r in view["display_rows"])
            valid = visible_candidate or conn.execute(text("""
                SELECT 1 FROM public.employees e JOIN public.person_assignments pa ON pa.person_id=e.person_id
                WHERE e.employee_id=:replacement AND (:employee IS NULL OR e.employee_id<>:employee)
                  AND pa.active_flag=true AND pa.lifecycle_status='active'
                  AND pa.start_date<=:last AND (pa.end_date IS NULL OR pa.end_date>=:first) LIMIT 1
            """), {"replacement": replacement_employee_id, "employee": row["employee_id"],
                   "unit": unit, "first": first, "last": last}).scalar_one_or_none()
            if not valid:
                raise HTTPException(422, "Действующее назначение замещаемого за выбранный месяц не найдено.")
        if basis_order_id is not None and not _order_query(conn, unit, first, last, order_id=basis_order_id):
            raise HTTPException(422, "Приказ недоступен в журнале вашего подразделения.")
        _put_pref(conn, int(grid["grid_id"]), row_key, row.get("employee_id"), actor,
                  position=position_override, rate=rate, replacement=replacement_employee_id,
                  replacement_row_key=replacement_row_key, basis_order_id=basis_order_id,
                  basis_external_number=external_number, basis_external_date=basis_external_date,
                  set_metadata=True)
        revision = _bump(conn, int(grid["grid_id"]), actor)
        return {"revision": revision, "row_key": row_key}


def move_main_row(user: dict[str, Any], month: str, kind: str, employee_id: int | None,
                  row_key: str | None, scope: str, direction: int,
                  expected_revision: int) -> dict[str, Any]:
    if kind not in {"schedule", "schedule_extra", "timesheet", "timesheet_extra"} or scope not in {"employee", "line"} or direction not in {-1, 1}:
        raise HTTPException(422, "Некорректное перемещение.")
    first, _ = _month(month)
    view = _visible(user, month, kind)
    rows = (view["display_rows"] if kind in {"schedule_extra", "timesheet", "timesheet_extra"} else
            [r for r in view["display_rows"] if r.get("block", "Основной") == "Основной"])
    selected = next((r for r in rows if r.get("row_key") == row_key), None)
    if not selected or selected.get("employee_id") != employee_id:
        raise HTTPException(404, "Строка не найдена.")
    employee_key = selected.get("employee_order_key")
    if not employee_key:
        raise HTTPException(422, "У строки нет ключа блока сотрудника.")
    sequence = _movement_sequence(rows, selected, scope)
    selected_key = str(employee_key) if scope == "employee" else str(row_key)
    if selected_key not in sequence:
        raise HTTPException(404, "Строка не найдена в сетке.")
    index = sequence.index(selected_key)
    neighbor = index + direction
    if neighbor < 0 or neighbor >= len(sequence):
        return {"revision": expected_revision, "changed": False}
    sequence[index], sequence[neighbor] = sequence[neighbor], sequence[index]
    with engine.begin() as conn:
        unit, _, actor = _scope(conn, user)
        grid = _grid_row(conn, unit, first, kind, lock=True)
        _check_revision(grid, expected_revision)
        if not grid:
            raise HTTPException(404, "Сетка не найдена.")
        if kind in {"timesheet", "timesheet_extra"}:
            _assert_timesheet_editable(conn, int(grid["grid_id"]))
        for rank, key in enumerate(sequence):
            member = next(r for r in rows
                          if r.get("block", "Основной") == selected.get("block", "Основной")
                          and (r.get("employee_order_key") == key if scope == "employee"
                               else r.get("row_key") == key))
            preference_key = _employee_preference_key(member) if scope == "employee" else str(key)
            _put_pref(conn, int(grid["grid_id"]), preference_key, member.get("employee_id"), actor,
                      sort_index=rank)
        revision = _bump(conn, int(grid["grid_id"]), actor)
        return {"revision": revision, "changed": True}
