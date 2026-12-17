"""Account-root TEST deletion using the employee kit catalog and delete graph.

An account with a confirmed test employee is handled by the employee kit.
This service handles account-only deletion, preserving an inert identity when
shared history still references the original user ID.
"""
from __future__ import annotations

import json
from collections import defaultdict, deque
from typing import Any

from sqlalchemy import text

from app.services import test_employee_cleanup_service as kit
from app.services.user_linkage_preview_service import is_service_account
from app.services.security_audit_service import write_security_event

CREATED = "SYSADMIN_TEST_ACCOUNT_CREATED"


ACTOR_COLUMNS = frozenset({
    "actor_id", "actor_user_id", "author_user_id", "confirmer_user_id",
    "record_creator_user_id", "imported_by", "selected_by", "voided_by",
})
ACTOR_PREFIXES = (
    "created_by", "updated_by", "published_by", "reviewed_by", "decided_by",
    "confirmed_by", "uploaded_by", "recorded_by", "granted_by",
    "revoked_by", "enrolled_by", "registered_by", "issued_by", "returned_by",
    "applied_by", "removed_by", "reconciled_by", "deleted_by", "promoted_by",
    "assigned_by", "marked_by", "linked_by", "completed_by", "submitted_by",
    "signed_by", "verified_by", "issuer_verified_by",
    "ready_for_signature_by", "started_by",
)
TERMINAL_REVIEW_STATES = frozenset({"approved", "returned", "closed", "rejected", "cancelled"})


def _historical_author_edge(parent: str, child: str, column: str,
                            state: dict[str, Any]) -> bool:
    if parent != "users":
        return False
    if (parent, child, column) in kit.RETAINED_HISTORY:
        return True
    if child == "timesheet_review_tasks" and column == "reviewer_user_id":
        return (str(state.get("status") or "").lower() in TERMINAL_REVIEW_STATES
                and state.get("decided_at") is not None)
    if child == "org_unit_managers" and column == "user_id":
        return not bool(state.get("is_active"))
    if child in {"tasks", "timesheet_review_assignments"}:
        return False
    if column in ACTOR_COLUMNS or any(column.startswith(prefix) for prefix in ACTOR_PREFIXES):
        return True
    # A history table can also contain a live assignee or recipient.  Treat
    # only the actor column as immutable; unknown roles remain blockers.
    return False


def _owned_account_draft(state: dict[str, Any], user: dict[str, Any],
                         employee: dict[str, Any] | None) -> bool:
    """A private, unsubmitted draft of the linked test-looking employee."""
    if not employee or state.get("owner_user_id") != user["user_id"]:
        return False
    if state.get("employee_id") != employee["employee_id"]:
        return False
    if "тест" not in str(employee.get("full_name") or "").casefold() and \
            "test" not in str(employee.get("full_name") or "").casefold():
        return False
    return (state.get("status") == "DRAFT" and state.get("submitted_at") is None
            and state.get("personnel_order_id") is None
            and state.get("visa_user_id") is None
            and state.get("visa_decided_at") is None
            and state.get("returned_at") is None)


