"""Versioned review and execution control for orders sourced from memo task results."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text

from app.auth import get_current_user
from app.incoming_information.application.query_service import (
    get_incoming_document_detail, list_incoming_documents,
)
from app.incoming_information.domain.errors import IncomingInformationError
from app.db.engine import engine
from app.internal_memos.order_clauses import binding_state, extract_clauses
from app.internal_memos.results import DOCX_CONTENT_TYPE, MAX_BYTES, _docx_text
from app.internal_memos.router import _active_assignments, _no_store, _uid
from app.operational_orders.permissions import can_read_workspace, can_create_intake
from app.operational_orders.scope import resolve_user_scope_unit_ids, assert_submitting_unit_in_scope
from app.operational_orders.errors import OperationalOrderForbiddenError
from app.operational_orders.services.publication_service import get_approved_effective_date
from app.operational_orders.services import draft_intake_service as intake_svc
from app.operational_orders.services import editorial_workflow_service as editorial_svc
from app.db.models.operational_orders import (
    AUDIT_ACTION_BLOCK_ADDED, AUDIT_ACTION_EFFECTIVE_TEXT_CHANGED,
    PROVENANCE_ACTION_BLOCK_ADD, PROVENANCE_ACTION_EFFECTIVE_EDIT,
    STALENESS_CURRENT,
)

router = APIRouter(prefix="/api/memo-order-workspaces", tags=["memo-order-workflow"])

BASIS_TYPE_CODES = {
    "SERVICE_MEMO", "INCOMING_DOCUMENT", "PRESENTATION", "INSPECTION_ACT",
    "COMMISSION_PROTOCOL", "APPLICATION", "WRITTEN_INSTRUCTION",
    "APPROVED_PLAN_EVENT", "OTHER_DOCUMENTED",
}


def _project(conn, workspace_id: int) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT p.*,w.stage AS workspace_stage,w.version AS workspace_version,w.proposed_title,
               w.submitting_org_unit_id,w.record_creator_user_id,
               d.id AS document_id,d.status AS document_status,d.signed_at,d.registered_at,
               d.published_at,d.version AS document_version,m.recipient_user_id AS director_user_id,
               COALESCE(parent_memo.incoming_document_id,m.incoming_document_id)
                   AS memo_incoming_document_id,
               COALESCE(pe.full_name,pu.full_name) AS preparer_name
        FROM public.operational_order_memo_projects p
        JOIN public.operational_order_draft_workspaces w ON w.workspace_id=p.workspace_id
        LEFT JOIN public.internal_memos m ON m.id=p.memo_id
        LEFT JOIN public.internal_memos parent_memo ON parent_memo.id=m.parent_memo_id
        JOIN public.users pu ON pu.user_id=p.preparer_user_id
        LEFT JOIN public.employees pe ON pe.employee_id=pu.employee_id
        LEFT JOIN public.operational_order_documents d ON d.workspace_id=p.workspace_id
        WHERE p.workspace_id=:id
    """), {"id": workspace_id}).mappings().first()
    if not row:
        raise HTTPException(404, "Memo order project not found")
    return dict(row)


def _can_read(conn, project: dict[str, Any], user: dict) -> bool:
    actor = _uid(user)
    try:
        if can_read_workspace(user, project):
            return True
    except OperationalOrderForbiddenError:
        pass
    if actor in (project["preparer_user_id"], project["director_user_id"]):
        return True
    return bool(conn.execute(text("""
        SELECT 1 FROM public.operational_order_memo_visas v
        JOIN public.operational_order_memo_approval_rounds r ON r.id=v.round_id
        WHERE r.workspace_id=:id AND v.reviewer_user_id=:actor
        UNION ALL
        SELECT 1 FROM public.operational_order_memo_control_items c
        WHERE c.workspace_id=:id AND :actor IN (c.executor_user_id,c.controller_user_id)
        LIMIT 1
    """), {"id": project["workspace_id"], "actor": actor}).first())


def _readable_project(conn, workspace_id: int, user: dict) -> dict[str, Any]:
    project = _project(conn, workspace_id)
    if not _can_read(conn, project, user):
        raise HTTPException(403, "Order project is outside your scope")
    return project


def _require_preparer(project: dict[str, Any], actor: int) -> None:
    if project["preparer_user_id"] != actor:
        raise HTTPException(403, "Only the assigned preparer may change this order")


def _require_editable(project: dict[str, Any], *, materials: bool = False) -> None:
    if project["document_status"] in {"SIGNED", "REGISTERED", "PUBLISHED", "VOIDED"}:
        raise HTTPException(409, "A signed order cannot be changed")
    if materials and project["document_id"] is not None:
        raise HTTPException(409, "Official snapshot is frozen; create a new revision through the standard order workflow")


