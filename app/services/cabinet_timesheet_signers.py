"""Resolve timesheet signature names from dated Corpsite appointments."""
from __future__ import annotations

from datetime import date

from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_timesheet_totals_service import _short_name


def _name(row: dict) -> str:
    return _short_name(row.get("last_name"), row.get("first_name"),
                       row.get("middle_name"), row.get("full_name") or "")


def _single_name(rows: list[dict]) -> str | None:
    names = {name for row in rows if (name := _name(row))}
    return next(iter(names)) if len(names) == 1 else None


def resolve_timesheet_signers(unit_id: int, user_id: int | None = None,
                              on_date: date | None = None) -> dict[str, str | None]:
    """Use active unit heads and personnel assignments; ambiguous roles stay blank."""
    day = on_date or date.today()
    with engine.connect() as conn:
        managers = [dict(row) for row in conn.execute(text("""
            SELECT m.unit_id,ou.name AS unit_name,u.full_name,
                   p.last_name,p.first_name,p.middle_name
            FROM public.org_unit_managers m
            JOIN public.org_units ou ON ou.unit_id=m.unit_id
            JOIN public.users u ON u.user_id=m.user_id AND u.is_active IS TRUE
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            LEFT JOIN public.persons p ON p.person_id=e.person_id
            WHERE upper(btrim(m.manager_type))='HEAD' AND m.is_active IS TRUE
              AND (m.date_from IS NULL OR m.date_from<=:day)
              AND (m.date_to IS NULL OR m.date_to>=:day)
        """), {"day": day}).mappings()]
        assignments = [dict(row) for row in conn.execute(text("""
            SELECT pa.org_unit_id,ou.name AS unit_name,pa.person_id,
                   p.last_name,p.first_name,p.middle_name,
                   e.full_name,pd.name AS position_name,pd.job_code
            FROM public.person_assignments pa
            JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
            JOIN public.position_directory pd ON pd.position_id=pa.position_id
            JOIN public.persons p ON p.person_id=pa.person_id
            LEFT JOIN public.employees e ON e.person_id=pa.person_id AND e.is_active IS TRUE
            WHERE pa.active_flag IS TRUE AND pa.lifecycle_status='active'
              AND pa.start_date<=:day AND (pa.end_date IS NULL OR pa.end_date>=:day)
        """), {"day": day}).mappings()]
        legacy_assignments = [dict(row) for row in conn.execute(text("""
            SELECT e.employee_id,e.person_id,e.org_unit_id,ou.name AS unit_name,
                   e.full_name,p.last_name,p.first_name,p.middle_name,
                   pd.name AS position_name,pd.job_code
            FROM public.employees e
            JOIN public.org_units ou ON ou.unit_id=e.org_unit_id AND ou.is_active IS TRUE
            JOIN public.position_directory pd ON pd.position_id=e.position_id
            LEFT JOIN public.persons p ON p.person_id=e.person_id
            WHERE e.is_active IS TRUE
              AND COALESCE(e.operational_status,'active')='active'
              AND e.date_from IS NOT NULL AND e.date_from<=:day
              AND (e.date_to IS NULL OR e.date_to>=:day)
        """), {"day": day}).mappings()]
        reviewer_settings = [dict(row) for row in conn.execute(text("""
            SELECT a.reviewer_role,p.last_name,p.first_name,p.middle_name,u.full_name
            FROM public.timesheet_review_assignments a
            JOIN public.users u ON u.user_id=a.reviewer_user_id AND u.is_active IS TRUE
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
            JOIN public.persons p ON p.person_id=e.person_id
            WHERE a.org_unit_id=:unit AND p.last_name IS NOT NULL AND p.first_name IS NOT NULL
        """), {"unit": unit_id}).mappings()]
        actor_person_id = (conn.execute(text("""
            SELECT e.person_id FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
            WHERE u.user_id=:user AND u.unit_id=:unit AND u.is_active IS TRUE
        """), {"user": user_id, "unit": unit_id}).scalar_one_or_none()
                           if user_id is not None else None)

    def assignment_names(predicate) -> str | None:
        matches = {int(row["person_id"]): row for row in assignments if predicate(row)}
        return _single_name(list(matches.values()))

    def legacy_names(predicate) -> str | None:
        return _single_name([row for row in legacy_assignments if predicate(row)])

    head = _single_name([row for row in managers if row["unit_id"] == unit_id])
    if not head:
        head = assignment_names(lambda row: row["org_unit_id"] == unit_id and (
            row["job_code"] in {"CLINICAL_DEPARTMENT_HEAD", "DEPARTMENT_HEAD_UNSPECIFIED"}
            or "заведующий отделением" in row["position_name"].casefold()))
    if not head:
        head = legacy_names(lambda row: row["org_unit_id"] == unit_id and
                            row["job_code"] in {"CLINICAL_DEPARTMENT_HEAD",
                                                "DEPARTMENT_HEAD_UNSPECIFIED", "DEPARTMENT_CHIEF", "HEAD"})
    if not head:
        head = _single_name([row for row in reviewer_settings if row["reviewer_role"] == "head"])
    executor = (assignment_names(lambda row: row["org_unit_id"] == unit_id
                                 and row["job_code"] == "SENIOR_NURSE"
                                 and row["person_id"] == actor_person_id)
                if actor_person_id is not None else None)
    if not executor:
        executor = assignment_names(lambda row: row["org_unit_id"] == unit_id
                                    and row["job_code"] == "SENIOR_NURSE")

    def department_head(*fragments: str, personnel_only: bool = False) -> str | None:
        units = {row.get("unit_id", row.get("org_unit_id"))
                 for row in managers + assignments + legacy_assignments
                 if any(fragment in row["unit_name"].casefold() for fragment in fragments)}
        if len(units) != 1:
            return None
        target = next(iter(units))
        if not personnel_only:
            manager = _single_name([row for row in managers if row["unit_id"] == target])
            if manager:
                return manager
        head_codes = {"DEPARTMENT_HEAD", "HEAD_OF_DEPARTMENT", "DEPARTMENT_CHIEF",
                      "DEPARTMENT_MANAGER", "HEAD"}
        def is_head_role(row: dict) -> bool:
            return row["job_code"] in head_codes or (
                not personnel_only and any(word in row["position_name"].casefold()
                                           for word in ("начальник", "руководитель", "заведующ")))
        canonical = assignment_names(lambda row: row["org_unit_id"] == target and
                                      is_head_role(row))
        if canonical:
            return canonical
        return legacy_names(lambda row: row["org_unit_id"] == target and
                            is_head_role(row))

    economic = department_head("экономическ", "экономик", "жоспарлау", personnel_only=True)
    hr = department_head("кадр", "персонал", "ресурс")
    return {
        "head": head,
        "executor": executor,
        "economic_planning": economic,
        "hr": hr or _single_name(
            [row for row in reviewer_settings if row["reviewer_role"] == "hr"]),
    }
