"""Read-only personnel application notifications for HR and timesheet clerks."""

from __future__ import annotations

import calendar
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_application_reason_classifier import reason_for


def _application_binding(conn, user: dict[str, Any]) -> tuple[int, str]:
    """Resolve the active senior nurse's assigned unit without grid pilot limits."""
    uid, eid, pid, unit = (user.get(key) for key in ("user_id", "employee_id", "position_id", "unit_id"))
    if not all((uid, eid, pid, unit)):
        raise HTTPException(403, "Нет доступа к кадровым заявкам закреплённого отделения.")
    rows = conn.execute(text("""
        SELECT u.unit_id, ou.name AS unit_name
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
    """), {"user_id": int(uid), "employee_id": int(eid),
           "position_id": int(pid), "unit_id": int(unit)}).mappings().all()
    if len(rows) != 1:
        raise HTTPException(403, "Нет доступа к кадровым заявкам закреплённого отделения.")
    return int(rows[0]["unit_id"]), str(rows[0]["unit_name"])


def cabinet_applications_access(user: dict[str, Any]) -> dict[str, Any]:
    with engine.connect() as conn:
        unit_id, unit_name = _application_binding(conn, user)
    return {"available": True, "assigned_unit": {"id": unit_id, "name": unit_name}}


def _month_bounds(month: str) -> tuple[date, date]:
    first = date.fromisoformat(month + "-01")
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _application_rows(conn, first: date, last: date) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT a.application_id, a.employee_id, a.type_code, a.status,
          a.leave_start_date, a.leave_end_date, a.context_snapshot,
          a.transfer_details, a.submitted_snapshot, a.personnel_order_id,
          t.name_ru AS type_name,
          e.full_name AS employee_name,
          ou.unit_id, ou.name AS unit_name, ou.group_id,
          pa.position_id, p.name AS position_name,
          po.status AS order_status, po.order_number, po.basis_summary,
          po.voided_at, po.void_kind,
          EXISTS (
            SELECT 1 FROM public.employee_events ev
            JOIN public.cabinet_grid_applied_events ae ON ae.event_id=ev.event_id
            WHERE ev.order_id=po.order_id
          ) AS transferred_to_timesheet
        FROM public.personnel_employee_application_drafts a
        JOIN public.personnel_application_template_versions v ON v.version_id=a.template_version_id
        JOIN public.personnel_application_templates t ON t.template_id=v.template_id
        JOIN public.employees e ON e.employee_id=a.employee_id
        LEFT JOIN public.org_units ou ON ou.unit_id=COALESCE(
          NULLIF(a.submitted_snapshot->>'org_unit_id','')::bigint,
          NULLIF(a.context_snapshot #>> '{employee,org_unit,unit_id}','')::bigint,
          e.org_unit_id)
        LEFT JOIN LATERAL (
          SELECT x.position_id FROM public.person_assignments x
          WHERE x.person_id=e.person_id AND x.org_unit_id=ou.unit_id
          ORDER BY x.is_primary DESC, x.active_flag DESC, x.start_date DESC, x.assignment_id DESC
          LIMIT 1
        ) pa ON TRUE
        LEFT JOIN public.positions p ON p.position_id=pa.position_id
        LEFT JOIN public.personnel_orders po ON po.order_id=a.personnel_order_id
        WHERE a.leave_start_date<=:last AND a.leave_end_date>=:first
        ORDER BY a.leave_start_date DESC, a.application_id DESC
    """), {"first": first, "last": last}).mappings().all()
    result = []
    for row in rows:
        source = dict(row)
        context = source["context_snapshot"] or {}
        transfer = source["transfer_details"] or {}
        employee = context.get("employee") or {}
        order_status = source["order_status"]
        published = order_status == "REGISTERED"
        voided = order_status == "VOIDED" and source["void_kind"] == "ANNUL" and bool(source["voided_at"])
        reason = reason_for(source["type_code"])
        from_unit = employee.get("org_unit") or {}
        result.append({
            "key": f"application:{source['application_id']}",
            "source": "application", "application_id": int(source["application_id"]),
            "employee_id": int(source["employee_id"]),
            "start_date": source["leave_start_date"].isoformat(),
            "end_date": source["leave_end_date"].isoformat(),
            "employee_name": source["employee_name"],
            "position_id": source["position_id"],
            "position_name": (employee.get("position") or {}).get("name") or source["position_name"],
            "unit_id": source["unit_id"], "unit_name": source["unit_name"],
            "group_id": source["group_id"],
            "from_unit_name": transfer.get("from_org_unit_ru") or from_unit.get("name") if transfer else None,
            "to_unit_name": transfer.get("org_unit_ru") or transfer.get("to_org_unit_ru") if transfer else None,
            "event": reason.label_ru if reason else source["type_name"],
            "application_type": source["type_name"],
            "status": "VOIDED" if voided else source["status"],
            "reason": (reason.label_ru if reason else (source["basis_summary"] or source["type_name"])) if published or voided else None,
            "reason_code": reason.code if reason and published else None,
            "order_id": int(source["personnel_order_id"]) if (published or voided) and source["personnel_order_id"] is not None else None,
            "order_number": source["order_number"] if published or voided else None,
            "order_url": f"/directory/personnel/orders?order_id={source['personnel_order_id']}" if (published or voided) and source["personnel_order_id"] else None,
            "reconciliation_required": bool(voided and source["transferred_to_timesheet"]),
        })
    return result


def _traveler_rows(conn, first: date, last: date) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
      SELECT tr.workspace_id,tr.employee_id,tr.position_id,tr.org_unit_id,
             tr.period_start,tr.period_end,e.full_name AS employee_name,
             p.name AS position_name,ou.name AS unit_name,ou.group_id,
             d.id AS document_id,d.status AS document_status,d.registration_number,
             d.signed_at,d.registered_at,
             EXISTS (
               SELECT 1 FROM public.cabinet_grid_cells cell
               JOIN public.cabinet_month_grids grid ON grid.grid_id=cell.grid_id
               WHERE grid.kind='timesheet' AND grid.org_unit_id=tr.org_unit_id
                 AND cell.employee_id=tr.employee_id AND cell.absence_code='К'
                 AND cell.work_date BETWEEN tr.period_start AND tr.period_end
             ) AS timesheet_has_trip_code
      FROM public.operational_order_travelers tr
      JOIN public.operational_order_draft_workspaces ws ON ws.workspace_id=tr.workspace_id
      JOIN public.employees e ON e.employee_id=tr.employee_id
      JOIN public.positions p ON p.position_id=tr.position_id
      JOIN public.org_units ou ON ou.unit_id=tr.org_unit_id
      LEFT JOIN public.operational_order_documents d ON d.workspace_id=ws.workspace_id
        AND d.deleted_at IS NULL
      WHERE tr.period_start<=:last AND tr.period_end>=:first
      ORDER BY tr.period_start DESC,tr.workspace_id DESC,tr.employee_id
    """), {"first": first, "last": last}).mappings().all()
    result = []
    for row in rows:
        source = dict(row)
        registered = source["document_status"] in {"REGISTERED", "PUBLISHED"} and source["signed_at"] and source["registered_at"]
        voided = source["document_status"] == "VOIDED"
        document_id = source["document_id"] if registered or voided else None
        result.append({
            "key": f"travel:{source['workspace_id']}:{source['employee_id']}",
            "source": "operational_order", "application_id": None,
            "workspace_id": int(source["workspace_id"]),
            "employee_id": int(source["employee_id"]),
            "start_date": source["period_start"].isoformat(),
            "end_date": source["period_end"].isoformat(),
            "employee_name": source["employee_name"],
            "position_id": source["position_id"], "position_name": source["position_name"],
            "unit_id": source["org_unit_id"], "unit_name": source["unit_name"],
            "group_id": source["group_id"],
            "from_unit_name": None, "to_unit_name": None,
            "event": "Командировка", "application_type": "Командировка по производственному приказу",
            "status": "VOIDED" if voided else "REGISTERED" if registered else "DRAFT",
            "reason": "Командировка" if registered or voided else None,
            "reason_code": "К" if registered else None,
            "order_id": int(document_id) if document_id else None,
            "order_number": source["registration_number"] if document_id else None,
            "order_url": f"/directory/operational-orders/documents/{document_id}" if document_id else None,
            "reconciliation_required": bool(voided and source["timesheet_has_trip_code"]),
        })
    return result


