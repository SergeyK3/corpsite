"""Verify that a digital annual-leave order still cites its approved application."""
from __future__ import annotations

import json
from typing import Any, Mapping

from sqlalchemy import text
from sqlalchemy.engine import Connection


def annual_leave_basis_problem(
    *, order_id: int, item: Mapping[str, Any], application: Mapping[str, Any] | None,
    basis_row: Mapping[str, Any] | None, matching_visa_event: bool,
) -> str | None:
    """Return a stable blocker code; manual orders without a source stay manual."""
    if str(item.get("item_type_code") or "").upper() != "LEAVE.ANNUAL.GRANT":
        return None
    payload = item.get("payload") or {}
    source = payload.get("source_application") if isinstance(payload, dict) else None
    if application is None:
        return "APPLICATION_BASIS_NOT_LINKED" if source else None
    if not isinstance(source, dict):
        return "APPLICATION_BASIS_SOURCE_MISSING"
    snapshot = application.get("submitted_snapshot")
    if (application.get("status") != "VISA_APPROVED" or not isinstance(snapshot, dict)
            or application.get("visa_user_id") is None
            or application.get("visa_decided_by_user_id") != application.get("visa_user_id")
            or application.get("visa_decided_at") is None or not matching_visa_event):
        return "APPLICATION_BASIS_VISA_INVALID"
    app_id = int(application["application_id"])
    employee_id = int(application["employee_id"])
    if (application.get("personnel_order_id") != order_id
            or application.get("type_code") != "LEAVE.ANNUAL.GRANT"
            or item.get("employee_id") != employee_id
            or source.get("application_id") != app_id
            or source.get("submitted_revision") != snapshot.get("revision")
            or source.get("url") != f"/profile/orders?visa_application_id={app_id}"
            or snapshot.get("type_code") != application.get("type_code")
            or snapshot.get("template_version_id") != application.get("template_version_id")
            or (snapshot.get("context_snapshot") or {}).get("employee_id") != employee_id):
        return "APPLICATION_BASIS_SOURCE_MISMATCH"
    start = snapshot.get("leave_start_date")
    end = snapshot.get("leave_end_date")
    if (not start or not end or str(payload.get("leave_start")) != str(start)
            or str(payload.get("leave_end")) != str(end)
            or str(item.get("effective_date")) != str(start)):
        return "APPLICATION_BASIS_PERIOD_MISMATCH"
    submitted_at = application.get("submitted_at")
    submitted_date = submitted_at.date() if submitted_at else None
    payload_basis = payload.get("basis")
    if (not isinstance(payload_basis, dict) or payload_basis.get("kind") != "PERSONAL_APPLICATION"
            or payload_basis.get("application_id") != app_id
            or str(payload_basis.get("number")) != str(app_id)
            or str(payload_basis.get("date")) != str(submitted_date)
            or payload_basis.get("url") != f"/profile/orders?visa_application_id={app_id}"):
        return "APPLICATION_BASIS_REFERENCE_MISMATCH"
    if (basis_row is None or basis_row.get("basis_type") != "PERSONAL_APPLICATION"
            or basis_row.get("subject_employee_id") != employee_id
            or basis_row.get("document_date") != submitted_date
            or str(basis_row.get("document_number")) != str(app_id)):
        return "APPLICATION_BASIS_FACT_MISMATCH"
    return None


def linked_annual_leave_basis_problem(conn: Connection, *, order_id: int, item: Mapping[str, Any]) -> str | None:
    if str(item.get("item_type_code") or "").upper() != "LEAVE.ANNUAL.GRANT":
        return None
    application = conn.execute(text("""
        SELECT application_id,personnel_order_id,employee_id,type_code,status,
               template_version_id,submitted_snapshot,submitted_at,visa_user_id,
               visa_decided_by_user_id,visa_decided_at
        FROM public.personnel_employee_application_drafts
        WHERE personnel_order_id=:order_id
    """), {"order_id": order_id}).mappings().first()
    basis_row = conn.execute(text("""
        SELECT basis_type,subject_employee_id,document_date,document_number
        FROM public.personnel_order_item_bases WHERE order_item_id=:item_id
    """), {"item_id": item["item_id"]}).mappings().first()
    matching_visa_event = False
    if application is not None and application.get("submitted_snapshot") is not None:
        matching_visa_event = conn.execute(text("""
            SELECT EXISTS(SELECT 1 FROM public.personnel_employee_application_events
              WHERE application_id=:application_id AND event_code='visa_approved'
                AND actor_user_id=:reviewer AND submitted_snapshot=CAST(:snapshot AS jsonb))
        """), {"application_id": application["application_id"],
               "reviewer": application["visa_user_id"],
               "snapshot": json.dumps(application["submitted_snapshot"], ensure_ascii=False)}).scalar_one()
    return annual_leave_basis_problem(order_id=order_id, item=item, application=application,
                                      basis_row=basis_row, matching_visa_event=matching_visa_event)
