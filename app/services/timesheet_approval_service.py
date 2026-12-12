"""Approval of immutable monthly timesheet versions on the TEST cabinet."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.services.cabinet_month_grid_service import _binding, _cells, _ensure_grid, _grid_row, _month, _roster
from app.services.cabinet_personnel_summary_service import build_cabinet_personnel_summary

ROLES = ("head", "hr", "economist")
ROLE_NAMES = {"head": "Руководитель отделения", "hr": "Кадровик", "economist": "Экономист"}


def _assignments(conn, unit: int) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT a.reviewer_role, a.reviewer_user_id, u.full_name
        FROM public.timesheet_review_assignments a
        JOIN public.users u ON u.user_id=a.reviewer_user_id AND u.is_active IS TRUE
        WHERE a.org_unit_id=:unit
    """), {"unit": unit}).mappings().all()
    return [{"role": row["reviewer_role"], "user_id": int(row["reviewer_user_id"]),
             "name": row["full_name"]} for row in rows]


def _route(conn, unit: int, sender: int) -> list[dict[str, Any]]:
    route = _assignments(conn, unit)
    by_role = {item["role"]: item for item in route}
    missing = [ROLE_NAMES[role] for role in ROLES if role not in by_role]
    if missing:
        raise HTTPException(409, "Не назначены проверяющие: " + ", ".join(missing) + ".")
    if len({sender, *(by_role[role]["user_id"] for role in ROLES)}) != 4:
        raise HTTPException(409, "Табельщик и три проверяющих должны быть разными пользователями.")
    return [by_role[role] for role in ROLES]


def _totals(cells: list[dict[str, Any]]) -> dict[str, float | int]:
    return {"days": sum(1 for cell in cells if (cell["hours"] or 0) > 0),
            "hours": round(sum(cell["hours"] or 0 for cell in cells), 2),
            "night_hours": round(sum(cell["night_hours"] or 0 for cell in cells), 2)}


def _versions(conn, grid_id: int | None) -> list[dict[str, Any]]:
    if grid_id is None:
        return []
    rows = conn.execute(text("""
        SELECT v.version_id,v.version_number,v.grid_revision,v.calendar_year,v.status,
               v.sent_at,v.sent_by,u.full_name AS sender_name
        FROM public.timesheet_versions v JOIN public.users u ON u.user_id=v.sent_by
        WHERE v.grid_id=:grid ORDER BY v.version_number DESC
    """), {"grid": grid_id}).mappings().all()
    return [{**dict(row), "sent_at": row["sent_at"].isoformat()} for row in rows]


