"""Read-only personnel-order evidence for a scoped timesheet Excel export."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from calendar import monthrange
import re
from typing import Any

from sqlalchemy import text

from app.db.engine import engine


@dataclass(frozen=True)
class OrderLink:
    order_id: int
    number: str
    order_date: date


@dataclass(frozen=True)
class RowBasis:
    orders: tuple[OrderLink, ...] = ()
    missing: bool = False


_ASSIGNMENT_ORDER = re.compile(r"^hire:order:(\d+):item:\d+$")
_ORDER_TYPES = frozenset({
    "HIRE", "TRANSFER", "TERMINATION", "RETURN_FROM_CHILDCARE_LEAVE",
    "CONCURRENT_DUTY_START", "CONCURRENT_DUTY_END", "SUPPLEMENTARY_PAY",
})
_ABSENCE_EVENTS = frozenset({"ANNUAL_LEAVE", "UNPAID_LEAVE", "BUSINESS_TRIP"})


def _is_absence_order(item_type: str | None, event_type: str | None = None) -> bool:
    return bool((item_type or "").startswith("LEAVE.") or (event_type or "") in _ABSENCE_EVENTS)


def _needs_absence_order(row: dict[str, Any]) -> bool:
    totals = row.get("totals_display") or {}
    return any(float(totals.get(key) or 0) > 0 for key in ("leave", "admin_leave", "trip"))


def _link(row: dict[str, Any]) -> OrderLink | None:
    if row.get("order_id") is None or not row.get("order_number") or row.get("order_date") is None:
        return None
    return OrderLink(int(row["order_id"]), str(row["order_number"]), row["order_date"])


def _row_matches_evidence(row: dict[str, Any], evidence: dict[str, Any],
                          *, employee_row_count: int,
                          direct_event_ids: set[int] | None = None) -> bool:
    """Require an assignment or position match before attributing an order.

    A personnel order for the same employee can concern a different job,
    concurrent duty or supplement in the same month. The employee ID alone
    therefore never identifies the timesheet row when several rows exist.
    """
    payload = evidence.get("payload") or {}
    if not isinstance(payload, dict):
        payload = {}
    metadata = evidence.get("metadata") or {}
    if not isinstance(metadata, dict):
        metadata = {}
    assignment_ids = {int(value) for value in (
        payload.get("assignment_id"), (payload.get("concurrent") or {}).get("base_assignment_id"),
        metadata.get("assignment_id")) if str(value or "").isdigit()}
    position_ids = {int(value) for value in (
        payload.get("position_id"), metadata.get("position_id"))
        if str(value or "").isdigit()}
    assignment_id = row.get("assignment_id")
    position_id = row.get("position_id")
    if evidence.get("event_id") is not None and int(evidence["event_id"]) in (direct_event_ids or set()):
        return True
    if assignment_ids:
        return assignment_id is not None and int(assignment_id) in assignment_ids
    if position_ids:
        return position_id is not None and int(position_id) in position_ids
    # An employee-wide event (for example leave) is unambiguous only when the
    # employee has one displayed row. Otherwise it needs a saved row source.
    return employee_row_count == 1 and assignment_id is not None


def timesheet_row_bases(data: dict[str, Any]) -> list[RowBasis]:
    """Resolve only this unit's approved events, active items and assignments.

    A plain worked shift needs no separate order. A personnel event in the
    month, a new assignment, or leave/trip totals do. Import enrollment is a
    technical event, so it does not create a missing-order finding.
    """
    rows = list(data.get("display_rows") or [])
    employees = sorted({int(row["employee_id"]) for row in rows
                        if row.get("employee_id") is not None})
    assignments = sorted({int(row["assignment_id"]) for row in rows
                         if row.get("assignment_id") is not None})
    if not employees:
        return [RowBasis(missing=True) for _ in rows]
    first = date.fromisoformat(data["month"] + "-01")
    last = first.replace(day=monthrange(first.year, first.month)[1])
    unit = int(data["unit_id"])
    source_ids = {int(cell["source_event_id"]) for cell in data.get("cells", [])
                  if cell.get("source_event_id") is not None}
    with engine.connect() as conn:
        grid_id = conn.execute(text("""
            SELECT grid_id FROM public.cabinet_month_grids
            WHERE org_unit_id=:unit AND month_start=:first AND kind=:kind
        """), {"unit": unit, "first": first, "kind": data["kind"]}).scalar_one_or_none()
        if grid_id is not None:
            source_ids.update(int(value) for value in conn.execute(text("""
                SELECT event_id FROM public.cabinet_grid_applied_events WHERE grid_id=:grid
            """), {"grid": int(grid_id)}).scalars())
        event_rows = conn.execute(text("""
            SELECT ev.event_id,ev.employee_id,ev.event_type,
                   COALESCE(ev.order_id, source_item.order_id) AS linked_order_id,
                   po.order_id,po.order_number,po.order_date,
                   source_item.item_type_code,source_item.payload,ev.metadata
            FROM public.employee_events ev
            LEFT JOIN public.personnel_order_items source_item
              ON source_item.item_id=ev.order_item_id AND source_item.item_status='ACTIVE'
            LEFT JOIN public.personnel_orders po
              ON po.order_id=COALESCE(ev.order_id,source_item.order_id)
             AND po.status IN ('SIGNED','REGISTERED')
             AND po.deleted_at IS NULL AND po.archived_at IS NULL
             AND EXISTS (SELECT 1 FROM public.personnel_order_items own_item
                         WHERE own_item.order_id=po.order_id
                           AND own_item.employee_id=ev.employee_id
                           AND own_item.item_status='ACTIVE')
            WHERE ev.employee_id=ANY(CAST(:employees AS bigint[]))
              AND ev.lifecycle_status='APPROVED'
              AND ev.event_type <> 'EMPLOYEE_ENROLLED_FROM_IMPORT'
              AND (ev.from_org_unit_id=:unit OR ev.to_org_unit_id=:unit
                   OR ev.event_id=ANY(CAST(:sources AS bigint[])))
              AND (ev.event_id=ANY(CAST(:sources AS bigint[])) OR (
                   COALESCE(source_item.period_start,
                            NULLIF(ev.metadata->>'leave_start','')::date,
                            NULLIF(ev.metadata->>'period_start','')::date,
                            ev.effective_date)<=:last
                   AND COALESCE(source_item.period_end,
                                NULLIF(ev.metadata->>'leave_end','')::date,
                                NULLIF(ev.metadata->>'period_end','')::date,
                                ev.effective_date)>=:first))
            ORDER BY ev.employee_id,ev.effective_date,ev.event_id
        """), {"employees": employees, "unit": unit, "sources": sorted(source_ids),
               "first": first, "last": last}).mappings().all()
        item_rows = conn.execute(text("""
            SELECT poi.employee_id,poi.item_type_code,poi.payload,po.order_id,
                   po.order_number,po.order_date
            FROM public.personnel_order_items poi
            JOIN public.personnel_orders po ON po.order_id=poi.order_id
            JOIN public.employees e ON e.employee_id=poi.employee_id
            WHERE poi.employee_id=ANY(CAST(:employees AS bigint[]))
              AND poi.item_status='ACTIVE'
              AND po.status IN ('SIGNED','REGISTERED')
              AND po.deleted_at IS NULL AND po.archived_at IS NULL
              AND (poi.item_type_code=ANY(CAST(:types AS text[]))
                   OR poi.item_type_code LIKE 'LEAVE.%')
              AND COALESCE(poi.period_start,poi.effective_date,po.order_date)<=:last
              AND COALESCE(poi.period_end,poi.effective_date,po.order_date)>=:first
              AND (poi.payload->>'org_unit_id'=:unit_text
                   OR poi.payload->>'to_org_unit_id'=:unit_text
                   OR poi.payload->>'from_org_unit_id'=:unit_text
                   OR EXISTS (SELECT 1 FROM public.person_assignments exact_assignment
                       WHERE exact_assignment.assignment_id=
                           NULLIF(poi.payload->>'assignment_id','')::bigint
                         AND exact_assignment.org_unit_id=:unit)
                   OR (e.org_unit_id=:unit AND NOT EXISTS (
                       SELECT 1 FROM public.person_assignments other
                       WHERE other.person_id=e.person_id AND other.org_unit_id<>:unit
                         AND other.active_flag IS TRUE AND other.lifecycle_status='active'
                         AND other.start_date<=:last
                         AND (other.end_date IS NULL OR other.end_date>=:first))))
            ORDER BY poi.employee_id,po.order_date,po.order_id
        """), {"employees": employees, "types": sorted(_ORDER_TYPES), "unit": unit,
               "unit_text": str(unit), "first": first, "last": last}).mappings().all()
        assignment_rows = conn.execute(text("""
            SELECT pa.assignment_id,pa.start_date,pa.assignment_key,
                   e.employee_id
            FROM public.person_assignments pa
            JOIN public.employees e ON e.person_id=pa.person_id
            WHERE pa.assignment_id=ANY(CAST(:assignments AS bigint[]))
              AND e.employee_id=ANY(CAST(:employees AS bigint[]))
              AND pa.org_unit_id=:unit AND pa.start_date<=:last
              AND (pa.end_date IS NULL OR pa.end_date>=:first)
        """), {"assignments": assignments, "employees": employees, "unit": unit,
               "first": first, "last": last}).mappings().all() if assignments else []
        linked_ids = {int(match.group(1)) for row in assignment_rows
                      if (match := _ASSIGNMENT_ORDER.fullmatch(str(row["assignment_key"] or "")))}
        assignment_orders = conn.execute(text("""
            SELECT poi.employee_id,po.order_id,po.order_number,po.order_date
            FROM public.personnel_orders po
            JOIN public.personnel_order_items poi ON poi.order_id=po.order_id
            WHERE po.order_id=ANY(CAST(:ids AS bigint[]))
              AND poi.employee_id=ANY(CAST(:employees AS bigint[]))
              AND COALESCE(poi.period_start,poi.effective_date,po.order_date)<=:last
              AND po.status IN ('SIGNED','REGISTERED')
              AND po.deleted_at IS NULL AND po.archived_at IS NULL
              AND poi.item_status='ACTIVE'
        """), {"ids": sorted(linked_ids), "employees": employees,
               "last": last}).mappings().all() if linked_ids else []
    by_employee_events: dict[int, list[dict[str, Any]]] = {}
    by_employee_items: dict[int, list[dict[str, Any]]] = {}
    by_assignment = {int(row["assignment_id"]): row for row in assignment_rows}
    by_order_employee = {(int(row["order_id"]), int(row["employee_id"])): row
                         for row in assignment_orders}
    for row in event_rows:
        by_employee_events.setdefault(int(row["employee_id"]), []).append(dict(row))
    for row in item_rows:
        by_employee_items.setdefault(int(row["employee_id"]), []).append(dict(row))
    result = []
    row_counts: dict[int, int] = {}
    for row in rows:
        if row.get("employee_id") is not None:
            employee_id = int(row["employee_id"])
            row_counts[employee_id] = row_counts.get(employee_id, 0) + 1
    cell_source_ids: dict[int, set[int]] = {}
    for cell in data.get("cells", []):
        if cell.get("employee_id") is not None and cell.get("source_event_id") is not None:
            cell_source_ids.setdefault(int(cell["employee_id"]), set()).add(int(cell["source_event_id"]))
    for row in rows:
        if row.get("employee_id") is None:
            result.append(RowBasis(missing=True))
            continue
        employee_id = int(row["employee_id"])
        orders: dict[int, OrderLink] = {}
        missing = False
        absence_order = False
        employment_order = False
        direct_event_ids = (cell_source_ids.get(employee_id, set())
                            if row.get("assignment_id") is not None and not row.get("is_reference")
                            and not row.get("is_secondary_timesheet") else set())
        for event in by_employee_events.get(employee_id, []):
            if not _row_matches_evidence(row, event, employee_row_count=row_counts[employee_id],
                                         direct_event_ids=direct_event_ids):
                continue
            link = _link(event)
            if link is None:
                missing = True
            else:
                orders[link.order_id] = link
                absence_order |= _is_absence_order(event.get("item_type_code"), event["event_type"])
                employment_order |= event["event_type"] in {
                    "HIRE", "TRANSFER", "CONCURRENT_DUTY_START"}
        for item in by_employee_items.get(employee_id, []):
            if not _row_matches_evidence(row, item, employee_row_count=row_counts[employee_id]):
                continue
            link = _link(item)
            if link is not None:
                orders[link.order_id] = link
                absence_order |= _is_absence_order(item["item_type_code"])
                employment_order |= item["item_type_code"] in {
                    "HIRE", "TRANSFER", "CONCURRENT_DUTY_START"}
        assignment = by_assignment.get(int(row["assignment_id"])) if row.get("assignment_id") is not None else None
        if assignment and first <= assignment["start_date"] <= last:
            match = _ASSIGNMENT_ORDER.fullmatch(str(assignment["assignment_key"] or ""))
            linked = by_order_employee.get((int(match.group(1)), employee_id)) if match else None
            if linked is None and not employment_order:
                missing = True
            else:
                link = _link(linked)
                if link is not None:
                    orders[link.order_id] = link
        if _needs_absence_order(row) and not absence_order:
            missing = True
        if not orders:
            missing = True
        result.append(RowBasis(tuple(sorted(orders.values(), key=lambda item: (item.order_date, item.order_id))), missing))
    return result


def order_item_notes(rows: list[dict[str, Any]], language: str,
                     bases: list[RowBasis] | None = None) -> list[str | None]:
    """Read whitelisted details only for already linked employee/order pairs."""
    from app.services.hr_event_registry import get_event_def

    ids_by_row = []
    row_counts: dict[int, int] = {}
    for index, row in enumerate(rows):
        order_ids = {order.order_id for order in bases[index].orders} if bases is not None else set()
        if row.get("basis_order_id") and row.get("basis_order_number") and row.get("basis_order_date"):
            order_ids.add(int(row["basis_order_id"]))
        ids_by_row.append(order_ids)
        if row.get("employee_id") is not None:
            employee_id = int(row["employee_id"])
            row_counts[employee_id] = row_counts.get(employee_id, 0) + 1
    pairs = sorted({(int(row["employee_id"]), order_id) for row, order_ids in zip(rows, ids_by_row)
                    if row.get("employee_id") is not None for order_id in order_ids})
    if not pairs:
        return [None] * len(rows)

    with engine.connect() as connection:
        items = connection.execute(text("""
            WITH requested AS (
                SELECT * FROM unnest(CAST(:employees AS bigint[]), CAST(:orders AS bigint[]))
                AS source(employee_id, order_id)
            )
            SELECT poi.employee_id, poi.order_id, po.order_number,
                   poi.item_type_code, poi.payload,
                   COALESCE(poi.period_start, poi.effective_date) AS start_date, poi.period_end AS end_date,
                   COALESCE(poi.payload->>'to_rate', poi.payload->>'rate',
                            poi.payload->>'employment_rate', poi.payload->>'to_employment_rate',
                            poi.payload->>'total_rate', poi.payload->>'new_rate') AS rate,
                   COALESCE(poi.payload #>> '{allowance,percent}',
                            poi.payload #>> '{replacement,allowance_percent}',
                            poi.payload->>'supplement_percent') AS allowance_percent,
                   COALESCE(poi.payload #>> '{allowance,amount}',
                            poi.payload->>'supplement_amount') AS allowance_amount
            FROM requested r
            JOIN public.personnel_order_items poi ON poi.order_id=r.order_id
                                               AND poi.employee_id=r.employee_id
            JOIN public.personnel_orders po ON po.order_id=poi.order_id
            WHERE poi.item_status='ACTIVE' AND po.status IN ('SIGNED','REGISTERED')
              AND po.deleted_at IS NULL AND po.archived_at IS NULL
            ORDER BY poi.order_id, poi.item_id
        """), {"employees": [pair[0] for pair in pairs], "orders": [pair[1] for pair in pairs]}).mappings().all()
    by_pair: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for item in items:
        by_pair.setdefault((int(item["employee_id"]), int(item["order_id"])), []).append(dict(item))

    def note(item) -> str:
        code = item["item_type_code"]
        definition = get_event_def(code)
        label = ((definition.label_kk if language == "kk" else definition.label_ru)
                 if definition else None) or code
        parts = [f"№ {item['order_number']}: {label}"]
        for field, label_ru, label_kk, suffix in (
            ("start_date", "с", "басы", ""),
            ("end_date", "по", "соңы", ""),
            ("rate", "ставка", "мөлшерлеме", ""),
            ("allowance_percent", "доплата", "үстемеақы", "%"),
            ("allowance_amount", "доплата", "үстемеақы", ""),
        ):
            value = item.get(field)
            if value is None or value == "":
                continue
            if isinstance(value, date):
                value = f"{value:%d.%m.%Y}"
            parts.append(f"{label_ru if language == 'ru' else label_kk}: {value}{suffix}")
        return ", ".join(parts)

    result = []
    for row, order_ids in zip(rows, ids_by_row):
        employee_id = row.get("employee_id")
        matched = []
        if employee_id is not None:
            employee_id = int(employee_id)
            for order_id in sorted(order_ids):
                for item in by_pair.get((employee_id, order_id), []):
                    if _row_matches_evidence(row, item, employee_row_count=row_counts[employee_id]):
                        matched.append(note(item))
        result.append(" | ".join(dict.fromkeys(matched)) if matched else None)
    return result
