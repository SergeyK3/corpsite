"""Read-only monthly personnel summary for a position cabinet."""
from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.directory.rbac import require_personnel_admin_or_403
from app.services.hr_event_registry import get_event_label


def _as_text_date(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, date) else (str(value) if value else None)


def _rate(value: Any) -> float | None:
    return float(value) if isinstance(value, (Decimal, int, float)) else None


def _is_rate_only_transfer(row: Any) -> bool:
    """A rate-only order uses TRANSFER in the order model, but no unit moves."""
    return (
        row["event_type"] == "TRANSFER"
        and row["from_org_unit_id"] is not None
        and row["from_org_unit_id"] == row["to_org_unit_id"]
        and row["from_position_id"] is not None
        and row["from_position_id"] == row["to_position_id"]
        and row["from_rate"] is not None
        and row["to_rate"] is not None
        and row["from_rate"] != row["to_rate"]
    )


def _correction_details(row: Any) -> list[str]:
    """Show only tabulation-relevant changes recorded in the event itself."""
    metadata = row["event_metadata"] or {}
    changes = metadata.get("changes") if isinstance(metadata, dict) else None
    if not isinstance(changes, dict):
        return []
    labels = {
        "org_unit_id": "Отделение", "position_id": "Должность",
        "employment_rate": "Ставка", "date_from": "Дата начала",
        "date_to": "Дата окончания", "status": "Статус",
    }

    def value(key: str, raw: Any, side: str) -> str:
        if raw is None:
            return "—"
        if key == "org_unit_id" and raw == row[f"{side}_org_unit_id"]:
            return row[f"{side}_unit_name"] or str(raw)
        if key == "position_id" and raw == row[f"{side}_position_id"]:
            return row[f"{side}_position_name"] or str(raw)
        return str(raw)

    details = []
    for key, label in labels.items():
        change = changes.get(key)
        if not isinstance(change, dict) or "from" not in change or "to" not in change:
            continue
        old, new = change["from"], change["to"]
        if old != new:
            details.append(f"{label}: {value(key, old, 'from')} → {value(key, new, 'to')}")
    return details


