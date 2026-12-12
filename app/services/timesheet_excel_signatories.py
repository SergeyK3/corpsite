"""Names for printed timesheet signature lines from dated TEST personnel records."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import text


def initials(full_name: str | None) -> str:
    parts = str(full_name or "").strip().split()
    if not parts:
        return ""
    return parts[0] + (" " + "".join(part[0].upper() + "." for part in parts[1:3]) if len(parts) > 1 else "")


def _one_name(rows) -> str:
    names = set()
    for row in rows:
        if row.get("last_name") and row.get("first_name"):
            name = " ".join(str(row[part]).strip() for part in ("last_name", "first_name", "middle_name") if row.get(part))
        else:
            name = str(row.get("full_name") or "").strip()
        if name:
            names.add(name)
    return next(iter(names)) if len(names) == 1 else ""


def _head(conn, unit: int, day: date) -> str:
    # HEAD is an explicit dated appointment; a route reviewer is not proof of it.
    rows = conn.execute(text("""
        SELECT u.full_name,p.last_name,p.first_name,p.middle_name FROM public.org_unit_managers m
        JOIN public.users u ON u.user_id=m.user_id
        LEFT JOIN public.employees e ON e.employee_id=u.employee_id
        LEFT JOIN public.persons p ON p.person_id=e.person_id
        WHERE m.unit_id=:unit AND upper(btrim(m.manager_type))='HEAD'
          AND (m.date_from IS NULL OR m.date_from<=:day)
          AND (m.date_to IS NULL OR m.date_to>=:day)
    """), {"unit": unit, "day": day}).mappings().all()
    return _one_name(rows)


def _service_head(conn, code: str, day: date) -> str:
    rows = conn.execute(text("""
        SELECT e.full_name,p.last_name,p.first_name,p.middle_name FROM public.org_units ou
        JOIN public.person_assignments pa ON pa.org_unit_id=ou.unit_id
        JOIN public.employees e ON e.person_id=pa.person_id
        LEFT JOIN public.persons p ON p.person_id=e.person_id
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
        WHERE ou.code=:code AND pa.start_date<=:day
          AND (pa.end_date IS NULL OR pa.end_date>=:day)
          AND pa.lifecycle_status='active'
          AND (pd.category='leaders' OR pd.job_code IN ('HR_HEAD','ECON_HEAD'))
    """), {"code": code, "day": day}).mappings().all()
    return _one_name(rows)


def _performer(conn, unit: int, version: Any, day: date) -> str:
    if version is not None and version.get("sent_by") is not None:
        rows = conn.execute(text("""
            SELECT u.full_name,p.last_name,p.first_name,p.middle_name FROM public.users u
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            LEFT JOIN public.persons p ON p.person_id=e.person_id
            WHERE u.user_id=:uid
        """), {"uid": int(version["sent_by"])}).mappings().all()
        return _one_name(rows)
    rows = conn.execute(text("""
        SELECT u.full_name,p.last_name,p.first_name,p.middle_name FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id
        LEFT JOIN public.persons p ON p.person_id=e.person_id
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
          AND pa.org_unit_id=:unit AND pa.start_date<=:day
          AND (pa.end_date IS NULL OR pa.end_date>=:day)
          AND pa.lifecycle_status='active'
        JOIN public.position_directory pd ON pd.position_id=pa.position_id
          AND pd.job_code='SENIOR_NURSE'
        WHERE u.unit_id=:unit AND u.is_active IS TRUE
    """), {"unit": unit, "day": day}).mappings().all()
    return _one_name(rows)


def resolve_signatories(conn, *, unit: int, day: date, version: Any = None,
                        snapshot: dict | None = None) -> dict[str, str]:
    frozen = (snapshot or {}).get("signatories")
    if isinstance(frozen, dict):
        return {role: initials(frozen.get(role)) for role in ("head", "performer", "economy", "hr")}
    # Existing versions predate signer snapshots. Use their submission date for
    # a historical lookup, and leave any ambiguous or missing appointment blank.
    if version is not None and version.get("sent_at") is not None:
        sent_at = version["sent_at"]
        day = sent_at.date() if isinstance(sent_at, datetime) else date.fromisoformat(str(sent_at)[:10])
    return {
        "head": initials(_head(conn, unit, day)),
        "performer": initials(_performer(conn, unit, version, day)),
        "economy": initials(_service_head(conn, "ECON", day)),
        "hr": initials(_service_head(conn, "HR", day)),
    }


def service_titles(conn) -> dict[str, dict[str, str]]:
    rows = conn.execute(text("""
        SELECT code,name,name_kk FROM public.org_units WHERE code IN ('ECON','HR')
    """)).mappings().all()
    return {str(row["code"]): {"ru": str(row["name"] or ""),
                                "kk": str(row["name_kk"] or "")}
            for row in rows}
