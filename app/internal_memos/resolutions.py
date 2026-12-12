"""A director's single resolution and its two independent memo tasks."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.internal_memos.router import _can_read, _memo, _no_store, _recipient, _uid
from app.internal_memos.attachments import DOCX_CONTENT_TYPE, read_docx
from app.internal_memos.resolution_attachments import file_bytes as resolution_file_bytes, metadata as resolution_attachment_metadata, store as store_resolution_attachment
from app.operational_orders.authority_grants import (
    OFFICIAL_CONTENT_SERVICE_READ, has_exact_operational_grant, workspace_resource_key,
)
from app.operational_orders.promotion_permissions import can_read_document

resolution_router = APIRouter(prefix="/api/internal-memos", tags=["internal-memo-resolutions"])
task_router = APIRouter(prefix="/api/internal-memo-tasks", tags=["internal-memo-tasks"])


class ResolutionCreateIn(BaseModel):
    resolution_text: str = Field(min_length=1, max_length=10000)
    task1_responsible_user_id: int = Field(ge=1)
    task1_collaborator_role_text: str = Field(min_length=1, max_length=120)
    task1_instruction: str = Field(min_length=1, max_length=2000)
    task2_responsible_user_id: int = Field(ge=1)
    task2_collaborator_user_id: int = Field(ge=1)
    task2_instruction: str = Field(min_length=1, max_length=2000)
    task2_due_date: date | None = None

    @field_validator("resolution_text", "task1_collaborator_role_text", "task1_instruction", "task2_instruction")
    @classmethod
    def nonblank(cls, value: str) -> str:
        result = value.strip()
        if not result:
            raise ValueError("Text is required")
        return result

    @model_validator(mode="after")
    def distinct_collaborator(self):
        if self.task2_responsible_user_id == self.task2_collaborator_user_id:
            raise ValueError("The second task collaborator must differ from its responsible person")
        return self


def _can_resolve(conn, memo: dict[str, Any], user_id: int) -> bool:
    if memo["status"] != "SUBMITTED" or memo["recipient_user_id"] != user_id:
        return False
    return bool(conn.execute(text("""
        SELECT 1 FROM public.users u JOIN public.roles r ON r.role_id=u.role_id
        WHERE u.user_id=:user AND u.is_active AND r.code='DIRECTOR'
    """), {"user": user_id}).first())


def _resolution_row(conn, memo_id: int, *, lock: bool = False) -> dict[str, Any] | None:
    row = conn.execute(text("SELECT * FROM public.internal_memo_resolutions WHERE memo_id=:memo" +
                            (" FOR UPDATE" if lock else "")), {"memo": memo_id}).mappings().first()
    return dict(row) if row else None


def _task_rows(conn, resolution_id: int, actor: int) -> list[dict[str, Any]]:
    rows = [dict(row) for row in conn.execute(text("""
        SELECT t.id,t.resolution_id,r.memo_id,m.subject AS memo_subject,
               t.ordinal,t.responsible_user_id,
               t.responsible_name_snapshot AS responsible_name,t.collaborator_user_id,
               t.collaborator_name_snapshot AS collaborator_name,
               t.collaborator_role_text AS collaborator_role,
               t.instruction,t.due_date,t.status,t.created_at,t.completed_at,
               t.completed_by_user_id,
               (t.status='OPEN' AND t.responsible_user_id=:actor) AS can_complete
        FROM public.internal_memo_resolution_tasks t
        JOIN public.internal_memo_resolutions r ON r.id=t.resolution_id
        JOIN public.internal_memos m ON m.id=r.memo_id
        WHERE t.resolution_id=:resolution ORDER BY t.ordinal
    """), {"resolution": resolution_id, "actor": actor}).mappings()]
    for row in rows:
        row["results"] = _result_summaries(conn, row["id"])
    return rows


def _result_summaries(conn, task_id: int) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(text("""
        SELECT r.id,r.task_id,r.kind,r.status,r.related_result_id,r.file_name,r.byte_size,r.created_at,
               l.workspace_id AS order_workspace_id,w.stage AS order_workspace_stage,
               d.id AS order_document_id,
               d.status AS order_status,d.registration_number,d.registration_date
        FROM public.internal_memo_task_results r
        LEFT JOIN public.internal_memo_order_workspace_links l ON l.order_result_id=r.id
        LEFT JOIN public.operational_order_draft_workspaces w ON w.workspace_id=l.workspace_id
        LEFT JOIN LATERAL (
          SELECT id,status,registration_number,registration_date
          FROM public.operational_order_documents d
          WHERE d.workspace_id=l.workspace_id ORDER BY id DESC LIMIT 1
        ) d ON TRUE
        WHERE r.task_id=:task ORDER BY r.id
    """), {"task": task_id}).mappings()]


def _resolution_detail(conn, row: dict[str, Any], actor: int) -> dict[str, Any]:
    return {
        "id": row["id"], "memo_id": row["memo_id"],
        "director_user_id": row["director_user_id"],
        "resolution_text": row["resolution_text"], "created_at": row["created_at"],
        "attachment": resolution_attachment_metadata(conn, row["id"]),
        "tasks": _task_rows(conn, row["id"], actor),
        "can_resolve": False,
    }


@resolution_router.get("/{memo_id}/resolution")
def get_resolution(memo_id: int, response: Response,
                   user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        memo = _memo(conn, memo_id)
        if not _can_read(conn, memo, actor):
            raise HTTPException(403, "Memo is outside your route")
        row = _resolution_row(conn, memo_id)
        if row:
            return _resolution_detail(conn, row, actor)
        return {"resolution": None, "tasks": [], "can_resolve": _can_resolve(conn, memo, actor)}


@resolution_router.get("/{memo_id}/decision")
def get_source_memo_decision(memo_id: int, response: Response,
                             user: dict[str, Any] = Depends(get_current_user)):
    """Show only tasks addressed to this reader from a submitted successor memo."""
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        source = _memo(conn, memo_id)
        if not _can_read(conn, source, actor):
            raise HTTPException(403, "Memo is outside your route")
        rows = conn.execute(text("""
            SELECT t.id,t.ordinal,t.status,t.instruction,t.due_date
            FROM public.internal_memos successor
            JOIN public.internal_memo_resolutions r ON r.memo_id=successor.id
            JOIN public.internal_memo_resolution_tasks t ON t.resolution_id=r.id
            WHERE successor.parent_memo_id=:source
              AND successor.status='SUBMITTED'
              AND :actor IN (t.responsible_user_id,t.collaborator_user_id)
            ORDER BY successor.id,t.ordinal
        """), {"source": memo_id, "actor": actor}).mappings().all()
        tasks = []
        for row in rows:
            results = _result_summaries(conn, row["id"])
            for result in results:
                document_id = result.get("order_document_id")
                if not document_id:
                    continue
                doc = conn.execute(text("""
                    SELECT d.id,d.workspace_id,d.status,d.created_by_user_id,
                           w.submitting_org_unit_id
                    FROM public.operational_order_documents d
                    JOIN public.operational_order_draft_workspaces w
                      ON w.workspace_id=d.workspace_id
                    WHERE d.id=:id
                """), {"id": document_id}).mappings().one_or_none()
                if doc is None or not can_read_document(user, dict(doc)) or not has_exact_operational_grant(
                    conn, user_id=actor, role_code=OFFICIAL_CONTENT_SERVICE_READ,
                    resource_key=workspace_resource_key(doc["workspace_id"], "official-content"),
                    org_unit_id=doc["submitting_org_unit_id"],
                ):
                    for key in ("order_workspace_id", "order_document_id", "order_status", "registration_number",
                                "registration_date"):
                        result[key] = None
            tasks.append({"id": row["id"], "ordinal": row["ordinal"],
                          "status": row["status"], "instruction": row["instruction"],
                          "due_date": row["due_date"], "results": results})
        return {"tasks": tasks}


@resolution_router.post("/{memo_id}/resolution")
def create_resolution(memo_id: int, payload: ResolutionCreateIn, response: Response,
                      user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    with engine.begin() as conn:
        return _create_resolution(conn, memo_id, payload, _uid(user))


@resolution_router.post("/{memo_id}/resolution/with-attachment")
async def create_resolution_with_attachment(memo_id: int, response: Response,
                                            payload: str = Form(...), file: UploadFile = File(...),
                                            user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    parsed = ResolutionCreateIn.model_validate_json(payload)
    attachment = await read_docx(file)
    with engine.begin() as conn:
        return _create_resolution(conn, memo_id, parsed, _uid(user), attachment)


@resolution_router.get("/{memo_id}/resolution/attachment/file")
def download_resolution_attachment(memo_id: int, user: dict[str, Any] = Depends(get_current_user)):
    with engine.connect() as conn:
        memo = _memo(conn, memo_id)
        actor = _uid(user)
        if not _can_read(conn, memo, actor):
            raise HTTPException(403, "Memo is outside your route")
        resolution = _resolution_row(conn, memo_id)
        if resolution is None:
            raise HTTPException(404, "Resolution not found")
        name, content = resolution_file_bytes(conn, resolution["id"])
    return Response(content=content, media_type=DOCX_CONTENT_TYPE, headers={
        "Cache-Control": "private, no-store", "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
    })


def _create_resolution(conn, memo_id: int, payload: ResolutionCreateIn, actor: int,
                       attachment: tuple[str, bytes, str] | None = None) -> dict[str, Any]:
    canonical = payload.model_dump(mode="json")
    if attachment is not None:
        canonical["attachment_sha256"] = attachment[2]
    fingerprint = hashlib.sha256(json.dumps(canonical, ensure_ascii=False, sort_keys=True,
                                          separators=(",", ":")).encode("utf-8")).hexdigest()
    memo = _memo(conn, memo_id, lock=True)
    if not _can_resolve(conn, memo, actor):
        raise HTTPException(403, "Only the recipient director may resolve a submitted memo")
    existing = _resolution_row(conn, memo_id, lock=True)
    if existing:
        if existing["request_fingerprint"] != fingerprint:
            raise HTTPException(409, "Resolution already exists with different content")
        return _resolution_detail(conn, existing, actor)

    responsible1 = _recipient(conn, payload.task1_responsible_user_id)
    responsible2 = _recipient(conn, payload.task2_responsible_user_id)
    collaborator2 = _recipient(conn, payload.task2_collaborator_user_id)
    resolution_id = int(conn.execute(text("""
            INSERT INTO public.internal_memo_resolutions
              (memo_id,director_user_id,resolution_text,request_fingerprint)
            VALUES (:memo,:director,:content,:fingerprint) RETURNING id
        """), {"memo": memo_id, "director": actor, "content": payload.resolution_text,
               "fingerprint": fingerprint}).scalar_one())
    if attachment is not None:
        store_resolution_attachment(conn, resolution_id, attachment)
    conn.execute(text("""
            INSERT INTO public.internal_memo_resolution_events
              (resolution_id,action,actor_user_id,details)
            VALUES (:resolution,'RESOLUTION_CREATED',:actor,CAST(:details AS jsonb))
        """), {"resolution": resolution_id, "actor": actor,
               "details": json.dumps({"memo_id": memo_id}, ensure_ascii=False)})

    due1 = datetime.now(ZoneInfo("Asia/Qyzylorda")).date() + timedelta(days=2)
    specs = (
            (1, payload.task1_responsible_user_id, responsible1["full_name"], None, None,
             payload.task1_collaborator_role_text, payload.task1_instruction, due1),
            (2, payload.task2_responsible_user_id, responsible2["full_name"],
             payload.task2_collaborator_user_id, collaborator2["full_name"], None,
             payload.task2_instruction, payload.task2_due_date),
    )
    for ordinal, responsible_id, responsible_name, collaborator_id, collaborator_name, collaborator_role, instruction, due in specs:
        task_id = int(conn.execute(text("""
                INSERT INTO public.internal_memo_resolution_tasks
                  (resolution_id,ordinal,responsible_user_id,responsible_name_snapshot,
                   collaborator_user_id,collaborator_name_snapshot,collaborator_role_text,
                   instruction,due_date)
                VALUES (:resolution,:ordinal,:responsible,:responsible_name,
                        :collaborator,:collaborator_name,:collaborator_role,:instruction,:due)
                RETURNING id
            """), {"resolution": resolution_id, "ordinal": ordinal,
                   "responsible": responsible_id, "responsible_name": responsible_name,
                   "collaborator": collaborator_id, "collaborator_name": collaborator_name,
                   "collaborator_role": collaborator_role, "instruction": instruction,
                   "due": due}).scalar_one())
        conn.execute(text("""
                INSERT INTO public.internal_memo_resolution_events
                  (resolution_id,task_id,action,actor_user_id,details)
                VALUES (:resolution,:task,'TASK_CREATED',:actor,CAST(:details AS jsonb))
            """), {"resolution": resolution_id, "task": task_id, "actor": actor,
                   "details": json.dumps({"ordinal": ordinal, "due_date": due.isoformat() if due else None})})
    return _resolution_detail(conn, _resolution_row(conn, memo_id), actor)


def _task(conn, task_id: int, actor: int, *, lock: bool = False) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT t.*,r.memo_id,r.director_user_id,m.subject AS memo_subject
        FROM public.internal_memo_resolution_tasks t
        JOIN public.internal_memo_resolutions r ON r.id=t.resolution_id
        JOIN public.internal_memos m ON m.id=r.memo_id
        WHERE t.id=:task
    """ + (" FOR UPDATE OF t" if lock else "")), {"task": task_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "Task not found")
    result = dict(row)
    if actor not in (result["responsible_user_id"], result["collaborator_user_id"],
                     result["director_user_id"]):
        raise HTTPException(403, "Task is outside your route")
    return result


