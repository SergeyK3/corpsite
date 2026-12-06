"""Rehearse and apply the reviewed DEP_ADMIN position consolidation.

Run with the release's Python environment and DATABASE_URL.  The same file is
used against a restored PROD snapshot and PROD itself; only --database differs.
No DDL is performed.  The apply phase is a single transaction and rolls back
on any failed precondition or postcondition.
"""
from __future__ import annotations

import argparse
import json
import os

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.directory.positions_routes import PositionUpsert
from app.services.cabinet_access_resolver_service import resolve_effective_permissions
from app.services.current_assignment_position_correction import correct_current_assignment_position
from app.services.leave_application_visa_service import _route
from app.services.position_directory_service import save_details


OLD_ID = 121
NEW_ID = 99
EMPLOYEE_ID = 44
ASSIGNMENT_ID = 425
ORG_UNIT_ID = 79
ACTOR_ID = 1
OLD_NAME = "Зам по адм вопросам"
NEW_NAME = "Заместитель директора по административным вопросам"
EXPECTED_GRANTS = {
    "HR_ENROLLMENT_MANAGER",
    "OPERATIONAL_ORDERS_INTAKE_READ",
    "PERSONNEL_CARD_EDIT",
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def rows(conn, statement: str, **params):
    return [dict(row) for row in conn.execute(text(statement), params).mappings()]


def state(conn):
    out = {}
    out["positions"] = rows(conn, """SELECT position_id,name,category,record_kind,revision,job_code
        FROM public.position_directory WHERE position_id IN (99,121) ORDER BY position_id""")
    out["personnel"] = rows(conn, """SELECT e.employee_id,e.person_id,e.position_id AS card_position_id,e.is_active,
        pa.assignment_id,pa.position_id AS assignment_position_id,pa.org_unit_id,pa.is_primary,
        pa.active_flag,pa.lifecycle_status,pa.start_date,pa.end_date
        FROM public.employees e JOIN public.person_assignments pa ON pa.person_id=e.person_id
        WHERE e.employee_id=44 AND pa.assignment_id=425""")
    out["allowed"] = rows(conn, """SELECT org_unit_id,position_id,is_active FROM public.org_unit_allowed_positions
        WHERE org_unit_id=79 AND position_id IN (99,121) ORDER BY position_id""")
    out["actor"] = rows(conn, """SELECT u.user_id,u.is_active,r.code AS role_code FROM public.users u
        JOIN public.roles r ON r.role_id=u.role_id WHERE u.user_id=1""")
    out["reviewer"] = rows(conn, """SELECT u.user_id,u.employee_id,u.is_active,r.role_id,r.code AS role_code
        FROM public.users u JOIN public.roles r ON r.role_id=u.role_id WHERE u.user_id=17""")
    out["grants"] = rows(conn, """SELECT g.grant_id,g.target_type,g.target_id,g.resource_key,g.active_flag,
        ar.code AS access_role_code FROM public.access_grants g
        JOIN public.access_roles ar ON ar.access_role_id=g.access_role_id
        WHERE (g.target_type='ROLE' AND g.target_id=13)
           OR (g.target_type='USER' AND g.target_id=17)
           OR (g.target_type='POSITION' AND g.target_id IN (99,121)) ORDER BY g.grant_id""")
    out["history"] = rows(conn, """SELECT event_id,event_type,from_position_id,to_position_id
        FROM public.employee_events WHERE employee_id=44 ORDER BY event_id""")
    out["cabinet_for_99"] = resolve_effective_permissions(
        org_unit_id=ORG_UNIT_ID, catalog_position_id=NEW_ID, conn=conn)
    out["cabinet_for_employee"] = resolve_effective_permissions(employee_id=EMPLOYEE_ID, conn=conn)
    out["route"] = _route(conn, 16, 22)
    out["selectable_pair"] = rows(conn, """SELECT position_id,name FROM public.position_directory
        WHERE position_id IN (99,121) AND record_kind <> 'search_synonym' ORDER BY position_id""")
    return out


def common_invariants(data):
    require([p["position_id"] for p in data["positions"]] == [99,121], "Position pair changed")
    require(data["positions"][0]["name"] == NEW_NAME, "Full title changed")
    require(data["positions"][1]["name"] == OLD_NAME, "Historical title changed")
    require(len(data["personnel"]) == 1, "Employee/assignment link changed")
    personnel = data["personnel"][0]
    require(personnel["is_active"] and personnel["is_primary"] and personnel["active_flag"]
            and personnel["lifecycle_status"] == "active" and personnel["org_unit_id"] == ORG_UNIT_ID,
            "Current primary appointment changed")
    require(data["allowed"] == [{"org_unit_id": ORG_UNIT_ID, "position_id": NEW_ID, "is_active": True}],
            "Administration allowance changed")
    require(len(data["actor"]) == 1 and data["actor"][0]["is_active"]
            and data["actor"][0]["role_code"] == "ADMIN", "Audit actor changed")
    require(len(data["reviewer"]) == 1 and data["reviewer"][0]["employee_id"] == EMPLOYEE_ID
            and data["reviewer"][0]["is_active"] and data["reviewer"][0]["role_code"] == "DEP_ADMIN",
            "Reviewer account or role changed")
    active = {g["access_role_code"] for g in data["grants"] if g["active_flag"]}
    require(EXPECTED_GRANTS <= active, "Reviewer access grants changed")
    require(not any(g["target_type"] == "POSITION" for g in data["grants"]),
            "Direct position grant needs separate migration")
    cabinet = data["cabinet_for_99"]
    require(cabinet["resolved"] and cabinet["org_unique_position"]["org_unique_position_id"] == 34
            and cabinet["position_cabinet"]["position_cabinet_id"] == 34
            and cabinet["permission_template"]["permission_template_id"] == 34,
            "Position cabinet 34 is not available on ID 99")
    require(any(e["event_id"] == 93 and e["to_position_id"] == NEW_ID for e in data["history"]),
            "Original historical event 93 changed")
    route = data["route"]
    require(route["ok"] and route["code"] == "ADMIN_DEPUTY"
            and route["reviewer"]["employee_id"] == EMPLOYEE_ID
            and route["reviewer"]["user_id"] == 17, "Leave approval route changed")


def before_invariants(data):
    common_invariants(data)
    by_id = {p["position_id"]: p for p in data["positions"]}
    require(by_id[NEW_ID]["record_kind"] == "standalone" and by_id[NEW_ID]["job_code"] is None,
            "ID 99 is no longer the unlinked full title")
    require(by_id[OLD_ID]["record_kind"] == "variant" and by_id[OLD_ID]["job_code"] == "DEP_ADMIN",
            "ID 121 is no longer the source of DEP_ADMIN")
    personnel = data["personnel"][0]
    require(personnel["card_position_id"] == OLD_ID and personnel["assignment_position_id"] == OLD_ID,
            "Current employee links changed")
    require(data["route"]["reviewer"]["position"] == OLD_NAME,
            "Before-route title changed")
    require([p["position_id"] for p in data["selectable_pair"]] == [99,121],
            "Before-selection changed")


def after_invariants(before, after):
    common_invariants(after)
    old = {p["position_id"]: p for p in before["positions"]}
    new = {p["position_id"]: p for p in after["positions"]}
    require(new[NEW_ID]["record_kind"] == "standalone" and new[NEW_ID]["job_code"] == "DEP_ADMIN"
            and new[NEW_ID]["revision"] == old[NEW_ID]["revision"] + 1, "ID 99 update incomplete")
    require(new[OLD_ID]["record_kind"] == "search_synonym" and new[OLD_ID]["job_code"] is None
            and new[OLD_ID]["revision"] == old[OLD_ID]["revision"] + 1, "ID 121 retirement incomplete")
    personnel = after["personnel"][0]
    require(personnel["card_position_id"] == NEW_ID and personnel["assignment_position_id"] == NEW_ID,
            "Employee card and current assignment did not move together")
    require(after["allowed"] == before["allowed"] and after["grants"] == before["grants"],
            "Allowance or grants changed")
    require(after["cabinet_for_99"] == before["cabinet_for_99"], "Cabinet 34 changed")
    employee_cabinet = after["cabinet_for_employee"]
    require(employee_cabinet["resolved"] and employee_cabinet["position_cabinet"]["position_cabinet_id"] == 34,
            "Employee does not resolve to cabinet 34")
    require(after["history"][:-1] == before["history"], "Existing personnel history changed")
    event = after["history"][-1]
    require(event["event_type"] == "CORRECTION" and event["from_position_id"] == OLD_ID
            and event["to_position_id"] == NEW_ID, "Correction event missing")
    require(after["route"]["reviewer"]["position"] == NEW_NAME, "Route still shows the short title")
    require(after["selectable_pair"] == [{"position_id": NEW_ID, "name": NEW_NAME}],
            "Historical ID 121 is still selectable")


def make_payload(position, **changes):
    return PositionUpsert(name=position["name"], category=position["category"], **changes)


def apply(conn, before):
    positions = {p["position_id"]: p for p in before["positions"]}
    # The directory writer uses the same lock; the service below locks both
    # personnel rows.  Every change, including the audit event, commits once.
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('position_directory_write'))"))
    conn.execute(text("SELECT position_id FROM public.positions WHERE position_id IN (99,121) ORDER BY position_id FOR UPDATE"))
    before_invariants(before)
    changed = conn.execute(text("""UPDATE public.positions SET revision=revision+1
        WHERE position_id=99 AND revision=:revision"""), {"revision": positions[NEW_ID]["revision"]})
    require(changed.rowcount == 1, "ID 99 was edited concurrently")
    save_details(conn, NEW_ID, make_payload(positions[NEW_ID], job_code="DEP_ADMIN"))
    correct_current_assignment_position(conn, employee_id=EMPLOYEE_ID,
        expected_assignment_id=ASSIGNMENT_ID, expected_position_id=OLD_ID,
        position_id=NEW_ID, reason="Сверка и объединение исторического дубля должности 121 → 99",
        actor_user_id=ACTOR_ID)
    changed = conn.execute(text("""UPDATE public.positions SET revision=revision+1
        WHERE position_id=121 AND revision=:revision"""), {"revision": positions[OLD_ID]["revision"]})
    require(changed.rowcount == 1, "ID 121 was edited concurrently")
    active_links = conn.execute(text("""SELECT EXISTS(SELECT 1 FROM public.employees WHERE position_id=121 AND is_active IS TRUE)
        OR EXISTS(SELECT 1 FROM public.person_assignments WHERE position_id=121 AND active_flag IS TRUE AND lifecycle_status='active')
        OR EXISTS(SELECT 1 FROM public.org_unit_allowed_positions WHERE position_id=121 AND is_active IS TRUE)""")).scalar_one()
    require(not active_links, "ID 121 still has current links")
    save_details(conn, OLD_ID, make_payload(positions[OLD_ID], record_kind="search_synonym", job_code=None))
    after = state(conn)
    after_invariants(before, after)
    return after


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("check", "apply", "verify"), required=True)
    parser.add_argument("--database", required=True)
    args = parser.parse_args()
    require(args.database == "corpsite" or args.database.startswith("corpsite_posmerge_"),
            "Unexpected database name")
    url = make_url(os.environ["DATABASE_URL"]).set(database=args.database)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            db_name = conn.execute(text("SELECT current_database()")).scalar_one()
            require(db_name == args.database, "Connected to the wrong database")
            if args.mode != "apply":
                conn.execute(text("SET TRANSACTION READ ONLY"))
            before = state(conn)
            if args.mode == "check":
                before_invariants(before)
                after = before
            elif args.mode == "apply":
                before_invariants(before)
                after = apply(conn, before)
            else:
                # Verification of a previously committed apply.  Reconstruct
                # only the invariant baseline fields that must not change.
                common_invariants(before)
                positions = {p["position_id"]: p for p in before["positions"]}
                require(positions[NEW_ID]["job_code"] == "DEP_ADMIN"
                        and positions[OLD_ID]["record_kind"] == "search_synonym"
                        and positions[OLD_ID]["job_code"] is None, "Position merge not committed")
                require(before["personnel"][0]["card_position_id"] == NEW_ID
                        and before["personnel"][0]["assignment_position_id"] == NEW_ID,
                        "Employee links not committed")
                require(before["cabinet_for_employee"]["resolved"]
                        and before["cabinet_for_employee"]["position_cabinet"]["position_cabinet_id"] == 34,
                        "Employee cabinet not resolved")
                require(before["selectable_pair"] == [{"position_id": NEW_ID, "name": NEW_NAME}],
                        "Historical position remains selectable")
                require(any(e["event_type"] == "CORRECTION" and e["from_position_id"] == OLD_ID
                            and e["to_position_id"] == NEW_ID for e in before["history"]),
                        "Historical correction event missing")
                require(before["route"]["reviewer"]["position"] == NEW_NAME,
                        "Approval route did not update")
                after = before
            print(json.dumps({"mode": args.mode, "database": db_name,
                "positions": after["positions"], "personnel": after["personnel"],
                "allowed": after["allowed"], "cabinet_id": after["cabinet_for_99"]["position_cabinet"]["position_cabinet_id"],
                "employee_cabinet_resolved": after["cabinet_for_employee"]["resolved"],
                "reviewer_role": after["reviewer"][0]["role_code"],
                "grant_codes": [g["access_role_code"] for g in after["grants"] if g["active_flag"]],
                "route": after["route"], "selectable_pair": after["selectable_pair"],
                "history_last": after["history"][-1]}, ensure_ascii=False, default=str, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
