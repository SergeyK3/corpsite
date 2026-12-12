"""Administration API for annual production calendars."""

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.security.admin_guard import require_sysadmin_api
from app.security.directory_scope import is_system_admin
from app.services.production_calendar_service import calendar_years, find_kurban_ait, holiday_rows

router = APIRouter(prefix="/production-calendars", tags=["admin-production-calendar"])


def require_calendar_admin(admin: dict = Depends(require_sysadmin_api)) -> None:
    if not is_system_admin(admin):
        raise HTTPException(403, "Требуются права системного администратора.")


def current_date() -> date:
    return datetime.now(ZoneInfo("Asia/Qyzylorda")).date()


@router.get("", dependencies=[Depends(require_calendar_admin)])
def list_production_calendars() -> dict:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT year, holidays, kurban_ait_source
            FROM public.production_calendars ORDER BY year
        """)).mappings().all()
    return {"current_year": current_date().year, "calendars": [dict(row) for row in rows]}


@router.post("", dependencies=[Depends(require_calendar_admin)])
def create_production_calendars() -> dict:
    results = []
    for year in calendar_years(current_date()):
        with engine.connect() as conn:
            exists = conn.execute(text("""
                SELECT year FROM public.production_calendars WHERE year = :year
            """), {"year": year}).scalar_one_or_none()
        if exists is not None:
            results.append({"year": year, "status": "exists"})
            continue

        source = find_kurban_ait(year)
        if source is None:
            results.append({"year": year, "status": "date_unavailable"})
            continue

        kurban_ait, source_url = source
        with engine.begin() as conn:
            inserted = conn.execute(text("""
                INSERT INTO public.production_calendars (year, holidays, kurban_ait_source)
                VALUES (:year, CAST(:holidays AS jsonb), :source)
                ON CONFLICT (year) DO NOTHING RETURNING year
            """), {
                "year": year,
                "holidays": json.dumps(holiday_rows(year, kurban_ait), ensure_ascii=False),
                "source": source_url,
            }).scalar_one_or_none()
        results.append({"year": year, "status": "created" if inserted is not None else "exists"})
    return {"results": results}