def _reviews(conn, version_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT t.task_id,t.reviewer_role,t.reviewer_user_id,u.full_name AS reviewer_name,
               t.status,t.opened_at,t.decided_at,t.reason
        FROM public.timesheet_review_tasks t JOIN public.users u ON u.user_id=t.reviewer_user_id
        WHERE t.version_id=:version ORDER BY CASE t.reviewer_role
          WHEN 'head' THEN 1 WHEN 'hr' THEN 2 ELSE 3 END
    """), {"version": version_id}).mappings().all()
    return [{**dict(row), "opened_at": row["opened_at"].isoformat() if row["opened_at"] else None,
             "decided_at": row["decided_at"].isoformat() if row["decided_at"] else None}
            for row in rows]


def preview_submission(user: dict[str, Any], month: str) -> dict[str, Any]:
    first, last = _month(month)
    with engine.connect() as conn:
        unit, name, sender = _binding(conn, user)
        route = _route(conn, unit, sender)
        grid = _grid_row(conn, unit, first, "timesheet")
        versions = _versions(conn, int(grid["grid_id"]) if grid else None)
        cells = list(_cells(conn, int(grid["grid_id"]) if grid else None).values())
        if not cells:
            raise HTTPException(409, "Табель за выбранный месяц ещё не заполнен.")
        if not grid or grid["calendar_year"] != first.year:
            raise HTTPException(409, "К табелю не привязан производственный календарь выбранного года.")
        if versions and versions[0]["status"] in ("head_review", "parallel_review", "agreed"):
            raise HTTPException(409, "Текущая версия уже отправлена или согласована.")
        if versions and int(grid["revision"]) <= versions[0]["grid_revision"]:
            raise HTTPException(409, "После возврата сохраните исправление в табеле перед новой отправкой.")
        return {"month": month, "unit_id": unit, "unit_name": name,
                "version_number": versions[0]["version_number"] + 1 if versions else 1,
                "grid_revision": int(grid["revision"]), "calendar_year": int(grid["calendar_year"]),
                "totals": _totals(cells), "route": route}


def submit_timesheet(user: dict[str, Any], month: str, expected_revision: int) -> dict[str, Any]:
    # The personnel summary is read before locking the grid; submission repeats
    # all authorization and revision checks inside its own transaction.
    first, last = _month(month)
    personnel_summary = build_cabinet_personnel_summary(user, first)
    with engine.begin() as conn:
        unit, name, sender = _binding(conn, user)
        route = _route(conn, unit, sender)
        grid = _grid_row(conn, unit, first, "timesheet", lock=True)
        if not grid or int(grid["revision"]) != expected_revision:
            raise HTTPException(409, "Табель изменился. Обновите предпросмотр отправки.")
        if grid["calendar_year"] != first.year:
            raise HTTPException(409, "К табелю не привязан производственный календарь выбранного года.")
        versions = _versions(conn, int(grid["grid_id"]))
        if versions and versions[0]["status"] in ("head_review", "parallel_review", "agreed"):
            raise HTTPException(409, "Текущая версия уже отправлена или согласована.")
        if versions and expected_revision <= versions[0]["grid_revision"]:
            raise HTTPException(409, "После возврата сохраните исправление в табеле.")
        cells = list(_cells(conn, int(grid["grid_id"])).values())
        if not cells:
            raise HTTPException(409, "Табель за выбранный месяц ещё не заполнен.")
        calendar = conn.execute(text("SELECT holidays FROM public.production_calendars WHERE year=:year"),
                                {"year": first.year}).scalar_one_or_none()
        if calendar is None:
            raise HTTPException(409, "Производственный календарь выбранного года не найден.")
        version_number = versions[0]["version_number"] + 1 if versions else 1
        snapshot = {"month": month, "unit_id": unit, "unit_name": name,
                    "calendar_year": first.year, "holidays": calendar,
                    "employees": _roster(conn, unit, first, last), "cells": cells,
                    "totals": _totals(cells), "personnel_summary": personnel_summary}
        version_id = conn.execute(text("""
            INSERT INTO public.timesheet_versions
              (grid_id,version_number,grid_revision,calendar_year,snapshot,sent_by)
            VALUES (:grid,:number,:revision,:year,CAST(:snapshot AS jsonb),:sender)
            RETURNING version_id
        """), {"grid": int(grid["grid_id"]), "number": version_number,
               "revision": expected_revision, "year": first.year,
               "snapshot": json.dumps(snapshot, ensure_ascii=False, default=str),
               "sender": sender}).scalar_one()
        for reviewer in route:
            conn.execute(text("""
                INSERT INTO public.timesheet_review_tasks
                  (version_id,reviewer_role,reviewer_user_id,status,opened_at)
                VALUES (:version,:role,:reviewer,:status,
                        CASE WHEN :role='head' THEN now() ELSE NULL END)
            """), {"version": version_id, "role": reviewer["role"],
                   "reviewer": reviewer["user_id"],
                   "status": "pending" if reviewer["role"] == "head" else "closed"})
    return {"version_id": version_id, "version_number": version_number, "status": "head_review"}


def timesheet_state(user: dict[str, Any], month: str) -> dict[str, Any]:
    first, _ = _month(month)
    with engine.connect() as conn:
        unit, name, _ = _binding(conn, user)
        grid = _grid_row(conn, unit, first, "timesheet")
        versions = _versions(conn, int(grid["grid_id"]) if grid else None)
        for version in versions:
            version["reviews"] = _reviews(conn, int(version["version_id"]))
        return {"month": month, "unit_name": name, "versions": versions,
                "status": versions[0]["status"] if versions else "draft"}


def my_review_tasks(user: dict[str, Any]) -> list[dict[str, Any]]:
    uid = user.get("user_id")
    if not uid:
        raise HTTPException(403, "Требуется вход в систему.")
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT t.task_id,t.reviewer_role,t.status,t.version_id,v.version_number,
                   v.sent_at,g.month_start,o.name AS unit_name,v.status AS version_status
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            JOIN public.cabinet_month_grids g ON g.grid_id=v.grid_id
            JOIN public.org_units o ON o.unit_id=g.org_unit_id
            WHERE t.reviewer_user_id=:uid AND t.opened_at IS NOT NULL
              AND t.status='pending'
            ORDER BY v.sent_at DESC LIMIT 100
        """), {"uid": int(uid)}).mappings().all()
    return [{**dict(row), "month": row["month_start"].strftime("%Y-%m"),
             "month_start": row["month_start"].isoformat(),
             "sent_at": row["sent_at"].isoformat()} for row in rows]


