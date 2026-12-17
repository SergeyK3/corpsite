"""System administration of dated HR/economist timesheet review authority on TEST."""
from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.services.security_audit_service import write_security_event
from app.services.test_account_lifecycle_service import require_test_database

REVIEWER_ROLES = {"hr", "economist"}


class ReviewAssignmentConflict(ValueError):
    pass


def _unit(conn, unit_id: int, *, lock: bool = False) -> dict[str, Any]:
    sql = "SELECT unit_id,name,group_id,is_active FROM public.org_units WHERE unit_id=:unit"
    if lock:
        sql += " FOR UPDATE"
    row = conn.execute(text(sql), {"unit": unit_id}).mappings().first()
    if row is None:
        raise LookupError("Подразделение не найдено.")
    if not row["is_active"]:
        raise ReviewAssignmentConflict("Подразделение неактивно.")
    return dict(row)


def _term_rows(conn, unit_id: int, role: str, *, lock: bool = False) -> list[dict[str, Any]]:
    sql = """SELECT a.assignment_id,a.org_unit_id,a.reviewer_role,a.reviewer_user_id,
        a.date_from,a.date_to,a.assigned_at,a.assigned_by_user_id,a.assigned_by_name,
        a.ended_at,a.ended_by_user_id,a.ended_by_name,a.superseded_at,
        u.login,u.full_name,u.is_active AS user_active
        FROM public.timesheet_review_assignment_terms a
        LEFT JOIN public.users u ON u.user_id=a.reviewer_user_id
        WHERE a.org_unit_id=:unit AND a.reviewer_role=:role
        ORDER BY a.date_from NULLS FIRST,a.assignment_id"""
    if lock:
        sql += " FOR UPDATE OF a"
    return [dict(row) for row in conn.execute(text(sql), {"unit": unit_id, "role": role}).mappings()]


def _active_term(terms: list[dict[str, Any]], day: date) -> dict[str, Any] | None:
    active = [row for row in terms if row["superseded_at"] is None
              and (row["date_from"] is None or row["date_from"] <= day)
              and (row["date_to"] is None or row["date_to"] >= day)]
    if len(active) > 1:
        raise ReviewAssignmentConflict("Найдены пересекающиеся назначения. Требуется проверка истории.")
    return active[0] if active else None


def _pending(conn, unit_id: int, role: str, user_id: int | None,
             *, lock: bool = False) -> list[dict[str, Any]]:
    if user_id is None:
        return []
    sql = """SELECT t.task_id,t.version_id,t.status,t.opened_at,
        v.version_number,v.status AS version_status,g.month_start
        FROM public.timesheet_review_tasks t
        JOIN public.timesheet_versions v ON v.version_id=t.version_id
        JOIN public.cabinet_month_grids g ON g.grid_id=v.grid_id
        WHERE g.org_unit_id=:unit AND t.reviewer_role=:role
          AND t.reviewer_user_id=:user AND t.status IN ('pending','closed')
          AND v.status IN ('head_review','parallel_review')
        ORDER BY t.task_id"""
    if lock:
        sql += " FOR UPDATE OF v,t"
    return [dict(row) for row in conn.execute(text(sql),
        {"unit": unit_id, "role": role, "user": user_id}).mappings()]


def _candidate(conn, user_id: int) -> dict[str, Any]:
    row = conn.execute(text("""SELECT user_id,login,full_name,is_active,locked_at
        FROM public.users WHERE user_id=:user"""), {"user": user_id}).mappings().first()
    if row is None or not row["is_active"] or row["locked_at"] is not None or not row["login"]:
        raise ReviewAssignmentConflict("Выберите существующий активный и разблокированный аккаунт.")
    return dict(row)