def _current_material(conn, workspace_id: int) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT * FROM public.operational_order_memo_material_versions
        WHERE workspace_id=:id ORDER BY version_no DESC LIMIT 1
    """), {"id": workspace_id}).mappings().first()
    if row is None:
        raise HTTPException(409, "Order material version is missing")
    return dict(row)


def _clause_source(conn, project: dict[str, Any]) -> dict[str, Any]:
    """The version currently editable or awaiting a signature."""
    document_id = project.get("document_id")
    if document_id:
        if project["document_status"] in {"SIGNED", "REGISTERED", "PUBLISHED"}:
            version_id = conn.execute(text("""
                SELECT a.document_version_id
                FROM public.operational_order_signing_attestations a
                WHERE a.document_id=:id
            """), {"id": document_id}).scalar_one()
        else:
            version_id = conn.execute(text("""
                SELECT id FROM public.operational_order_document_versions
                WHERE document_id=:id AND is_current
            """), {"id": document_id}).scalar_one()
        texts = conn.execute(text("""
            SELECT official_text FROM public.operational_order_document_localizations
            WHERE document_version_id=:version AND locale='ru' AND block_type='BODY'
            ORDER BY sequence,id
        """), {"version": version_id}).scalars().all()
        kind = "DOCUMENT"
    else:
        version_id = int(project["workspace_version"])
        texts = conn.execute(text("""
            SELECT COALESCE(workspace_effective_text,submitted_text)
            FROM public.operational_order_draft_blocks
            WHERE workspace_id=:workspace AND locale='ru' AND block_type='BODY'
            ORDER BY sequence,block_id
        """), {"workspace": project["workspace_id"]}).scalars().all()
        kind = "WORKSPACE"
    return {"kind": kind, "id": int(version_id), "clauses": extract_clauses([str(value) for value in texts])}


def _latest_clause_binding(conn, item_id: int) -> dict[str, Any] | None:
    row = conn.execute(text("""
        SELECT id,version_kind,version_id,clause_number,clause_text,created_at
        FROM public.operational_order_memo_control_clause_bindings
        WHERE item_id=:id ORDER BY id DESC LIMIT 1
    """), {"id": item_id}).mappings().first()
    return dict(row) if row else None


def _validate_clause_selection(source: dict[str, Any], body: Any) -> dict[str, str]:
    if body.version_kind != source["kind"] or body.version_id != source["id"]:
        raise HTTPException(409, "Версия текста изменилась. Обновите карточку и выберите пункт снова.")
    matches = [item for item in source["clauses"]
               if item["number"] == body.clause_number and item["text"] == body.clause_text]
    if len(matches) != 1:
        raise HTTPException(409, "Пункт приказа изменился или номер неоднозначен. Обновите карточку.")
    return matches[0]


def _insert_clause_binding(conn, item_id: int, source: dict[str, Any], clause: dict[str, str], actor: int) -> None:
    conn.execute(text("""
        INSERT INTO public.operational_order_memo_control_clause_bindings
          (item_id,version_kind,version_id,clause_number,clause_text,created_by_user_id)
        VALUES (:item,:kind,:version,:number,:wording,:actor)
    """), {"item": item_id, "kind": source["kind"], "version": source["id"],
           "number": clause["number"], "wording": clause["text"], "actor": actor})


def _content_hash(conn, workspace_id: int, material: dict[str, Any]) -> str:
    blocks = [dict(row) for row in conn.execute(text("""
        SELECT locale,block_type,sequence,
               COALESCE(workspace_effective_text,submitted_text) AS current_text
        FROM public.operational_order_draft_blocks WHERE workspace_id=:id
        ORDER BY locale,block_type,sequence,block_id
    """), {"id": workspace_id}).mappings()]
    payload = {"blocks": blocks, "order_sha256": material["order_sha256"],
               "regulation_sha256": material["regulation_sha256"]}
    if material.get("kk_regulation_sha256"):
        payload["kk_regulation_sha256"] = material["kk_regulation_sha256"]
    if material.get("kk_order_sha256"):
        payload["kk_order_sha256"] = material["kk_order_sha256"]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _latest_round(conn, workspace_id: int) -> dict[str, Any] | None:
    row = conn.execute(text("""
        SELECT * FROM public.operational_order_memo_approval_rounds
        WHERE workspace_id=:id ORDER BY id DESC LIMIT 1
    """), {"id": workspace_id}).mappings().first()
    return dict(row) if row else None


def _project_title(conn, project: dict[str, Any]) -> str:
    body = conn.execute(text("""
        SELECT COALESCE(workspace_effective_text,submitted_text)
        FROM public.operational_order_draft_blocks
        WHERE workspace_id=:workspace AND locale='ru' AND block_type='BODY'
        ORDER BY sequence,block_id LIMIT 1
    """), {"workspace": project["workspace_id"]}).scalar_one_or_none()
    if body:
        for line in str(body).splitlines()[:14]:
            title = line.strip()
            if re.match(r"^(?:Об|О)\s+[А-ЯЁа-яё]", title, re.IGNORECASE) and len(title) <= 250:
                return title
    return str(project.get("proposed_title") or f"Проект приказа № {project['workspace_id']}")


def _item(conn, item_id: int) -> dict[str, Any]:
    row = conn.execute(text("SELECT * FROM public.operational_order_memo_control_items WHERE id=:id"),
                       {"id": item_id}).mappings().first()
    if not row:
        raise HTTPException(404, "Control item not found")
    return dict(row)


def _actual_due(project: dict[str, Any], item: dict[str, Any]) -> date | None:
    if item["due_kind"] == "ABSOLUTE":
        return item["due_date"]
    trigger = item["trigger_event"]
    if trigger == "MANUAL":
        event_date = item["manual_trigger_date"]
    elif trigger == "EFFECTIVE":
        event_date = get_approved_effective_date(document_id=project["document_id"]) if project["document_id"] else None
    else:
        event_at = project.get({"SIGNED": "signed_at", "REGISTERED": "registered_at",
                                "PUBLISHED": "published_at"}[trigger])
        event_date = event_at.astimezone(ZoneInfo("Asia/Qyzylorda")).date() if event_at else None
    if trigger in {"MANUAL", "EFFECTIVE"} and event_date and event_date > datetime.now(ZoneInfo("Asia/Qyzylorda")).date():
        return None
    return event_date + timedelta(days=item["offset_calendar_days"]) if event_date else None


def _control_items(conn, project: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    rows = conn.execute(text("""
        SELECT c.*,eu.full_name AS executor_name,cu.full_name AS controller_name
        FROM public.operational_order_memo_control_items c
        JOIN public.users eu ON eu.user_id=c.executor_user_id
        JOIN public.users cu ON cu.user_id=c.controller_user_id
        WHERE c.workspace_id=:id ORDER BY c.id
    """), {"id": project["workspace_id"]}).mappings()
    result = []
    for row in rows:
        item = dict(row)
        binding = _latest_clause_binding(conn, item["id"])
        state = binding_state(binding, source["clauses"])
        item["clause_binding"] = {
            "status": state["status"], "latest": binding, "suggested": state["suggested"],
        }
        item["signed_clause"] = state["suggested"] if (
            project["document_status"] in {"SIGNED", "REGISTERED", "PUBLISHED"}
            and state["status"] == "CURRENT") else None
        item["actual_due_date"] = _actual_due(project, item)
        item["results"] = [dict(result_row) for result_row in conn.execute(text("""
            SELECT id,file_name,sha256,submitted_by_user_id,submitted_at,
                   decision,controller_user_id,controller_comment,decided_at
            FROM public.operational_order_memo_control_results
            WHERE item_id=:id ORDER BY id
        """), {"id": item["id"]}).mappings()]
        result.append(item)
    return result


def assert_approved_for_promotion(workspace_id: int) -> bool:
    """Native promotion calls this only for linked memo projects."""
    with engine.connect() as conn:
        present = conn.execute(text("""
            SELECT 1 FROM public.operational_order_memo_projects WHERE workspace_id=:id
        """), {"id": workspace_id}).first()
        if not present:
            return False
        round_row = _latest_round(conn, workspace_id)
        material = _current_material(conn, workspace_id)
        if (not round_row or round_row["status"] != "APPROVED"
                or round_row["material_version_id"] != material["id"]
                or round_row["content_sha256"] != _content_hash(conn, workspace_id, material)):
            raise HTTPException(409, "Current order text and both DOCX files require completed approval")
        return True


def bind_promoted_version(workspace_id: int, document_version_id: int) -> None:
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE public.operational_order_memo_approval_rounds
            SET document_version_id=:version
            WHERE id=(SELECT id FROM public.operational_order_memo_approval_rounds
                      WHERE workspace_id=:workspace AND status='APPROVED' ORDER BY id DESC LIMIT 1)
        """), {"workspace": workspace_id, "version": document_version_id})


def assert_approved_for_signature(document_id: int) -> None:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT p.workspace_id,v.id AS current_version_id
            FROM public.operational_order_memo_projects p
            JOIN public.operational_order_documents d ON d.workspace_id=p.workspace_id
            JOIN public.operational_order_document_versions v ON v.document_id=d.id AND v.is_current
            WHERE d.id=:id
        """), {"id": document_id}).mappings().first()
        if not row:
            return
        approved = _latest_round(conn, row["workspace_id"])
        material = _current_material(conn, row["workspace_id"])
        if (not approved or approved["status"] != "APPROVED"
                or approved["document_version_id"] != row["current_version_id"]
                or approved["material_version_id"] != material["id"]
                or approved["content_sha256"] != _content_hash(conn, row["workspace_id"], material)):
            raise HTTPException(409, "Current signed version and attachment require completed approval")
        project = _project(conn, row["workspace_id"])
        source = _clause_source(conn, project)
        items = conn.execute(text("""
            SELECT id FROM public.operational_order_memo_control_items
            WHERE workspace_id=:workspace ORDER BY id
        """), {"workspace": row["workspace_id"]}).scalars().all()
        for item_id in items:
            state = binding_state(_latest_clause_binding(conn, item_id), source["clauses"])
            if state["status"] != "CURRENT":
                raise HTTPException(409, f"Контрольный пункт № {item_id}: подтвердите связь с пунктом текущей версии приказа.")


class PreparerIn(BaseModel):
    user_id: int = Field(ge=1)


class StartApprovalIn(BaseModel):
    reviewer_user_ids: list[int] = Field(min_length=1, max_length=12)


class DecisionIn(BaseModel):
    decision: str
    comment: str = ""


@router.get("/my/pending-approvals")
def my_pending_approvals(response: Response, user: dict = Depends(get_current_user)):
    """Only the actor's undecided visa in the current material approval round."""
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        assignments = conn.execute(text("""
            SELECT r.id AS round_id,r.workspace_id,r.started_at
            FROM public.operational_order_memo_visas v
            JOIN public.operational_order_memo_approval_rounds r ON r.id=v.round_id
            WHERE v.reviewer_user_id=:actor AND v.status='PENDING' AND r.status='PENDING'
            ORDER BY r.started_at DESC,r.id DESC LIMIT 200
        """), {"actor": actor}).mappings().all()
        items = []
        for assignment in assignments:
            project = _project(conn, assignment["workspace_id"])
            if not _can_read(conn, project, user):
                continue
            latest = _latest_round(conn, assignment["workspace_id"])
            if not latest or latest["id"] != assignment["round_id"]:
                continue
            material = _current_material(conn, assignment["workspace_id"])
            if (latest["material_version_id"] != material["id"]
                    or latest["content_sha256"] != _content_hash(conn, assignment["workspace_id"], material)
                    or (project["document_id"] is not None and latest["document_version_id"] is None)):
                continue
            items.append({
                "workspace_id": int(project["workspace_id"]),
                "title": _project_title(conn, project),
                "preparer_name": project["preparer_name"],
                "started_at": assignment["started_at"],
                "round_id": int(assignment["round_id"]),
                "material_version_no": int(material["version_no"]),
            })
        return {"items": items}


