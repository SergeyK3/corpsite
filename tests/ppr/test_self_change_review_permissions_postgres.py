"""Regression: an inaccessible photo must not block permitted card decisions."""
from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.self_change_review_service import complete
from tests.ppr.conftest import insert_employee, insert_person, ppr_db_available


@pytest.fixture
def requests_with_hidden_photo():
    with engine.begin() as conn:
        database = conn.scalar(text("SELECT current_database()"))
        if not database.startswith("corpsite_") or not database.endswith("_test"):
            pytest.skip("Requires a dedicated isolated PostgreSQL database")
        suffix = uuid4().hex[:8]
        person_id = insert_person(conn, full_name=f"Review regression {suffix}")
        employee_id = insert_employee(conn, full_name=f"Review employee {suffix}", person_id=person_id)
        reviewer_id = conn.scalar(text("""INSERT INTO public.users(full_name,role_id,is_active,login)
            VALUES (:name,2,true,:login) RETURNING user_id"""),
            {"name": f"Review admin {suffix}", "login": f"review_admin_{suffix}"})
        employee_user_id = conn.scalar(text("""INSERT INTO public.users(full_name,role_id,is_active,login,employee_id)
            VALUES (:name,2,true,:login,:employee) RETURNING user_id"""),
            {"name": f"Review submitter {suffix}", "login": f"review_submitter_{suffix}", "employee": employee_id})
        conn.execute(text("""INSERT INTO public.person_contacts
            (person_id,mobile_phone,email,registration_address,residence_address,version)
            VALUES (:pid,'+77000000000','before@example.test','Old','Old',1)"""), {"pid": person_id})
        request_id, previous_id, photo_id, set_id = (str(uuid4()) for _ in range(4))
        proposed = '{"mobile_phone":"+77000000001","email":"after@example.test","registration_address":"New","residence_address":"New"}'
        for rid, status, revision in ((request_id, "pending", 1), (previous_id, "approved", 2)):
            conn.execute(text("""INSERT INTO public.person_card_change_requests
                (request_id,person_id,employee_context_id,section,request_kind,current,proposed,
                 expected_version,status,revision,submitted_by,decided_by,decided_at)
                VALUES (:rid,:pid,:employee,'contacts','correction','{}'::jsonb,
                    CAST(:proposed AS jsonb),1,:status,:revision,:submitter,
                    CASE WHEN :status='approved' THEN :reviewer ELSE NULL END,
                    CASE WHEN :status='approved' THEN now() ELSE NULL END)"""),
                {"rid": rid, "pid": person_id, "employee": employee_id, "proposed": proposed,
                 "status": status, "revision": revision, "submitter": employee_user_id,
                 "reviewer": reviewer_id})
        conn.execute(text("""INSERT INTO public.personnel_file_sets(set_id,person_id,kind,title)
            VALUES (:sid,:pid,'photo','Photo')"""), {"sid": set_id, "pid": person_id})
        conn.execute(text("""INSERT INTO public.personnel_file_versions
            (version_id,set_id,version_no,state,storage_key,original_name,mime_type,byte_size,
             checksum_sha256,page_count,preview_checksums,uploaded_by)
            VALUES (:vid,:sid,1,'pending',:storage_key,'photo.jpg','image/jpeg',1,
                    repeat('0',64),1,'{}'::jsonb,:submitter)"""),
            {"vid": photo_id, "sid": set_id, "storage_key": f"isolated/{photo_id}",
             "submitter": employee_user_id})
    return {"person_id": person_id, "request_id": request_id, "previous_id": previous_id,
            "photo_id": photo_id, "user": {"user_id": reviewer_id, "role_id": 2,
            "role_code": "ADMIN", "is_active": True}}


@pytest.mark.skipif(not ppr_db_available(), reason="PostgreSQL unavailable")
def test_permitted_batch_ignores_hidden_photo_and_finished_card(requests_with_hidden_photo):
    case = requests_with_hidden_photo
    result = complete(case["user"], case["person_id"], [{"kind": "card", "id": case["request_id"],
        "expected_revision": 1, "action": "approve", "reason": ""}])
    assert result["results"] == [{"kind": "card", "id": case["request_id"], "status": "approved"}]
    assert result["has_remaining_pending"] is True
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT status FROM public.person_card_change_requests WHERE request_id=:rid"),
            {"rid": case["request_id"]}) == "approved"
        assert conn.scalar(text("SELECT status FROM public.person_card_change_requests WHERE request_id=:rid"),
            {"rid": case["previous_id"]}) == "approved"
        assert conn.scalar(text("SELECT state FROM public.personnel_file_versions WHERE version_id=:vid"),
            {"vid": case["photo_id"]}) == "pending"


@pytest.mark.skipif(not ppr_db_available(), reason="PostgreSQL unavailable")
def test_explicit_hidden_photo_decision_is_forbidden_and_atomic(requests_with_hidden_photo):
    case = requests_with_hidden_photo
    with pytest.raises(HTTPException) as error:
        complete(case["user"], case["person_id"], [
            {"kind": "card", "id": case["request_id"], "expected_revision": 1,
             "action": "return", "reason": "Please correct"},
            {"kind": "photo", "id": case["photo_id"], "expected_revision": 1,
             "action": "approve", "reason": ""},
        ])
    assert error.value.status_code == 403
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT status FROM public.person_card_change_requests WHERE request_id=:rid"),
            {"rid": case["request_id"]}) == "pending"
        assert conn.scalar(text("SELECT state FROM public.personnel_file_versions WHERE version_id=:vid"),
            {"vid": case["photo_id"]}) == "pending"
