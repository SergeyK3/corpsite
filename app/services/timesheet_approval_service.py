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

from app.services.timesheet_review_route import resolve_review_route as _route
from app.services.security_audit_service import write_security_event
from app.security.admin_permissions import ECONOMIST_WORKSPACE, has_admin_permission
from app.security.directory_scope import is_system_admin
from app.directory.rbac import require_personnel_admin_or_403
from app.services.timesheet_review_export import build_review_snapshot_xlsx


def _authorized(conn, uid: int, role: str, curator: int) -> bool:
    if role == "head":
        return uid == curator
    if role == "economist" and not has_admin_permission(uid, ECONOMIST_WORKSPACE):
        return False
    return conn.execute(text("""
        SELECT 1 FROM public.timesheet_active_reviewers
        WHERE reviewer_role=:role AND reviewer_user_id=:uid LIMIT 1
    """), {"role": role, "uid": uid}).first() is not None


def _can_read_review(conn, user: dict[str, Any], role: str, curator: int) -> bool:
    if role == "economist" and is_system_admin(user):
        return True
    return _authorized(conn, int(user["user_id"]), role, curator)


def _audit(conn, uid: int, task_id: int, action: str, **details: Any) -> None:
    audit_id = write_security_event(
        event_type="ACCESS_CHANGED", actor_user_id=uid, target_user_id=uid,
        metadata={"action": action, "task_id": task_id, **details}, conn=conn)
    if audit_id is None:
        raise RuntimeError("Timesheet review audit is unavailable")


def _totals(cells: list[dict[str, Any]]) -> dict[str, float | int]:
    return {"days": sum(1 for cell in cells if (cell["hours"] or 0) > 0),
            "hours": round(sum(cell["hours"] or 0 for cell in cells), 2),
            "night_hours": round(sum(cell["night_hours"] or 0 for cell in cells), 2)}


def _versions(conn, grid_id: int | None) -> list[dict[str, Any]]:
    if grid_id is None:
        return []
    rows = conn.execute(text("""
        SELECT v.version_id,v.version_number,v.grid_revision,v.calendar_year,v.status,
               v.sent_at,v.sent_by,COALESCE(u.full_name, 'Не указан') AS sender_name
        FROM public.timesheet_versions v LEFT JOIN public.users u ON u.user_id=v.sent_by
        WHERE v.grid_id=:grid ORDER BY v.version_number DESC
    """), {"grid": grid_id}).mappings().all()
    return [{**dict(row), "sent_at": row["sent_at"].isoformat()} for row in rows]


