"""Exercise the accepted sequential approval path on an isolated PostgreSQL DB."""
from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services import timesheet_approval_service as approvals


def test_head_hr_economist_open_in_order_and_audit(monkeypatch):
    suffix = uuid4().hex[:12]
    with engine.begin() as conn:
        role_id = conn.execute(text("SELECT role_id FROM public.roles ORDER BY role_id LIMIT 1")).scalar_one()
        unit_id = conn.execute(text("""INSERT INTO public.org_units(name,code)
            VALUES (:name,:code) RETURNING unit_id"""),
            {"name": f"Synthetic review {suffix}", "code": f"SYNTH_REVIEW_{suffix}"}).scalar_one()
        user_ids = [conn.execute(text("""INSERT INTO public.users(full_name,login,role_id,is_active)
            VALUES (:name,:login,:role,true) RETURNING user_id"""),
            {"name": f"Review {role} {suffix}", "login": f"review_{role}_{suffix}", "role": role_id}).scalar_one()
            for role in ("head", "hr", "economist")]
        grid_id = conn.execute(text("""INSERT INTO public.cabinet_month_grids
            (org_unit_id,month_start,kind,revision,calendar_year)
            VALUES (:unit,'2026-07-01','timesheet',1,2026) RETURNING grid_id"""),
            {"unit": unit_id}).scalar_one()
        version_id = conn.execute(text("""INSERT INTO public.timesheet_versions
            (grid_id,version_number,grid_revision,calendar_year,snapshot,sent_by,status)
            VALUES (:grid,1,1,2026,'{}'::jsonb,:sender,'head_review') RETURNING version_id"""),
            {"grid": grid_id, "sender": user_ids[0]}).scalar_one()
        tasks = {}
        for role, uid in zip(("head", "hr", "economist"), user_ids):
            tasks[role] = conn.execute(text("""INSERT INTO public.timesheet_review_tasks
                (version_id,reviewer_role,reviewer_user_id,status,opened_at)
                VALUES (:version,:role,:uid,:status,CASE WHEN :role='head' THEN now() ELSE NULL END)
                RETURNING task_id"""), {"version": version_id, "role": role,
                "uid": uid, "status": "pending" if role == "head" else "closed"}).scalar_one()
        for role, uid in (("hr", user_ids[1]), ("economist", user_ids[2])):
            conn.execute(text("""INSERT INTO public.timesheet_review_assignment_terms
                (org_unit_id,reviewer_role,reviewer_user_id) VALUES (:unit,:role,:uid)"""),
                {"unit": unit_id, "role": role, "uid": uid})
    monkeypatch.setattr(approvals, "has_admin_permission",
                        lambda uid, permission: uid == user_ids[2])
    try:
        users = {role: {"user_id": uid} for role, uid in
                 zip(("head", "hr", "economist"), user_ids)}
        for role in ("hr", "economist"):
            with pytest.raises(HTTPException) as error:
                approvals.decide_review(users[role], tasks[role], "approve", None)
            assert error.value.status_code == 409
        for role, expected in (("head", "hr_review"),
                               ("hr", "economist_review"),
                               ("economist", "agreed")):
            approvals.claim_review(users[role], tasks[role])
            assert approvals.decide_review(users[role], tasks[role], "approve", None)["status"] == expected
            with engine.connect() as conn:
                state = conn.execute(text("""SELECT reviewer_role,status,opened_at
                    FROM public.timesheet_review_tasks WHERE version_id=:version"""),
                    {"version": version_id}).mappings().all()
                by_role = {row["reviewer_role"]: row for row in state}
                if role == "head":
                    assert by_role["hr"]["status"] == "pending"
                    assert by_role["economist"]["status"] == "closed"
                if role == "hr":
                    assert by_role["economist"]["status"] == "pending"
                assert conn.execute(text("""SELECT status FROM public.timesheet_versions
                    WHERE version_id=:version"""), {"version": version_id}).scalar_one() == expected
        with engine.connect() as conn:
            events = conn.execute(text("""SELECT count(*) FROM public.security_audit_log
                WHERE actor_user_id=ANY(:users) AND metadata->>'action'='timesheet_review_decided'"""),
                {"users": user_ids}).scalar_one()
            assert events == 3
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM public.security_audit_log WHERE actor_user_id=ANY(:users)"), {"users": user_ids})
            conn.execute(text("DELETE FROM public.timesheet_review_assignment_terms WHERE reviewer_user_id=ANY(:users)"), {"users": user_ids})
            conn.execute(text("DELETE FROM public.timesheet_review_tasks WHERE version_id=:version"), {"version": version_id})
            conn.execute(text("DELETE FROM public.timesheet_versions WHERE version_id=:version"), {"version": version_id})
            conn.execute(text("DELETE FROM public.cabinet_month_grids WHERE grid_id=:grid"), {"grid": grid_id})
            conn.execute(text("DELETE FROM public.users WHERE user_id=ANY(:users)"), {"users": user_ids})
            conn.execute(text("DELETE FROM public.org_units WHERE unit_id=:unit"), {"unit": unit_id})