def _task_detail(conn, row: dict[str, Any], actor: int) -> dict[str, Any]:
    return {
        "id": row["id"], "resolution_id": row["resolution_id"],
        "memo_id": row["memo_id"], "memo_subject": row["memo_subject"],
        "ordinal": row["ordinal"], "instruction": row["instruction"],
        "responsible_user_id": row["responsible_user_id"],
        "responsible_name": row["responsible_name_snapshot"],
        "collaborator_user_id": row["collaborator_user_id"],
        "collaborator_name": row["collaborator_name_snapshot"],
        "collaborator_role": row["collaborator_role_text"],
        "due_date": row["due_date"], "status": row["status"],
        "created_at": row["created_at"], "completed_at": row["completed_at"],
        "can_complete": row["status"] == "OPEN" and row["responsible_user_id"] == actor,
        "can_add_result": row["responsible_user_id"] == actor,
        "results": _result_summaries(conn, row["id"]),
    }


@task_router.get("")
def list_tasks(response: Response, user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT t.id,t.resolution_id,t.ordinal,t.instruction,t.due_date,t.status,
                   t.responsible_user_id,t.responsible_name_snapshot AS responsible_name,
                   t.collaborator_user_id,t.collaborator_name_snapshot AS collaborator_name,
                   t.collaborator_role_text AS collaborator_role,
                   r.memo_id,m.subject AS memo_subject
            FROM public.internal_memo_resolution_tasks t
            JOIN public.internal_memo_resolutions r ON r.id=t.resolution_id
            JOIN public.internal_memos m ON m.id=r.memo_id
            WHERE :actor IN (t.responsible_user_id,t.collaborator_user_id,r.director_user_id)
            ORDER BY t.id DESC LIMIT 200
        """), {"actor": actor}).mappings().all()
        return {"items": [dict(row) for row in rows]}


@task_router.get("/{task_id}")
def get_task(task_id: int, response: Response,
             user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        return _task_detail(conn, _task(conn, task_id, actor), actor)


@task_router.post("/{task_id}/complete")
def complete_task(task_id: int, response: Response,
                  user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        task = _task(conn, task_id, actor, lock=True)
        if task["responsible_user_id"] != actor:
            raise HTTPException(403, "Only the responsible person may complete this task")
        if task["status"] == "DONE":
            return _task_detail(conn, task, actor)
        conn.execute(text("""
            UPDATE public.internal_memo_resolution_tasks
            SET status='DONE',completed_at=now(),completed_by_user_id=:actor
            WHERE id=:task
        """), {"task": task_id, "actor": actor})
        conn.execute(text("""
            INSERT INTO public.internal_memo_resolution_events
              (resolution_id,task_id,action,actor_user_id,details)
            VALUES (:resolution,:task,'TASK_COMPLETED',:actor,'{}'::jsonb)
        """), {"resolution": task["resolution_id"], "task": task_id, "actor": actor})
        return _task_detail(conn, _task(conn, task_id, actor), actor)