def _plan(conn, user_id: int, actor_user_id: int) -> dict[str, Any]:
    kit._assert_kit_test_database(conn)
    kit._assert_sysadmin(conn, actor_user_id)
    user = conn.execute(text("""SELECT user_id,login,google_login,full_name,employee_id,
        role_id,is_active,is_system_identity,created_at FROM public.users WHERE user_id=:id"""),
        {"id": user_id}).mappings().one_or_none()
    if user is None:
        raise kit.TestEmployeeCleanupError("ACCOUNT_NOT_FOUND", "Учётная запись не найдена.", 404)
    user = dict(user)
    marks = list(conn.execute(text("""SELECT provenance_id,source FROM public.test_system_identity_provenance
        WHERE object_type='USER' AND object_id=:id ORDER BY provenance_id"""),
        {"id": user_id}).mappings())
    explicit_origin = any(row["source"] == CREATED for row in marks)
    named_test = "test" in str(user.get("login") or "").casefold() or any(
        token in str(user.get("full_name") or "").casefold() for token in ("test", "тест"))
    blockers = []
    if user_id == actor_user_id:
        blockers.append("Нельзя удалить собственную учётную запись.")
    if user_id == 7:
        blockers.append("Тестовый аккаунт системного администратора используется для проверки TEST.")
    if user["is_system_identity"] or is_service_account(user):
        blockers.append("Системная или служебная учётная запись защищена от удаления.")
    if not explicit_origin and not (user["employee_id"] is None and named_test):
        blockers.append("Тестовое происхождение учётной записи не установлено. Одного имени недостаточно.")
    # A SYSADMIN-created test account can be removed without deleting its
    # unconfirmed employee card.  The card's name is not account provenance.
    if not user["is_active"] and user["login"] is None:
        blockers.append("Учётная запись уже выведена из эксплуатации.")
    if user["employee_id"] is not None and conn.execute(text("""SELECT 1
        FROM public.active_test_employee_marks WHERE employee_id=:employee LIMIT 1"""),
        {"employee": user["employee_id"]}).first():
        blockers.append("Аккаунт связан с подтверждённым тестовым сотрудником. Используйте удаление комплекта от кадровой карточки.")

    edges, composite = kit._fk_edges(conn), kit._composite_fk_edges(conn)
    by_parent = defaultdict(list)
    for edge in edges:
        by_parent[edge.parent].append(edge)
    graph: dict[str, dict[str, dict[str, Any]]] = {}
    kit._add(graph, "users", kit._rows(conn, "users", "t.user_id=:id", {"id": user_id}))
    kit._add(graph, "access_grants", kit._rows(conn, "access_grants",
        "t.target_type='USER' AND t.target_id=:id", {"id": user_id}))
    employee = None
    if user["employee_id"] is not None:
        employee = conn.execute(text("""SELECT e.employee_id,COALESCE(p.full_name,e.full_name) AS full_name
            FROM public.employees e
            LEFT JOIN public.persons p ON p.person_id=e.person_id
            WHERE e.employee_id=:id"""), {"id": user["employee_id"]}).mappings().one_or_none()
        employee = dict(employee) if employee else None
    # Account-only cleanup may remove an unsubmitted private draft.  It must
    # still belong to the linked test-looking employee; shared or submitted
    # applications are protected by the external-edge check below.
    if explicit_origin and employee:
        drafts = kit._rows(conn, "personnel_employee_application_drafts",
            "t.owner_user_id=:id", {"id": user_id})
        selected_drafts = [(tid, state) for tid, state in drafts
                           if _owned_account_draft(state, user, employee)]
        if selected_drafts:
            kit._add(graph, "personnel_employee_application_drafts", selected_drafts)
    queue = deque(graph)
    while queue:
        parent = queue.popleft()
        for edge in by_parent.get(parent, []):
            if kit._owned(edge) and not (parent == "users" and edge.child == "org_unit_managers") \
                    and kit._add(graph, edge.child,
                    kit._edge_rows(conn, edge, graph[parent])):
                queue.append(edge.child)

    retained = []
    for parent, rows in list(graph.items()):
        for edge in by_parent.get(parent, []):
            external = [(tid, state) for tid, state in kit._edge_rows(conn, edge, rows)
                        if tid not in graph.get(edge.child, {})]
            for _, state in external:
                dependency = {"table": edge.child, "column": edge.child_column,
                              "id": state.get(kit.HISTORY_KEYS.get(edge.child, "id")),
                              "state": state}
                if _historical_author_edge(parent, edge.child, edge.child_column, state):
                    retained.append(dependency)
                else:
                    if edge.child == "timesheet_review_assignments" and edge.child_column == "reviewer_user_id":
                        blockers.append(f"Аккаунт назначен согласующим табеля для подразделения №{state.get('org_unit_id')} ({state.get('reviewer_role')}). Сначала назначьте другого согласующего.")
                    elif edge.child == "org_unit_managers" and edge.child_column == "user_id":
                        blockers.append(f"Аккаунт назначен действующим руководителем подразделения №{state.get('unit_id')} ({state.get('manager_type')}). Сначала переназначьте руководителя.")
                    elif edge.child == "timesheet_review_tasks" and edge.child_column == "reviewer_user_id":
                        blockers.append(f"Задача согласования табеля №{state.get('task_id')} ещё не завершена. Сначала завершите или переназначьте её.")
                    else:
                        blockers.append(f"Общая зависимость {edge.child}.{edge.child_column} требует отдельного решения.")
        for edge in composite:
            if edge.parent != parent:
                continue
            if any(tid not in graph.get(edge.child, {})
                   for tid, _ in kit._composite_child_rows(conn, edge, rows)):
                blockers.append(f"Составная связь {edge.child}.{edge.constraint} требует отдельного решения.")

    # A logical user reference without an FK still needs its original ID.
    logical = []
    columns = conn.execute(text("""SELECT table_name,column_name FROM information_schema.columns
        WHERE table_schema='public' AND data_type IN ('bigint','integer','smallint')
          AND (column_name='user_id' OR column_name LIKE '%_user_id'
               OR column_name IN ('created_by','updated_by','sent_by','actor_id','actor_user_id'))
        ORDER BY table_name,column_name""")).mappings()
    physical = {(edge.child, edge.child_column) for edge in edges if edge.parent == "users"}
    for row in columns:
        table, column = str(row["table_name"]), str(row["column_name"])
        if (table, column) in physical or not kit.SAFE_NAME.fullmatch(table):
            continue
        if table in {"users", "test_employee_user_history_identity"}:
            continue
        count = conn.execute(text(f'SELECT count(*) FROM public."{table}" WHERE "{column}"=:id'),
                             {"id": user_id}).scalar_one()
        if count:
            logical.append({"table": table, "column": column, "count": int(count)})
    retain_user = bool(retained or logical)
    if retain_user:
        graph.pop("users", None)
    steps, objects = kit._kit_manifest(conn, {"_plan": graph, "_edges": edges,
        "_composite_edges": composite, "personnel_orders": [], "kit_dependencies": []})
    if retain_user:
        steps.append({"table": "users_retired", "count": 1,
                      "items": [{"key": {"user_id": user_id}, "name": "Отключить вход; сохранить исходный ID автора"}]})
    origin = (f"Аккаунт №{user_id}, логин {user.get('login') or 'не указан'}, "
              f"имя {user.get('full_name') or 'не указано'}, создан {user.get('created_at')}; "
              f"кадровая карточка {user.get('employee_id') or 'отсутствует'}.")
    snapshot = {"user": user, "employee": employee, "origin": origin,
                "marks": [dict(row) for row in marks],
                "delete": graph, "retained": retained, "logical": logical,
                "steps": steps, "blockers": blockers}
    retained_groups: dict[tuple[str, str], dict[str, Any]] = {}
    for item in retained:
        key = (item["table"], item["column"])
        group = retained_groups.setdefault(key, {"table": key[0], "column": key[1],
                                                "count": 0, "ids": []})
        group["count"] += 1
        if item["id"] is not None and len(group["ids"]) < 20:
            group["ids"].append(item["id"])
    return {"user_id": user_id, "employee_id": user["employee_id"],
        "login": user["login"], "full_name": user["full_name"],
        "root_kind": "ACCOUNT", "is_test_candidate": explicit_origin or named_test,
        "origin_evidence": origin, "origin_confirmed_before": explicit_origin,
        "retained_user": retain_user, "retained_dependencies": list(retained_groups.values()),
        "logical_dependencies": logical, "deletion_steps": steps,
        "deleted_objects": objects, "blockers": sorted(set(blockers)),
        "can_delete": not blockers, "snapshot_hash": kit._hash(snapshot),
        "_graph": graph, "_edges": edges, "_composite": composite, "_user": user}


