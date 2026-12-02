"""Typed document-only correction of active personnel-order items."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Mapping, Optional

from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_order_document_department import apply_document_department
from app.services.personnel_order_document_position import apply_document_position
from app.db.models.personnel_orders import LIFECYCLE_AUDIT_ACTION_DOCUMENT_REOPENED, LIFECYCLE_AUDIT_ACTION_ITEM_UPDATED, PERSONNEL_ORDER_ITEM_TYPE_CODES
from app.services.personnel_order_document_review_service import PersonnelOrderDocumentReviewConflictError
from app.services.personnel_order_lifecycle_audit_service import append_personnel_order_lifecycle_audit
from app.services.personnel_orders_editorial.generation_service import generate_editorial
from app.services.personnel_orders_query_service import PersonnelOrderNotFoundError
from app.services.personnel_orders_command_service import require_active_personnel_order


def _safe_context(payload: Mapping[str, Any], context: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    out = dict(payload)
    for key, value in (context or {}).items():
        text_value = str(value or "").strip()
        if key == "position_name":
            out["source_position_name"] = text_value
            out["document_forms_ru"] = {**dict(out.get("document_forms_ru") or {}), "position_document_nominative_ru": text_value}
        elif key == "org_unit_name": out["source_org_unit_name"] = text_value
        elif key in {"employee_full_name_dative_ru", "employee_full_name_dative_kk"}:
            if not text_value or len(text_value) > 300: raise ValueError("INVALID_DOCUMENT_NAME_FORM")
            locale = key.rsplit("_", 1)[-1]
            forms_key = f"document_forms_{locale}"
            out[forms_key] = {**dict(out.get(forms_key) or {}), key: text_value}
        elif key in {"recall_position_kk", "recall_org_unit_kk", "basis_ru", "basis_kk"}: out[key] = text_value
        elif key == "specialty": out["document_specialty"] = text_value or None
        elif key == "rate": out["document_rate"] = text_value or None
    return out


def _typed_row(row: Mapping[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["effective_date"] = item["effective_date"].isoformat() if item.get("effective_date") else None
    return item


def list_document_items(*, order_id: int) -> dict[str, Any]:
    with engine.connect() as c:
        order = c.execute(text("SELECT document_revision FROM personnel_orders WHERE order_id=:id"), {"id": order_id}).mappings().one_or_none()
        if not order: raise PersonnelOrderNotFoundError(f"Personnel order {order_id} not found.")
        rows = c.execute(text("""
            SELECT poi.item_id, poi.item_number, poi.item_type_code, poi.employee_id,
              COALESCE(NULLIF(BTRIM(poi.payload ->> 'source_employee_name'), ''), e.full_name) AS employee_name,
              CASE WHEN poi.payload ? 'document_org_unit' THEN poi.payload ->> 'source_org_unit_name' ELSE COALESCE(NULLIF(BTRIM(poi.payload ->> 'source_org_unit_name'), ''), ou.name) END AS org_unit_name,
              poi.payload #> '{document_org_unit,draft}' AS document_department,
              (poi.payload #>> '{document_org_unit,unit_id}')::integer AS document_org_unit_id,
              poi.payload #>> '{document_org_unit,name_kk}' AS document_org_unit_kk,
              poi.payload #>> '{document_org_unit,document_genitive_kk}' AS document_org_unit_genitive_kk,
              COALESCE(NULLIF(BTRIM(poi.payload ->> 'source_position_name'), ''), pos.name) AS position_name,
              COALESCE(NULLIF(BTRIM(poi.payload ->> 'document_specialty'), ''), NULLIF(BTRIM(poi.payload #>> '{unresolved_subject,specialty}'), '')) AS specialty,
              NULLIF(BTRIM(poi.payload ->> 'document_rate'), '') AS rate,
              CASE WHEN poi.payload #>> '{unresolved_subject,needs_employee_link}' = 'true' THEN TRUE ELSE FALSE END AS needs_employee_link,
              (poi.payload #>> '{document_position,position_id}')::integer AS document_position_id,
              poi.payload #>> '{document_position,name_kk}' AS document_position_kk,
              poi.payload #>> '{document_position,document_nominative_ru}' AS document_position_nominative_ru,
              poi.payload #>> '{document_position,document_possessive_kk}' AS document_position_possessive_kk,
              poi.payload ->> 'recall_position_kk' AS recall_position_kk,
              poi.payload ->> 'recall_org_unit_kk' AS recall_org_unit_kk,
              poi.payload ->> 'basis_ru' AS basis_ru, poi.payload ->> 'basis_kk' AS basis_kk,
              poi.effective_date
            FROM personnel_order_items poi
            LEFT JOIN employees e ON e.employee_id=poi.employee_id
            LEFT JOIN LATERAL (
              SELECT a.org_unit_id,a.position_id FROM person_assignments a
              WHERE a.person_id=e.person_id AND a.active_flag IS TRUE
                AND a.is_primary IS TRUE AND a.lifecycle_status='active'
                AND a.start_date <= COALESCE(poi.effective_date,CURRENT_DATE)
                AND (a.end_date IS NULL OR a.end_date >= COALESCE(poi.effective_date,CURRENT_DATE))
              ORDER BY a.start_date DESC,a.assignment_id DESC LIMIT 1
            ) current_assignment ON TRUE
            LEFT JOIN org_units ou ON ou.unit_id=current_assignment.org_unit_id
            LEFT JOIN positions pos ON pos.position_id=current_assignment.position_id
            WHERE poi.order_id=:order_id AND poi.item_status='ACTIVE'
            ORDER BY poi.item_number, poi.item_id
        """), {"order_id": order_id}).mappings().all()
    return {"document_revision": int(order["document_revision"]), "items": [_typed_row(row) for row in rows]}


def patch_document_item(*, order_id: int, item_id: int, expected_document_revision: int, item_type_code: str, employee_id: Optional[int], effective_date: Optional[date], document_subject_context: Optional[Mapping[str, Any]], reason_code: Optional[str], reason_text: Optional[str], actor_user_id: int) -> dict[str, Any]:
    with engine.begin() as c:
        require_active_personnel_order(c, order_id, lock=True)
        order = c.execute(text("SELECT order_id,status,order_type_code,document_revision FROM personnel_orders WHERE order_id=:id FOR UPDATE"), {"id": order_id}).mappings().one_or_none()
        if not order: raise PersonnelOrderNotFoundError(f"Personnel order {order_id} not found.")
        if int(order["document_revision"]) != expected_document_revision: raise PersonnelOrderDocumentReviewConflictError("DOCUMENT_REVISION_CONFLICT")
        if order["status"] in {"REGISTERED", "SIGNED"} and (not str(reason_code or "").strip() or not str(reason_text or "").strip()): raise ValueError("CORRECTION_REASON_REQUIRED")
        if item_type_code not in PERSONNEL_ORDER_ITEM_TYPE_CODES: raise ValueError("INVALID_ITEM_TYPE_CODE")
        item = c.execute(text("SELECT item_id,item_type_code,employee_id,effective_date,payload FROM personnel_order_items WHERE order_id=:order_id AND item_id=:item_id AND item_status='ACTIVE' FOR UPDATE"), {"order_id": order_id, "item_id": item_id}).mappings().one_or_none()
        if not item: raise ValueError("ACTIVE_ITEM_NOT_FOUND")
        employee = None
        if employee_id is not None:
            employee = c.execute(text("SELECT employee_id,full_name FROM employees WHERE employee_id=:id"), {"id": employee_id}).mappings().one_or_none()
            if employee is None: raise ValueError("EMPLOYEE_NOT_FOUND")
        old_payload = item["payload"] if isinstance(item["payload"], dict) else json.loads(item["payload"] or "{}")
        current_basis_type = c.execute(text("SELECT basis_type FROM personnel_order_item_bases WHERE order_item_id=:item_id"), {"item_id": item_id}).scalar_one_or_none()
        new_payload = apply_document_position(c, apply_document_department(c, _safe_context(old_payload, document_subject_context), document_subject_context), document_subject_context)
        if employee is not None:
            # The name is server-derived for the document context; the browser
            # still sends only the selected internal employee_id.
            new_payload["source_employee_name"] = str(employee["full_name"] or "").strip()
        requested_basis_type = str((document_subject_context or {}).get("basis_type") or "").strip().upper()
        before = {"item_type_code": item["item_type_code"], "employee_id": item["employee_id"], "effective_date": item["effective_date"].isoformat() if item["effective_date"] else None, "document_subject_context": {"position_name": old_payload.get("source_position_name"), "org_unit_name": old_payload.get("source_org_unit_name"), "specialty": old_payload.get("document_specialty"), "rate": old_payload.get("document_rate"), "basis_type": current_basis_type}}
        after = {"item_type_code": item_type_code, "employee_id": employee_id, "effective_date": effective_date.isoformat() if effective_date else None, "document_subject_context": {"position_name": new_payload.get("source_position_name"), "org_unit_name": new_payload.get("source_org_unit_name"), "specialty": new_payload.get("document_specialty"), "rate": new_payload.get("document_rate"), "basis_type": requested_basis_type or current_basis_type}}
        for field in ("document_position", "document_forms_ru", "position_title_ru", "position_title_kk", "document_org_unit", "document_forms_kk", "org_unit_title_kk", "recall_position_kk", "recall_org_unit_kk", "basis_ru", "basis_kk"):
            before['document_subject_context'][field] = old_payload.get(field)
            after['document_subject_context'][field] = new_payload.get(field)
        if item_type_code == "LEAVE.ANNUAL.RECALL":
            from app.services.personnel_order_recall_contract import values
            values(new_payload, effective_date)
        if before == after: return {"no_op": True, "resulting_document_revision": int(order["document_revision"]), "audit_event_ids": []}
        c.execute(text("UPDATE personnel_order_items SET item_type_code=:type,employee_id=:employee,effective_date=:date,payload=CAST(:payload AS jsonb) WHERE item_id=:id"), {"type": item_type_code, "employee": employee_id, "date": effective_date, "payload": json.dumps(new_payload, ensure_ascii=False), "id": item_id})
        if requested_basis_type:
            c.execute(text("UPDATE personnel_order_item_bases SET basis_type=:basis_type WHERE order_item_id=:item_id"), {"basis_type": requested_basis_type, "item_id": item_id})
        types = c.execute(text("SELECT DISTINCT item_type_code FROM personnel_order_items WHERE order_id=:id AND item_status='ACTIVE'"), {"id": order_id}).scalars().all()
        header_type = types[0] if len(types) == 1 else "COMPOSITE"; revision = int(order["document_revision"]) + 1
        c.execute(text("UPDATE personnel_orders SET order_type_code=:type,document_revision=:revision WHERE order_id=:id"), {"type": header_type, "revision": revision, "id": order_id})
        audit_id = append_personnel_order_lifecycle_audit(c, order_id=order_id, action=LIFECYCLE_AUDIT_ACTION_ITEM_UPDATED, previous_status=order["status"], new_status=order["status"], previous_void_kind=None, new_void_kind=None, actor_user_id=actor_user_id, reason_code=reason_code, reason_text=reason_text, metadata_json={"item_id": item_id, "before": before, "after": after, "expected_document_revision": expected_document_revision, "resulting_document_revision": revision, "header_type_before": order["order_type_code"], "header_type_after": header_type})
        latest = c.execute(text("SELECT action FROM personnel_order_lifecycle_audit WHERE order_id=:id AND action IN ('DOCUMENT_CONFIRMED','DOCUMENT_REOPENED') ORDER BY created_at DESC,id DESC LIMIT 1"), {"id": order_id}).scalar()
        audit_ids = [audit_id] if audit_id else []
        if latest == "DOCUMENT_CONFIRMED":
            reopened = append_personnel_order_lifecycle_audit(c, order_id=order_id, action=LIFECYCLE_AUDIT_ACTION_DOCUMENT_REOPENED, previous_status=order["status"], new_status=order["status"], previous_void_kind=None, new_void_kind=None, actor_user_id=actor_user_id, reason_code="ITEM_CHANGED", reason_text="Document item changed", metadata_json={"resulting_document_revision": revision})
            if reopened: audit_ids.append(reopened)
        # Older reconstructed orders may predate evidence scopes.  The scope is
        # internal generation concurrency state, not document content.
        c.execute(text("INSERT INTO personnel_order_evidence_scopes(order_id) VALUES (:id) ON CONFLICT (order_id) DO NOTHING"), {"id": order_id})
        generate_editorial(order_id, user_id=actor_user_id, conn=c, scope={"item_id": item_id}, allow_document_correction=True)
    return {"no_op": False, "resulting_document_revision": revision, "header_type_code": header_type, "document_review_state": "NEEDS_REVIEW" if len(audit_ids) > 1 else None, "audit_event_ids": audit_ids}
