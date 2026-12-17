"""TEST-only read-only August source rows alongside posted schedule/timesheet data."""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.db.engine import engine


def order_schedule_display_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply the shared position sort after all personnel and reference rows merge."""
    from app.services.cabinet_month_grid_service import grouped_employee_rows

    main = [dict(row) for row in rows if row.get("block", "Основной") == "Основной"]
    additional = [dict(row) for row in rows if row.get("block", "Основной") != "Основной"]

    def order_block(block_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        name_ids: dict[str, set[int]] = {}
        for row in block_rows:
            if row.get("employee_id") is not None:
                name_ids.setdefault(str(row["employee_name"]).casefold(), set()).add(int(row["employee_id"]))
        for sequence, row in enumerate(block_rows):
            ids = name_ids.get(str(row["employee_name"]).casefold(), set())
            row["_display_identity"] = (int(row["employee_id"]) if row.get("employee_id") is not None
                                        else next(iter(ids)) if len(ids) == 1
                                        else f"name:{str(row['employee_name']).casefold()}")
            identity = row["_display_identity"]
            row["employee_order_key"] = (f"employee:{identity}" if isinstance(identity, int)
                                         else f"employee-{identity}")
            row["_display_order"] = (int(row["manual_order"]) if row.get("manual_order") is not None
                                     else int(row["source_row"]) if row.get("source_row") is not None
                                     else 100000 + sequence)
        ordered = grouped_employee_rows(block_rows, name_key="employee_name",
                                        position_key="position_name", source_order_key="_display_order",
                                        employee_key="_display_identity")
        for row in ordered:
            row.pop("_display_identity", None)
            row.pop("_display_order", None)
        return ordered

    return order_block(main) + order_block(additional)


def with_august_reference_rows(user: dict[str, Any], month: str, unit_id: int,
                               posted_rows: list[dict[str, Any]], *, kind: str) -> list[dict[str, Any]] | None:
    if month != "2026-08" or unit_id != 30:
        return None
    with engine.connect() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
            return None
        removed_assignments = set(conn.execute(text("""
            SELECT r.assignment_id FROM public.cabinet_schedule_roster_rows r
            JOIN public.cabinet_month_grids g ON g.grid_id=r.grid_id
            WHERE g.org_unit_id=:unit AND g.month_start=DATE '2026-08-01'
              AND g.kind='schedule' AND r.removed=true AND r.assignment_id IS NOT NULL
        """), {"unit": unit_id}).scalars().all()) if kind == "schedule" else set()

    from app.services.test_surg1_aug2026_schedule_service import get_schedule, _source_rows
    from app.services.schedule_absence_codes import absence_kind, normalize_absence_input

    pilot = get_schedule(user, month)
    source_by_row = {row["excel_row"]: row for row in _source_rows()}
    posted_by_assignment = {int(row["assignment_id"]): row for row in posted_rows
                            if row.get("assignment_id") is not None}
    display_rows = []
    matched_assignments = set()
    for source in pilot["rows"]:
        aid = source.get("assignment_id")
        if aid is not None and int(aid) in removed_assignments:
            continue
        posted = posted_by_assignment.get(int(aid)) if aid is not None else None
        if posted is not None and source["block"] == "Основной" and not source["repeat_display_only"]:
            matched_assignments.add(int(aid))
            display_rows.append({**posted, "source_row": source["excel_row"],
                                 "row_number": source["excel_row"], "block": source["block"],
                                 "is_reference": False, "repeat_display_only": False,
                                 "basis_index": source["basis_index"]})
            continue

        raw = source_by_row[source["excel_row"]]["manual_days"]
        day_values = []
        for stored, manual in zip(source["days"], raw):
            if source["repeat_display_only"]:
                # Repeated reference rows must remain outside accounting, but
                # explicit absence codes from their own Excel cells stay visible.
                day_values.append(normalize_absence_input(manual)
                                  if kind == "schedule" and absence_kind(manual) else None)
            elif stored is not None:
                day_values.append(normalize_absence_input(stored)
                                  if absence_kind(stored) else stored)
            elif manual is None or not str(manual).strip():
                day_values.append(None)
            else:
                day_values.append(normalize_absence_input(manual)
                                  if absence_kind(manual) else manual)
        note = source["note"]
        if not source["repeat_display_only"] and any(
                stored is None and value is not None for stored, value in zip(source["days"], day_values)):
            note += " Неперенесённые исходные отметки показаны справочно."
        display_rows.append({
            "source_row": source["excel_row"], "row_number": source["excel_row"],
            "block": source["block"], "is_reference": True,
            "repeat_display_only": bool(source["repeat_display_only"]),
            "linked_main_source_row": source["linked_main_source_row"],
            "employee_id": source["employee_id"], "employee_name": source["final_name"],
            "assignment_id": None, "position_id": source["position_id"],
            "position_name": source["position_name"] or source["source_title"],
            "position_group": source["position_group"],
            "position_group_kk": source["position_group_kk"],
            "rate_raw": source["rate_raw"], "basis_index": source["basis_index"],
            "days_display": day_values, "status": "Для сверки", "note": note,
            "reference_reason": source["status"],
            "totals": source["totals"] if kind == "schedule" else None,
            "norm_hours": None, "deviation_hours": None,
        })
    extra_rows = [{**posted, "source_row": None, "block": "Основной",
                   "is_reference": False, "repeat_display_only": False}
                  for aid, posted in posted_by_assignment.items() if aid not in matched_assignments]
    extra_rows.extend({**posted, "source_row": None, "block": "Основной",
                       "is_reference": True, "repeat_display_only": False}
                      for posted in posted_rows if posted.get("is_draft") and not posted.get("assignment_id"))
    display_rows.extend(extra_rows)
    return order_schedule_display_rows(display_rows)
