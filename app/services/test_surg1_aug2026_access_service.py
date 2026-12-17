"""Shared TEST Surgery 1 authorization for the accepted August schedule tools."""
from __future__ import annotations
from typing import Any
from fastapi import HTTPException
from sqlalchemy import text
from app.db.engine import engine
DATABASE = "corpsite_hire_accept_20261120_test"
UNIT_ID = 30

def _authorize(conn, user: dict[str, Any]) -> None:
    if conn.execute(text("SELECT current_database()"), {}).scalar_one() != DATABASE:
        raise HTTPException(404, "Тестовый эталон недоступен на этом сервере.")
    if int(user.get("role_id") or 0) == 2 and user.get("is_active"):
        return
    user_id = int(user.get("user_id") or 0)
    if not user_id or int(user.get("unit_id") or 0) != UNIT_ID:
        raise HTTPException(403, "Нет доступа к табелю «Хирургии 1».")
    authorized = conn.execute(text("""
        SELECT EXISTS (
          SELECT 1 FROM public.users u
          JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
          JOIN public.person_assignments pa ON pa.person_id=e.person_id
            AND pa.org_unit_id=u.unit_id AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
            AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
            AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
          JOIN public.position_directory pd ON pd.position_id=pa.position_id
            AND pd.job_code='SENIOR_NURSE'
          WHERE u.user_id=:uid AND u.unit_id=:unit_id AND u.is_active IS TRUE
        )
    """), {"uid": user_id, "unit_id": UNIT_ID}).scalar_one()
    if not authorized:
        raise HTTPException(403, "Нет доступа к табелю «Хирургии 1».")


def is_available(user: dict[str, Any]) -> bool:
    try:
        with engine.connect() as conn:
            _authorize(conn, user)
        return True
    except HTTPException:
        return False