def build_cabinet_personnel_summary(user: dict[str, Any], month: date) -> dict[str, Any]:
    """Resolve the pilot department on the server and show only applied events."""
    unit_id = user.get("unit_id")
    employee_id = user.get("employee_id")
    position_id = user.get("position_id")
    if not unit_id or not employee_id or not position_id:
        raise HTTPException(status_code=403, detail="Нет доступа к кадровой сводке отделения.")
    first = month.replace(day=1)
    last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
    with engine.connect() as conn:
        binding = conn.execute(text("""
            SELECT ou.name, ou.code
            FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
              AND pa.org_unit_id=u.unit_id AND pa.position_id=:position_id
              AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
              AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
              AND pd.job_code='SENIOR_NURSE'
            JOIN public.org_units ou ON ou.unit_id=u.unit_id
            WHERE u.user_id=:user_id AND u.employee_id=:employee_id
              AND u.unit_id=:unit_id AND u.is_active IS TRUE
        """), {"user_id": int(user["user_id"]), "employee_id": int(employee_id),
                "unit_id": int(unit_id), "position_id": int(position_id)}).mappings().all()
        if len(binding) != 1:
            raise HTTPException(status_code=403, detail="Нет доступа к кадровой сводке отделения.")

        rows = conn.execute(text("""
            SELECT ev.event_id, ev.employee_id, e.full_name AS employee_name,
              ev.event_type, ev.effective_date, ev.from_org_unit_id, ev.to_org_unit_id,
              ev.from_position_id, ev.to_position_id,
              fou.name AS from_unit_name, tou.name AS to_unit_name,
              fp.name AS from_position_name, tp.name AS to_position_name,
              ev.from_rate, ev.to_rate, ev.order_ref, ev.order_id, ev.metadata AS event_metadata,
              po.order_number, po.order_date, po.status AS order_status, poi.item_type_code,
              COALESCE(poi.payload #>> '{allowance,percent}',
                       poi.payload #>> '{replacement,allowance_percent}',
                       ev.metadata #>> '{allowance,percent}') AS supplement_percent,
              poi.payload #>> '{replacement,employee_name_ru}' AS replacement_employee_name,
              poi.payload #>> '{replacement,allowance_basis_ru}' AS allowance_basis,
              po.basis_summary,
              COALESCE(poi.payload #>> '{allowance,amount}',
                       ev.metadata #>> '{allowance,amount}') AS supplement_amount,
              COALESCE(poi.period_start, NULLIF(ev.metadata->>'leave_start','')::date,
                       NULLIF(ev.metadata->>'period_start','')::date) AS period_start,
              COALESCE(poi.period_end, NULLIF(ev.metadata->>'leave_end','')::date,
                       NULLIF(ev.metadata->>'period_end','')::date) AS period_end
            FROM public.employee_events ev
            JOIN public.employees e ON e.employee_id=ev.employee_id
            LEFT JOIN public.org_units fou ON fou.unit_id=ev.from_org_unit_id
            LEFT JOIN public.org_units tou ON tou.unit_id=ev.to_org_unit_id
            LEFT JOIN public.positions fp ON fp.position_id=ev.from_position_id
            LEFT JOIN public.positions tp ON tp.position_id=ev.to_position_id
            LEFT JOIN public.personnel_orders po ON po.order_id=ev.order_id
            LEFT JOIN public.personnel_order_items poi ON poi.item_id=ev.order_item_id
            WHERE ev.lifecycle_status='APPROVED'
              AND (po.order_id IS NULL OR po.status IN ('SIGNED', 'REGISTERED'))
              AND (poi.item_id IS NULL OR poi.item_status='ACTIVE')
              AND (ev.from_org_unit_id=:unit_id OR ev.to_org_unit_id=:unit_id)
              AND (
                (COALESCE(poi.period_start, NULLIF(ev.metadata->>'leave_start','')::date,
                          NULLIF(ev.metadata->>'period_start','')::date) IS NOT NULL
                 AND COALESCE(poi.period_start, NULLIF(ev.metadata->>'leave_start','')::date,
                              NULLIF(ev.metadata->>'period_start','')::date)<=:month_end
                 AND COALESCE(poi.period_end, NULLIF(ev.metadata->>'leave_end','')::date,
                              NULLIF(ev.metadata->>'period_end','')::date,
                              'infinity'::date)>=:month_start)
                OR (COALESCE(poi.period_start, NULLIF(ev.metadata->>'leave_start','')::date,
                             NULLIF(ev.metadata->>'period_start','')::date) IS NULL
                    AND ev.effective_date BETWEEN :month_start AND :month_end)
              )
            ORDER BY e.full_name, ev.effective_date, ev.event_id
        """), {"unit_id": int(unit_id), "month_start": first, "month_end": last}).mappings().all()
        linked_order_items = conn.execute(text("""
            SELECT poi.item_id, poi.employee_id, e.full_name AS employee_name,
              poi.item_type_code, poi.effective_date, poi.period_start, poi.period_end,
              po.order_id, po.order_number, po.order_date, po.status AS order_status,
              t.name_ru AS application_type,
              COALESCE(NULLIF(poi.payload->>'source_position_name',''),p.name) AS position_name,
              poi.payload #>> '{replacement,allowance_percent}' AS supplement_percent,
              poi.payload #>> '{replacement,employee_name_ru}' AS replacement_employee_name,
              poi.payload #>> '{replacement,allowance_basis_ru}' AS allowance_basis,
              po.basis_summary
            FROM public.personnel_employee_application_drafts a
            JOIN public.personnel_orders po ON po.order_id=a.personnel_order_id
              AND po.status IN ('SIGNED', 'REGISTERED')
            JOIN public.personnel_order_items poi ON poi.order_id=po.order_id
              AND poi.employee_id=a.employee_id AND poi.item_status='ACTIVE'
            JOIN public.employees e ON e.employee_id=poi.employee_id
            LEFT JOIN public.positions p ON p.position_id=e.position_id
            JOIN public.personnel_application_template_versions v ON v.version_id=a.template_version_id
            JOIN public.personnel_application_templates t ON t.template_id=v.template_id
            WHERE COALESCE(NULLIF(a.submitted_snapshot->>'org_unit_id','')::bigint,
                           NULLIF(a.context_snapshot #>> '{employee,org_unit,unit_id}','')::bigint,
                           e.org_unit_id)=:unit_id
              AND COALESCE(poi.period_start,poi.effective_date,a.leave_start_date)<=:month_end
              AND COALESCE(poi.period_end,poi.period_start,poi.effective_date,a.leave_end_date)>=:month_start
              AND NOT EXISTS (SELECT 1 FROM public.employee_events ev
                              WHERE ev.order_item_id=poi.item_id AND ev.lifecycle_status='APPROVED')
            ORDER BY e.full_name,poi.item_id
        """), {"unit_id": int(unit_id), "month_start": first, "month_end": last}).mappings().all()
        trip_items = conn.execute(text("""
            SELECT tr.workspace_id,tr.employee_id,e.full_name AS employee_name,
              p.name AS position_name,
              tr.period_start,tr.period_end,d.id AS document_id,
              d.registration_number,d.registration_date
            FROM public.operational_order_travelers tr
            JOIN public.employees e ON e.employee_id=tr.employee_id
            LEFT JOIN public.positions p ON p.position_id=e.position_id
            JOIN public.operational_order_documents d ON d.workspace_id=tr.workspace_id
              AND d.status IN ('REGISTERED','PUBLISHED') AND d.signed_at IS NOT NULL
              AND d.registered_at IS NOT NULL AND d.deleted_at IS NULL
            WHERE tr.org_unit_id=:unit_id AND tr.period_start<=:month_end
              AND tr.period_end>=:month_start
            ORDER BY e.full_name,tr.workspace_id,tr.employee_id
        """), {"unit_id": int(unit_id), "month_start": first, "month_end": last}).mappings().all()

    try:
        require_personnel_admin_or_403(user)
        can_open_orders = True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        can_open_orders = False

    employees: dict[int, dict[str, Any]] = {}
    for row in rows:
        correction_details = _correction_details(row) if row["event_type"] == "CORRECTION" else []
        if row["event_type"] == "CORRECTION" and not correction_details:
            continue
        eid = int(row["employee_id"])
        entry = employees.setdefault(eid, {"employee_id": eid, "employee_name": row["employee_name"], "actions": []})
        from_id, to_id = row["from_org_unit_id"], row["to_org_unit_id"]
        direction = None
        if row["event_type"] == "TRANSFER" and from_id != to_id:
            direction = "прибыл" if to_id == unit_id else "выбыл"
        event_label = (
            get_event_label("RATE_CHANGE") if _is_rate_only_transfer(row)
            else ("\u0421\u043e\u0432\u043c\u0435\u0449\u0435\u043d\u0438\u0435" if row["item_type_code"] == "CONCURRENT_DUTY_START"
                  else get_event_label(row["event_type"]))
        )
        entry["actions"].append({
            "event_id": int(row["event_id"]), "event_type": row["event_type"],
            "event_label": event_label,
            "effective_date": _as_text_date(row["effective_date"]),
            "last_working_day": (_as_text_date(row["effective_date"])
                                 if row["event_type"] == "TERMINATION" else None),
            "period_start": _as_text_date(row["period_start"]),
            "period_end": _as_text_date(row["period_end"]),
            "direction": direction,
            "from_unit_name": row["from_unit_name"], "to_unit_name": row["to_unit_name"],
            "from_position_name": row["from_position_name"], "to_position_name": row["to_position_name"],
            "from_rate": _rate(row["from_rate"]), "to_rate": _rate(row["to_rate"]),
            "supplement_percent": row["supplement_percent"],
            "supplement_amount": row["supplement_amount"],
            "replacement_employee_name": row["replacement_employee_name"],
            "allowance_basis": row["allowance_basis"],
            "basis_summary": row["basis_summary"],
            "correction_details": correction_details,
            "order_number": row["order_number"],
            "order_status": row["order_status"],
            "application_status": ("APPLIED" if row["order_id"] is not None else None),
            "order_date": _as_text_date(row["order_date"]),
            "order_url": (f"/directory/personnel/orders?order_id={int(row['order_id'])}"
                          if can_open_orders and row["order_id"] is not None else None),
        })
    for row in linked_order_items:
        eid = int(row["employee_id"])
        entry = employees.setdefault(eid, {"employee_id": eid, "employee_name": row["employee_name"], "actions": []})
        entry["actions"].append({
            "event_id": None, "event_type": row["item_type_code"],
            "event_label": row["application_type"],
            "effective_date": _as_text_date(row["effective_date"]),
            "last_working_day": (_as_text_date(row["effective_date"])
                                 if row["item_type_code"] == "TERMINATION" else None),
            "period_start": _as_text_date(row["period_start"]),
            "period_end": _as_text_date(row["period_end"]),
            "direction": None, "from_unit_name": None, "to_unit_name": None,
            "from_position_name": None, "to_position_name": row["position_name"],
            "from_rate": None, "to_rate": None,
            "supplement_percent": row["supplement_percent"], "supplement_amount": None,
            "replacement_employee_name": row["replacement_employee_name"],
            "allowance_basis": row["allowance_basis"],
            "basis_summary": row["basis_summary"],
            "order_number": row["order_number"],
            "order_status": row["order_status"],
            "application_status": "NOT_APPLIED",
            "order_date": _as_text_date(row["order_date"]),
            "order_url": (f"/directory/personnel/orders?order_id={int(row['order_id'])}" if can_open_orders
                          else f"/profile/documents/personnel-order/{int(row['order_id'])}"
                          if row["order_status"] == "REGISTERED" else None),
            "requires_manual_accounting": True,
        })
    for row in trip_items:
        eid = int(row["employee_id"])
        entry = employees.setdefault(eid, {"employee_id": eid, "employee_name": row["employee_name"], "actions": []})
        entry["actions"].append({
            "event_id": None, "event_type": "BUSINESS_TRIP", "event_label": "Командировка",
            "effective_date": _as_text_date(row["period_start"]),
            "period_start": _as_text_date(row["period_start"]),
            "period_end": _as_text_date(row["period_end"]),
            "direction": None, "from_unit_name": None, "to_unit_name": None,
            "from_position_name": None, "to_position_name": row["position_name"],
            "from_rate": None, "to_rate": None,
            "supplement_percent": None, "supplement_amount": None,
            "order_number": row["registration_number"],
            "order_date": _as_text_date(row["registration_date"]),
            "order_url": f"/directory/operational-orders/documents/{int(row['document_id'])}",
            "requires_manual_accounting": True,
        })
    return {"month": first.strftime("%Y-%m"), "unit_id": int(unit_id),
            "unit_name": binding[0]["name"], "employees": list(employees.values())}