def _preview(conn, *, unit_id: int, role: str, operation: str,
             user_id: int | None, date_from: date | None, date_to: date | None,
             lock: bool = False) -> dict[str, Any]:
    if role not in REVIEWER_ROLES:
        raise ValueError("Для табеля через этот раздел назначаются кадровик и экономист.")
    if operation not in {"assign", "end"}:
        raise ValueError("Неизвестное действие.")
    unit = _unit(conn, unit_id, lock=lock)
    terms = _term_rows(conn, unit_id, role, lock=lock)
    today = date.today()
    if operation == "assign":
        if user_id is None or date_from is None:
            raise ValueError("Укажите аккаунт и дату начала полномочий.")
        if date_from < today:
            raise ValueError("Дата начала не может быть раньше текущего дня.")
        if date_to is not None and date_to < date_from:
            raise ValueError("Дата окончания не может предшествовать дате начала.")
        target = _candidate(conn, user_id)
        day = date_from
        # One human cannot perform two review roles for the same unit.
        other_roles = [dict(row) for row in conn.execute(text("""SELECT reviewer_role,reviewer_user_id
            FROM public.timesheet_review_assignment_terms
            WHERE org_unit_id=:unit AND reviewer_role IN ('hr','economist')
              AND reviewer_role<>:role AND reviewer_user_id=:user
              AND (date_from IS NULL OR date_from<=:day)
              AND (date_to IS NULL OR date_to>=:day)"""),
            {"unit": unit_id, "role": role, "user": user_id, "day": day}).mappings()]
        head = conn.execute(text("""SELECT 1 FROM public.org_unit_managers
            WHERE unit_id=:unit AND user_id=:user AND upper(btrim(manager_type))='HEAD'
              AND is_active IS TRUE AND (date_from IS NULL OR date_from<=:day)
              AND (date_to IS NULL OR date_to>=:day) LIMIT 1"""),
            {"unit": unit_id, "user": user_id, "day": day}).first()
        if other_roles or head:
            raise ReviewAssignmentConflict("Для подразделения этот аккаунт уже исполняет другую роль согласования.")
    else:
        if date_to is None:
            raise ValueError("Укажите дату окончания полномочий.")
        if date_to < today:
            raise ValueError("Дата окончания не может быть раньше текущего дня.")
        target = None
        day = date_to
    current = _active_term(terms, day)
    if operation == "end" and current is None:
        raise ReviewAssignmentConflict("На выбранную дату действующее назначение не найдено.")
    if operation == "assign" and current and current["reviewer_user_id"] == user_id:
        raise ReviewAssignmentConflict("Этот аккаунт уже назначен на выбранную дату.")
    if operation == "assign":
        # A future schedule may only be added if it does not overlap another term
        # beyond the one being replaced at the start date.
        for row in terms:
            if current and row["assignment_id"] == current["assignment_id"]:
                continue
            if row["superseded_at"] is not None:
                continue
            row_start = row["date_from"] or date.min
            row_end = row["date_to"] or date.max
            requested_end = date_to or date.max
            if row_start <= requested_end and row_end >= date_from:
                raise ReviewAssignmentConflict("Период пересекается с другим назначением. Сначала измените план.")
    pending = _pending(conn, unit_id, role,
                       int(current["reviewer_user_id"]) if current else None,
                       lock=lock)
    reassign_available = operation == "assign" and date_from == today and bool(current)
    blocked_reason = ("Есть незавершённые задачи. Сначала назначьте замену и переназначьте задачи."
                      if operation == "end" and pending and date_to == today else None)
    payload = {
        "unit_id": unit_id, "role": role, "operation": operation,
        "user_id": user_id, "date_from": str(date_from) if date_from else None,
        "date_to": str(date_to) if date_to else None,
        "current_assignment_id": current["assignment_id"] if current else None,
        "current_user_id": current["reviewer_user_id"] if current else None,
        "current_date_from": str(current["date_from"]) if current and current["date_from"] else None,
        "current_date_to": str(current["date_to"]) if current and current["date_to"] else None,
        "pending_tasks": [{"task_id": row["task_id"], "version_id": row["version_id"],
                           "status": row["status"], "version_status": row["version_status"]}
                          for row in pending],
    }
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return {"unit": unit, "role": role, "operation": operation,
            "target": target, "current": current, "pending_tasks": pending,
            "reassign_available": reassign_available, "blocked_reason": blocked_reason,
            "fingerprint": fingerprint,
            "date_from": date_from, "date_to": date_to}


def preview_change(**kwargs: Any) -> dict[str, Any]:
    require_test_database()
    with engine.connect() as conn:
        return _preview(conn, **kwargs)


