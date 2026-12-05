"""TEST-only batch cleanup for operational order draft workspaces.

Deletion removes a draft from the working registry. The workspace, its links,
source memoranda/tasks, and its complete draft audit remain in the database.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db.engine import engine
from app.services.test_account_lifecycle_service import require_test_database
from app.services.test_employee_cleanup_service import _assert_sysadmin


class TestWorkspaceCleanupError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


RELATED_TABLES = (
    "operational_order_draft_blocks", "operational_order_text_provenance",
    "operational_order_clarifications", "operational_order_draft_audit",
    "operational_order_translation_assignments", "operational_order_content_confirmations",
    "operational_order_bilingual_reconciliations", "operational_order_assignment_supervisors",
    "operational_order_promotions", "operational_order_documents",
    "operational_order_memo_projects", "internal_memo_order_workspace_links",
)


def assert_actor(conn: Connection, actor_user_id: int) -> None:
    try:
        require_test_database()
        _assert_sysadmin(conn, actor_user_id)
    except PermissionError as exc:
        raise TestWorkspaceCleanupError("TEST_DATABASE_REQUIRED", "Удаление рабочих проектов доступно только на TEST.", 403) from exc
    except Exception as exc:
        if hasattr(exc, "code"):
            raise TestWorkspaceCleanupError(exc.code, str(exc), getattr(exc, "status_code", 403)) from exc
        raise


def _state(conn: Connection, workspace_id: int, *, lock: bool = False) -> dict[str, Any] | None:
    row = conn.execute(text("""SELECT to_jsonb(w) AS data FROM public.operational_order_draft_workspaces w
        WHERE w.workspace_id=:id""" + (" FOR UPDATE" if lock else "")), {"id": workspace_id}).scalar_one_or_none()
    if row is None:
        return None
    related: dict[str, list[dict[str, Any]]] = {}
    for table in RELATED_TABLES:
        related[table] = list(conn.execute(text(
            f"SELECT to_jsonb(t) FROM public.{table} t WHERE workspace_id=:id ORDER BY to_jsonb(t)::text"
        ), {"id": workspace_id}).scalars())
    return {"workspace": row, "related": related}


def _preview(conn: Connection, workspace_id: int, *, lock: bool = False) -> dict[str, Any]:
    state = _state(conn, workspace_id, lock=lock)
    if state is None:
        return {"workspace_id": workspace_id, "ready": False, "blockers": [{
            "code": "WORKSPACE_NOT_FOUND", "message": f"Проект ID {workspace_id} не найден."}]}
    workspace = state["workspace"]
    related = state["related"]
    blockers: list[dict[str, str]] = []
    if workspace["deleted_at"] is not None:
        blockers.append({"code": "ALREADY_DELETED", "message": f"Проект ID {workspace_id} уже удалён из рабочего списка."})
    if workspace["test_origin_created_by"] is None or workspace["test_origin_at"] is None:
        blockers.append({"code": "TEST_ORIGIN_REQUIRED", "message": f"У проекта ID {workspace_id} нет серверной отметки тестового происхождения."})
    documents = related["operational_order_documents"]
    promotions = related["operational_order_promotions"]
    if documents:
        status_labels = {"REGISTERED": "зарегистрирован", "PUBLISHED": "опубликован"}
        descriptions = ", ".join(
            f"ID {item['id']} (статус {status_labels.get(str(item.get('status')), item.get('status'))})"
            for item in documents
        )
        blockers.append({"code": "OFFICIAL_ORDER_EXISTS", "message": f"Из проекта ID {workspace_id} создан официальный приказ {descriptions}. Удаление заблокировано."})
    elif promotions or workspace["stage"] == "DOCUMENT_PROMOTED":
        blockers.append({"code": "PROMOTED_PROJECT", "message": f"Проект ID {workspace_id} передан в официальный контур."})
    active_supervisors = [item for item in related["operational_order_assignment_supervisors"] if item.get("revoked_at") is None]
    if active_supervisors:
        blockers.append({"code": "ACTIVE_ASSIGNMENT", "message": f"У проекта ID {workspace_id} есть действующее назначение ответственного."})
    payload = json.dumps(state, ensure_ascii=False, sort_keys=True, default=str)
    snapshot_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    source_links = related["operational_order_memo_projects"] + related["internal_memo_order_workspace_links"]
    return {
        "workspace_id": workspace_id, "title": workspace.get("proposed_title") or f"Проект ID {workspace_id}",
        "stage": workspace["stage"], "ready": not blockers, "blockers": blockers,
        "batch_ready": not any(item["code"] != "TEST_ORIGIN_REQUIRED" for item in blockers),
        "batch_blockers": [item for item in blockers if item["code"] != "TEST_ORIGIN_REQUIRED"],
        "test_origin": {"confirmed": workspace["test_origin_at"] is not None,
                        "actor_user_id": workspace["test_origin_created_by"],
                        "confirmed_at": workspace["test_origin_at"]},
        "snapshot_hash": snapshot_hash, "documents": [{"id": row["id"], "status": row.get("status")}
                                                   for row in documents],
        "linked_sources": source_links,
        "audit_rows": len(related["operational_order_draft_audit"]),
        "preservation": "Записки, поручения, связи и журнал проекта сохраняются.",
        "_state": state,
    }


def preview(*, workspace_id: int, actor_user_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        assert_actor(conn, actor_user_id)
        result = _preview(conn, workspace_id)
    result.pop("_state", None)
    return result


def preview_page(*, workspace_ids: list[int], actor_user_id: int) -> list[dict[str, Any]]:
    """Return the same package preview for a visible page in one request."""
    if not 1 <= len(workspace_ids) <= 50 or any(value <= 0 for value in workspace_ids):
        raise TestWorkspaceCleanupError("INVALID_SELECTION", "Проверка доступна для 1–50 проектов.", 422)
    with engine.connect() as conn:
        assert_actor(conn, actor_user_id)
        results = []
        for workspace_id in workspace_ids:
            result = _preview(conn, workspace_id)
            result.pop("_state", None)
            results.append(result)
    return results


def confirm_for_batch(conn: Connection, *, workspace_id: int, actor_user_id: int,
                      expected_snapshot_hash: str, job_id: UUID) -> str:
    """Audit the administrator's package decision and return the new snapshot."""
    assert_actor(conn, actor_user_id)
    before = _preview(conn, workspace_id, lock=True)
    state = before.get("_state")
    if state is None or before["snapshot_hash"] != expected_snapshot_hash:
        return expected_snapshot_hash  # The worker reports the stale/missing item.
    workspace = state["workspace"]
    if workspace["deleted_at"] is not None or workspace["test_origin_at"] is not None:
        return expected_snapshot_hash
    title = str(workspace.get("proposed_title") or f"Проект ID {workspace_id}").strip()
    marked_at = conn.execute(text("""INSERT INTO public.test_operational_workspace_origin_audit
        (workspace_id,actor_user_id,confirmed_title,evidence,snapshot_hash)
        VALUES (:id,:actor,:title,:evidence,:snapshot) RETURNING confirmed_at"""), {
        "id": workspace_id, "actor": actor_user_id, "title": title,
        "evidence": f"Подтверждено системным администратором при пакетном удалении {job_id}.",
        "snapshot": expected_snapshot_hash,
    }).scalar_one()
    conn.execute(text("""UPDATE public.operational_order_draft_workspaces
        SET test_origin_created_by=:actor,test_origin_at=:marked_at
        WHERE workspace_id=:id AND test_origin_at IS NULL"""),
        {"id": workspace_id, "actor": actor_user_id, "marked_at": marked_at})
    return _preview(conn, workspace_id)["snapshot_hash"]


