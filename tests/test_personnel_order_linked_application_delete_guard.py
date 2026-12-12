"""Rollback-only linked TEST project; deletion must preserve the application."""
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_order_draft_deletion_service import DraftDeletionError, _preview_tx


def test_linked_project_delete_refusal_preserves_application_and_history():
    assert engine.url.database == "corpsite_hire_accept_20261120_test"
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            source = conn.execute(text("""SELECT owner_user_id,employee_id,template_version_id,
              type_code,language,leave_start_date,leave_end_date
              FROM public.personnel_employee_application_drafts WHERE application_id=3""")).mappings().one()
            order_id = int(conn.execute(text("""INSERT INTO public.personnel_orders
              (order_number,order_date,order_type_code,status,source_mode,created_by)
              VALUES (:number,CURRENT_DATE,'LEAVE.ANNUAL.GRANT','DRAFT','DIGITAL',:owner)
              RETURNING order_id"""), {"number": f"ПРОЕКТ-ЗАЯВЛЕНИЕ-TEST-{uuid4().hex[:10]}",
                                     "owner": source["owner_user_id"]}).scalar_one())
            application_id = int(conn.execute(text("""INSERT INTO public.personnel_employee_application_drafts
              (owner_user_id,employee_id,template_version_id,type_code,language,
               leave_start_date,leave_end_date,context_snapshot,status,personnel_order_id)
              VALUES (:owner,:employee,:template,:type,:language,:start,:end,'{}'::jsonb,
                      'VISA_APPROVED',:order) RETURNING application_id"""), {
                  "owner": source["owner_user_id"], "employee": source["employee_id"],
                  "template": source["template_version_id"], "type": source["type_code"],
                  "language": source["language"], "start": source["leave_start_date"],
                  "end": source["leave_end_date"], "order": order_id,
              }).scalar_one())
            event_id = int(conn.execute(text("""INSERT INTO public.personnel_employee_application_events
              (application_id,actor_user_id,event_code) VALUES (:app,:actor,'qa_visa_approved')
              RETURNING event_id"""), {"app": application_id,
                                       "actor": source["owner_user_id"]}).scalar_one())
            before = conn.execute(text("SELECT status,deleted_at FROM public.personnel_orders WHERE order_id=:id"), {"id": order_id}).one()
            with pytest.raises(DraftDeletionError) as exc:
                _preview_tx(conn, order_id)
            assert exc.value.code == "APPLICATION_ORDER_DELETE_FORBIDDEN"
            assert exc.value.details["application_url"] == f"/profile/orders?visa_application_id={application_id}"
            assert conn.execute(text("SELECT status,deleted_at FROM public.personnel_orders WHERE order_id=:id"), {"id": order_id}).one() == before
            assert conn.execute(text("SELECT personnel_order_id FROM public.personnel_employee_application_drafts WHERE application_id=:id"), {"id": application_id}).scalar_one() == order_id
            assert conn.execute(text("SELECT event_id FROM public.personnel_employee_application_events WHERE application_id=:id"), {"id": application_id}).scalar_one() == event_id
        finally:
            transaction.rollback()