@router.get("/my/preparing-projects")
def my_preparing_projects(response: Response, user: dict = Depends(get_current_user)):
    """Memo order projects currently assigned to the signed-in preparer."""
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        workspace_ids = conn.execute(text("""
            SELECT workspace_id FROM public.operational_order_memo_projects
            WHERE preparer_user_id=:actor OR created_by_user_id=:actor
            ORDER BY workspace_id DESC LIMIT 200
        """), {"actor": actor}).scalars().all()
        items = []
        for workspace_id in workspace_ids:
            project = _project(conn, workspace_id)
            if not _can_read(conn, project, user):
                continue
            items.append({
                "workspace_id": int(project["workspace_id"]),
                "title": _project_title(conn, project),
                "stage": project["workspace_stage"],
            })
        return {"items": items, "can_create": can_create_intake(user) and bool(_active_assignments(conn, actor))}


def _require_create(user: dict) -> int:
    if not can_create_intake(user):
        raise HTTPException(403, "Нет права создавать проект приказа")
    actor = _uid(user)
    return actor


def _create_scope(user: dict) -> set[int] | None:
    try:
        return resolve_user_scope_unit_ids(user)
    except OperationalOrderForbiddenError as exc:
        raise HTTPException(403, str(exc)) from exc


def _assert_create_unit(user: dict, unit_id: int) -> None:
    try:
        assert_submitting_unit_in_scope(user, unit_id)
    except OperationalOrderForbiddenError as exc:
        raise HTTPException(403, str(exc)) from exc


def _readable_incoming(conn, user: dict, document_id: int):
    try:
        return get_incoming_document_detail(
            conn, user=user, incoming_document_id=document_id,
        )
    except IncomingInformationError as exc:
        raise HTTPException(403, "Incoming document is unavailable") from exc


def _incoming_link(conn, user: dict, document_id: int | None) -> dict | None:
    if document_id is None:
        return None
    try:
        document = get_incoming_document_detail(
            conn, user=user, incoming_document_id=int(document_id),
        )
    except IncomingInformationError:
        return None
    return {"incoming_document_id": document.incoming_document_id,
            "href": f"/directory/incoming-information/documents/{document.incoming_document_id}",
            "registration_number": document.registration_number,
            "document_type_code": document.document_type_code,
            "document_type_label": document.document_type_label,
            "summary": document.summary}