def confirm_test_origin(*, workspace_id: int, actor_user_id: int,
                        confirmed_title: str, evidence: str,
                        expected_snapshot_hash: str) -> dict[str, Any]:
    confirmed_title = confirmed_title.strip()
    evidence = evidence.strip()
    if not 20 <= len(evidence) <= 1000:
        raise TestWorkspaceCleanupError("EVIDENCE_REQUIRED", "Укажите основание подтверждения (20–1000 символов).", 422)
    if not expected_snapshot_hash:
        raise TestWorkspaceCleanupError("PREVIEW_REQUIRED", "Обновите предпросмотр проекта.", 422)
    with engine.begin() as conn:
        assert_actor(conn, actor_user_id)
        before = _preview(conn, workspace_id, lock=True)
        state = before.get("_state")
        if state is None:
            raise TestWorkspaceCleanupError("WORKSPACE_NOT_FOUND", f"Проект ID {workspace_id} не найден.", 404)
        if state["workspace"]["deleted_at"] is not None:
            raise TestWorkspaceCleanupError("ALREADY_DELETED", f"Проект ID {workspace_id} уже удалён из рабочего списка.")
        if before["snapshot_hash"] != expected_snapshot_hash:
            raise TestWorkspaceCleanupError("PREVIEW_STALE", f"Проект ID {workspace_id} изменился. Обновите предпросмотр.")
        actual_title = str(state["workspace"].get("proposed_title") or f"Проект ID {workspace_id}").strip()
        if confirmed_title != actual_title:
            raise TestWorkspaceCleanupError("TITLE_MISMATCH", "Введите точное название проекта.", 422)
        if state["workspace"]["test_origin_at"] is None:
            mark = conn.execute(text("""INSERT INTO public.test_operational_workspace_origin_audit
                (workspace_id,actor_user_id,confirmed_title,evidence,snapshot_hash)
                VALUES (:id,:actor,:title,:evidence,:snapshot) RETURNING confirmed_at"""), {
                "id": workspace_id, "actor": actor_user_id, "title": confirmed_title,
                "evidence": evidence, "snapshot": expected_snapshot_hash,
            }).scalar_one()
            conn.execute(text("""UPDATE public.operational_order_draft_workspaces
                SET test_origin_created_by=:actor,test_origin_at=:marked_at
                WHERE workspace_id=:id AND test_origin_at IS NULL"""),
                {"id": workspace_id, "actor": actor_user_id, "marked_at": mark})
        after = _preview(conn, workspace_id)
    after.pop("_state", None)
    return after


