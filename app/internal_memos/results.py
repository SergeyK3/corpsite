"""Immutable DOCX draft results with the same task access rule for cards and files."""
from __future__ import annotations

import hashlib
from io import BytesIO
from urllib.parse import quote
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.internal_memos.resolutions import _task
from app.internal_memos.router import _no_store, _uid
from app.operational_orders.permissions import can_create_intake, can_read_workspace
from app.operational_orders.scope import assert_submitting_unit_in_scope
from app.operational_orders.errors import OperationalOrderForbiddenError
from app.operational_orders.services import draft_intake_service as order_intake

task_result_router = APIRouter(prefix="/api/internal-memo-tasks", tags=["internal-memo-task-results"])
result_router = APIRouter(prefix="/api/internal-memo-task-results", tags=["internal-memo-task-results"])
DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_BYTES = 10 * 1024 * 1024
KINDS = {"LETTER_DRAFT": 1, "REGULATION_DRAFT": 2, "ORDER_DRAFT": 2}
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_text(content: bytes) -> str:
    try:
        with ZipFile(BytesIO(content)) as archive:
            root = ElementTree.fromstring(archive.read("word/document.xml"))
        paragraphs = ["".join(node.itertext()).strip() for node in root.iter(f"{WORD_NS}p")]
        text_value = "\n".join(item for item in paragraphs if item)
    except (BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise HTTPException(422, "Order draft DOCX cannot be read") from exc
    if not text_value:
        raise HTTPException(422, "Order draft DOCX has no text")
    return text_value


def _metadata(row, conn=None) -> dict:
    metadata = {
        "id": row["id"], "task_id": row["task_id"], "kind": row["kind"],
        "status": row["status"], "related_result_id": row["related_result_id"],
        "file_name": row["file_name"], "content_type": row["content_type"],
        "byte_size": row["byte_size"], "sha256": row["sha256"],
        "created_by_user_id": row["created_by_user_id"], "created_at": row["created_at"],
    }
    if conn is not None and row["kind"] == "ORDER_DRAFT":
        link = conn.execute(text("""
            SELECT l.workspace_id,l.regulation_result_id,d.id AS document_id,
                   d.status AS order_status,d.registration_number,d.registration_date
            FROM public.internal_memo_order_workspace_links l
            LEFT JOIN public.operational_order_documents d ON d.workspace_id=l.workspace_id
            WHERE l.order_result_id=:result
            ORDER BY d.id DESC LIMIT 1
        """), {"result": row["id"]}).mappings().first()
        metadata["order_link"] = dict(link) if link else None
    return metadata


def _result(conn, result_id: int, actor: int, *, with_content: bool = False):
    fields = "*" if with_content else "id,task_id,kind,status,related_result_id,file_name,content_type,byte_size,sha256,created_by_user_id,created_at"
    row = conn.execute(text(f"SELECT {fields} FROM public.internal_memo_task_results WHERE id=:id"),
                       {"id": result_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "Result not found")
    _task(conn, row["task_id"], actor)
    return row


@task_result_router.get("/{task_id}/results")
def list_task_results(task_id: int, response: Response,
                      user: dict = Depends(get_current_user)):
    _no_store(response)
    with engine.connect() as conn:
        _task(conn, task_id, _uid(user))
        rows = conn.execute(text("""
            SELECT id,task_id,kind,status,related_result_id,file_name,content_type,
                   byte_size,sha256,created_by_user_id,created_at
            FROM public.internal_memo_task_results WHERE task_id=:task ORDER BY id
        """), {"task": task_id}).mappings().all()
        return {"items": [_metadata(row, conn) for row in rows]}


@task_result_router.post("/{task_id}/results/{kind}")
async def upload_task_result(task_id: int, kind: str, response: Response,
                             file: UploadFile = File(...),
                             related_result_id: int | None = Form(default=None),
                             user: dict = Depends(get_current_user)):
    _no_store(response)
    if kind not in KINDS:
        raise HTTPException(422, "Unknown result kind")
    name = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not name or len(name) > 255 or not name.lower().endswith(".docx"):
        raise HTTPException(422, "A DOCX file name is required")
    content = await file.read(MAX_BYTES + 1)
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(413, "DOCX file exceeds the 10 MB limit")
    try:
        with ZipFile(BytesIO(content)) as archive:
            names = set(archive.namelist())
            if not {"[Content_Types].xml", "word/document.xml"}.issubset(names):
                raise HTTPException(422, "Invalid DOCX document")
    except BadZipFile as exc:
        raise HTTPException(422, "Invalid DOCX document") from exc
    digest = hashlib.sha256(content).hexdigest()
    actor = _uid(user)
    with engine.begin() as conn:
        task = _task(conn, task_id, actor, lock=True)
        if task["responsible_user_id"] != actor or task["ordinal"] != KINDS[kind]:
            raise HTTPException(403, "Only the responsible person may add this task result")
        if kind == "ORDER_DRAFT":
            if related_result_id is None:
                raise HTTPException(422, "The order draft must link to its regulation")
            related = conn.execute(text("""
                SELECT id FROM public.internal_memo_task_results
                WHERE id=:id AND task_id=:task AND kind='REGULATION_DRAFT'
            """), {"id": related_result_id, "task": task_id}).first()
            if related is None:
                raise HTTPException(422, "Linked regulation draft not found in this task")
        elif related_result_id is not None:
            raise HTTPException(422, "Only an order draft may link to a regulation")
        existing = conn.execute(text("""
            SELECT id,task_id,kind,status,related_result_id,file_name,content_type,
                   byte_size,sha256,created_by_user_id,created_at
            FROM public.internal_memo_task_results WHERE task_id=:task AND kind=:kind
        """), {"task": task_id, "kind": kind}).mappings().first()
        if existing:
            if existing["sha256"] == digest and existing["related_result_id"] == related_result_id:
                return _metadata(existing, conn)
            raise HTTPException(409, "A different draft result is already linked to this task")
        row = conn.execute(text("""
            INSERT INTO public.internal_memo_task_results
              (task_id,kind,related_result_id,file_name,content_type,byte_size,
               sha256,file_content,created_by_user_id)
            VALUES (:task,:kind,:related,:name,:mime,:size,:sha,:content,:actor)
            RETURNING id,task_id,kind,status,related_result_id,file_name,content_type,
                      byte_size,sha256,created_by_user_id,created_at
        """), {"task": task_id, "kind": kind, "related": related_result_id,
               "name": name, "mime": DOCX_CONTENT_TYPE, "size": len(content),
               "sha": digest, "content": content, "actor": actor}).mappings().one()
        return _metadata(row, conn)


class OrderWorkspaceLinkIn(BaseModel):
    workspace_id: int = Field(ge=1)
    order_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    regulation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


@result_router.post("/{result_id}/order-workspace-link")
def link_order_workspace(result_id: int, body: OrderWorkspaceLinkIn, response: Response,
                         user: dict = Depends(get_current_user)):
    """Declare the exact immutable DOCX sources of an own, new order workspace."""
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        result = _result(conn, result_id, actor)
        task = _task(conn, result["task_id"], actor, lock=True)
        if result["kind"] != "ORDER_DRAFT" or task["ordinal"] != 2:
            raise HTTPException(422, "An order draft from task 2 is required")
        if task["responsible_user_id"] != actor:
            raise HTTPException(403, "Only the responsible person may link an order")
        regulation = conn.execute(text("""
            SELECT id,sha256 FROM public.internal_memo_task_results
            WHERE id=:id AND task_id=:task AND kind='REGULATION_DRAFT'
        """), {"id": result["related_result_id"], "task": task["id"]}).mappings().first()
        if regulation is None or result["sha256"] != body.order_sha256 or regulation["sha256"] != body.regulation_sha256:
            raise HTTPException(409, "Checked DOCX sources do not match")
        workspace = conn.execute(text("""
            SELECT workspace_id,stage,record_creator_user_id,content_author_type,
                   content_author_reference
            FROM public.operational_order_draft_workspaces WHERE workspace_id=:id FOR UPDATE
        """), {"id": body.workspace_id}).mappings().first()
        if workspace is None:
            raise HTTPException(404, "Order workspace not found")
        if workspace["record_creator_user_id"] != actor or workspace["content_author_type"] != "PERSON" or workspace["content_author_reference"] != str(actor):
            raise HTTPException(403, "Order workspace must belong to the responsible author")
        existing = conn.execute(text("""
            SELECT order_result_id,workspace_id FROM public.internal_memo_order_workspace_links
            WHERE order_result_id=:result OR workspace_id=:workspace
        """), {"result": result_id, "workspace": body.workspace_id}).mappings().first()
        if existing:
            if existing["order_result_id"] == result_id and existing["workspace_id"] == body.workspace_id:
                return _metadata(result, conn)
            raise HTTPException(409, "A different order workspace is already linked")
        if workspace["stage"] != "SUBMITTED":
            raise HTTPException(409, "Link the checked sources before order intake advances")
        conn.execute(text("""
            INSERT INTO public.internal_memo_order_workspace_links
              (order_result_id,regulation_result_id,workspace_id,linked_by_user_id)
            VALUES (:result,:regulation,:workspace,:actor)
        """), {"result": result_id, "regulation": regulation["id"],
               "workspace": body.workspace_id, "actor": actor})
        return _metadata(result, conn)


@result_router.post("/{result_id}/create-order-workspace")
def create_order_workspace_from_result(result_id: int, response: Response,
                                       user: dict = Depends(get_current_user)):
    """Create a linked working project from the immutable order and regulation results."""
    _no_store(response)
    actor = _uid(user)
    if not can_create_intake(user):
        raise HTTPException(403, "Order intake permission is required")
    lock_key = 721300000 + result_id
    with engine.connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": lock_key})
        try:
            result = _result(lock_conn, result_id, actor, with_content=True)
            task = _task(lock_conn, result["task_id"], actor)
            if result["kind"] != "ORDER_DRAFT" or task["ordinal"] != 2:
                raise HTTPException(422, "A task-2 order draft is required")
            if task["responsible_user_id"] != actor:
                raise HTTPException(403, "Only the responsible person may create this project")
            existing = lock_conn.execute(text("""
                SELECT l.workspace_id,d.id AS document_id,d.status AS document_status
                FROM public.internal_memo_order_workspace_links l
                LEFT JOIN public.operational_order_documents d ON d.workspace_id=l.workspace_id
                WHERE l.order_result_id=:result ORDER BY d.id DESC LIMIT 1
            """), {"result": result_id}).mappings().first()
            if existing:
                _ensure_memo_order_project(lock_conn, result, task, actor, existing["workspace_id"])
                return {"workspace_id": existing["workspace_id"],
                        "document_id": existing["document_id"],
                        "document_status": existing["document_status"], "created": False}
            regulation = lock_conn.execute(text("""
                SELECT * FROM public.internal_memo_task_results
                WHERE id=:id AND task_id=:task AND kind='REGULATION_DRAFT'
            """), {"id": result["related_result_id"], "task": task["id"]}).mappings().first()
            if regulation is None:
                raise HTTPException(422, "Linked regulation draft is missing")
            from app.internal_memos.router import _active_assignments
            assignments = _active_assignments(lock_conn, actor)
            if not assignments:
                raise HTTPException(403, "An active employee assignment is required")
            unit_id = int(assignments[0]["org_unit_id"])
            try:
                assert_submitting_unit_in_scope(user, unit_id)
            except OperationalOrderForbiddenError as exc:
                raise HTTPException(403, str(exc)) from exc
            memo = lock_conn.execute(text("""
                SELECT * FROM public.internal_memos WHERE id=:id
            """), {"id": task["memo_id"]}).mappings().one()
            source_id = memo["parent_memo_id"] or memo["id"]
            source = lock_conn.execute(text("""
                SELECT * FROM public.internal_memos WHERE id=:id
            """), {"id": source_id}).mappings().one()
            title = str(result["file_name"]).rsplit(".", 1)[0].strip()
            draft_text = _docx_text(bytes(result["file_content"]))
            workspace = order_intake.create_submission(
                initiator_type="PERSON", initiator_reference=str(source["author_user_id"]),
                initiator_display_name=source["author_name_snapshot"],
                content_author_type="PERSON", content_author_reference=str(actor),
                content_author_display_name=task["responsible_name_snapshot"],
                submitting_org_unit_id=unit_id, record_creator_user_id=actor,
                blocks=[
                    {"locale": "ru", "block_type": "TITLE", "submitted_text": title,
                     "sequence": 1, "source_type": "IMPORTED"},
                    {"locale": "ru", "block_type": "BODY", "submitted_text": draft_text,
                     "sequence": 1, "source_type": "IMPORTED"},
                ], proposed_title=title, source_language="ru", required_locales=["ru", "kk"],
                proposed_signer_type="PERSON", proposed_signer_reference=str(task["director_user_id"]),
                proposed_signer_display_name=memo["recipient_name_snapshot"],
            )
            workspace_id = int(workspace["workspace"]["workspace_id"])
            link_order_workspace(result_id, OrderWorkspaceLinkIn(
                workspace_id=workspace_id, order_sha256=result["sha256"],
                regulation_sha256=regulation["sha256"]), Response(), user)
            _ensure_memo_order_project(lock_conn, result, task, actor, workspace_id)
            return {"workspace_id": workspace_id, "document_id": None,
                    "document_status": None, "created": True}
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": lock_key})


def _ensure_memo_order_project(conn, result: dict, task: dict, actor: int, workspace_id: int) -> None:
    """Seed workflow rows from the immutable sources, also repairing an older link."""
    with engine.begin() as write_conn:
        regulation = write_conn.execute(text("""
            SELECT id,file_name,sha256,file_content FROM public.internal_memo_task_results
            WHERE id=:id AND task_id=:task AND kind='REGULATION_DRAFT'
        """), {"id": result["related_result_id"], "task": task["id"]}).mappings().one()
        memo = write_conn.execute(text("""
            SELECT m.parent_memo_id,
                   COALESCE(parent.incoming_document_id,m.incoming_document_id) AS incoming_document_id
            FROM public.internal_memos m
            LEFT JOIN public.internal_memos parent ON parent.id=m.parent_memo_id
            WHERE m.id=:id
        """),
                                  {"id": task["memo_id"]}).mappings().one()
        write_conn.execute(text("""
            INSERT INTO public.operational_order_memo_projects
              (workspace_id,order_result_id,regulation_result_id,memo_id,task_id,
               preparer_user_id,created_by_user_id,basis_type_code,basis_incoming_document_id)
            VALUES (:workspace,:order_result,:regulation,:memo,:task,:actor,:actor,'WRITTEN_INSTRUCTION',:incoming)
            ON CONFLICT (workspace_id) DO NOTHING
        """), {"workspace": workspace_id, "order_result": result["id"],
               "regulation": regulation["id"], "memo": task["memo_id"],
               "task": task["id"], "actor": actor,
               "incoming": memo["incoming_document_id"]})
        write_conn.execute(text("""
            INSERT INTO public.operational_order_memo_material_versions
              (workspace_id,version_no,order_file_name,order_sha256,order_content,
               regulation_file_name,regulation_sha256,regulation_content,created_by_user_id)
            SELECT :workspace,1,:order_name,:order_sha,:order_content,
                   :reg_name,:reg_sha,:reg_content,:actor
            WHERE NOT EXISTS (SELECT 1 FROM public.operational_order_memo_material_versions
                              WHERE workspace_id=:workspace)
        """), {"workspace": workspace_id, "order_name": result["file_name"],
               "order_sha": str(result["sha256"]).strip(), "order_content": bytes(result["file_content"]),
               "reg_name": regulation["file_name"], "reg_sha": str(regulation["sha256"]).strip(),
               "reg_content": bytes(regulation["file_content"]), "actor": actor})


def _workspace_sources(conn, workspace_id: int, user: dict) -> dict:
    workspace = conn.execute(text("""
        SELECT workspace_id,submitting_org_unit_id,record_creator_user_id
        FROM public.operational_order_draft_workspaces WHERE workspace_id=:id
    """), {"id": workspace_id}).mappings().first()
    if workspace is None:
        raise HTTPException(404, "Order workspace not found")
    if not can_read_workspace(user, dict(workspace)):
        raise HTTPException(403, "Order workspace is outside your scope")
    row = conn.execute(text("""
        SELECT l.order_result_id,l.regulation_result_id,o.file_name AS order_file_name,
               o.sha256 AS order_sha256,r.file_name AS regulation_file_name,
               r.sha256 AS regulation_sha256,t.id AS task_id,z.memo_id,m.parent_memo_id,
               COALESCE(p.basis_incoming_document_id,parent.incoming_document_id,
                        m.incoming_document_id) AS incoming_document_id
        FROM public.internal_memo_order_workspace_links l
        JOIN public.internal_memo_task_results o ON o.id=l.order_result_id
        JOIN public.internal_memo_task_results r ON r.id=l.regulation_result_id
        JOIN public.internal_memo_resolution_tasks t ON t.id=o.task_id
        JOIN public.internal_memo_resolutions z ON z.id=t.resolution_id
        JOIN public.internal_memos m ON m.id=z.memo_id
        LEFT JOIN public.internal_memos parent ON parent.id=m.parent_memo_id
        LEFT JOIN public.operational_order_memo_projects p ON p.workspace_id=l.workspace_id
        WHERE l.workspace_id=:id
    """), {"id": workspace_id}).mappings().first()
    if row is None:
        row = conn.execute(text("""
            SELECT p.order_result_id,p.regulation_result_id,
                   NULL::text AS order_file_name,NULL::text AS order_sha256,
                   NULL::text AS regulation_file_name,NULL::text AS regulation_sha256,
                   p.task_id,p.memo_id,m.parent_memo_id,
                   COALESCE(p.basis_incoming_document_id,parent.incoming_document_id,
                            m.incoming_document_id) AS incoming_document_id
            FROM public.operational_order_memo_projects p
            LEFT JOIN public.internal_memos m ON m.id=p.memo_id
            LEFT JOIN public.internal_memos parent ON parent.id=m.parent_memo_id
            WHERE p.workspace_id=:id
        """), {"id": workspace_id}).mappings().first()
        if row is None:
            raise HTTPException(404, "Order project source not found")
    source = dict(row)
    if source["task_id"] is not None:
        try:
            _task(conn, source["task_id"], _uid(user))
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            source["task_id"] = None
    return source


@result_router.get("/order-workspaces/{workspace_id}/sources")
def get_order_workspace_sources(workspace_id: int, response: Response,
                                user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        source = _workspace_sources(conn, workspace_id, user)
        from app.internal_memos.router import _can_read, _memo
        memo_id = source["memo_id"]
        source["memo_id"] = memo_id if memo_id and _can_read(conn, _memo(conn, memo_id), actor) else None
        parent_id = source["parent_memo_id"]
        source["source_memo_id"] = parent_id if parent_id and _can_read(conn, _memo(conn, parent_id), actor) else None
        del source["parent_memo_id"]
        incoming_id = source.pop("incoming_document_id")
        if incoming_id is not None:
            from app.incoming_information.application.query_service import get_incoming_document_detail
            from app.incoming_information.domain.errors import IncomingInformationError
            try:
                incoming = get_incoming_document_detail(
                    conn, user=user, incoming_document_id=int(incoming_id),
                )
            except IncomingInformationError:
                source["source_incoming_document"] = None
            else:
                source["source_incoming_document"] = {
                    "incoming_document_id": incoming.incoming_document_id,
                    "href": f"/directory/incoming-information/documents/{incoming.incoming_document_id}",
                    "registration_number": incoming.registration_number,
                    "document_type_label": incoming.document_type_label,
                    "summary": incoming.summary,
                }
        else:
            source["source_incoming_document"] = None
        return source


@result_router.get("/order-workspaces/{workspace_id}/sources/{kind}/file")
def download_order_workspace_source(workspace_id: int, kind: str,
                                    user: dict = Depends(get_current_user)):
    if kind not in {"order", "regulation"}:
        raise HTTPException(404, "Source file not found")
    with engine.connect() as conn:
        source = _workspace_sources(conn, workspace_id, user)
        result_id = source["order_result_id" if kind == "order" else "regulation_result_id"]
        if result_id is None:
            raise HTTPException(404, "Source file not found")
        row = conn.execute(text("""
            SELECT file_name,file_content FROM public.internal_memo_task_results WHERE id=:id
        """), {"id": result_id}).mappings().one()
    return Response(content=bytes(row["file_content"]), media_type=DOCX_CONTENT_TYPE, headers={
        "Cache-Control": "private, no-store", "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['file_name'])}",
    })


@result_router.get("/{result_id}")
def get_task_result(result_id: int, response: Response,
                    user: dict = Depends(get_current_user)):
    _no_store(response)
    with engine.connect() as conn:
        return _metadata(_result(conn, result_id, _uid(user)), conn)


@result_router.get("/{result_id}/file")
def download_task_result(result_id: int, user: dict = Depends(get_current_user)):
    with engine.connect() as conn:
        row = _result(conn, result_id, _uid(user), with_content=True)
        content = bytes(row["file_content"])
        filename = row["file_name"]
    return Response(content=content, media_type=DOCX_CONTENT_TYPE, headers={
        "Cache-Control": "private, no-store",
        "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
    })