def preview(*, user_id: int, actor_user_id: int) -> dict[str, Any]:
    with kit.engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            result = _plan(conn, user_id, actor_user_id)
            return {key: value for key, value in result.items() if not key.startswith("_")}
        finally:
            tx.rollback()


def execute(*, user_id: int, actor_user_id: int, expected_snapshot_hash: str,
            acknowledgment: str) -> dict[str, Any]:
    if acknowledgment != kit.KIT_ORIGIN_ACKNOWLEDGMENT:
        raise kit.TestEmployeeCleanupError("CONFIRMATION_REQUIRED", "Подтвердите тестовое происхождение перечня.", 422)
    with kit.engine.connect().execution_options(isolation_level="SERIALIZABLE") as conn:
        with conn.begin():
            kit._assert_kit_test_database(conn)
            kit._assert_sysadmin(conn, actor_user_id, lock=True)
            kit._lock_catalog(conn)
            conn.execute(text("SELECT user_id FROM public.users WHERE user_id=:id FOR UPDATE"),
                         {"id": user_id}).first()
            plan = _plan(conn, user_id, actor_user_id)
            if plan["snapshot_hash"] != expected_snapshot_hash:
                raise kit.TestEmployeeCleanupError("SNAPSHOT_CHANGED", "Состав зависимостей изменился. Обновите предпросмотр.")
            if not plan["can_delete"]:
                raise kit.TestEmployeeCleanupError("DEPENDENCIES_BLOCKED", "; ".join(plan["blockers"][:5]))
            deleted = {}
            if plan["retained_user"]:
                changed = conn.execute(text("""UPDATE public.users SET is_active=FALSE,
                    login=NULL,google_login=NULL,password_hash=NULL,employee_id=NULL,
                    telegram_id=NULL,telegram_username=NULL,telegram_bound_at=NULL,
                    locked_at=now(),locked_until=NULL,locked_reason='admin',
                    must_change_password=FALSE,temp_password_expires_at=NULL,
                    token_version=COALESCE(token_version,1)+1 WHERE user_id=:id"""),
                    {"id": user_id})
                if changed.rowcount != 1:
                    raise kit.TestEmployeeCleanupError("ACCOUNT_CHANGED", "Учётная запись изменилась.")
            for table in kit._delete_order(plan["_graph"], plan["_edges"], plan["_composite"], kit=True):
                tids = sorted(plan["_graph"][table])
                changed = conn.execute(text(f'DELETE FROM public."{table}" WHERE ctid::text=ANY(:tids)'),
                                       {"tids": tids})
                if changed.rowcount != len(tids):
                    raise kit.TestEmployeeCleanupError("DELETE_COUNT_CHANGED", "Состав зависимостей изменился.")
                deleted[table] = len(tids)
            details = {"user_id": user_id, "employee_id": plan["employee_id"],
                       "login": plan["login"], "full_name": plan["full_name"],
                       "retained_user": plan["retained_user"], "origin_evidence": plan["origin_evidence"],
                       "original_user": plan["_user"],
                       "acknowledgment": acknowledgment, "deleted_counts": deleted,
                       "deleted_objects": plan["deleted_objects"],
                       "deleted_draft_history": {
                           table: list(plan["_graph"].get(table, {}).values())
                           for table in ("personnel_employee_application_drafts",
                                         "personnel_employee_application_events")
                           if plan["_graph"].get(table)},
                       "retained_dependencies": plan["retained_dependencies"],
                       "logical_dependencies": plan["logical_dependencies"]}
            conn.execute(text("""INSERT INTO public.audit_log
                (actor_user_id,entity,entity_id,action,after_data)
                VALUES (:actor,'user',:id,'test_account_kit_delete',CAST(:details AS jsonb))"""),
                {"actor": actor_user_id, "id": user_id,
                 "details": json.dumps(details, ensure_ascii=False, default=str)})
            write_security_event(event_type="ACCESS_CHANGED", actor_user_id=actor_user_id,
                target_user_id=user_id if plan["retained_user"] else None, conn=conn,
                metadata={"action": "test_account_kit_delete", "user_id": user_id,
                          "retained_user": plan["retained_user"]})
            return {"user_id": user_id, "deleted_counts": deleted,
                    "retained_user": plan["retained_user"]}