def _reviews(conn, version_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT t.task_id,t.reviewer_role,t.reviewer_user_id,u.full_name AS reviewer_name,
               t.status,t.opened_at,t.decided_at,t.reason,t.claimed_by_user_id,
               t.decided_by_user_id,du.full_name AS decided_by_name
        FROM public.timesheet_review_tasks t JOIN public.users u ON u.user_id=t.reviewer_user_id
        LEFT JOIN public.users du ON du.user_id=t.decided_by_user_id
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
        if versions and versions[0]["status"] in ("head_review", "hr_review", "economist_review", "parallel_review", "agreed"):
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
        if versions and versions[0]["status"] in ("head_review", "hr_review", "economist_review", "parallel_review", "agreed"):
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


def my_review_tasks(user: dict[str, Any], *, scope: str = "all", journal: bool = False,
                    role: str | None = None, month: str | None = None,
                    group_id: int | None = None, unit_id: int | None = None,
                    status: str | None = None) -> list[dict[str, Any]]:
    uid = user.get("user_id")
    if not uid:
        raise HTTPException(403, "Требуется вход в систему.")
    if (scope not in ("all", "mine") or role not in (None, "head", "hr", "economist")
            or status not in (None, "pending", "approved", "returned", "closed")
            or (month is not None and (len(month) != 7 or month[4] != "-"
                or not month[:4].isdigit() or month[5:] not in {f"{n:02d}" for n in range(1, 13)}))):
        raise HTTPException(422, "Invalid queue filter")
    sysadmin_read = is_system_admin(user)
    economist_access = has_admin_permission(int(uid), ECONOMIST_WORKSPACE) or sysadmin_read
    if role == "economist" and not economist_access:
        raise HTTPException(403, "Economist workspace access is required")
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT t.task_id,t.reviewer_role,t.status,t.version_id,v.version_number,
                   v.sent_at,t.opened_at,g.month_start,o.name AS unit_name,o.unit_id,o.group_id,
                   og.name AS group_name,
                   v.status AS version_status,t.reviewer_user_id,
                   curator.full_name AS curator_name,t.claimed_by_user_id,
                   claimant.full_name AS claimed_by_name,t.decided_by_user_id,
                   decider.full_name AS decided_by_name
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            JOIN public.cabinet_month_grids g ON g.grid_id=v.grid_id
            JOIN public.org_units o ON o.unit_id=g.org_unit_id
            LEFT JOIN public.org_unit_groups og ON og.group_id=o.group_id
            JOIN public.users curator ON curator.user_id=t.reviewer_user_id
            LEFT JOIN public.users claimant ON claimant.user_id=t.claimed_by_user_id
            LEFT JOIN public.users decider ON decider.user_id=t.decided_by_user_id
            WHERE t.opened_at IS NOT NULL
              AND (:journal OR t.status='pending')
              AND (:status IS NULL OR t.status=:status)
              AND (:role IS NULL OR t.reviewer_role=:role)
              AND (t.reviewer_role<>'economist' OR :economist_access)
              AND (:month IS NULL OR g.month_start=CAST(:month || '-01' AS date))
              AND (:group_id IS NULL OR o.group_id=:group_id)
              AND (:unit_id IS NULL OR o.unit_id=:unit_id)
              AND (t.reviewer_user_id=:uid OR
                   (:sysadmin_read AND t.reviewer_role='economist') OR
                   (t.reviewer_role IN ('hr','economist') AND EXISTS (
                    SELECT 1 FROM public.timesheet_active_reviewers ar
                    WHERE ar.reviewer_user_id=:uid AND ar.reviewer_role=t.reviewer_role)))
              AND (:scope='all' OR t.reviewer_user_id=:uid)
            ORDER BY v.sent_at DESC LIMIT 100
        """), {"uid": int(uid), "scope": scope, "journal": journal,
               "role": role, "status": status, "month": month,
               "group_id": group_id, "unit_id": unit_id,
               "economist_access": economist_access, "sysadmin_read": sysadmin_read}).mappings().all()
    return [{**dict(row), "month": row["month_start"].strftime("%Y-%m"),
             "month_start": row["month_start"].isoformat(),
             "sent_at": row["sent_at"].isoformat(),
             "opened_at": row["opened_at"].isoformat()} for row in rows]


def review_roles(user: dict[str, Any]) -> list[str]:
    with engine.connect() as conn:
        roles = list(conn.execute(text("""
            SELECT DISTINCT reviewer_role FROM public.timesheet_active_reviewers
            WHERE reviewer_user_id=:uid AND reviewer_role IN ('hr','economist')
            ORDER BY reviewer_role
        """), {"uid": int(user["user_id"])}).scalars())
    return [role for role in roles if role != "economist" or
            has_admin_permission(int(user["user_id"]), ECONOMIST_WORKSPACE)]


def export_review_snapshot_xlsx(user: dict[str, Any], task_id: int) -> tuple[bytes, str]:
    """Export the immutable sent version visible in the review card."""
    return build_review_snapshot_xlsx(review_card(user, task_id))


def claim_review(user: dict[str, Any], task_id: int, *, release: bool = False) -> dict[str, Any]:
    uid = int(user["user_id"])
    with engine.begin() as conn:
        task = conn.execute(text("""
            SELECT t.task_id,t.reviewer_role,t.reviewer_user_id,t.status,
                   t.opened_at,t.claimed_by_user_id,v.status AS version_status
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            WHERE t.task_id=:task FOR UPDATE OF v,t
        """), {"task": task_id}).mappings().first()
        if not task or not _authorized(conn, uid, task["reviewer_role"],
                                       int(task["reviewer_user_id"])):
            raise HTTPException(404, "Review task not found")
        expected = {"head": "head_review", "hr": "hr_review",
                    "economist": "economist_review"}[task["reviewer_role"]]
        if task["status"] != "pending" or not task["opened_at"] or task["version_status"] != expected:
            raise HTTPException(409, "Review task is no longer active")
        owner = task["claimed_by_user_id"]
        if release:
            if owner != uid:
                raise HTTPException(409, "Review task is held by another reviewer")
        elif owner is not None and owner != uid:
            raise HTTPException(409, "Review task is held by another reviewer")
        conn.execute(text("""
            UPDATE public.timesheet_review_tasks
            SET claimed_by_user_id=:owner,claimed_at=CASE WHEN :owner IS NULL THEN NULL ELSE now() END
            WHERE task_id=:task
        """), {"owner": None if release else uid, "task": task_id})
        _audit(conn, uid, task_id, "timesheet_review_released" if release else "timesheet_review_claimed")
    return {"task_id": task_id, "claimed_by_user_id": None if release else uid}


def _card_snapshot(snapshot: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    """Read legacy cabinet snapshots in the same shape as native review snapshots."""
    if "grid" not in snapshot:
        result = dict(snapshot)
    else:
        grid = snapshot["grid"]
        cells = grid.get("cells") or []
        result = {"month": snapshot.get("month") or grid.get("month"),
                  "unit_name": grid.get("unit_name") or "",
                  "calendar_year": grid.get("calendar_year"),
                  "employees": grid.get("employees") or [], "cells": cells,
                  "totals": _totals(cells),
                  "personnel_summary": snapshot.get("personnel_summary") or {"employees": []}}
    try:
        require_personnel_admin_or_403(user)
        can_open_orders = True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        can_open_orders = False
    if not can_open_orders:
        summary = dict(result.get("personnel_summary") or {})
        summary["employees"] = [
            {**employee, "actions": [{**action, "order_url": None}
                                      for action in employee.get("actions") or []]}
            for employee in summary.get("employees") or []
        ]
        result["personnel_summary"] = summary
    return result


def review_card(user: dict[str, Any], task_id: int) -> dict[str, Any]:
    uid = user.get("user_id")
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT t.task_id,t.reviewer_user_id,t.reviewer_role,t.status AS task_status,
                   t.claimed_by_user_id,claimant.full_name AS claimed_by_name,
                   v.version_id,v.grid_id,v.version_number,v.status AS version_status,v.snapshot,
                   v.sent_at,v.sent_by,COALESCE(u.full_name, 'Не указан') AS sender_name
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            LEFT JOIN public.users u ON u.user_id=v.sent_by
            LEFT JOIN public.users claimant ON claimant.user_id=t.claimed_by_user_id
            WHERE t.task_id=:task
        """), {"task": task_id}).mappings().first()
        if not row or not _can_read_review(conn, user, row["reviewer_role"],
                                            int(row["reviewer_user_id"])):
            raise HTTPException(404, "Задача проверки не найдена.")
        can_review = _authorized(conn, int(uid), row["reviewer_role"],
                                 int(row["reviewer_user_id"]))
        history = _versions(conn, int(row["grid_id"]))
        for version in history:
            version["reviews"] = _reviews(conn, int(version["version_id"]))
        return {**dict(row), "can_review": can_review,
                "snapshot": _card_snapshot(row["snapshot"], user),
                "sent_at": row["sent_at"].isoformat(),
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
            SELECT t.task_id,t.version_id,t.reviewer_role,t.reviewer_user_id,
                   t.claimed_by_user_id,t.status,t.opened_at,v.status AS version_status
            FROM public.timesheet_review_tasks t
            JOIN public.timesheet_versions v ON v.version_id=t.version_id
            WHERE t.task_id=:task FOR UPDATE OF v,t
        """), {"task": task_id}).mappings().first()
        if not task or not _authorized(conn, int(uid), task["reviewer_role"],
                                       int(task["reviewer_user_id"])):
            raise HTTPException(404, "Задача проверки не найдена.")
        expected = {"head": "head_review", "hr": "hr_review",
                    "economist": "economist_review"}[task["reviewer_role"]]
        if task["status"] != "pending" or task["opened_at"] is None or task["version_status"] != expected:
            raise HTTPException(409, "Задача закрыта или относится к устаревшей версии табеля.")
        if task["claimed_by_user_id"] != uid:
            raise HTTPException(409, "Claim the review task before deciding")
        conn.execute(text("""
            UPDATE public.timesheet_review_tasks
            SET status=:status, decided_at=now(), reason=:reason,
                decided_by_user_id=:uid WHERE task_id=:task
        """), {"status": "approved" if decision == "approve" else "returned",
               "reason": reason or None, "task": task_id, "uid": uid})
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
                WHERE version_id=:version AND reviewer_role='hr' AND status='closed'
            """), {"version": version_id})
            status = "hr_review"
        elif task["reviewer_role"] == "hr":
            conn.execute(text("""
                UPDATE public.timesheet_review_tasks SET status='pending',opened_at=now()
                WHERE version_id=:version AND reviewer_role='economist' AND status='closed'
            """), {"version": version_id})
            status = "economist_review"
        else:
            pending = conn.execute(text("""
                SELECT count(*) FROM public.timesheet_review_tasks
                WHERE version_id=:version AND status<>'approved'
            """), {"version": version_id}).scalar_one()
            status = "agreed" if pending == 0 else "economist_review"
        conn.execute(text("UPDATE public.timesheet_versions SET status=:status WHERE version_id=:version"),
                     {"status": status, "version": version_id})
        _audit(conn, int(uid), task_id, "timesheet_review_decided",
               decision=decision, reason=reason or None, version_id=version_id,
               reviewer_role=task["reviewer_role"])
    return {"version_id": version_id, "status": status}
