"""Read one memo route without widening access to any of its stages."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.internal_memos.router import _can_read, _detail, _memo, _no_store, _uid
from app.internal_memos.resolutions import _can_resolve, _resolution_detail, _resolution_row, _task, _task_detail
from app.operational_orders.promotion_permissions import can_read_document
from app.operational_orders.permissions import can_read_workspace

router = APIRouter(prefix="/api/internal-memos", tags=["internal-memo-review-chain"])


def _visible_order_links(conn, task: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    for result in task["results"]:
        workspace_id = result.get("order_workspace_id")
        if workspace_id:
            workspace = conn.execute(text("""
                SELECT workspace_id,submitting_org_unit_id,record_creator_user_id
                FROM public.operational_order_draft_workspaces WHERE workspace_id=:id
            """), {"id": workspace_id}).mappings().first()
            if workspace is None or not can_read_workspace(user, dict(workspace)):
                for key in ("order_workspace_id", "order_workspace_stage", "order_document_id",
                            "order_status", "registration_number", "registration_date"):
                    result[key] = None
                continue
        document_id = result.get("order_document_id")
        if not document_id:
            continue
        document = conn.execute(text("""
            SELECT d.id,d.workspace_id,d.status,d.created_by_user_id,w.submitting_org_unit_id
            FROM public.operational_order_documents d
            JOIN public.operational_order_draft_workspaces w ON w.workspace_id=d.workspace_id
            WHERE d.id=:id
        """), {"id": document_id}).mappings().first()
        if document is None or not can_read_document(user, dict(document)):
            for key in ("order_workspace_id", "order_workspace_stage", "order_document_id",
                        "order_status", "registration_number", "registration_date"):
                result[key] = None
    return task


def _read_task(conn, task_id: int, actor: int, user: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return _visible_order_links(conn, _task_detail(conn, _task(conn, task_id, actor), actor), user)
    except HTTPException as exc:
        if exc.status_code == 403:
            return None
        raise


def _is_director_destination(conn, source: dict[str, Any], successor: dict[str, Any]) -> bool:
    if successor["author_user_id"] != source["recipient_user_id"]:
        return False
    return bool(conn.execute(text("""
        SELECT 1 FROM public.users u
        JOIN public.roles r ON r.role_id=u.role_id
        WHERE u.user_id=:recipient AND r.code='DIRECTOR'
    """), {"recipient": successor["recipient_user_id"]}).first())


def _is_director_handoff(conn, source: dict[str, Any], successor: dict[str, Any]) -> bool:
    """A sent handoff comes from the source recipient and is addressed to a director."""
    return successor["status"] == "SUBMITTED" and _is_director_destination(conn, source, successor)


def _review_memo_detail(conn, memo: dict[str, Any], actor: int) -> dict[str, Any]:
    detail = _detail(conn, memo, actor)
    detail["can_forward_to_director"] = (
        memo["status"] == "SUBMITTED" and memo["recipient_user_id"] == actor
    )
    detail["director_continuations"] = []
    children = conn.execute(text("""
        SELECT * FROM public.internal_memos
        WHERE parent_memo_id=:parent AND author_user_id=:forwarder
        ORDER BY COALESCE(submitted_at,created_at) DESC,id DESC
    """), {"parent": memo["id"], "forwarder": memo["recipient_user_id"]}).mappings().all()
    for child_row in children:
        child = dict(child_row)
        if _is_director_destination(conn, memo, child) and _can_read(conn, child, actor):
            detail["director_continuations"].append({
                "id": child["id"], "subject": child["subject"], "status": child["status"],
            })
    return detail


@router.get("/{memo_id}/review-chain")
def get_review_chain(memo_id: int, response: Response,
                     user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        opened = _memo(conn, memo_id)
        if not _can_read(conn, opened, actor):
            raise HTTPException(403, "Memo is outside your route")
        source = _memo(conn, opened["parent_memo_id"]) if opened["parent_memo_id"] else opened
        if not _can_read(conn, source, actor):
            raise HTTPException(403, "Source memo is outside your route")

        successor_rows = conn.execute(text("""
            SELECT id FROM public.internal_memos WHERE parent_memo_id=:source
            ORDER BY submitted_at DESC NULLS LAST,id DESC
        """), {"source": source["id"]}).mappings().all()
        chosen = None
        chosen_resolution = None
        chosen_tasks: list[dict[str, Any]] = []
        chosen_is_director_handoff = False
        for candidate in successor_rows:
            successor = _memo(conn, candidate["id"])
            resolution = _resolution_row(conn, successor["id"])
            tasks = []
            if resolution:
                task_ids = conn.execute(text("""
                    SELECT id FROM public.internal_memo_resolution_tasks
                    WHERE resolution_id=:resolution ORDER BY ordinal
                """), {"resolution": resolution["id"]}).scalars().all()
                tasks = [task for task in (
                    _read_task(conn, task_id, actor, user) for task_id in task_ids
                ) if task is not None]
            if _can_read(conn, successor, actor) or tasks:
                is_director_handoff = _is_director_handoff(conn, source, successor)
                if chosen is None or successor["id"] == memo_id or (is_director_handoff and not chosen_is_director_handoff):
                    chosen = successor
                    chosen_resolution = resolution
                    chosen_tasks = tasks
                    chosen_is_director_handoff = is_director_handoff
                if successor["id"] == memo_id or (opened["id"] == source["id"] and is_director_handoff):
                    break

        linked_visible = chosen is not None and _can_read(conn, chosen, actor)
        resolution_detail = _resolution_detail(conn, chosen_resolution, actor) if chosen_resolution and linked_visible else None
        if resolution_detail:
            resolution_detail["tasks"] = []  # task data is separately checked for each reader
        return {
            "opened_memo_id": memo_id,
            "source": _review_memo_detail(conn, source, actor),
            "linked_memo": _review_memo_detail(conn, chosen, actor) if linked_visible else None,
            "linked_stage_kind": ("director_handoff" if chosen_is_director_handoff else "related") if linked_visible else None,
            "linked_restricted": bool(successor_rows) and not linked_visible,
            "resolution": resolution_detail,
            "can_resolve": bool(chosen and linked_visible and not chosen_resolution
                                and _can_resolve(conn, chosen, actor)),
            "tasks": chosen_tasks,
        }