def apply_change(*, unit_id: int, role: str, operation: str,
                 user_id: int | None, date_from: date | None, date_to: date | None,
                 fingerprint: str, reassign_pending: bool,
                 actor_user_id: int) -> dict[str, Any]:
    require_test_database()
    with engine.begin() as conn:
        preview = _preview(conn, unit_id=unit_id, role=role, operation=operation,
                           user_id=user_id, date_from=date_from, date_to=date_to, lock=True)
        if preview["fingerprint"] != fingerprint:
            raise ReviewAssignmentConflict("Маршрут или задачи изменились. Обновите предпросмотр.")
        if preview["blocked_reason"]:
            raise ReviewAssignmentConflict(preview["blocked_reason"])
        if reassign_pending and not preview["reassign_available"]:
            raise ReviewAssignmentConflict("Переназначение задач доступно только при немедленной замене.")
        if preview["pending_tasks"] and preview["reassign_available"] and not reassign_pending:
            raise ReviewAssignmentConflict("Для немедленной замены подтвердите переназначение незавершённых задач.")
        actor = conn.execute(text("SELECT full_name FROM public.users WHERE user_id=:user"),
                             {"user": actor_user_id}).scalar_one()
        current = preview["current"]
        today = date.today()
        if operation == "assign":
            if current is not None:
                cutoff = date_from - timedelta(days=1)
                same_day = current["date_from"] is not None and cutoff < current["date_from"]
                conn.execute(text("""UPDATE public.timesheet_review_assignment_terms
                    SET date_to=:cutoff,ended_at=now(),ended_by_user_id=:actor,
                        ended_by_name=:actor_name,superseded_at=CASE WHEN :same_day THEN now() ELSE NULL END
                    WHERE assignment_id=:assignment"""),
                    {"cutoff": current["date_from"] if same_day else cutoff,
                     "same_day": same_day, "actor": actor_user_id, "actor_name": actor,
                     "assignment": current["assignment_id"]})
            new_id = conn.execute(text("""INSERT INTO public.timesheet_review_assignment_terms
                (org_unit_id,reviewer_role,reviewer_user_id,date_from,date_to,
                 assigned_by_user_id,assigned_by_name)
                VALUES (:unit,:role,:user,:start,:end,:actor,:actor_name)
                RETURNING assignment_id"""),
                {"unit": unit_id, "role": role, "user": user_id, "start": date_from,
                 "end": date_to, "actor": actor_user_id, "actor_name": actor}).scalar_one()
            moved = []
            if reassign_pending:
                for task in preview["pending_tasks"]:
                    conn.execute(text("""UPDATE public.timesheet_review_tasks
                        SET reviewer_user_id=:new WHERE task_id=:task"""),
                        {"new": user_id, "task": task["task_id"]})
                    conn.execute(text("""INSERT INTO public.timesheet_review_task_reassignments
                        (task_id,from_user_id,to_user_id,changed_by_user_id)
                        VALUES (:task,:old,:new,:actor)"""),
                        {"task": task["task_id"], "old": current["reviewer_user_id"],
                         "new": user_id, "actor": actor_user_id})
                    moved.append(int(task["task_id"]))
            action = "timesheet_reviewer_assigned"
            target_user = user_id
        else:
            new_id = None
            conn.execute(text("""UPDATE public.timesheet_review_assignment_terms
                SET date_to=:end,ended_at=now(),ended_by_user_id=:actor,
                    ended_by_name=:actor_name,
                    superseded_at=CASE WHEN :immediate THEN now() ELSE superseded_at END
                WHERE assignment_id=:assignment"""),
                {"end": date_to, "immediate": date_to == today,
                 "actor": actor_user_id, "actor_name": actor,
                 "assignment": current["assignment_id"]})
            moved = []
            action = "timesheet_reviewer_ended"
            target_user = current["reviewer_user_id"]
        metadata = {"action": action, "org_unit_id": unit_id, "reviewer_role": role,
                    "old_assignment_id": current["assignment_id"] if current else None,
                    "old_user_id": current["reviewer_user_id"] if current else None,
                    "new_assignment_id": new_id, "new_user_id": user_id if operation == "assign" else None,
                    "date_from": str(date_from) if date_from else None,
                    "date_to": str(date_to) if date_to else None,
                    "pending_task_ids": [int(t["task_id"]) for t in preview["pending_tasks"]],
                    "reassigned_task_ids": moved}
        audit_id = write_security_event(event_type="ACCESS_CHANGED", actor_user_id=actor_user_id,
            target_user_id=int(target_user), metadata=metadata, conn=conn)
        if audit_id is None:
            raise RuntimeError("Штатный аудит недоступен; изменение отменено.")
        if moved:
            extra_id = write_security_event(event_type="ACCESS_CHANGED",
                actor_user_id=actor_user_id, target_user_id=user_id,
                metadata={**metadata, "action": "timesheet_review_tasks_reassigned"}, conn=conn)
            if extra_id is None:
                raise RuntimeError("Штатный аудит недоступен; изменение отменено.")
    return {"assignment_id": new_id, "reassigned_task_ids": moved,
            "audit_id": audit_id, "unit_id": unit_id, "role": role}


