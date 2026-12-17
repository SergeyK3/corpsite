"""Resolve the active three-person timesheet review route."""

from typing import Any

from fastapi import HTTPException
from sqlalchemy import text


ROLES = ("head", "hr", "economist")
ROLE_NAMES = {"head": "Руководитель отделения", "hr": "Кадровик", "economist": "Экономист"}


def resolve_review_route(conn, unit: int, sender: int) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT a.reviewer_role, a.reviewer_user_id, u.full_name
        FROM public.timesheet_active_reviewers a
        JOIN public.users u ON u.user_id=a.reviewer_user_id AND u.is_active IS TRUE
        WHERE a.org_unit_id=:unit
    """), {"unit": unit}).mappings().all()
    by_role = {row["reviewer_role"]: {"role": row["reviewer_role"],
               "user_id": int(row["reviewer_user_id"]), "name": row["full_name"]}
               for row in rows}
    missing = [ROLE_NAMES[role] for role in ROLES if role not in by_role]
    if missing:
        raise HTTPException(409, "Не назначены проверяющие: " + ", ".join(missing) + ".")
    if len(rows) != 3 or len({sender, *(by_role[role]["user_id"] for role in ROLES)}) != 4:
        raise HTTPException(409, "Табельщик и три проверяющих должны быть разными пользователями.")
    return [by_role[role] for role in ROLES]
