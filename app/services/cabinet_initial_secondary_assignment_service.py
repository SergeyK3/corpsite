"""Audited initial entry of an approved secondary appointment on TEST.

This records only the pilot appointment period. It does not create employment
history, an order, or change the employee's primary card projection.
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.db.engine import engine
from app.services.test_surg1_sep2026_secondary_timesheet import PREFIX, SOURCE_ROWS, TEST_DB


def create_initial_secondary_assignment(row: dict, *, actor_user_id: int,
                                        august_file: str, september_file: str,
                                        august_sha256: str, september_sha256: str) -> dict:
    source_row = int(row["september_row"])
    if source_row not in SOURCE_ROWS or actor_user_id <= 0:
        raise ValueError("Source row is outside the approved pilot")
    employee_id = int(row["employee_id"])
    position_id = int(row["candidate_position_id"])
    rate = Decimal(str(row["rate_from_excel"]).strip().replace(",", "."))
    if rate <= 0 or rate > Decimal("1.5"):
        raise ValueError("Invalid appointment rate")
    key = PREFIX + str(source_row)
    with engine.begin() as conn:
        if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DB:
            raise RuntimeError("Initial entry is restricted to TEST")
        actor = conn.execute(text("""
            SELECT user_id FROM public.users WHERE user_id=:actor AND role_id=2 AND is_active=true
        """), {"actor": actor_user_id}).scalar_one_or_none()
        if actor is None:
            raise ValueError("Active SYSADMIN is required for initial entry")
        employee = conn.execute(text("""
            SELECT employee_id,person_id,full_name FROM public.employees
            WHERE employee_id=:employee AND is_active=true AND org_unit_id=30 FOR UPDATE
        """), {"employee": employee_id}).mappings().one_or_none()
        if not employee or " ".join(employee["full_name"].split()) != " ".join(row["employee"].split()):
            raise ValueError("Employee card does not match approved source row")
        position = conn.execute(text("""
            SELECT position_id,name FROM public.position_directory WHERE position_id=:position
        """), {"position": position_id}).mappings().one_or_none()
        if not position:
            raise ValueError("Position directory entry is missing")
        existing = conn.execute(text("""
            SELECT assignment_id,person_id,position_id,rate,start_date,end_date,
                   is_primary,source FROM public.person_assignments
            WHERE assignment_key=:key FOR UPDATE
        """), {"key": key}).mappings().one_or_none()
        if existing:
            if (int(existing["person_id"]) != int(employee["person_id"])
                    or int(existing["position_id"]) != position_id
                    or existing["rate"] != rate
                    or existing["start_date"] != date(2026, 9, 1)
                    or existing["end_date"] != date(2026, 9, 30)
                    or existing["is_primary"] or existing["source"] != "manual"):
                raise ValueError("Existing initial appointment differs from approved row")
            return {"source_row": source_row, "assignment_id": int(existing["assignment_id"]),
                    "already_applied": True}
        assignment_id = int(conn.execute(text("""
            INSERT INTO public.person_assignments
              (person_id,org_unit_id,position_id,employment_type,rate,start_date,end_date,
               active_flag,is_primary,lifecycle_status,assignment_key,source)
            VALUES (:person,30,:position,'part_time',:rate,DATE '2026-09-01',DATE '2026-09-30',
                    true,false,'active',:key,'manual') RETURNING assignment_id
        """), {"person": int(employee["person_id"]), "position": position_id,
               "rate": rate, "key": key}).scalar_one())
        link_id = int(conn.execute(text("""
            INSERT INTO public.employee_assignment_links
              (employee_id,assignment_id,link_status,enrolled_by_user_id)
            VALUES (:employee,:assignment,'active',:actor) RETURNING link_id
        """), {"employee": employee_id, "assignment": assignment_id,
               "actor": actor_user_id}).scalar_one())
        audit = {
            "employee_id": employee_id, "person_id": int(employee["person_id"]),
            "position_id": position_id, "position_name": position["name"],
            "source_position_title": row["position_from_excel"],
            "rate": str(rate), "start_date": "2026-09-01", "end_date": "2026-09-30",
            "link_id": link_id, "september_excel": {"file": september_file,
                "sha256": september_sha256, "sheet": " Хир 1", "row": source_row},
            "august_excel": {"file": august_file, "sha256": august_sha256,
                "sheet": " Хир 1", "rows": row["august_exact_rows"]},
            "basis": "approved_initial_pilot_package_2026-12-14",
        }
        conn.execute(text("""
            INSERT INTO public.audit_log(actor_user_id,entity,entity_id,action,after_data)
            VALUES (:actor,'person_assignments',:assignment,
                    'approved_initial_secondary_assignment_created',CAST(:data AS jsonb))
        """), {"actor": actor_user_id, "assignment": assignment_id,
               "data": json.dumps(audit, ensure_ascii=False)})
        return {"source_row": source_row, "assignment_id": assignment_id,
                "link_id": link_id, "already_applied": False}