def list_routes(*, group_id: int | None = None, unit_id: int | None = None) -> dict[str, Any]:
    require_test_database()
    with engine.connect() as conn:
        rows = [dict(row) for row in conn.execute(text("""SELECT o.unit_id,o.name,o.group_id,
            g.name AS group_name,r.reviewer_role,r.reviewer_user_id,u.login,u.full_name
            FROM public.org_units o
            LEFT JOIN public.org_unit_groups g ON g.group_id=o.group_id
            LEFT JOIN public.timesheet_active_reviewers r ON r.org_unit_id=o.unit_id
            LEFT JOIN public.users u ON u.user_id=r.reviewer_user_id
            WHERE o.is_active IS TRUE
              AND (:group_id IS NULL OR o.group_id=:group_id)
              AND (:unit_id IS NULL OR o.unit_id=:unit_id)
            ORDER BY o.name,o.unit_id,r.reviewer_role"""),
            {"group_id": group_id, "unit_id": unit_id}).mappings()]
    units: dict[int, dict[str, Any]] = {}
    for row in rows:
        unit = units.setdefault(row["unit_id"], {"unit_id": row["unit_id"],
            "name": row["name"], "group_id": row["group_id"],
            "group_name": row["group_name"], "reviewers": {}})
        if row["reviewer_role"]:
            unit["reviewers"].setdefault(row["reviewer_role"], []).append({
                "user_id": row["reviewer_user_id"], "login": row["login"],
                "full_name": row["full_name"]})
    return {"items": list(units.values())}


def get_route(unit_id: int) -> dict[str, Any]:
    require_test_database()
    with engine.connect() as conn:
        unit = _unit(conn, unit_id)
        current = [dict(row) for row in conn.execute(text("""SELECT r.reviewer_role,r.reviewer_user_id,
            u.login,u.full_name FROM public.timesheet_active_reviewers r
            JOIN public.users u ON u.user_id=r.reviewer_user_id
            WHERE r.org_unit_id=:unit ORDER BY r.reviewer_role"""), {"unit": unit_id}).mappings()]
        history = [dict(row) for row in conn.execute(text("""SELECT a.assignment_id,a.reviewer_role,
            a.reviewer_user_id,u.login,u.full_name,a.date_from,a.date_to,
            a.assigned_at,a.assigned_by_user_id,a.assigned_by_name,
            a.ended_at,a.ended_by_user_id,a.ended_by_name,a.superseded_at
            FROM public.timesheet_review_assignment_terms a
            LEFT JOIN public.users u ON u.user_id=a.reviewer_user_id
            WHERE a.org_unit_id=:unit AND a.reviewer_role IN ('hr','economist')
            ORDER BY a.assigned_at DESC,a.assignment_id DESC"""),
            {"unit": unit_id}).mappings()]
        head_history = [dict(row) for row in conn.execute(text("""SELECT m.manager_id,m.user_id,
            u.login,u.full_name,m.date_from,m.date_to,m.is_active
            FROM public.org_unit_managers m LEFT JOIN public.users u ON u.user_id=m.user_id
            WHERE m.unit_id=:unit AND upper(btrim(m.manager_type))='HEAD'
            ORDER BY m.date_from DESC NULLS LAST,m.manager_id DESC"""),
            {"unit": unit_id}).mappings()]
    return {"unit": unit, "current": current, "history": history,
            "head_history": head_history}


def list_candidates(q: str = "") -> dict[str, Any]:
    require_test_database()
    pattern = "%" + q.strip().casefold() + "%"
    with engine.connect() as conn:
        rows = [dict(row) for row in conn.execute(text("""SELECT user_id,login,full_name
            FROM public.users WHERE is_active IS TRUE AND locked_at IS NULL
              AND login IS NOT NULL AND btrim(login)<>''
              AND (lower(login) LIKE :q OR lower(full_name) LIKE :q)
            ORDER BY full_name,user_id LIMIT 100"""), {"q": pattern}).mappings()]
    return {"items": rows}
