"""Last opened schedule/timesheet month, scoped to the signed-in user's unit."""
from __future__ import annotations

from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _binding, _month


def get_document_month(user: dict[str, Any]) -> dict[str, Any]:
    with engine.connect() as conn:
        unit_id, _, user_id = _binding(conn, user)
        month = conn.execute(text("""
            SELECT to_char(month_start, 'YYYY-MM')
            FROM public.cabinet_document_month_preferences
            WHERE user_id=:user_id AND org_unit_id=:unit_id
        """), {"user_id": user_id, "unit_id": unit_id}).scalar_one_or_none()
    return {"unit_id": unit_id, "month": month}


def set_document_month(user: dict[str, Any], month: str) -> dict[str, Any]:
    first, _ = _month(month)
    with engine.begin() as conn:
        unit_id, _, user_id = _binding(conn, user)
        conn.execute(text("""
            INSERT INTO public.cabinet_document_month_preferences
                (user_id, org_unit_id, month_start, updated_at)
            VALUES (:user_id, :unit_id, :month_start, now())
            ON CONFLICT (user_id, org_unit_id) DO UPDATE
            SET month_start=EXCLUDED.month_start, updated_at=now()
        """), {"user_id": user_id, "unit_id": unit_id, "month_start": first})
    return {"unit_id": unit_id, "month": month}
