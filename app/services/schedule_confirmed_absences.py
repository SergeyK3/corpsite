"""Absence dates taken only from approved personnel source periods."""
from __future__ import annotations

from datetime import date

from sqlalchemy import text

from app.services.schedule_absence_codes import absence_kind, normalize_absence_input

EVENT_CODES = {
    "ANNUAL_LEAVE": "ОТ",
    "UNPAID_LEAVE": "ОБС",
    "SICK_LEAVE": "Б",
    "BUSINESS_TRIP": "К",
}


def event_absence_code(event_type: str, metadata_code: str | None) -> str | None:
    kind = str(event_type or "").upper()
    explicit_code = normalize_absence_input(metadata_code) if absence_kind(metadata_code) else None
    if kind in EVENT_CODES:
        return (explicit_code if explicit_code and absence_kind(explicit_code) == absence_kind(EVENT_CODES[kind])
                else EVENT_CODES[kind])
    if any(part in kind for part in ("LEAVE", "SICK", "ABSENCE", "TRIP")) and explicit_code:
        return explicit_code
    return None


def confirmed_periods(conn, unit: int, first: date, last: date) -> list[dict]:
    rows = conn.execute(text("""
        SELECT ev.event_id,ev.employee_id,ev.event_type,
          ev.metadata->>'absence_code' AS metadata_code,
          COALESCE(poi.period_start,NULLIF(ev.metadata->>'leave_start','')::date,
                   NULLIF(ev.metadata->>'period_start','')::date) AS period_start,
          COALESCE(poi.period_end,NULLIF(ev.metadata->>'leave_end','')::date,
                   NULLIF(ev.metadata->>'period_end','')::date) AS period_end
        FROM public.employee_events ev
        JOIN public.employees e ON e.employee_id=ev.employee_id
        LEFT JOIN public.personnel_orders po ON po.order_id=ev.order_id
        LEFT JOIN public.personnel_order_items poi ON poi.item_id=ev.order_item_id
        WHERE ev.lifecycle_status='APPROVED'
          AND (po.order_id IS NULL OR po.status IN ('SIGNED','REGISTERED'))
          AND (poi.item_id IS NULL OR poi.item_status='ACTIVE')
          AND (ev.from_org_unit_id=:unit OR ev.to_org_unit_id=:unit OR e.org_unit_id=:unit)
          AND COALESCE(poi.period_start,NULLIF(ev.metadata->>'leave_start','')::date,
                       NULLIF(ev.metadata->>'period_start','')::date)<=:last
          AND COALESCE(poi.period_end,NULLIF(ev.metadata->>'leave_end','')::date,
                       NULLIF(ev.metadata->>'period_end','')::date)>=:first
        ORDER BY ev.employee_id,ev.event_id
    """), {"unit": unit, "first": first, "last": last}).mappings().all()
    periods = []
    for row in rows:
        code = event_absence_code(row["event_type"], row["metadata_code"])
        if code and row["period_start"] <= row["period_end"]:
            periods.append({"event_id": int(row["event_id"]),
                            "employee_id": int(row["employee_id"]),
                            "start": row["period_start"], "end": row["period_end"],
                            "code": code})
    # An unpaid-leave order is a confirmed source even though its application
    # does not yet produce an employee_events row in this schema.
    orders = conn.execute(text("""
        SELECT poi.item_id,poi.employee_id,
          COALESCE(poi.period_start,NULLIF(poi.payload->>'leave_start','')::date,
                   NULLIF(poi.payload->>'period_start','')::date) AS period_start,
          COALESCE(poi.period_end,NULLIF(poi.payload->>'leave_end','')::date,
                   NULLIF(poi.payload->>'period_end','')::date) AS period_end
        FROM public.personnel_order_items poi
        JOIN public.personnel_orders po ON po.order_id=poi.order_id
        JOIN public.employees e ON e.employee_id=poi.employee_id
        WHERE poi.item_type_code='LEAVE.UNPAID.GRANT'
          AND poi.item_status='ACTIVE' AND po.status IN ('SIGNED','REGISTERED')
          AND e.org_unit_id=:unit
          AND COALESCE(poi.period_start,NULLIF(poi.payload->>'leave_start','')::date,
                       NULLIF(poi.payload->>'period_start','')::date)<=:last
          AND COALESCE(poi.period_end,NULLIF(poi.payload->>'leave_end','')::date,
                       NULLIF(poi.payload->>'period_end','')::date)>=:first
    """), {"unit": unit, "first": first, "last": last}).mappings().all()
    for row in orders:
        if row["period_start"] <= row["period_end"]:
            periods.append({"event_id": -int(row["item_id"]),
                            "employee_id": int(row["employee_id"]),
                            "start": row["period_start"], "end": row["period_end"],
                            "code": "ОБС"})
    return periods