def list_personnel_applications(user: dict[str, Any], *, month: str, cabinet: bool,
                                group_id: int | None = None, unit_id: int | None = None,
                                position_id: int | None = None, employee_id: int | None = None) -> dict[str, Any]:
    first, last = _month_bounds(month)
    assigned_unit = None
    with engine.connect() as conn:
        if cabinet:
            own_unit, own_unit_name = _application_binding(conn, user)
            allowed_units = {own_unit}
            assigned_unit = {"id": own_unit, "name": own_unit_name}
        else:
            from app.directory.rbac import resolve_personnel_events_scope_or_403
            scope = resolve_personnel_events_scope_or_403(user)
            allowed_units = set(scope) if scope is not None else None
        rows = _application_rows(conn, first, last) + _traveler_rows(conn, first, last)
        groups = conn.execute(text("SELECT group_id, group_name FROM public.deps_group ORDER BY group_id")).mappings().all()
        catalog_units = conn.execute(text("""
            SELECT unit_id, name, group_id FROM public.org_units
            WHERE COALESCE(is_active, true) = true ORDER BY name, unit_id
        """)).mappings().all()
        catalog_position_unit = own_unit if cabinet else unit_id
        catalog_positions = conn.execute(text("""
            SELECT DISTINCT p.position_id, p.name
            FROM public.org_unit_allowed_positions link
            JOIN public.positions p ON p.position_id = link.position_id
            WHERE link.org_unit_id = :unit_id AND link.is_active IS TRUE
              AND COALESCE(p.record_kind, '') <> 'search_synonym'
            ORDER BY p.name, p.position_id
        """), {"unit_id": catalog_position_unit}).mappings().all() if catalog_position_unit is not None else []
    rows = [r for r in rows if r["unit_id"] is not None and (allowed_units is None or r["unit_id"] in allowed_units)]
    visible_units = [u for u in catalog_units if allowed_units is None or u["unit_id"] in allowed_units]
    selected_unit_visible = any(u["unit_id"] == catalog_position_unit and (group_id is None or u["group_id"] == group_id) for u in visible_units)
    options = {
        "groups": [{"id": g["group_id"], "name": g["group_name"]} for g in groups if allowed_units is None or any(u["group_id"] == g["group_id"] for u in visible_units)],
        "units": [{"id": u["unit_id"], "name": u["name"], "group_id": u["group_id"]} for u in visible_units if group_id is None or u["group_id"] == group_id],
        "positions": [{"id": p["position_id"], "name": p["name"]} for p in catalog_positions] if selected_unit_visible else [],
        "employees": [{"id": key, "name": value} for key, value in sorted({(r["employee_id"], r["employee_name"]) for r in rows if (group_id is None or r["group_id"] == group_id) and (unit_id is None or r["unit_id"] == unit_id) and (position_id is None or r["position_id"] == position_id)})],
    }
    if group_id is not None: rows = [r for r in rows if r["group_id"] == group_id]
    if unit_id is not None: rows = [r for r in rows if r["unit_id"] == unit_id]
    if position_id is not None: rows = [r for r in rows if r["position_id"] == position_id]
    if employee_id is not None: rows = [r for r in rows if r["employee_id"] == employee_id]
    if cabinet:
        for row in rows:
            if row["source"] == "application" and row["order_id"] is not None:
                row["order_url"] = f"/profile/documents/personnel-order/{row['order_id']}"
            elif row["source"] == "operational_order" and row["order_id"] is not None:
                row["order_url"] = f"/profile/documents/{row['order_id']}"
    return {"month": month, "items": rows, "filters": options, "assigned_unit": assigned_unit}