def review_card(user: dict[str, Any], task_id: int) -> dict[str, Any]:
    uid = user.get("user_id")
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT t.task_id,t.reviewer_user_id,t.reviewer_role,t.status AS task_status,
                   v.version_id,v.grid_id,v.version_number,v.status AS version_status,v.snapshot,
                   v.sent_at,v.sent_by,u.full_name AS sender_name
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            JOIN public.users u ON u.user_id=v.sent_by
            WHERE t.task_id=:task AND t.reviewer_user_id=:uid
        """), {"task": task_id, "uid": uid}).mappings().first()
        if not row:
            raise HTTPException(404, "Задача проверки не найдена.")
        history = _versions(conn, int(row["grid_id"]))
        for version in history:
            version["reviews"] = _reviews(conn, int(version["version_id"]))
        return {**dict(row), "sent_at": row["sent_at"].isoformat(),
                "reviews": _reviews(conn, int(row["version_id"])), "history": history}


def decide_review(user: dict[str, Any], task_id: int, decision: str, reason: str | None) -> dict[str, Any]:
    if decision not in ("approve", "return"):
        raise HTTPException(422, "Некорректное решение.")
    reason = (reason or "").strip()
    if decision == "return" and len(reason) < 5:
        raise HTTPException(422, "Укажите причину возврата (не менее 5 символов).")
    uid = user.get("user_id")
    with engine.begin() as conn:
        task = conn.execute(text("""
            SELECT t.task_id,t.version_id,t.reviewer_role,t.status,t.opened_at,v.status AS version_status
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            WHERE t.task_id=:task AND t.reviewer_user_id=:uid FOR UPDATE OF v,t
        """), {"task": task_id, "uid": uid}).mappings().first()
        if not task:
            raise HTTPException(404, "Задача проверки не найдена.")
        expected = "head_review" if task["reviewer_role"] == "head" else "parallel_review"
        if task["status"] != "pending" or task["opened_at"] is None or task["version_status"] != expected:
            raise HTTPException(409, "Задача закрыта или относится к устаревшей версии табеля.")
        conn.execute(text("""
            UPDATE public.timesheet_review_tasks
            SET status=:status, decided_at=now(), reason=:reason WHERE task_id=:task
        """), {"status": "approved" if decision == "approve" else "returned",
               "reason": reason or None, "task": task_id})
        version_id = int(task["version_id"])
        if decision == "return":
            conn.execute(text("""
                UPDATE public.timesheet_review_tasks SET status='closed'
                WHERE version_id=:version AND task_id<>:task AND status='pending'
            """), {"version": version_id, "task": task_id})
            status = "returned"
        elif task["reviewer_role"] == "head":
            conn.execute(text("""
                UPDATE public.timesheet_review_tasks SET status='pending',opened_at=now()
                WHERE version_id=:version AND reviewer_role IN ('hr','economist') AND status='closed'
            """), {"version": version_id})
            status = "parallel_review"
        else:
            pending = conn.execute(text("""
                SELECT count(*) FROM public.timesheet_review_tasks
                WHERE version_id=:version AND status<>'approved'
            """), {"version": version_id}).scalar_one()
            status = "agreed" if pending == 0 else "parallel_review"
        conn.execute(text("UPDATE public.timesheet_versions SET status=:status WHERE version_id=:version"),
                     {"status": status, "version": version_id})
    return {"version_id": version_id, "status": status}
