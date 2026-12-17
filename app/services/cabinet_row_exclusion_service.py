"""TEST-only, month-scoped exclusion of one displayed grid row.

Source rows, day cells, personnel records and audit history remain intact.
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
from app.services.cabinet_schedule_roster_service import (
    TEST_DATABASE, _bump, _check_revision, _reset_approvals,
)

KINDS = frozenset({"schedule", "schedule_extra", "timesheet", "timesheet_extra"})


def filter_excluded_rows(view: dict[str, Any]) -> dict[str, Any]:
    """Apply only this grid's explicit row exclusions to its displayed rows."""
    if view.get("kind") not in KINDS or not view.get("display_rows"):
        return view
    first, _ = _month(view["month"])
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
            return view
        grid = _grid_row(conn, int(view["unit_id"]), first, view["kind"])
        if grid is None:
            return view
        hidden = set(conn.execute(text("""
            SELECT row_key FROM public.cabinet_schedule_extra_row_preferences
            WHERE grid_id=:grid AND excluded_from_grid=true
        """), {"grid": int(grid["grid_id"])}).scalars())
    if hidden:
        original = view["display_rows"]
        kept_indexes = [index for index, row in enumerate(original)
                        if row.get("row_key") not in hidden]
        view["display_rows"] = [original[index] for index in kept_indexes]
        audit = view.get("totals_audit")
        if isinstance(audit, list):
            from app.services.cabinet_timesheet_totals_service import TOTAL_KEYS
            width = len(TOTAL_KEYS)
            if len(audit) == len(original) * width:
                view["totals_audit"] = [item for index in kept_indexes
                                        for item in audit[index * width:(index + 1) * width]]
        if view["kind"] not in {"schedule_extra", "timesheet_extra"}:
            seen: set[tuple[str, str | int]] = set()
            number = 0
            for row in view["display_rows"]:
                identity = (("id", int(row["employee_id"])) if row.get("employee_id") is not None
                            else ("name", str(row["employee_name"]).casefold()))
                if identity not in seen:
                    number += 1
                    seen.add(identity)
                    if "display_number" in row:
                        row["display_number"] = number
                elif "display_number" in row:
                    row["display_number"] = None
    if view["kind"] in {"schedule_extra", "timesheet_extra"}:
        for number, row in enumerate(view["display_rows"], 1):
            row["row_number"] = number
            row["display_number"] = number
    return view


def _view(user: dict[str, Any], kind: str, month: str) -> dict[str, Any]:
    if kind == "schedule":
        from app.services.cabinet_schedule_view_service import get_schedule_view
        return get_schedule_view(user, month)
    if kind == "schedule_extra":
        from app.services.cabinet_extra_schedule_service import get_extra_schedule_view
        return get_extra_schedule_view(user, month)
    from app.services.cabinet_month_grid_service import get_month_grid
    return get_month_grid(user, kind=kind, month=month)


def _assert_editable(conn, unit: int, first: date, kind: str) -> None:
    if kind not in {"timesheet", "timesheet_extra"}:
        return
    main = _grid_row(conn, unit, first, "timesheet")
    if main is not None:
        _assert_timesheet_editable(conn, int(main["grid_id"]))
    if kind == "timesheet_extra":
        extra = _grid_row(conn, unit, first, "timesheet_extra")
        if extra is not None:
            _assert_timesheet_editable(conn, int(extra["grid_id"]))


def preview_row_exclusion(user: dict[str, Any], month: str, kind: str,
                          row_key: str) -> dict[str, Any]:
    if kind not in KINDS:
        raise HTTPException(422, "Некорректная сетка.")
    first, _ = _month(month)
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
            raise HTTPException(403, "Исключение строк доступно только на TEST.")
        unit, name, _ = _binding(conn, user)
        grid = _grid_row(conn, unit, first, kind)
        try:
            _assert_editable(conn, unit, first, kind)
            blocked = None
        except HTTPException as exc:
            blocked = str(exc.detail)
    view = _view(user, kind, month)
    row = next((item for item in view.get("display_rows") or []
                if item.get("row_key") == row_key), None)
    if row is None:
        raise HTTPException(404, "Строка не найдена в выбранной сетке и месяце.")
    filled = [day for day, value in zip(view["days"], row.get("days_display") or [])
              if value is not None and str(value).strip()]
    if not filled:
        filled = sorted({cell["date"] for cell in view.get("assignment_cells") or []
                         if cell.get("row_key") == row_key and any(
                             cell.get(field) is not None for field in
                             ("hours", "absence_code", "shift_code", "shift_start_at"))})
    rate = row.get("rate_raw")
    if rate is None:
        rate = row.get("rate_display")
    return {"month": month, "kind": kind, "unit_id": unit, "unit_name": name,
            "revision": int(grid["revision"]) if grid else 0,
            "row_key": row_key, "employee_id": row.get("employee_id"),
            "employee_name": row["employee_name"],
            "position_name": row.get("position_name") or "",
            "rate_display": str(rate) if rate is not None else "",
            "filled_dates": filled, "filled_count": len(filled),
            "can_remove": blocked is None, "reason": blocked}


def remove_grid_row(user: dict[str, Any], month: str, kind: str, row_key: str,
                    expected_revision: int) -> dict[str, Any]:
    preview = preview_row_exclusion(user, month, kind, row_key)
    if not preview["can_remove"]:
        raise HTTPException(409, preview["reason"])
    if preview["revision"] != expected_revision:
        raise HTTPException(409, "Сетка изменилась. Откройте строку заново.")
    first, _ = _month(month)
    with engine.begin() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
            raise HTTPException(403, "Исключение строк доступно только на TEST.")
        unit, _, actor = _binding(conn, user)
        grid = _grid_row(conn, unit, first, kind, lock=True)
        _check_revision(grid, expected_revision)
        if grid is None:
            raise HTTPException(404, "Сетка не найдена.")
        _assert_editable(conn, unit, first, kind)
        conn.execute(text("""
            INSERT INTO public.cabinet_schedule_extra_row_preferences
              (grid_id,row_key,employee_id,excluded_from_grid,updated_by)
            VALUES (:grid,:key,:employee,true,:actor)
            ON CONFLICT (grid_id,row_key) DO UPDATE SET
              excluded_from_grid=true,updated_by=EXCLUDED.updated_by,updated_at=now()
        """), {"grid": int(grid["grid_id"]), "key": row_key,
               "employee": preview["employee_id"], "actor": actor})
        revision = _bump(conn, int(grid["grid_id"]), actor)
        days = [date.fromisoformat(day) for day in preview["filled_dates"]]
        reset = _reset_approvals(conn, int(grid["grid_id"]), days, revision, actor)
        return {"revision": revision, "removed": True, "reset_days": reset,
                "row_key": row_key}