def cabinet_linked_order(user: dict[str, Any], order_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        unit, _ = _application_binding(conn, user)
        row = conn.execute(text("""
          SELECT po.order_id,po.order_number,po.order_date,po.status,po.basis_summary,
                 a.application_id,a.leave_start_date,a.leave_end_date,
                 e.full_name AS employee_name,t.name_ru AS application_type
          FROM public.personnel_orders po
          JOIN public.personnel_employee_application_drafts a ON a.personnel_order_id=po.order_id
          JOIN public.employees e ON e.employee_id=a.employee_id
          JOIN public.personnel_application_template_versions v ON v.version_id=a.template_version_id
          JOIN public.personnel_application_templates t ON t.template_id=v.template_id
          WHERE po.order_id=:order AND (po.status='REGISTERED' OR (po.status='VOIDED' AND po.void_kind='ANNUL'))
            AND COALESCE(NULLIF(a.submitted_snapshot->>'org_unit_id','')::bigint,
                         NULLIF(a.context_snapshot #>> '{employee,org_unit,unit_id}','')::bigint,
                         e.org_unit_id)=:unit
          LIMIT 1
        """), {"order": order_id, "unit": unit}).mappings().first()
    if row is None:
        raise HTTPException(404, "Приказ недоступен в вашем отделении.")
    return {key: value.isoformat() if isinstance(value, date) else value for key, value in dict(row).items()}