def execute(*, workspace_id: int, actor_user_id: int, expected_snapshot_hash: str,
            deletion_id: UUID) -> None:
    if not expected_snapshot_hash:
        raise TestWorkspaceCleanupError("PREVIEW_REQUIRED", "Сначала выполните предпросмотр проекта.")
    with engine.begin() as conn:
        assert_actor(conn, actor_user_id)
        result = _preview(conn, workspace_id, lock=True)
        if result.get("snapshot_hash") != expected_snapshot_hash:
            raise TestWorkspaceCleanupError("PREVIEW_STALE", f"Проект ID {workspace_id} изменился после предпросмотра.")
        if not result["ready"]:
            reason = "; ".join(item["message"] for item in result["blockers"])
            raise TestWorkspaceCleanupError(result["blockers"][0]["code"], reason)
        state = result["_state"]
        conn.execute(text("""UPDATE public.operational_order_draft_workspaces
            SET deleted_at=now(), deleted_by_user_id=:actor, deletion_id=:deletion,
                updated_at=now(), version=version+1
            WHERE workspace_id=:id AND deleted_at IS NULL"""),
            {"id": workspace_id, "actor": actor_user_id, "deletion": deletion_id})
        conn.execute(text("""INSERT INTO public.test_operational_workspace_deletion_audit
            (deletion_id,workspace_id,actor_user_id,snapshot_hash,workspace_state,related_state)
            VALUES (:deletion,:id,:actor,:snapshot,CAST(:workspace AS jsonb),CAST(:related AS jsonb))"""), {
            "deletion": deletion_id, "id": workspace_id, "actor": actor_user_id,
            "snapshot": expected_snapshot_hash,
            "workspace": json.dumps(state["workspace"], default=str, ensure_ascii=False),
            "related": json.dumps(state["related"], default=str, ensure_ascii=False),
        })
