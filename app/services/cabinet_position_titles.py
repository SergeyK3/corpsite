"""Confirmed position titles for Kazakh schedule and timesheet exports."""
from __future__ import annotations

from sqlalchemy import text

from app.db.engine import engine


def confirmed_kazakh_titles(position_ids: set[int]) -> dict[int, str]:
    if not position_ids:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT position_id, name_kk
            FROM public.position_directory
            WHERE position_id = ANY(:ids)
              AND translation_status = 'confirmed'
              AND NULLIF(BTRIM(name_kk), '') IS NOT NULL
        """), {"ids": sorted(position_ids)}).mappings().all()
    return {int(row["position_id"]): str(row["name_kk"]) for row in rows}