@router.get("/my/create-options")
def direct_project_options(response: Response, user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _require_create(user)
    with engine.connect() as conn:
        assignments = _active_assignments(conn, actor)
        if not assignments:
            raise HTTPException(403, "Требуется действующее назначение сотрудника")
        scope = _create_scope(user)
        units = [dict(row) for row in conn.execute(text("""
            SELECT unit_id,name FROM public.org_units WHERE is_active ORDER BY name,unit_id
        """)).mappings() if scope is None or row["unit_id"] in scope]
        own_units = {row["org_unit_id"] for row in assignments if any(u["unit_id"] == row["org_unit_id"] for u in units)}
        memos = [dict(row) for row in conn.execute(text("""
            SELECT id,subject,status FROM public.internal_memos
            WHERE author_user_id=:actor OR (recipient_user_id=:actor AND status='SUBMITTED')
            ORDER BY id DESC LIMIT 100
        """), {"actor": actor}).mappings()]
        tasks = [dict(row) for row in conn.execute(text("""
            SELECT t.id,t.instruction,r.memo_id FROM public.internal_memo_resolution_tasks t
            JOIN public.internal_memo_resolutions r ON r.id=t.resolution_id
            WHERE t.responsible_user_id=:actor OR t.collaborator_user_id=:actor
            ORDER BY t.id DESC LIMIT 100
        """), {"actor": actor}).mappings()]
        try:
            incoming_rows, _ = list_incoming_documents(conn, user=user, limit=100)
        except IncomingInformationError:
            incoming_rows = []
        incoming_documents = [
            {"incoming_document_id": row.incoming_document_id,
             "registration_number": row.registration_number,
             "document_type_label": row.document_type_label,
             "summary": row.summary}
            for row in incoming_rows
        ]
        return {"initiator_user_id": actor, "initiator_name": assignments[0]["full_name"],
                "units": units, "default_unit_id": next(iter(own_units)) if len(own_units) == 1 else None,
                "memos": memos, "tasks": tasks, "incoming_documents": incoming_documents}


@router.get("/my/preparer-options")
def direct_preparer_options(response: Response, unit_id: int = Query(...),
                            q: str = Query(default="", max_length=120),
                            user: dict = Depends(get_current_user)):
    _no_store(response)
    _require_create(user)
    _assert_create_unit(user, unit_id)
    if len(q.strip()) < 2:
        return {"items": []}
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (u.user_id) u.user_id,e.full_name AS name,p.name AS position_name
            FROM public.users u JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active
            JOIN public.person_assignments a ON a.person_id=e.person_id
              AND a.active_flag AND a.lifecycle_status='active'
              AND a.start_date<=CURRENT_DATE AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
            JOIN public.positions p ON p.position_id=a.position_id
            WHERE u.is_active AND a.org_unit_id=:unit AND e.full_name ILIKE :query
            ORDER BY u.user_id,a.is_primary DESC,a.assignment_id DESC LIMIT 30
        """), {"unit": unit_id, "query": f"%{q.strip()}%"}).mappings()
        return {"items": [dict(row) for row in rows]}


@router.post("/my/projects", status_code=201)
async def create_direct_project(response: Response,
                                title: str = Form(...), unit_id: int = Form(...),
                                request_id: str = Form(...),
                                preparer_user_id: int | None = Form(default=None),
                                basis_kind: str = Form(default="none"), basis_id: int | None = Form(default=None),
                                basis_type_code: str | None = Form(default=None),
                                basis_incoming_document_id: int | None = Form(default=None),
                                basis_manual_requisites: str | None = Form(default=None),
                                order_file: UploadFile | None = File(default=None),
                                regulation_file: UploadFile | None = File(default=None),
                                kk_order_file: UploadFile | None = File(default=None),
                                kk_regulation_file: UploadFile | None = File(default=None),
                                user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _require_create(user)
    title = title.strip()
    if not title or len(title) > 300:
        raise HTTPException(422, "Укажите название проекта до 300 символов")
    try:
        request_id = str(uuid.UUID(request_id))
    except ValueError as exc:
        raise HTTPException(422, "Некорректный ключ создания проекта") from exc
    _assert_create_unit(user, unit_id)
    basis_kind = basis_kind.strip().lower()
    basis_type_code = (basis_type_code or "").strip().upper() or None
    basis_manual_requisites = (basis_manual_requisites or "").strip() or None
    if basis_kind == "none" and basis_id is None:
        if basis_incoming_document_id is not None and basis_manual_requisites:
            raise HTTPException(422, "Select one basis source")
        if basis_incoming_document_id is not None:
            basis_kind = "incoming"
        elif basis_manual_requisites:
            basis_kind = "manual"
    if basis_type_code and basis_type_code not in BASIS_TYPE_CODES:
        raise HTTPException(422, "Invalid basis type code")
    if basis_manual_requisites and len(basis_manual_requisites) > 2000:
        raise HTTPException(422, "Basis requisites are too long")
    if basis_kind not in {"none", "memo", "task", "incoming", "manual"}:
        raise HTTPException(422, "Invalid basis kind")
    if basis_kind in {"none", "memo", "task"} and (basis_incoming_document_id is not None or basis_manual_requisites):
        raise HTTPException(422, "Basis sources cannot be combined")
    if basis_kind == "incoming" and (basis_id is not None or basis_incoming_document_id is None or basis_manual_requisites):
        raise HTTPException(422, "Select one incoming document")
    if basis_kind == "manual" and (basis_id is not None or basis_incoming_document_id is not None or not basis_manual_requisites):
        raise HTTPException(422, "Enter manual basis requisites")
    derived_type = {"memo": "SERVICE_MEMO", "task": "WRITTEN_INSTRUCTION"}.get(basis_kind)
    if derived_type and basis_type_code not in {None, derived_type}:
        raise HTTPException(422, "Memo and task basis types are derived")
    if basis_kind == "none" and basis_type_code:
        raise HTTPException(422, "Basis type requires a source")
    if basis_kind in {"incoming", "manual"} and not basis_type_code:
        raise HTTPException(422, "Basis type code is required")
    if derived_type:
        basis_type_code = derived_type
    files: dict[str, tuple[str, bytes, str]] = {}
    for kind, file in (("order", order_file), ("regulation", regulation_file),
                       ("kk_order", kk_order_file), ("kk_regulation", kk_regulation_file)):
        if file is not None:
            name = _file_name(file)
            raw = await file.read(MAX_BYTES + 1)
            if not raw or len(raw) > MAX_BYTES:
                raise HTTPException(413, f"{name}: DOCX должен быть не больше 10 МБ")
            _docx_text(raw)
            files[kind] = (name, raw, hashlib.sha256(raw).hexdigest())
    order_text = _kazakh_docx_text(files["order"][1]) if "order" in files else None
    kk_text = _kazakh_docx_text(files["kk_order"][1]) if "kk_order" in files else None
    preparer = preparer_user_id or actor
    fingerprint_payload = {
        "actor": actor, "title": title, "unit_id": unit_id, "preparer": preparer,
        "basis_kind": basis_kind, "basis_id": basis_id,
        "files": {kind: [item[0], item[2]] for kind, item in sorted(files.items())},
    }
    if basis_kind in {"incoming", "manual"}:
        fingerprint_payload.update({
            "basis_type_code": basis_type_code,
            "basis_incoming_document_id": basis_incoming_document_id,
            "basis_manual_requisites": basis_manual_requisites,
        })
    fingerprint = hashlib.sha256(json.dumps(
        fingerprint_payload, ensure_ascii=False, sort_keys=True,
    ).encode()).hexdigest()
    with engine.begin() as conn:
        if basis_kind == "incoming":
            _readable_incoming(conn, user, basis_incoming_document_id)
        lock_key = int.from_bytes(hashlib.sha256(request_id.encode()).digest()[:8], "big", signed=True)
        conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})
        existing = conn.execute(text("""
            SELECT p.workspace_id,p.created_by_user_id,p.creation_fingerprint,w.stage
            FROM public.operational_order_memo_projects p
            JOIN public.operational_order_draft_workspaces w ON w.workspace_id=p.workspace_id
            WHERE p.creation_request_id=CAST(:request_id AS uuid)
        """), {"request_id": request_id}).mappings().first()
        if existing:
            if existing["created_by_user_id"] != actor:
                raise HTTPException(403, "Ключ создания принадлежит другому сотруднику")
            if existing["creation_fingerprint"] != fingerprint:
                raise HTTPException(409, "Ключ создания уже использован для других данных")
            return {"workspace_id": int(existing["workspace_id"]), "stage": existing["stage"],
                    "material_version_no": _current_material(conn, existing["workspace_id"])["version_no"],
                    "created": False}
        assignments = _active_assignments(conn, actor)
        if not assignments:
            raise HTTPException(403, "Требуется действующее назначение сотрудника")
        if not conn.execute(text("SELECT 1 FROM public.org_units WHERE unit_id=:id AND is_active"),
                            {"id": unit_id}).first():
            raise HTTPException(422, "Выберите действующее подразделение")
        if not any(row["org_unit_id"] == unit_id for row in _active_assignments(conn, preparer)):
            raise HTTPException(403, "Ответственный должен работать в выбранном подразделении")
        memo_id = task_id = None
        linked_memo_incoming_id = None
        if basis_kind == "memo" and basis_id is not None:
            memo = conn.execute(text("""
                SELECT m.id,COALESCE(parent.incoming_document_id,m.incoming_document_id)
                    AS incoming_document_id
                FROM public.internal_memos m
                LEFT JOIN public.internal_memos parent ON parent.id=m.parent_memo_id
                WHERE m.id=:id AND
                  (m.author_user_id=:actor OR (m.recipient_user_id=:actor AND m.status='SUBMITTED'))
            """), {"id": basis_id, "actor": actor}).mappings().first()
            if not memo:
                raise HTTPException(403, "Записка недоступна")
            memo_id = memo["id"]
            linked_memo_incoming_id = memo["incoming_document_id"]
        elif basis_kind == "task" and basis_id is not None:
            task = conn.execute(text("""
                SELECT t.id,r.memo_id,
                       COALESCE(parent.incoming_document_id,m.incoming_document_id)
                           AS incoming_document_id
                FROM public.internal_memo_resolution_tasks t
                JOIN public.internal_memo_resolutions r ON r.id=t.resolution_id
                JOIN public.internal_memos m ON m.id=r.memo_id
                LEFT JOIN public.internal_memos parent ON parent.id=m.parent_memo_id
                WHERE t.id=:id AND (t.responsible_user_id=:actor OR t.collaborator_user_id=:actor)
            """), {"id": basis_id, "actor": actor}).mappings().first()
            if not task:
                raise HTTPException(403, "Поручение недоступно")
            task_id, memo_id = task["id"], task["memo_id"]
            linked_memo_incoming_id = task["incoming_document_id"]
        elif basis_kind == "incoming":
            pass
        elif basis_kind == "manual":
            pass
        elif basis_kind != "none" or basis_id is not None:
            raise HTTPException(422, "Выберите доступное основание или оставьте поле пустым")
        if linked_memo_incoming_id is not None:
            _readable_incoming(conn, user, int(linked_memo_incoming_id))
        workspace_id = conn.execute(text("""
            INSERT INTO public.operational_order_draft_workspaces
              (organization_id,drafting_path,stage,initiator_type,initiator_reference,
               initiator_display_name,content_author_type,content_author_reference,
               content_author_display_name,submitting_org_unit_id,record_creator_user_id,
               intended_document_kind,proposed_title,source_language,required_locales)
            VALUES (:unit,'SUBMITTED_TEXT','DRAFT','PERSON',:actor_ref,:name,'PERSON',:actor_ref,:name,
                    :unit,:actor,'OPERATIONAL_ORDER',:title,'ru','["ru","kk"]'::jsonb)
            RETURNING workspace_id
        """), {"unit": unit_id, "actor": actor, "actor_ref": str(actor), "name": assignments[0]["full_name"],
               "title": title}).scalar_one()
        conn.execute(text("""
            INSERT INTO public.operational_order_memo_projects
              (workspace_id,memo_id,task_id,preparer_user_id,created_by_user_id,
               creation_request_id,creation_fingerprint,basis_type_code,
               basis_incoming_document_id,basis_manual_requisites)
            VALUES (:workspace,:memo,:task,:preparer,:actor,CAST(:request_id AS uuid),:fingerprint,
                    :basis_type_code,:basis_incoming_document_id,:basis_manual_requisites)
        """), {"workspace": workspace_id, "memo": memo_id, "task": task_id,
               "preparer": preparer, "actor": actor, "request_id": request_id,
               "fingerprint": fingerprint, "basis_type_code": basis_type_code,
               "basis_incoming_document_id": basis_incoming_document_id,
               "basis_manual_requisites": basis_manual_requisites})
        params = {"workspace": workspace_id, "actor": actor}
        for key, prefix in (("order", "order"), ("regulation", "reg"),
                            ("kk_order", "kk"), ("kk_regulation", "kk_reg")):
            item = files.get(key)
            params[f"{prefix}_name"] = item[0] if item else None
            params[f"{prefix}_sha"] = item[2] if item else None
            params[f"{prefix}_bytes"] = item[1] if item else None
        conn.execute(text("""
            INSERT INTO public.operational_order_memo_material_versions
              (workspace_id,version_no,order_file_name,order_sha256,order_content,
               regulation_file_name,regulation_sha256,regulation_content,
               kk_order_file_name,kk_order_sha256,kk_order_content,
               kk_regulation_file_name,kk_regulation_sha256,kk_regulation_content,created_by_user_id)
            VALUES (:workspace,1,:order_name,:order_sha,:order_bytes,:reg_name,:reg_sha,:reg_bytes,
                    :kk_name,:kk_sha,:kk_bytes,:kk_reg_name,:kk_reg_sha,:kk_reg_bytes,:actor)
        """), params)
        blocks = [("ru", "TITLE", order_text[0] if order_text else title)]
        if order_text:
            blocks.append(("ru", "BODY", order_text[1]))
        if kk_text:
            blocks.extend((("kk", "TITLE", kk_text[0]), ("kk", "BODY", kk_text[1])))
        for locale, kind, value in blocks:
            conn.execute(text("""
                INSERT INTO public.operational_order_draft_blocks
                  (workspace_id,locale,block_type,submitted_text,sequence,source_type)
                VALUES (:workspace,:locale,:kind,:value,1,'SUBMITTED')
            """), {"workspace": workspace_id, "locale": locale, "kind": kind, "value": value})
        return {"workspace_id": int(workspace_id), "stage": "DRAFT", "material_version_no": 1,
                "created": True}


@router.get("/{workspace_id}/employees")
def search_order_employees(workspace_id: int, response: Response,
                           q: str = Query(default="", max_length=120),
                           user: dict = Depends(get_current_user)):
    _no_store(response)
    with engine.connect() as conn:
        project = _readable_project(conn, workspace_id, user)
        if _uid(user) not in (project["preparer_user_id"], project["director_user_id"]):
            raise HTTPException(403, "Only the preparer or director may select participants")
        if len(q.strip()) < 2:
            return {"items": []}
        rows = conn.execute(text("""
            SELECT DISTINCT ON (u.user_id) u.user_id,e.full_name AS name,
                   p.name AS position_name,a.org_unit_id
            FROM public.users u JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active
            JOIN public.person_assignments a ON a.person_id=e.person_id
              AND a.active_flag AND a.lifecycle_status='active'
              AND a.start_date<=CURRENT_DATE AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
            JOIN public.positions p ON p.position_id=a.position_id
            WHERE u.is_active AND e.full_name ILIKE :query
            ORDER BY u.user_id,a.is_primary DESC,a.assignment_id DESC LIMIT 30
        """), {"query": f"%{q.strip()}%"}).mappings()
        return {"items": [dict(row) for row in rows]}


@router.get("/{workspace_id}")
def get_workflow(workspace_id: int, response: Response,
                 user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.connect() as conn:
        project = _readable_project(conn, workspace_id, user)
        clause_source = _clause_source(conn, project)
        material = _current_material(conn, workspace_id)
        round_row = _latest_round(conn, workspace_id)
        visas = []
        if round_row:
            visas = [dict(row) for row in conn.execute(text("""
                SELECT v.id,v.reviewer_user_id,COALESCE(e.full_name,u.full_name) AS reviewer_name,
                       v.status,v.comment,v.decided_at
                FROM public.operational_order_memo_visas v
                JOIN public.users u ON u.user_id=v.reviewer_user_id
                LEFT JOIN public.employees e ON e.employee_id=u.employee_id
                WHERE v.round_id=:round ORDER BY v.id
            """), {"round": round_row["id"]}).mappings()]
            round_row["is_current"] = (
                round_row["material_version_id"] == material["id"]
                and round_row["content_sha256"] == _content_hash(conn, workspace_id, material)
                and (project["document_id"] is None or round_row["document_version_id"] is not None)
            )
        source_incoming_id = (project["basis_incoming_document_id"]
                              or project["memo_incoming_document_id"])
        source_incoming = _incoming_link(conn, user, source_incoming_id)
        return {
            "workspace_id": workspace_id,
            "current_user_id": actor,
            "document_id": project["document_id"],
            "document_status": project["document_status"],
            "preparer_user_id": project["preparer_user_id"],
            "preparer_name": project["preparer_name"],
            "basis_type_code": project["basis_type_code"] or (
                "WRITTEN_INSTRUCTION" if project["task_id"] is not None else
                "SERVICE_MEMO" if project["memo_id"] is not None else None),
            "basis_incoming_document_id": (project["basis_incoming_document_id"]
                                            if source_incoming else None),
            "basis_manual_requisites": project["basis_manual_requisites"],
            "source_incoming_document": source_incoming,
            "basis_editable": (project["memo_id"] is None and project["task_id"] is None
                               and project["preparer_user_id"] == actor
                               and project["document_status"] not in {"SIGNED", "REGISTERED", "PUBLISHED", "VOIDED"}),
            "material": {key: material[key] for key in ("id", "version_no", "order_file_name",
                        "order_sha256", "regulation_file_name", "regulation_sha256", "created_at",
                        "kk_order_file_name", "kk_order_sha256",
                        "kk_regulation_file_name", "kk_regulation_sha256")},
            "approval": round_row,
            "visas": visas,
            "text_version": {"kind": clause_source["kind"], "id": clause_source["id"]},
            "clauses": clause_source["clauses"],
            "controls": _control_items(conn, project, clause_source),
            "can_prepare": project["preparer_user_id"] == actor and project["document_status"] not in {"SIGNED", "REGISTERED", "PUBLISHED", "VOIDED"},
            "can_assign_preparer": actor in (project["preparer_user_id"], project["director_user_id"])
                                   and project["document_id"] is None,
            "can_review": bool(round_row and round_row["status"] == "PENDING"
                               and round_row.get("is_current")
                               and any(v["reviewer_user_id"] == actor and v["status"] == "PENDING" for v in visas)),
        }


class BasisIn(BaseModel):
    basis_type_code: str | None = None
    basis_incoming_document_id: int | None = Field(default=None, ge=1)
    basis_manual_requisites: str | None = Field(default=None, max_length=2000)


@router.put("/{workspace_id}/basis")
def update_project_basis(workspace_id: int, body: BasisIn, response: Response,
                         user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    code = (body.basis_type_code or "").strip().upper() or None
    manual = (body.basis_manual_requisites or "").strip() or None
    incoming_id = body.basis_incoming_document_id
    if code is not None and code not in BASIS_TYPE_CODES:
        raise HTTPException(422, "Выберите вид основания из справочника")
    if bool(incoming_id) and bool(manual):
        raise HTTPException(422, "Выберите один документ основания")
    if bool(code) != bool(incoming_id or manual):
        raise HTTPException(422, "Укажите вид и документ основания либо очистите оба поля")
    with engine.begin() as conn:
        project = _readable_project(conn, workspace_id, user)
        _require_preparer(project, actor)
        _require_editable(project)
        if project["memo_id"] is not None or project["task_id"] is not None:
            raise HTTPException(409, "Основание связанного поручения задаётся источником")
        approval = _latest_round(conn, workspace_id)
        if approval and approval["status"] in {"PENDING", "APPROVED"}:
            raise HTTPException(409, "Изменение основания требует новой версии проекта")
        if incoming_id is not None:
            try:
                get_incoming_document_detail(conn, user=user, incoming_document_id=incoming_id)
            except IncomingInformationError as exc:
                raise HTTPException(403, "Входящий документ недоступен") from exc
        conn.execute(text("""
            UPDATE public.operational_order_memo_projects
            SET basis_type_code=:code,basis_incoming_document_id=:incoming,
                basis_manual_requisites=:manual
            WHERE workspace_id=:workspace
        """), {"code": code, "incoming": incoming_id, "manual": manual,
               "workspace": workspace_id})
    return {"workspace_id": workspace_id, "basis_type_code": code,
            "basis_incoming_document_id": incoming_id, "basis_manual_requisites": manual}


@router.post("/{workspace_id}/preparer")
def assign_preparer(workspace_id: int, body: PreparerIn, response: Response,
                    user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        project = _readable_project(conn, workspace_id, user)
        _require_editable(project, materials=True)
        if actor not in (project["preparer_user_id"], project["director_user_id"]):
            raise HTTPException(403, "Only the current preparer or director may assign preparation")
        if not _active_assignments(conn, body.user_id):
            raise HTTPException(422, "Select an active employee")
        if project["order_result_id"] is None and not any(
            assignment["org_unit_id"] == project["submitting_org_unit_id"]
            for assignment in _active_assignments(conn, body.user_id)
        ):
            raise HTTPException(403, "Ответственный должен работать в подразделении проекта")
        conn.execute(text("""
            UPDATE public.operational_order_memo_projects SET preparer_user_id=:preparer
            WHERE workspace_id=:id
        """), {"id": workspace_id, "preparer": body.user_id})
        return {"workspace_id": workspace_id, "preparer_user_id": body.user_id}


def _start_approval_round(conn, workspace_id: int, actor: int, reviewers: list[int]) -> dict:
    if not reviewers or len(reviewers) != len(set(reviewers)) or actor in reviewers:
        raise HTTPException(422, "Choose distinct reviewers other than the preparer")
    for reviewer in reviewers:
        if not _active_assignments(conn, reviewer):
            raise HTTPException(422, f"Reviewer {reviewer} is not an active employee")
    project = _project(conn, workspace_id)
    material = _current_material(conn, workspace_id)
    missing = [label for label, name in (
        ("приказ RU", material["order_file_name"]),
        ("приказ KK", material["kk_order_file_name"]),
        ("приложение RU", material["regulation_file_name"]),
        ("приложение KK", material["kk_regulation_file_name"]),
    ) if not name]
    if missing:
        raise HTTPException(409, "Неполный комплект RU/KK: " + ", ".join(missing))
    if project["workspace_stage"] == "DRAFT":
        conn.execute(text("""
            UPDATE public.operational_order_draft_workspaces
            SET stage='SUBMITTED',submitted_at=now(),version=version+1,updated_at=now()
            WHERE workspace_id=:id AND stage='DRAFT'
        """), {"id": workspace_id})
        project["workspace_version"] += 1
    content_sha = _content_hash(conn, workspace_id, material)
    previous = _latest_round(conn, workspace_id)
    if previous and previous["status"] == "PENDING":
        if previous["material_version_id"] == material["id"] and previous["content_sha256"] == content_sha:
            raise HTTPException(409, "An approval round is already running")
        conn.execute(text("""
            UPDATE public.operational_order_memo_approval_rounds
            SET status='STALE',completed_at=now() WHERE id=:id
        """), {"id": previous["id"]})
    if previous and previous["status"] == "RETURNED" and previous["content_sha256"] == content_sha:
        raise HTTPException(409, "Revise the order or appendix before restarting approval")
    round_id = conn.execute(text("""
        INSERT INTO public.operational_order_memo_approval_rounds
          (workspace_id,material_version_id,workspace_version,content_sha256,status,started_by_user_id)
        VALUES (:workspace,:material,:version,:hash,'PENDING',:actor) RETURNING id
    """), {"workspace": workspace_id, "material": material["id"],
           "version": project["workspace_version"], "hash": content_sha, "actor": actor}).scalar_one()
    for reviewer in reviewers:
        conn.execute(text("""
            INSERT INTO public.operational_order_memo_visas(round_id,reviewer_user_id)
            VALUES (:round,:reviewer)
        """), {"round": round_id, "reviewer": reviewer})
    return {"round_id": round_id, "status": "PENDING"}


@router.post("/{workspace_id}/approvals")
def start_approval(workspace_id: int, body: StartApprovalIn, response: Response,
                   user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        project = _readable_project(conn, workspace_id, user)
        _require_preparer(project, actor)
        _require_editable(project, materials=True)
        return _start_approval_round(conn, workspace_id, actor, body.reviewer_user_ids)


@router.post("/{workspace_id}/approvals/{round_id}/decision")
def decide_approval(workspace_id: int, round_id: int, body: DecisionIn, response: Response,
                    user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    if body.decision not in {"APPROVED", "RETURNED"}:
        raise HTTPException(422, "Decision must be APPROVED or RETURNED")
    if body.decision == "RETURNED" and not body.comment.strip():
        raise HTTPException(422, "A return comment is required")
    with engine.begin() as conn:
        project = _readable_project(conn, workspace_id, user)
        _require_editable(project, materials=True)
        round_row = _latest_round(conn, workspace_id)
        if not round_row or round_row["id"] != round_id or round_row["status"] != "PENDING":
            raise HTTPException(409, "Approval round is not current")
        material = _current_material(conn, workspace_id)
        if round_row["material_version_id"] != material["id"] or round_row["content_sha256"] != _content_hash(conn, workspace_id, material):
            raise HTTPException(409, "Materials changed; start a new approval round")
        visa = conn.execute(text("""
            SELECT * FROM public.operational_order_memo_visas
            WHERE round_id=:round AND reviewer_user_id=:actor FOR UPDATE
        """), {"round": round_id, "actor": actor}).mappings().first()
        if not visa:
            raise HTTPException(403, "Only an assigned reviewer may decide")
        if visa["status"] != "PENDING":
            raise HTTPException(409, "Reviewer decision already exists")
        conn.execute(text("""
            UPDATE public.operational_order_memo_visas
            SET status=:status,comment=:comment,decided_at=now() WHERE id=:id
        """), {"id": visa["id"], "status": body.decision, "comment": body.comment.strip() or None})
        if body.decision == "RETURNED":
            conn.execute(text("""
                UPDATE public.operational_order_memo_approval_rounds
                SET status='RETURNED',completed_at=now() WHERE id=:id
            """), {"id": round_id})
        else:
            pending = conn.execute(text("""
                SELECT 1 FROM public.operational_order_memo_visas
                WHERE round_id=:round AND status='PENDING' LIMIT 1
            """), {"round": round_id}).first()
            if not pending:
                conn.execute(text("""
                    UPDATE public.operational_order_memo_approval_rounds
                    SET status='APPROVED',completed_at=now() WHERE id=:id
                """), {"id": round_id})
        return {"round_id": round_id, "decision": body.decision}


def _file_name(file: UploadFile) -> str:
    name = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not name or len(name) > 255 or not name.lower().endswith(".docx"):
        raise HTTPException(422, "Select a DOCX file")
    return name


def _kazakh_docx_text(raw: bytes) -> tuple[str, str]:
    """Keep a readable text snapshot while retaining the DOCX as the source."""
    from io import BytesIO
    from docx import Document
    from docx.table import Table

    try:
        document = Document(BytesIO(raw))
        paragraphs = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
        parts: list[str] = []
        for item in document.iter_inner_content():
            if isinstance(item, Table):
                for row in item.rows:
                    parts.append(" | ".join(cell.text.strip().replace("\n", " / ") for cell in row.cells))
            elif item.text.strip():
                parts.append(item.text.strip())
    except Exception as exc:
        raise HTTPException(422, "Казахский DOCX не удалось прочитать") from exc
    title = paragraphs[0] if paragraphs else (parts[0] if parts else "")
    body = "\n".join(parts).strip()
    if not title or not body:
        raise HTTPException(422, "Казахский DOCX не содержит текста")
    return title, body


def _sync_order_blocks(conn, project: dict[str, Any], actor: int, title: str, body: str,
                       file_name: str, locale: str) -> None:
    """Update the versioned working text from the approved DOCX in the same transaction."""
    changed = False
    for kind, value in (("TITLE", title), ("BODY", body)):
        rows = [dict(row) for row in conn.execute(text("""
            SELECT * FROM public.operational_order_draft_blocks
            WHERE workspace_id=:workspace AND locale=:locale AND block_type=:kind
            ORDER BY block_id LIMIT 2
        """), {"workspace": project["workspace_id"], "locale": locale, "kind": kind}).mappings()]
        if len(rows) > 1:
            raise HTTPException(409, f"Найдено несколько блоков {locale} типа {kind}; уточните редакцию")
        old = rows[0] if rows else None
        if old and str(old["workspace_effective_text"] or old["submitted_text"]).strip() == value:
            continue
        if old:
            block_id = int(old["block_id"])
            conn.execute(text("""
                UPDATE public.operational_order_draft_blocks
                SET workspace_effective_text=:value,source_type='IMPORTED',review_state=:state,
                    version=version+1,updated_at=now()
                WHERE block_id=:id
            """), {"id": block_id, "value": value, "state": STALENESS_CURRENT})
            action, audit = PROVENANCE_ACTION_EFFECTIVE_EDIT, AUDIT_ACTION_EFFECTIVE_TEXT_CHANGED
        else:
            block_id = int(conn.execute(text("""
                INSERT INTO public.operational_order_draft_blocks
                  (workspace_id,locale,block_type,submitted_text,sequence,source_type,review_state)
                VALUES (:workspace,:locale,:kind,:value,1,'IMPORTED',:state)
                RETURNING block_id
            """), {"workspace": project["workspace_id"], "locale": locale, "kind": kind, "value": value,
                   "state": STALENESS_CURRENT}).scalar_one())
            action, audit = PROVENANCE_ACTION_BLOCK_ADD, AUDIT_ACTION_BLOCK_ADDED
        intake_svc._append_provenance(
            conn, workspace_id=project["workspace_id"], draft_block_id=block_id,
            locale=locale, source_type="IMPORTED", source_actor_type="PERSON",
            source_actor_reference=str(actor), source_org_unit_id=int(project["submitting_org_unit_id"]),
            source_language=locale, action=action, submitted_or_effective_text=value,
            metadata={"source_file_name": file_name},
        )
        intake_svc._append_audit(conn, workspace_id=project["workspace_id"], action=audit,
                                 actor_user_id=actor, metadata={"block_id": block_id, "source_file_name": file_name})
        editorial_svc.on_block_text_changed(conn, workspace_id=project["workspace_id"],
                                            block_id=block_id, locale=locale, actor_user_id=actor)
        changed = True
    if changed:
        conn.execute(text("""
            UPDATE public.operational_order_draft_workspaces
            SET version=version+1,updated_at=now() WHERE workspace_id=:workspace
        """), {"workspace": project["workspace_id"]})
        if project["workspace_stage"] in editorial_svc.EDITORIAL_ENTRY_STAGES:
            blocks = intake_svc._fetch_blocks(conn, project["workspace_id"])
            stage = editorial_svc._derive_editorial_stage(
                blocks=blocks,
                assignments=editorial_svc._fetch_assignments(conn, project["workspace_id"]),
                confirmations=editorial_svc._fetch_confirmations(conn, project["workspace_id"]),
            )
            editorial_svc._set_workspace_stage(conn, workspace_id=project["workspace_id"], stage=stage,
                                               actor_user_id=actor, previous_stage=project["workspace_stage"])


@router.post("/{workspace_id}/materials")
async def revise_materials(workspace_id: int, response: Response,
                           order_file: UploadFile | None = File(default=None),
                           regulation_file: UploadFile | None = File(default=None),
                           kk_order_file: UploadFile | None = File(default=None),
                           kk_regulation_file: UploadFile | None = File(default=None),
                           user: dict = Depends(get_current_user)):
    _no_store(response)
    if not order_file and not regulation_file and not kk_order_file and not kk_regulation_file:
        raise HTTPException(422, "Выберите DOCX приказа, приложения или казахской версии")
    files: dict[str, tuple[str, bytes, str]] = {}
    for kind, file in (("order", order_file), ("regulation", regulation_file),
                       ("kk_order", kk_order_file), ("kk_regulation", kk_regulation_file)):
        if file:
            name = _file_name(file)
            raw = await file.read(MAX_BYTES + 1)
            if not raw or len(raw) > MAX_BYTES:
                raise HTTPException(413, "DOCX must be 10 MB or smaller")
            _docx_text(raw)
            files[kind] = (name, raw, hashlib.sha256(raw).hexdigest())
    kk_text = _kazakh_docx_text(files["kk_order"][1]) if "kk_order" in files else None
    ru_text = _kazakh_docx_text(files["order"][1]) if "order" in files else None
    actor = _uid(user)
    with engine.begin() as conn:
        project = _readable_project(conn, workspace_id, user)
        _require_preparer(project, actor)
        _require_editable(project, materials=True)
        current = _current_material(conn, workspace_id)
        old_order = ((current["order_file_name"], bytes(current["order_content"]), current["order_sha256"])
                     if current["order_content"] is not None else None)
        old_regulation = ((current["regulation_file_name"], bytes(current["regulation_content"]), current["regulation_sha256"])
                          if current["regulation_content"] is not None else None)
        order = files.get("order", old_order)
        regulation = files.get("regulation", old_regulation)
        old_kk = ((current["kk_order_file_name"], bytes(current["kk_order_content"]), current["kk_order_sha256"])
                  if current["kk_order_content"] is not None else None)
        kk_order = files.get("kk_order", old_kk)
        old_kk_regulation = ((current["kk_regulation_file_name"], bytes(current["kk_regulation_content"]),
                              current["kk_regulation_sha256"])
                             if current["kk_regulation_content"] is not None else None)
        kk_regulation = files.get("kk_regulation", old_kk_regulation)
        if ((order[2] if order else None) == current["order_sha256"]
                and (regulation[2] if regulation else None) == current["regulation_sha256"]
                and (kk_order[2] if kk_order else None) == current["kk_order_sha256"]
                and (kk_regulation[2] if kk_regulation else None) == current["kk_regulation_sha256"]):
            return {"material_version_id": current["id"], "version_no": current["version_no"]}
        if ru_text and project["order_result_id"] is None:
            _sync_order_blocks(conn, project, actor, ru_text[0], ru_text[1], files["order"][0], "ru")
        if kk_text:
            _sync_order_blocks(conn, project, actor, kk_text[0], kk_text[1], files["kk_order"][0], "kk")
        row = conn.execute(text("""
            INSERT INTO public.operational_order_memo_material_versions
              (workspace_id,version_no,order_file_name,order_sha256,order_content,
               regulation_file_name,regulation_sha256,regulation_content,
               kk_order_file_name,kk_order_sha256,kk_order_content,
               kk_regulation_file_name,kk_regulation_sha256,kk_regulation_content,created_by_user_id)
            VALUES (:workspace,:version,:order_name,:order_sha,:order_bytes,
                    :reg_name,:reg_sha,:reg_bytes,:kk_name,:kk_sha,:kk_bytes,
                    :kk_reg_name,:kk_reg_sha,:kk_reg_bytes,:actor) RETURNING id,version_no
        """), {"workspace": workspace_id, "version": current["version_no"] + 1,
               "order_name": order[0] if order else None, "order_sha": order[2] if order else None,
               "order_bytes": order[1] if order else None,
               "reg_name": regulation[0] if regulation else None, "reg_sha": regulation[2] if regulation else None,
               "reg_bytes": regulation[1] if regulation else None,
               "kk_name": kk_order[0] if kk_order else None,
               "kk_sha": kk_order[2] if kk_order else None,
               "kk_bytes": kk_order[1] if kk_order else None,
               "kk_reg_name": kk_regulation[0] if kk_regulation else None,
               "kk_reg_sha": kk_regulation[2] if kk_regulation else None,
               "kk_reg_bytes": kk_regulation[1] if kk_regulation else None,
               "actor": actor}).mappings().one()
        result = {"material_version_id": row["id"], "version_no": row["version_no"]}
        conn.execute(text("""
            UPDATE public.operational_order_memo_approval_rounds SET status='STALE',completed_at=now()
            WHERE workspace_id=:id AND status='PENDING'
        """), {"id": workspace_id})
        return result


@router.get("/{workspace_id}/materials/{kind}/file")
def download_material(workspace_id: int, kind: str, user: dict = Depends(get_current_user)):
    if kind not in {"order", "regulation", "kk-order", "kk-regulation"}:
        raise HTTPException(404, "Material not found")
    with engine.connect() as conn:
        _readable_project(conn, workspace_id, user)
        material = _current_material(conn, workspace_id)
        key = kind.replace("-", "_")
        if material[f"{key}_content"] is None:
            raise HTTPException(404, "Material not found")
        content = bytes(material[f"{key}_content"])
        if hashlib.sha256(content).hexdigest() != str(material[f"{key}_sha256"]).strip():
            raise HTTPException(409, "Material integrity check failed")
        name = material[f"{key}_file_name"]
    return Response(content=content, media_type=DOCX_CONTENT_TYPE, headers={
        "Cache-Control": "private, no-store", "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
    })


class ControlItemIn(BaseModel):
    version_kind: str
    version_id: int = Field(ge=1)
    clause_number: str = Field(min_length=1, max_length=40)
    clause_text: str = Field(min_length=1, max_length=2000)
    executor_user_id: int = Field(ge=1)
    controller_user_id: int = Field(ge=1)
    expected_result: str = Field(min_length=1, max_length=2000)
    due_kind: str
    due_date: date | None = None
    trigger_event: str | None = None
    offset_calendar_days: int | None = Field(default=None, ge=0, le=3650)
    manual_trigger_date: date | None = None
    check_date: date | None = None

    @model_validator(mode="after")
    def validate_due(self):
        if self.due_kind == "ABSOLUTE":
            if not self.due_date or self.trigger_event or self.offset_calendar_days is not None:
                raise ValueError("Absolute due date is required")
        elif self.due_kind == "RELATIVE":
            if self.due_date or self.trigger_event not in {"SIGNED", "REGISTERED", "PUBLISHED", "EFFECTIVE", "MANUAL"} or self.offset_calendar_days is None:
                raise ValueError("Select a trigger event and number of calendar days")
            if self.trigger_event == "MANUAL" and not self.manual_trigger_date:
                raise ValueError("Manual trigger date is required")
        else:
            raise ValueError("Due kind must be ABSOLUTE or RELATIVE")
        return self


@router.post("/{workspace_id}/controls")
def add_control_item(workspace_id: int, body: ControlItemIn, response: Response,
                     user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        project = _readable_project(conn, workspace_id, user)
        _require_preparer(project, actor)
        _require_editable(project)
        source = _clause_source(conn, project)
        clause = _validate_clause_selection(source, body)
        for participant in (body.executor_user_id, body.controller_user_id):
            if not _active_assignments(conn, participant):
                raise HTTPException(422, f"Employee {participant} has no active assignment")
        row = conn.execute(text("""
            INSERT INTO public.operational_order_memo_control_items
              (workspace_id,clause,executor_user_id,controller_user_id,expected_result,
               due_kind,due_date,trigger_event,offset_calendar_days,manual_trigger_date,
               check_date,created_by_user_id)
            VALUES (:workspace,:clause,:executor,:controller,:expected,:kind,:due,:trigger,
                    :days,:manual,:check,:actor) RETURNING id
        """), {"workspace": workspace_id, "clause": f'{clause["number"]}. {clause["text"]}',
               "executor": body.executor_user_id, "controller": body.controller_user_id,
               "expected": body.expected_result.strip(), "kind": body.due_kind,
               "due": body.due_date, "trigger": body.trigger_event,
               "days": body.offset_calendar_days, "manual": body.manual_trigger_date,
               "check": body.check_date, "actor": actor}).mappings().one()
        _insert_clause_binding(conn, row["id"], source, clause, actor)
        return {"id": row["id"]}


class ConfirmClauseIn(BaseModel):
    version_kind: str
    version_id: int = Field(ge=1)
    clause_number: str = Field(min_length=1, max_length=40)
    clause_text: str = Field(min_length=1, max_length=2000)


@router.post("/controls/{item_id}/clause")
def confirm_control_clause(item_id: int, body: ConfirmClauseIn, response: Response,
                           user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        item = _item(conn, item_id)
        project = _readable_project(conn, item["workspace_id"], user)
        _require_preparer(project, actor)
        _require_editable(project)
        source = _clause_source(conn, project)
        clause = _validate_clause_selection(source, body)
        current = _latest_clause_binding(conn, item_id)
        if (current and current["version_kind"] == source["kind"]
                and current["version_id"] == source["id"]
                and current["clause_number"] == clause["number"]
                and current["clause_text"] == clause["text"]):
            return {"id": item_id, "confirmed": True}
        _insert_clause_binding(conn, item_id, source, clause, actor)
        conn.execute(text("""
            UPDATE public.operational_order_memo_control_items
            SET clause=:clause,updated_at=now() WHERE id=:id
        """), {"clause": f'{clause["number"]}. {clause["text"]}', "id": item_id})
        return {"id": item_id, "confirmed": True}


@router.delete("/controls/{item_id}")
def remove_control_item(item_id: int, response: Response,
                        user: dict = Depends(get_current_user)):
    _no_store(response)
    actor = _uid(user)
    with engine.begin() as conn:
        item = _item(conn, item_id)
        project = _readable_project(conn, item["workspace_id"], user)
        _require_preparer(project, actor)
        _require_editable(project)
        if conn.execute(text("""
            SELECT 1 FROM public.operational_order_memo_control_results
            WHERE item_id=:id LIMIT 1
        """), {"id": item_id}).first():
            raise HTTPException(409, "Пункт с результатами нельзя удалить")
        conn.execute(text("""
            DELETE FROM public.operational_order_memo_control_items WHERE id=:id
        """), {"id": item_id})
        return {"id": item_id, "removed": True}


@router.post("/controls/{item_id}/results")
async def submit_control_result(item_id: int, response: Response,
                                file: UploadFile = File(...),
                                user: dict = Depends(get_current_user)):
    _no_store(response)
    name = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not name or len(name) > 255 or not name.lower().endswith((".docx", ".pdf")):
        raise HTTPException(422, "Select a DOCX or PDF result")
    content = await file.read(MAX_BYTES + 1)
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(413, "Result must be 10 MB or smaller")
    actor = _uid(user)
    with engine.begin() as conn:
        item = _item(conn, item_id)
        project = _readable_project(conn, item["workspace_id"], user)
        if item["executor_user_id"] != actor:
            raise HTTPException(403, "Only the executor may submit a result")
        if project["document_status"] not in {"SIGNED", "REGISTERED", "PUBLISHED"}:
            raise HTTPException(409, "The order must be signed before execution")
        if item["status"] not in {"OPEN", "RETURNED"}:
            raise HTTPException(409, "This control item is not awaiting a result")
        row = conn.execute(text("""
            INSERT INTO public.operational_order_memo_control_results
              (item_id,file_name,file_content,sha256,submitted_by_user_id)
            VALUES (:item,:name,:bytes,:sha,:actor) RETURNING id
        """), {"item": item_id, "name": name, "bytes": content,
               "sha": hashlib.sha256(content).hexdigest(), "actor": actor}).mappings().one()
        conn.execute(text("""
            UPDATE public.operational_order_memo_control_items
            SET status='SUBMITTED',updated_at=now() WHERE id=:id
        """), {"id": item_id})
        return {"result_id": row["id"], "status": "SUBMITTED"}


class ControlDecisionIn(BaseModel):
    decision: str
    comment: str = ""


@router.post("/controls/{item_id}/decision")
def decide_control_result(item_id: int, body: ControlDecisionIn, response: Response,
                          user: dict = Depends(get_current_user)):
    _no_store(response)
    if body.decision not in {"ACCEPTED", "RETURNED"}:
        raise HTTPException(422, "Decision must be ACCEPTED or RETURNED")
    if body.decision == "RETURNED" and not body.comment.strip():
        raise HTTPException(422, "A return comment is required")
    actor = _uid(user)
    with engine.begin() as conn:
        item = _item(conn, item_id)
        _readable_project(conn, item["workspace_id"], user)
        if item["controller_user_id"] != actor:
            raise HTTPException(403, "Only the controller may decide")
        if item["status"] != "SUBMITTED":
            raise HTTPException(409, "No submitted result is awaiting control")
        latest = conn.execute(text("""
            SELECT id FROM public.operational_order_memo_control_results
            WHERE item_id=:id ORDER BY id DESC LIMIT 1 FOR UPDATE
        """), {"id": item_id}).mappings().one()
        conn.execute(text("""
            UPDATE public.operational_order_memo_control_results
            SET decision=:decision,controller_user_id=:actor,controller_comment=:comment,
                decided_at=now() WHERE id=:id
        """), {"decision": body.decision, "actor": actor,
               "comment": body.comment.strip() or None, "id": latest["id"]})
        conn.execute(text("""
            UPDATE public.operational_order_memo_control_items
            SET status=:status,updated_at=now() WHERE id=:id
        """), {"status": body.decision, "id": item_id})
        return {"id": item_id, "status": body.decision}


@router.get("/controls/{item_id}/results/{result_id}/file")
def download_control_result(item_id: int, result_id: int,
                            user: dict = Depends(get_current_user)):
    with engine.connect() as conn:
        item = _item(conn, item_id)
        _readable_project(conn, item["workspace_id"], user)
        row = conn.execute(text("""
            SELECT file_name,file_content,sha256 FROM public.operational_order_memo_control_results
            WHERE id=:result AND item_id=:item
        """), {"result": result_id, "item": item_id}).mappings().first()
        if not row:
            raise HTTPException(404, "Result not found")
        content = bytes(row["file_content"])
        if hashlib.sha256(content).hexdigest() != row["sha256"]:
            raise HTTPException(409, "Result integrity check failed")
    media = DOCX_CONTENT_TYPE if row["file_name"].lower().endswith(".docx") else "application/pdf"
    return Response(content=content, media_type=media, headers={
        "Cache-Control": "private, no-store", "Vary": "Authorization",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['file_name'])}",
    })
