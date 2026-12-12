"""Draft, submit and read internal memos with one server-side route rule."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.incoming_information.application.query_service import get_incoming_document_detail
from app.incoming_information.domain.errors import IncomingDocumentForbiddenError, IncomingDocumentNotFoundError
from app.internal_memos.attachments import DOCX_CONTENT_TYPE, file_bytes, metadata as attachment_metadata, read_docx, store as store_attachment

router = APIRouter(prefix="/api/internal-memos", tags=["internal-memos"])


class MemoCreateIn(BaseModel):
    recipient_user_id: int = Field(ge=1)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=20000)
    parent_memo_id: int | None = Field(default=None, ge=1)
    author_assignment_id: int | None = Field(default=None, ge=1)
    incoming_document_id: int | None = Field(default=None, ge=1)

    @field_validator("subject", "body")
    @classmethod
    def nonblank(cls, value: str) -> str:
        result = value.strip()
        if not result:
            raise ValueError("Text is required")
        return result


def _uid(user: dict[str, Any]) -> int:
    return int(user["user_id"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Authorization"


def _active_assignments(conn, user_id: int) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(text("""
        SELECT u.user_id,e.employee_id,e.person_id,e.full_name,a.assignment_id,
               a.org_unit_id,p.name AS position_name,o.name AS unit_name
        FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active
        JOIN public.person_assignments a ON a.person_id=e.person_id
          AND a.active_flag AND a.lifecycle_status='active'
          AND a.start_date<=CURRENT_DATE AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
        JOIN public.positions p ON p.position_id=a.position_id
        JOIN public.org_units o ON o.unit_id=a.org_unit_id AND o.is_active
        WHERE u.user_id=:user AND u.is_active
        ORDER BY a.is_primary DESC,a.start_date DESC,a.assignment_id DESC
    """), {"user": user_id}).mappings()]


def _author_assignment(conn, user_id: int, selected_id: int | None) -> dict[str, Any]:
    assignments = _active_assignments(conn, user_id)
    if selected_id is not None:
        selected = next((row for row in assignments if row["assignment_id"] == selected_id), None)
        if selected is None:
            raise HTTPException(403, "Selected assignment is not active for this employee")
        return selected
    if len(assignments) != 1:
        raise HTTPException(422, "Select one active author assignment")
    return assignments[0]


def _recipient(conn, user_id: int) -> dict[str, Any]:
    assignments = _active_assignments(conn, user_id)
    if not assignments:
        raise HTTPException(422, "Recipient must be an active employee with an assignment")
    return assignments[0]


def _memo(conn, memo_id: int, *, lock: bool = False) -> dict[str, Any]:
    row = conn.execute(text("SELECT * FROM public.internal_memos WHERE id=:id" +
                            (" FOR UPDATE" if lock else "")), {"id": memo_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "Memo not found")
    return dict(row)


def _can_read(conn, memo: dict[str, Any], user_id: int) -> bool:
    if memo["author_user_id"] == user_id:
        return True
    if memo["status"] != "SUBMITTED":
        return False
    if memo["recipient_user_id"] == user_id:
        return True
    # A submitted successor shares its source with that successor's recipient.
    return bool(conn.execute(text("""
        SELECT 1 FROM public.internal_memos successor
        WHERE successor.parent_memo_id=:id AND successor.status='SUBMITTED'
          AND successor.recipient_user_id=:user LIMIT 1
    """), {"id": memo["id"], "user": user_id}).first())


def _readable_incoming(conn, incoming_document_id: int, user: dict[str, Any]):
    try:
        return get_incoming_document_detail(conn, user=user, incoming_document_id=incoming_document_id)
    except (IncomingDocumentForbiddenError, IncomingDocumentNotFoundError):
        return None


def _detail(conn, memo: dict[str, Any], user_id: int, user: dict[str, Any] | None = None) -> dict[str, Any]:
    if not _can_read(conn, memo, user_id):
        raise HTTPException(403, "Memo is outside your route")
    result = {
        "id": memo["id"], "subject": memo["subject"], "body": memo["body"],
        "status": memo["status"], "author_user_id": memo["author_user_id"],
        "author_name": memo["author_name_snapshot"],
        "author_position": memo["author_position_snapshot"],
        "author_unit": memo["author_unit_snapshot"],
        "recipient_user_id": memo["recipient_user_id"],
        "recipient_name": memo["recipient_name_snapshot"],
        "recipient_position": memo["recipient_position_snapshot"],
        "created_at": memo["created_at"], "submitted_at": memo["submitted_at"],
        "parent_memo_id": memo["parent_memo_id"], "version": memo["version"],
        "incoming_document_id": None,
        "can_submit": memo["status"] == "DRAFT" and memo["author_user_id"] == user_id,
        "can_link": memo["status"] == "SUBMITTED" and user_id in (memo["author_user_id"], memo["recipient_user_id"]),
        "attachment": attachment_metadata(conn, int(memo["id"])),
    }
    if memo.get("incoming_document_id") is not None and user is not None:
        source = _readable_incoming(conn, int(memo["incoming_document_id"]), user)
        if source is not None:
            result["incoming_document_id"] = source.incoming_document_id
            result["incoming_registration_number"] = source.registration_number
    if memo["parent_memo_id"] is not None:
        parent = _memo(conn, memo["parent_memo_id"])
        if _can_read(conn, parent, user_id):
            result["parent"] = {"id": parent["id"], "subject": parent["subject"]}
    return result


@router.get("/recipients")
def recipients(q: str = Query(default="", max_length=120),
               user: dict[str, Any] = Depends(get_current_user)):
    with engine.connect() as conn:
        if not _active_assignments(conn, _uid(user)):
            raise HTTPException(403, "Employee account required")
        rows = conn.execute(text("""
            SELECT DISTINCT ON (u.user_id) u.user_id,e.full_name,
                   p.name AS position_name,o.name AS unit_name
            FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active
            JOIN public.person_assignments a ON a.person_id=e.person_id
              AND a.active_flag AND a.lifecycle_status='active'
              AND a.start_date<=CURRENT_DATE AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
            JOIN public.positions p ON p.position_id=a.position_id
            JOIN public.org_units o ON o.unit_id=a.org_unit_id AND o.is_active
            WHERE u.is_active AND u.user_id<>:actor AND e.full_name ILIKE :search
            ORDER BY u.user_id,a.is_primary DESC,a.start_date DESC
            LIMIT 30
        """), {"actor": _uid(user), "search": f"%{q.strip()}%"}).mappings().all()
        return {"items": [dict(row) for row in rows]}


@router.get("")
def list_memos(response: Response, box: str = Query(default="all"),
               user: dict[str, Any] = Depends(get_current_user)):
    if box not in {"all", "outgoing", "incoming", "linked"}:
        raise HTTPException(422, "Invalid memo box")
    _no_store(response)
    user_id = _uid(user)
    predicate = {
        "outgoing": "m.author_user_id=:user",
        "incoming": "m.status='SUBMITTED' AND m.recipient_user_id=:user",
        "linked": "m.status='SUBMITTED' AND EXISTS (SELECT 1 FROM public.internal_memos successor WHERE successor.parent_memo_id=m.id AND successor.status='SUBMITTED' AND successor.recipient_user_id=:user)",
        "all": "m.author_user_id=:user OR (m.status='SUBMITTED' AND (m.recipient_user_id=:user OR EXISTS (SELECT 1 FROM public.internal_memos successor WHERE successor.parent_memo_id=m.id AND successor.status='SUBMITTED' AND successor.recipient_user_id=:user)))",
    }[box]
    with engine.connect() as conn:
        rows = conn.execute(text(f"""
            SELECT m.id,m.subject,m.status,m.author_name_snapshot AS author_name,
                   m.recipient_name_snapshot AS recipient_name,m.parent_memo_id,
                   m.created_at,m.submitted_at
            FROM public.internal_memos m WHERE {predicate}
            ORDER BY COALESCE(m.submitted_at,m.created_at) DESC,m.id DESC LIMIT 200
        """), {"user": user_id}).mappings().all()
        return {"items": [dict(row) for row in rows]}


@router.post("")
def create_memo(body: MemoCreateIn, response: Response,
                user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    if actor == body.recipient_user_id:
        raise HTTPException(422, "Author and recipient must differ")
    with engine.begin() as conn:
        memo_id = _create_memo(conn, body, actor, user)
        return _detail(conn, _memo(conn, memo_id), actor, user)


def _create_memo(conn, body: MemoCreateIn, actor: int,
                 user: dict[str, Any],
                 attachment: tuple[str, bytes, str] | None = None) -> int:
    if actor == body.recipient_user_id:
        raise HTTPException(422, "Author and recipient must differ")
    author = _author_assignment(conn, actor, body.author_assignment_id)
    recipient = _recipient(conn, body.recipient_user_id)
    incoming_document_id = body.incoming_document_id
    if body.parent_memo_id is not None:
        parent = _memo(conn, body.parent_memo_id)
        if parent["status"] != "SUBMITTED" or actor not in (parent["author_user_id"], parent["recipient_user_id"]):
            raise HTTPException(403, "Linked memo must be a submitted memo in your route")
        parent_source_id = parent.get("incoming_document_id")
        if incoming_document_id is not None and parent_source_id is not None and incoming_document_id != parent_source_id:
            raise HTTPException(422, "Linked memo must keep its parent's incoming letter")
        incoming_document_id = incoming_document_id or parent_source_id
    if incoming_document_id is not None:
        source = _readable_incoming(conn, int(incoming_document_id), user)
        if source is None:
            raise HTTPException(403, "Incoming letter is unavailable")
        if source.document_type_code != "LETTER":
            raise HTTPException(422, "Source must be an incoming letter")
    memo_id = int(conn.execute(text("""
        INSERT INTO public.internal_memos
          (author_user_id,author_employee_id,author_person_id,author_assignment_id,
           author_name_snapshot,author_position_snapshot,author_unit_snapshot,
           recipient_user_id,recipient_name_snapshot,recipient_position_snapshot,
           subject,body,parent_memo_id,incoming_document_id)
        VALUES (:author_user,:employee,:person,:assignment,:author_name,:author_position,
                :author_unit,:recipient_user,:recipient_name,:recipient_position,
                :subject,:body,:parent,:incoming_document_id)
        RETURNING id
    """), {
        "author_user": actor, "employee": author["employee_id"],
        "person": author["person_id"], "assignment": author["assignment_id"],
        "author_name": author["full_name"], "author_position": author["position_name"],
        "author_unit": author["unit_name"], "recipient_user": body.recipient_user_id,
        "recipient_name": recipient["full_name"], "recipient_position": recipient["position_name"],
        "subject": body.subject, "body": body.body, "parent": body.parent_memo_id,
        "incoming_document_id": incoming_document_id,
    }).scalar_one())
    if attachment is not None:
        store_attachment(conn, memo_id, attachment)
    conn.execute(text("""
        INSERT INTO public.internal_memo_events(memo_id,action,actor_user_id,details)
        VALUES (:id,'CREATED',:actor,CAST(:details AS jsonb))
    """), {"id": memo_id, "actor": actor,
           "details": json.dumps({"parent_memo_id": body.parent_memo_id,
                                  "incoming_document_id": incoming_document_id,
                                  "attachment_sha256": attachment[2] if attachment else None})})
    return memo_id


@router.post("/with-attachment")
async def create_memo_with_attachment(response: Response,
                                      recipient_user_id: int = Form(...),
                                      subject: str = Form(...), body: str = Form(...),
                                      parent_memo_id: int | None = Form(default=None),
                                      incoming_document_id: int | None = Form(default=None),
                                      author_assignment_id: int | None = Form(default=None),
                                      file: UploadFile = File(...),
                                      user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    memo = MemoCreateIn(recipient_user_id=recipient_user_id, subject=subject, body=body,
                        parent_memo_id=parent_memo_id, author_assignment_id=author_assignment_id,
                        incoming_document_id=incoming_document_id)
    attachment = await read_docx(file)
    actor = _uid(user)
    with engine.begin() as conn:
        memo_id = _create_memo(conn, memo, actor, user, attachment)
        return _detail(conn, _memo(conn, memo_id), actor, user)


@router.get("/{memo_id}")
def get_memo(memo_id: int, response: Response,
             user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    with engine.connect() as conn:
        return _detail(conn, _memo(conn, memo_id), _uid(user), user)


@router.get("/by-incoming/{incoming_document_id}")
def list_memos_for_incoming(incoming_document_id: int, response: Response,
                            user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    with engine.connect() as conn:
        if _readable_incoming(conn, incoming_document_id, user) is None:
            raise HTTPException(403, "Incoming letter is unavailable")
        rows = conn.execute(text("""
            SELECT id, subject, status, author_user_id, recipient_user_id,
                   author_name_snapshot AS author_name,
                   recipient_name_snapshot AS recipient_name, created_at
            FROM public.internal_memos WHERE incoming_document_id=:id
            ORDER BY created_at DESC, id DESC
        """), {"id": incoming_document_id}).mappings()
        return {"items": [dict(row) for row in rows if _can_read(conn, dict(row), _uid(user))]}


@router.put("/{memo_id}/attachment")
async def replace_memo_attachment(memo_id: int, response: Response,
                                  file: UploadFile = File(...),
                                  user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    attachment = await read_docx(file)
    actor = _uid(user)
    with engine.begin() as conn:
        memo = _memo(conn, memo_id, lock=True)
        if memo["author_user_id"] != actor or memo["status"] != "DRAFT":
            raise HTTPException(403, "Only the author may change a draft attachment")
        store_attachment(conn, memo_id, attachment)
        conn.execute(text("UPDATE public.internal_memos SET version=version+1,updated_at=now() WHERE id=:id"),
                     {"id": memo_id})
        return _detail(conn, _memo(conn, memo_id), actor, user)


@router.delete("/{memo_id}/attachment")
def remove_memo_attachment(memo_id: int, response: Response,
                           user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        memo = _memo(conn, memo_id, lock=True)
        if memo["author_user_id"] != actor or memo["status"] != "DRAFT":
            raise HTTPException(403, "Only the author may change a draft attachment")
        deleted = conn.execute(text("DELETE FROM public.internal_memo_attachments WHERE memo_id=:id"),
                               {"id": memo_id}).rowcount
        if deleted:
            conn.execute(text("UPDATE public.internal_memos SET version=version+1,updated_at=now() WHERE id=:id"),
                         {"id": memo_id})
        return _detail(conn, _memo(conn, memo_id), actor, user)


@router.get("/{memo_id}/attachment/file")
def download_memo_attachment(memo_id: int, user: dict[str, Any] = Depends(get_current_user)):
    actor = _uid(user)
    with engine.connect() as conn:
        memo = _memo(conn, memo_id)
        if not _can_read(conn, memo, actor):
            raise HTTPException(403, "Memo is outside your route")
        name, content = file_bytes(conn, memo_id)
    return Response(content=content, media_type=DOCX_CONTENT_TYPE, headers={
        "Cache-Control": "private, no-store", "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
    })


@router.post("/{memo_id}/submit")
def submit_memo(memo_id: int, response: Response,
                user: dict[str, Any] = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        memo = _memo(conn, memo_id, lock=True)
        if memo["author_user_id"] != actor:
            raise HTTPException(403, "Only the author may submit this memo")
        if memo["status"] == "SUBMITTED":
            return _detail(conn, memo, actor, user)
        # Recheck the recipient at send time. A draft cannot enter an inactive inbox.
        _recipient(conn, memo["recipient_user_id"])
        conn.execute(text("""
            UPDATE public.internal_memos SET status='SUBMITTED',submitted_at=now(),
              updated_at=now(),version=version+1 WHERE id=:id
        """), {"id": memo_id})
        conn.execute(text("""
            INSERT INTO public.internal_memo_events(memo_id,action,actor_user_id,details)
            VALUES (:id,'SUBMITTED',:actor,CAST(:details AS jsonb))
        """), {"id": memo_id, "actor": actor,
               "details": json.dumps({"recipient_user_id": memo["recipient_user_id"]})})
        if memo["parent_memo_id"] is not None:
            conn.execute(text("""
                INSERT INTO public.internal_memo_events(memo_id,action,actor_user_id,details)
                VALUES (:parent,'LINK_SHARED',:actor,CAST(:details AS jsonb))
            """), {"parent": memo["parent_memo_id"], "actor": actor,
                   "details": json.dumps({"successor_id": memo_id,
                                          "recipient_user_id": memo["recipient_user_id"]})})
        return _detail(conn, _memo(conn, memo_id), actor, user)
