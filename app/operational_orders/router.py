"""Operational Orders intake API."""
from __future__ import annotations

from typing import Any
from datetime import date, datetime
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import text
from app.db.engine import engine
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.incoming_information.domain.content_disposition import build_attachment_content_disposition
from app.incoming_information.infrastructure.attachment_storage import delete_staging_attachment, write_staging_attachment
from app.services.table_export import build_table_workbook
from app.directory.common import as_http500, call_service
from app.operational_orders.auth_projection import has_any_operational_orders_read
from app.operational_orders.errors import (
    OperationalOrderBlockNotFoundError,
    OperationalOrderArchiveReviewConflictError,
    OperationalOrderArchiveRowNotFoundError,
    OperationalOrderClarificationNotFoundError,
    OperationalOrderConfirmationConflictError,
    OperationalOrderConfirmationNotFoundError,
    OperationalOrderConfirmationPartyMismatchError,
    OperationalOrderConfirmationStaleTextError,
    OperationalOrderDocumentNotFoundError,
    OperationalOrderDocumentVersionConflictError,
    OperationalOrderDocumentVersionNotFoundError,
    OperationalOrderDocumentAlreadyReadyError,
    OperationalOrderDocumentAlreadySignedError,
    OperationalOrderDocumentNotReadyError,
    OperationalOrderDocumentStatusConflictError,
    OperationalOrderEditorialPackageNotReadyError,
    OperationalOrderForbiddenError,
    OperationalOrderInvalidWorkspaceStageError,
    OperationalOrderLifecycleTransitionForbiddenError,
    OperationalOrderPromotionNotReadyError,
    OperationalOrderPromotionVersionConflictError,
    OperationalOrderRevisionRequiredError,
    OperationalOrderReconciliationNotFoundError,
    OperationalOrderReconciliationStaleError,
    OperationalOrderSigningAuthorityConflictError,
    OperationalOrderSigningAuthorityInvalidError,
    OperationalOrderSigningAuthorityNotFoundError,
    OperationalOrderSignAuthorityMismatchError,
    OperationalOrderSignIdempotencyConflictError,
    OperationalOrderSignOverrideReasonRequiredError,
    OperationalOrderSnapshotIntegrityError,
    OperationalOrderSubmittedTextImmutableError,
    OperationalOrderTranslationAssignmentConflictError,
    OperationalOrderTranslationAssignmentNotFoundError,
    OperationalOrderTranslationSourceStaleError,
    OperationalOrderValidationBlockedError,
    OperationalOrderValidationError,
    OperationalOrderVersionConflictError,
    OperationalOrderWorkspaceFrozenError,
    OperationalOrderWorkspaceNotFoundError,
)
from app.operational_orders.editorial_permissions import (
    can_assign_translation,
    can_confirm_as_content_author,
    can_confirm_content,
    can_mark_editorial_ready,
    can_read_editorial,
    can_reconcile,
    can_work_translation,
    user_matches_content_author,
)
from app.operational_orders.permissions import (
    PERMISSION_INTAKE_OPERATE,
    can_create_intake,
    can_operate_intake,
    can_read_workspace,
)
from app.operational_orders.promotion_permissions import (
    PERMISSION_PROMOTE,
    can_promote_workspace,
    can_read_document,
)
from app.operational_orders.lifecycle_permissions import (
    can_assign_signing_authority,
    can_mark_ready_for_signature,
    can_read_signature_readiness,
    can_return_from_signature,
    can_register_document,
    can_sign_document,
)
from app.operational_orders.scope import (
    assert_document_in_scope,
    assert_submitting_unit_in_scope,
    assert_workspace_matches_document,
    resolve_user_scope_unit_ids,
)
from app.security.admin_permissions import has_admin_permission
from app.security.directory_scope import is_privileged
from app.operational_orders.schemas.draft_workspace import (
    ClarificationResolveIn,
    DraftBlockAddIn,
    DraftBlockEffectivePatchIn,
    DraftWorkspaceCreateIn,
    DraftWorkspaceEditIn,
    DraftWorkspaceDetailOut,
    DraftWorkspaceListOut,
    VersionedActionIn,
)
from app.operational_orders.schemas.document_aggregate import (
    DocumentDetailOut,
    RegisterDocumentIn,
    DocumentListOut,
    DocumentLocalizationListOut,
    DocumentVersionDetailOut,
    PromotionIn,
    PromotionResultOut,
    ReadyForSignatureResultOut,
    ReturnToCreatedIn,
    ReturnToCreatedResultOut,
    SignDocumentIn,
    SignDocumentResultOut,
    SignatureReadinessOut,
    SigningAuthorityAssignIn,
    SigningAuthorityResultOut,
    VersionedDocumentActionIn,
)
from app.operational_orders.schemas.editorial_workflow import (
    BilingualReconciliationCreateIn,
    BilingualReconciliationInvalidateIn,
    BilingualReconciliationListOut,
    ContentConfirmationCreateIn,
    ContentConfirmationListOut,
    ContentConfirmationRevokeIn,
    EditorialPackageValidationOut,
    TranslationAssignmentActionIn,
    TranslationAssignmentCompleteIn,
    TranslationAssignmentCreateIn,
    TranslationAssignmentListOut,
)
from app.operational_orders.schemas.archive_review import (
    ArchiveInitialReviewState,
    ArchiveReviewDetailOut,
    ArchiveReviewListOut,
    ArchiveReviewOutcomeFilter,
    ArchiveReviewReturnIn,
    ArchiveReviewUpdateIn,
    ArchiveReviewCardUpdateIn,
)
from app.operational_orders.schemas.journal import JournalListOut
from app.operational_orders.schemas.author_authority import (
    AuthorAssignmentConfirmIn, AuthorAssignmentSelectIn, AuthorAssignmentStateOut,
    SupervisorAuthorityConfirmIn, SupervisorAuthorityOut,
)
from app.operational_orders.services import draft_intake_service as svc
from app.operational_orders.services import author_authority_service as authority_svc
from app.operational_orders.services import archive_review_service as archive_review_svc
from app.operational_orders.services import archive_review_card_service as archive_card_svc
from app.operational_orders.services import journal_service as journal_svc
from app.operational_orders.services import editorial_workflow_service as editorial_svc
from app.operational_orders.services import promotion_service as promotion_svc
from app.operational_orders.services import lifecycle_service as lifecycle_svc
from app.operational_orders.services import publication_service as publication_svc
from app.operational_orders.repository import lifecycle_available
from app.operational_orders.schemas import mappers

router = APIRouter(prefix="/api/operational-orders", tags=["operational-orders"])


class TravelerInput(BaseModel):
    employee_id: int = Field(ge=1)
    position_id: int = Field(ge=1)
    org_unit_id: int = Field(ge=1)
    period_start: date
    period_end: date


@router.get("/draft-workspaces/{workspace_id}/travelers")
def list_workspace_travelers(workspace_id: int, user: dict[str, Any] = Depends(get_current_user)):
    detail = call_service(svc.get_workspace, workspace_id=workspace_id)
    ws = detail["workspace"]
    if not can_read_workspace(user, ws):
        raise HTTPException(403, "Нет доступа к проекту приказа.")
    with engine.connect() as conn:
        rows = conn.execute(text("""
          SELECT tr.employee_id,e.full_name AS employee_name,tr.position_id,p.name AS position_name,
                 tr.org_unit_id,ou.name AS unit_name,tr.period_start,tr.period_end
          FROM public.operational_order_travelers tr
          JOIN public.employees e ON e.employee_id=tr.employee_id
          JOIN public.positions p ON p.position_id=tr.position_id
          JOIN public.org_units ou ON ou.unit_id=tr.org_unit_id
          WHERE tr.workspace_id=:workspace ORDER BY e.full_name,tr.employee_id
        """), {"workspace": workspace_id}).mappings().all()
        candidates = conn.execute(text("""
          SELECT DISTINCT ON (e.employee_id) e.employee_id,e.full_name AS employee_name,
                 pa.position_id,p.name AS position_name,pa.org_unit_id,ou.name AS unit_name
          FROM public.employees e
          JOIN public.person_assignments pa ON pa.person_id=e.person_id
            AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
            AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
            AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
          JOIN public.positions p ON p.position_id=pa.position_id
          JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
          WHERE e.is_active IS TRUE AND pa.org_unit_id=:unit
          ORDER BY e.employee_id,pa.start_date DESC LIMIT 500
        """), {"unit": int(ws["submitting_org_unit_id"])}).mappings().all()
    return {"items": [dict(row) for row in rows], "candidates": [dict(row) for row in candidates],
            "can_edit": bool(can_operate_intake(user, ws) and ws["document_id"] is None)}


@router.put("/draft-workspaces/{workspace_id}/travelers/{employee_id}")
def save_workspace_traveler(workspace_id: int, employee_id: int, body: TravelerInput,
                            user: dict[str, Any] = Depends(get_current_user)):
    detail = call_service(svc.get_workspace, workspace_id=workspace_id)
    ws = detail["workspace"]
    if not can_operate_intake(user, ws) or ws["document_id"] is not None:
        raise HTTPException(403, "Нет права изменять командируемых в этом проекте.")
    if body.employee_id != employee_id or body.period_end < body.period_start:
        raise HTTPException(422, "Проверьте сотрудника и период командировки.")
    if body.org_unit_id != int(ws["submitting_org_unit_id"]):
        raise HTTPException(422, "Отделение командируемого должно совпадать с отделением проекта.")
    with engine.begin() as conn:
        valid = conn.execute(text("""
          SELECT 1 FROM public.employees e JOIN public.person_assignments pa ON pa.person_id=e.person_id
          WHERE e.employee_id=:employee AND e.is_active IS TRUE
            AND pa.position_id=:position AND pa.org_unit_id=:unit
            AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE AND pa.lifecycle_status='active'
            AND pa.start_date<=CURRENT_DATE AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
        """), {"employee": employee_id, "position": body.position_id,
                "unit": body.org_unit_id}).first()
        if not valid:
            raise HTTPException(422, "Не найдено действующее назначение сотрудника в выбранном отделении.")
        conn.execute(text("""
          INSERT INTO public.operational_order_travelers
            (workspace_id,employee_id,position_id,org_unit_id,period_start,period_end)
          VALUES (:workspace,:employee,:position,:unit,:start,:end)
          ON CONFLICT (workspace_id,employee_id) DO UPDATE SET
            position_id=EXCLUDED.position_id,org_unit_id=EXCLUDED.org_unit_id,
            period_start=EXCLUDED.period_start,period_end=EXCLUDED.period_end,updated_at=now()
        """), {"workspace": workspace_id, "employee": employee_id,
                "position": body.position_id, "unit": body.org_unit_id,
                "start": body.period_start, "end": body.period_end})
    return {"workspace_id": workspace_id, "employee_id": employee_id}


@router.delete("/draft-workspaces/{workspace_id}/travelers/{employee_id}")
def delete_workspace_traveler(workspace_id: int, employee_id: int,
                              user: dict[str, Any] = Depends(get_current_user)):
    detail = call_service(svc.get_workspace, workspace_id=workspace_id)
    ws = detail["workspace"]
    if not can_operate_intake(user, ws) or ws["document_id"] is not None:
        raise HTTPException(403, "Нет права изменять командируемых в этом проекте.")
    with engine.begin() as conn:
        conn.execute(text("""
          DELETE FROM public.operational_order_travelers
          WHERE workspace_id=:workspace AND employee_id=:employee
        """), {"workspace": workspace_id, "employee": employee_id})
    return {"deleted": True}
PERMISSION_ARCHIVE_REVIEW = "OPERATIONAL_ORDER_ARCHIVE_REVIEW"


@router.get("/journal", response_model=JournalListOut)
def list_journal_endpoint(
    q: str | None = Query(default=None, max_length=200),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    source: str | None = Query(default=None),
    status: str | None = Query(default=None),
    org_group_id: int | None = Query(default=None, ge=1),
    submitting_org_unit_id: int | None = Query(default=None, ge=1),
    position_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    can_read_documents = is_privileged(user) or has_any_operational_orders_read(user)
    can_read_archive = can_read_documents or has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW)
    if not can_read_archive:
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        scope = resolve_user_scope_unit_ids(user) if can_read_documents else set()
        result = call_service(
            journal_svc.list_journal,
            search=q,
            date_from=date_from,
            date_to=date_to,
            source=source,
            status=status,
            org_group_id=org_group_id,
            submitting_org_unit_id=submitting_org_unit_id,
            position_id=position_id,
            scope_unit_ids=sorted(scope) if scope is not None else None,
            viewer_user_id=user_id,
            include_documents=can_read_documents,
            limit=limit,
            offset=offset,
        )
        return JournalListOut.model_validate(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


_JOURNAL_STATUS_LABELS = {
    "CREATED": "Создан", "READY_FOR_SIGNATURE": "Готов к подписи",
    "SIGNED": "Подписан", "REGISTERED": "Зарегистрирован",
    "PUBLISHED": "Опубликован", "VOIDED": "Аннулирован",
    "CONFIRMED": "Подтверждён",
}


@router.get("/journal/export.xlsx")
def export_journal_endpoint(
    q: str | None = Query(default=None, max_length=200),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    source: str | None = Query(default=None),
    status: str | None = Query(default=None),
    org_group_id: int | None = Query(default=None, ge=1),
    submitting_org_unit_id: int | None = Query(default=None, ge=1),
    position_id: int | None = Query(default=None, ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> Response:
    # The same query and authorization path as GET /journal, starting at page zero.
    offset = 0
    rows = []
    while True:
        page = list_journal_endpoint(q=q, date_from=date_from, date_to=date_to,
                                     source=source, status=status,
                                     org_group_id=org_group_id,
                                     submitting_org_unit_id=submitting_org_unit_id,
                                     position_id=position_id,
                                     limit=200, offset=offset, user=user)
        rows.extend(page.items)
        offset += len(page.items)
        if offset >= page.total:
            break
        if not page.items:
            raise HTTPException(status_code=409, detail="Список изменился во время выгрузки. Повторите выгрузку.")
    if len(rows) > 1048575:
        raise HTTPException(status_code=422, detail="Слишком много строк для одного листа Excel.")
    data = ((row.order_number or f"ID {row.record_id}", row.order_date,
             row.title or "—", "Архив" if row.source == "ARCHIVE" else "В системе",
             _JOURNAL_STATUS_LABELS.get(row.status, row.status)) for row in rows)
    content = build_table_workbook(
        ["Номер", "Дата приказа", "Заголовок", "Источник", "Статус"],
        data, title="Приказы", widths=[22, 18, 70, 18, 24],
    )
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="operational_orders.xlsx"',
                             "Cache-Control": "no-store"})


def _require_user_id(user: dict[str, Any]) -> int:
    uid = user.get("user_id") or user.get("id")
    if uid is None:
        raise HTTPException(status_code=401, detail="Unauthorized.")
    return int(uid)


def _domain_http(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    code = getattr(exc, "code", "OO_ERROR")
    if isinstance(exc, OperationalOrderArchiveRowNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderArchiveReviewConflictError):
        return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderWorkspaceNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, (OperationalOrderDocumentNotFoundError, OperationalOrderDocumentVersionNotFoundError)):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderBlockNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderClarificationNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderTranslationAssignmentNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderConfirmationNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderReconciliationNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderForbiddenError):
        return HTTPException(status_code=403, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderSignAuthorityMismatchError):
        return HTTPException(status_code=403, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderVersionConflictError):
        return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderDocumentVersionConflictError):
        return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderPromotionVersionConflictError):
        return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})
    if isinstance(
        exc,
        (
            OperationalOrderSubmittedTextImmutableError,
            OperationalOrderInvalidWorkspaceStageError,
            OperationalOrderTranslationAssignmentConflictError,
            OperationalOrderTranslationSourceStaleError,
            OperationalOrderConfirmationPartyMismatchError,
            OperationalOrderConfirmationStaleTextError,
            OperationalOrderConfirmationConflictError,
            OperationalOrderReconciliationStaleError,
            OperationalOrderEditorialPackageNotReadyError,
            OperationalOrderPromotionNotReadyError,
            OperationalOrderWorkspaceFrozenError,
            OperationalOrderDocumentAlreadyReadyError,
            OperationalOrderDocumentAlreadySignedError,
            OperationalOrderDocumentStatusConflictError,
            OperationalOrderSigningAuthorityConflictError,
            OperationalOrderSigningAuthorityInvalidError,
            OperationalOrderSignIdempotencyConflictError,
            OperationalOrderSnapshotIntegrityError,
            OperationalOrderRevisionRequiredError,
            OperationalOrderLifecycleTransitionForbiddenError,
        ),
    ):
        return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderDocumentNotReadyError):
        return HTTPException(status_code=409, detail={"code": code, "message": str(exc)})
    if isinstance(exc, OperationalOrderSigningAuthorityNotFoundError):
        return HTTPException(status_code=404, detail={"code": code, "message": str(exc)})
    if isinstance(exc, (OperationalOrderValidationBlockedError, OperationalOrderValidationError)):
        status = 422 if isinstance(exc, OperationalOrderValidationError) else 409
        return HTTPException(status_code=status, detail={"code": code, "message": str(exc)})
    return as_http500(exc)


@router.get("/archive-review", response_model=ArchiveReviewListOut)
def list_archive_review_endpoint(
    search: str | None = Query(default=None, max_length=200),
    initial_review_state: ArchiveInitialReviewState | None = Query(default=None),
    review_outcome: ArchiveReviewOutcomeFilter | None = Query(default=None),
    archive_section: str | None = Query(default=None, max_length=500),
    org_group_id: int | None = Query(default=None, ge=1),
    org_unit_id: int | None = Query(default=None, ge=1),
    position_id: int | None = Query(default=None, ge=1),
    only_missing_requisites: bool = Query(default=False),
    only_duplicate_sha: bool = Query(default=False),
    only_order_298: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not (
        is_privileged(user)
        or has_any_operational_orders_read(user)
        or has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW)
    ):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        return call_service(
            archive_review_svc.list_latest_archive_review,
            search=search,
            initial_review_state=initial_review_state,
            review_outcome=review_outcome,
            archive_section=archive_section,
            org_group_id=org_group_id,
            org_unit_id=org_unit_id,
            position_id=position_id,
            only_missing_requisites=only_missing_requisites,
            only_duplicate_sha=only_duplicate_sha,
            only_order_298=only_order_298,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/archive-review/filter-options")
def archive_review_filter_options_endpoint(
    org_group_id: int | None = Query(default=None, ge=1),
    org_unit_id: int | None = Query(default=None, ge=1),
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not (is_privileged(user) or has_any_operational_orders_read(user)
            or has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW)):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        return call_service(archive_review_svc.archive_review_filter_options,
                            org_group_id=org_group_id, org_unit_id=org_unit_id)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/archive-review/rows/{row_id}", response_model=ArchiveReviewDetailOut)
def get_archive_review_row_endpoint(
    row_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not (
        is_privileged(user)
        or has_any_operational_orders_read(user)
        or has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW)
    ):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        return call_service(archive_review_svc.get_archive_review_row, row_id=row_id)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.patch("/archive-review/rows/{row_id}", response_model=ArchiveReviewDetailOut)
def save_archive_review_endpoint(
    row_id: int,
    body: ArchiveReviewUpdateIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        return call_service(
            archive_review_svc.save_archive_review,
            row_id=row_id,
            actor_user_id=user_id,
            **body.model_dump(),
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/archive-review/comment-author")
def archive_comment_author_endpoint(user: dict[str, Any] = Depends(get_current_user)):
    user_id = _require_user_id(user)
    if not has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    return call_service(archive_review_svc.current_review_comment_author, actor_user_id=user_id)


@router.get("/archive-review/control-periodicities")
def archive_control_periodicities_endpoint(user: dict[str, Any] = Depends(get_current_user)):
    user_id = _require_user_id(user)
    if not (is_privileged(user) or has_any_operational_orders_read(user)
            or has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW)):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    return call_service(archive_card_svc.control_periodicities)


@router.get("/archive-review/controller-candidates")
def archive_controller_candidates_endpoint(user: dict[str, Any] = Depends(get_current_user)):
    user_id = _require_user_id(user)
    if not has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    return call_service(archive_card_svc.controller_candidates)


@router.get("/archive-review/unit-candidates")
def archive_unit_candidates_endpoint(user: dict[str, Any] = Depends(get_current_user)):
    user_id = _require_user_id(user)
    if not has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    return call_service(archive_card_svc.unit_candidates)


@router.post("/archive-review/rows/{row_id}/save", response_model=ArchiveReviewDetailOut)
async def save_archive_review_card_endpoint(
    row_id: int,
    payload: str = Form(...),
    files: list[UploadFile] | None = File(default=None),
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        body = ArchiveReviewCardUpdateIn.model_validate_json(payload)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    uploads = files or []
    if len(uploads) > 5:
        raise HTTPException(status_code=422, detail="At most five DOCX files per save.")
    staged: list[dict[str, str]] = []
    try:
        for upload in uploads:
            filename = (upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
            if not filename.lower().endswith(".docx") or len(filename) > 255 or len(filename) <= 5:
                raise HTTPException(status_code=422, detail="Only .docx attachments are allowed.")
            content = await upload.read(10 * 1024 * 1024 + 1)
            if len(content) > 10 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="DOCX exceeds 10 MB.")
            if not content:
                raise HTTPException(status_code=422, detail="DOCX file is empty.")
            staging_id = uuid.uuid4().hex
            write_staging_attachment(staging_id, content)
            staged.append({"staging_id": staging_id, "filename": filename})
        return call_service(archive_card_svc.save_review_card, row_id=row_id,
                            actor_user_id=user_id, update=body.model_dump(), staged_files=staged)
    except HTTPException:
        raise
    except Exception as exc:
        raise _domain_http(exc) from exc
    finally:
        for item in staged:
            delete_staging_attachment(item["staging_id"])


@router.get("/archive-review/rows/{row_id}/attachments/{attachment_id}/download")
def download_archive_review_attachment_endpoint(
    row_id: int,
    attachment_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not (is_privileged(user) or has_any_operational_orders_read(user)
            or has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW)):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        attachment, content = call_service(archive_card_svc.read_attachment,
                                           row_id=row_id, attachment_id=attachment_id)
        return Response(content, media_type=attachment["content_type"],
                        headers={"Content-Disposition": build_attachment_content_disposition(attachment["original_filename"]),
                                 "Cache-Control": "no-store"})
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/archive-review/rows/{row_id}/return", response_model=ArchiveReviewDetailOut)
def return_archive_review_endpoint(
    row_id: int,
    body: ArchiveReviewReturnIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    user_id = _require_user_id(user)
    if not has_admin_permission(user_id, PERMISSION_ARCHIVE_REVIEW):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        return call_service(
            archive_review_svc.return_archive_review,
            row_id=row_id,
            actor_user_id=user_id,
            **body.model_dump(),
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces", response_model=DraftWorkspaceDetailOut)
def create_draft_workspace(
    body: DraftWorkspaceCreateIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    if not can_create_intake(user):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    try:
        assert_submitting_unit_in_scope(user, body.submitting_org_unit_id)
        detail = call_service(
            svc.create_submission,
            initiator_type=body.initiator.reference_type,
            initiator_reference=body.initiator.reference,
            initiator_display_name=body.initiator.display_name,
            content_author_type=body.content_author.reference_type,
            content_author_reference=body.content_author.reference,
            content_author_display_name=body.content_author.display_name,
            submitting_org_unit_id=body.submitting_org_unit_id,
            record_creator_user_id=_require_user_id(user),
            blocks=[block.model_dump() for block in body.blocks],
            organization_id=body.organization_id,
            proposed_title=body.proposed_title,
            proposed_signer_type=body.proposed_signer.reference_type if body.proposed_signer else None,
            proposed_signer_reference=body.proposed_signer.reference if body.proposed_signer else None,
            proposed_signer_display_name=body.proposed_signer.display_name if body.proposed_signer else None,
            source_language=body.source_language,
            required_locales=body.required_locales,
            test_record=body.test_record,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/draft-workspaces", response_model=DraftWorkspaceListOut)
def list_draft_workspaces(
    q: str | None = Query(default=None),
    stage: str | None = Query(default=None),
    org_group_id: int | None = Query(default=None, ge=1),
    submitting_org_unit_id: int | None = Query(default=None),
    position_id: int | None = Query(default=None, ge=1),
    record_creator_user_id: int | None = Query(default=None),
    drafting_path: str | None = Query(default=None),
    promoted: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
):
    if not (can_create_intake(user) or has_any_operational_orders_read(user)):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    creator_filter = record_creator_user_id
    user_id = _require_user_id(user)
    scope_unit_ids = resolve_user_scope_unit_ids(user)
    if creator_filter is None and not (
        is_privileged(user) or has_admin_permission(user_id, PERMISSION_INTAKE_OPERATE)
    ):
        creator_filter = user_id
    try:
        result = call_service(
            svc.list_workspaces,
            q=q,
            stage=stage,
            org_group_id=org_group_id,
            submitting_org_unit_id=submitting_org_unit_id,
            position_id=position_id,
            record_creator_user_id=creator_filter,
            drafting_path=drafting_path,
            promoted=promoted,
            scope_unit_ids=sorted(scope_unit_ids) if scope_unit_ids is not None else None,
            limit=limit,
            offset=offset,
        )
        return mappers.to_list_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/draft-workspaces/{workspace_id}", response_model=DraftWorkspaceDetailOut)
def get_draft_workspace(
    workspace_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_workspace(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        ws = detail["workspace"]
        detail["can_edit"] = (can_operate_intake(user, ws) and ws["document_id"] is None
                              and ws["stage"] in {"SUBMITTED", "ACCEPTED", "INTAKE_REVIEW",
                                                  "CLARIFICATION_REQUIRED"})
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/draft-workspaces/{workspace_id}/initiating-memo")
def get_draft_initiating_memo(
    workspace_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_workspace(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        return call_service(svc.get_initiating_memo, workspace_id=workspace_id,
                            user_id=_require_user_id(user))
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/draft-workspaces/{workspace_id}/editor-options")
def get_draft_editor_options(
    workspace_id: int,
    q: str = Query(default="", max_length=120),
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        scope = resolve_user_scope_unit_ids(user)
        return call_service(svc.get_editor_options, workspace_id=workspace_id,
                            query=q, scope_unit_ids=sorted(scope) if scope is not None else None)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.patch("/draft-workspaces/{workspace_id}", response_model=DraftWorkspaceDetailOut)
def edit_draft_workspace(
    workspace_id: int,
    body: DraftWorkspaceEditIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        assert_submitting_unit_in_scope(user, body.submitting_org_unit_id)
        edited = call_service(
            svc.edit_workspace, workspace_id=workspace_id,
            actor_user_id=_require_user_id(user), **body.model_dump(),
        )
        edited["can_edit"] = True
        return mappers.to_detail_out(edited)
    except Exception as exc:
        raise _domain_http(exc) from exc


def _author_assignment_state(detail: dict[str, Any]) -> AuthorAssignmentStateOut:
    ws = detail["workspace"]
    return AuthorAssignmentStateOut.model_validate({
        key: ws.get(key) for key in AuthorAssignmentStateOut.model_fields
    })


@router.post("/draft-workspaces/{workspace_id}/author-assignment", response_model=AuthorAssignmentStateOut)
def select_author_assignment(
    workspace_id: int, body: AuthorAssignmentSelectIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_workspace(user, detail["workspace"]) or not user_matches_content_author(
            user, detail["workspace"]
        ):
            raise OperationalOrderForbiddenError("Access denied.")
        return _author_assignment_state(call_service(
            authority_svc.select_author_assignment,
            workspace_id=workspace_id, author_person_id=body.author_person_id,
            author_assignment_id=body.author_assignment_id,
            actor_user_id=_require_user_id(user), expected_version=body.expected_version,
        ))
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/author-assignment/confirm", response_model=AuthorAssignmentStateOut)
def confirm_author_assignment(
    workspace_id: int, body: AuthorAssignmentConfirmIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        return _author_assignment_state(call_service(
            authority_svc.confirm_author_assignment,
            workspace_id=workspace_id, actor_user_id=_require_user_id(user),
            basis=body.basis, expected_version=body.expected_version,
        ))
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/supervisor-authorities/confirm", response_model=SupervisorAuthorityOut)
def confirm_supervisor_authority(
    workspace_id: int, body: SupervisorAuthorityConfirmIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        return call_service(
            authority_svc.confirm_supervisor_authority,
            workspace_id=workspace_id, supervisor_user_id=body.supervisor_user_id,
            actor_user_id=_require_user_id(user), basis=body.basis,
            starts_at=body.starts_at, ends_at=body.ends_at,
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/supervisor-authorities/{authority_id}/grant", response_model=SupervisorAuthorityOut)
def grant_supervisor_authority(
    workspace_id: int, authority_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        return call_service(authority_svc.change_supervisor_authority,
                            workspace_id=workspace_id, authority_id=authority_id,
                            actor_user_id=_require_user_id(user))
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/supervisor-authorities/{authority_id}/revoke", response_model=SupervisorAuthorityOut)
def revoke_supervisor_authority(
    workspace_id: int, authority_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        return call_service(authority_svc.change_supervisor_authority,
                            workspace_id=workspace_id, authority_id=authority_id,
                            actor_user_id=_require_user_id(user), revoke=True)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/accept", response_model=DraftWorkspaceDetailOut)
def accept_draft_workspace(
    workspace_id: int,
    body: VersionedActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            svc.accept_submission,
            workspace_id=workspace_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/blocks", response_model=DraftWorkspaceDetailOut)
def add_draft_block(
    workspace_id: int,
    body: DraftBlockAddIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            svc.add_draft_block,
            workspace_id=workspace_id,
            locale=body.locale,
            block_type=body.block_type,
            submitted_text=body.submitted_text,
            source_type=body.source_type,
            sequence=body.sequence,
            actor_user_id=_require_user_id(user),
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.patch("/draft-workspaces/{workspace_id}/blocks/{block_id}", response_model=DraftWorkspaceDetailOut)
def patch_draft_block_effective_text(
    workspace_id: int,
    block_id: int,
    body: DraftBlockEffectivePatchIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            svc.update_workspace_effective_text,
            workspace_id=workspace_id,
            block_id=block_id,
            workspace_effective_text=body.workspace_effective_text,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/validate", response_model=DraftWorkspaceDetailOut)
def validate_draft_workspace(
    workspace_id: int,
    body: VersionedActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            svc.run_intake_validation,
            workspace_id=workspace_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/clarifications/{clarification_id}/resolve",
    response_model=DraftWorkspaceDetailOut,
)
def resolve_clarification(
    workspace_id: int,
    clarification_id: int,
    body: ClarificationResolveIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            svc.resolve_clarification,
            workspace_id=workspace_id,
            clarification_id=clarification_id,
            actor_user_id=_require_user_id(user),
            resolution_note=body.resolution_note,
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/ready-for-editorial", response_model=DraftWorkspaceDetailOut)
def ready_for_editorial(
    workspace_id: int,
    body: VersionedActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_operate_intake(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            svc.mark_ready_for_editorial,
            workspace_id=workspace_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/translation-assignments", response_model=DraftWorkspaceDetailOut)
def create_translation_assignment(
    workspace_id: int,
    body: TranslationAssignmentCreateIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_assign_translation(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.create_translation_assignment,
            workspace_id=workspace_id,
            target_locale=body.target_locale,
            assigned_to_type=body.assigned_to.reference_type,
            assigned_to_reference=body.assigned_to.reference,
            assigned_to_display_name=body.assigned_to.display_name,
            assigned_by_user_id=_require_user_id(user),
            due_at=body.due_at,
            notes=body.notes,
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get(
    "/draft-workspaces/{workspace_id}/translation-assignments",
    response_model=TranslationAssignmentListOut,
)
def list_translation_assignments(
    workspace_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_editorial(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(editorial_svc.list_translation_assignments, workspace_id=workspace_id)
        return TranslationAssignmentListOut.model_validate(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/translation-assignments/{assignment_id}/accept",
    response_model=DraftWorkspaceDetailOut,
)
def accept_translation_assignment(
    workspace_id: int,
    assignment_id: int,
    body: TranslationAssignmentActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        assignments = detail.get("translation_assignments", [])
        assignment = next((a for a in assignments if int(a["id"]) == int(assignment_id)), None)
        if not can_work_translation(user, detail["workspace"], assignment):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.accept_translation_assignment,
            workspace_id=workspace_id,
            assignment_id=assignment_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
            assignment_expected_version=body.assignment_expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/translation-assignments/{assignment_id}/start",
    response_model=DraftWorkspaceDetailOut,
)
def start_translation_assignment(
    workspace_id: int,
    assignment_id: int,
    body: TranslationAssignmentActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        assignments = detail.get("translation_assignments", [])
        assignment = next((a for a in assignments if int(a["id"]) == int(assignment_id)), None)
        if not can_work_translation(user, detail["workspace"], assignment):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.start_translation_assignment,
            workspace_id=workspace_id,
            assignment_id=assignment_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
            assignment_expected_version=body.assignment_expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/translation-assignments/{assignment_id}/complete",
    response_model=DraftWorkspaceDetailOut,
)
def complete_translation_assignment(
    workspace_id: int,
    assignment_id: int,
    body: TranslationAssignmentCompleteIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        assignments = detail.get("translation_assignments", [])
        assignment = next((a for a in assignments if int(a["id"]) == int(assignment_id)), None)
        if not can_work_translation(user, detail["workspace"], assignment):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.complete_translation_assignment,
            workspace_id=workspace_id,
            assignment_id=assignment_id,
            actor_user_id=_require_user_id(user),
            target_block_id=body.target_block_id,
            expected_version=body.expected_version,
            assignment_expected_version=body.assignment_expected_version,
            block_expected_version=body.block_expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/translation-assignments/{assignment_id}/cancel",
    response_model=DraftWorkspaceDetailOut,
)
def cancel_translation_assignment(
    workspace_id: int,
    assignment_id: int,
    body: TranslationAssignmentActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_assign_translation(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.cancel_translation_assignment,
            workspace_id=workspace_id,
            assignment_id=assignment_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
            assignment_expected_version=body.assignment_expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get(
    "/draft-workspaces/{workspace_id}/confirmations",
    response_model=ContentConfirmationListOut,
)
def list_content_confirmations(
    workspace_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_editorial(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(editorial_svc.list_content_confirmations, workspace_id=workspace_id)
        return ContentConfirmationListOut.model_validate(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/confirmations", response_model=DraftWorkspaceDetailOut)
def create_content_confirmation(
    workspace_id: int,
    body: ContentConfirmationCreateIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if body.confirmation_role == "CONTENT_AUTHOR":
            if not can_confirm_as_content_author(user, detail["workspace"]) and not (
                body.operator_recorded and can_confirm_content(user, detail["workspace"])
            ):
                raise OperationalOrderForbiddenError("Access denied.")
        elif not can_confirm_content(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.create_content_confirmation,
            workspace_id=workspace_id,
            block_id=body.block_id,
            confirmation_role=body.confirmation_role,
            confirmer_party_type=body.confirmer.reference_type,
            confirmer_party_reference=body.confirmer.reference,
            confirmer_display_name=body.confirmer.display_name,
            confirmer_user_id=_require_user_id(user),
            block_expected_version=body.block_expected_version,
            expected_version=body.expected_version,
            operator_recorded=body.operator_recorded,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/confirmations/{confirmation_id}/revoke",
    response_model=DraftWorkspaceDetailOut,
)
def revoke_content_confirmation(
    workspace_id: int,
    confirmation_id: int,
    body: ContentConfirmationRevokeIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_confirm_content(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.revoke_content_confirmation,
            workspace_id=workspace_id,
            confirmation_id=confirmation_id,
            actor_user_id=_require_user_id(user),
            revocation_reason=body.revocation_reason,
            expected_version=body.expected_version,
            confirmation_expected_version=body.confirmation_expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get(
    "/draft-workspaces/{workspace_id}/reconciliations",
    response_model=BilingualReconciliationListOut,
)
def list_bilingual_reconciliations(
    workspace_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_editorial(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(editorial_svc.list_bilingual_reconciliations, workspace_id=workspace_id)
        return BilingualReconciliationListOut.model_validate(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/reconciliations", response_model=DraftWorkspaceDetailOut)
def create_bilingual_reconciliation(
    workspace_id: int,
    body: BilingualReconciliationCreateIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_reconcile(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.create_bilingual_reconciliation,
            workspace_id=workspace_id,
            ru_block_id=body.ru_block_id,
            kk_block_id=body.kk_block_id,
            reconciled_by_user_id=_require_user_id(user),
            notes=body.notes,
            ru_block_expected_version=body.ru_block_expected_version,
            kk_block_expected_version=body.kk_block_expected_version,
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/reconciliations/{reconciliation_id}/invalidate",
    response_model=DraftWorkspaceDetailOut,
)
def invalidate_bilingual_reconciliation(
    workspace_id: int,
    reconciliation_id: int,
    body: BilingualReconciliationInvalidateIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_reconcile(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.invalidate_bilingual_reconciliation,
            workspace_id=workspace_id,
            reconciliation_id=reconciliation_id,
            actor_user_id=_require_user_id(user),
            invalidation_reason=body.invalidation_reason,
            expected_version=body.expected_version,
            reconciliation_expected_version=body.reconciliation_expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post(
    "/draft-workspaces/{workspace_id}/validate-editorial-package",
    response_model=EditorialPackageValidationOut,
)
def validate_editorial_package_endpoint(
    workspace_id: int,
    body: VersionedActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_read_editorial(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(
            editorial_svc.validate_editorial_package_command,
            workspace_id=workspace_id,
            expected_version=body.expected_version,
        )
        validation = result["validation"]
        return EditorialPackageValidationOut(
            workspace_id=int(result["workspace_id"]),
            validation=mappers._validation_out(validation),
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/draft-workspaces/{workspace_id}/editorial-package-ready", response_model=DraftWorkspaceDetailOut)
def editorial_package_ready(
    workspace_id: int,
    body: VersionedActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_mark_editorial_ready(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        detail = call_service(
            editorial_svc.mark_editorial_package_ready,
            workspace_id=workspace_id,
            actor_user_id=_require_user_id(user),
            expected_version=body.expected_version,
        )
        return mappers.to_detail_out(detail)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/workspaces/{workspace_id}/promote", response_model=PromotionResultOut)
def promote_workspace_endpoint(
    workspace_id: int,
    body: PromotionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(svc.get_workspace, workspace_id=workspace_id)
        if not can_promote_workspace(user, detail["workspace"]):
            raise OperationalOrderForbiddenError("Access denied.")
        from app.internal_memos.order_workflow import assert_approved_for_promotion, bind_promoted_version
        linked_memo_project = assert_approved_for_promotion(workspace_id)
        result = call_service(
            promotion_svc.promote_workspace,
            workspace_id=workspace_id,
            actor_user_id=_require_user_id(user),
            expected_workspace_version=body.expected_workspace_version,
        )
        if linked_memo_project:
            bind_promoted_version(workspace_id, result["document"]["current_version"]["id"])
        return mappers.to_promotion_result_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents", response_model=DocumentListOut)
def list_documents_endpoint(
    status: str | None = Query(default=None),
    workspace_id: int | None = Query(default=None),
    submitting_org_unit_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
):
    if not (is_privileged(user) or has_any_operational_orders_read(user)):
        raise HTTPException(status_code=403, detail={"code": "OO_FORBIDDEN", "message": "Access denied."})
    scope_unit_ids = resolve_user_scope_unit_ids(user)
    try:
        result = call_service(
            promotion_svc.list_documents,
            status=status,
            workspace_id=workspace_id,
            submitting_org_unit_id=submitting_org_unit_id,
            scope_unit_ids=sorted(scope_unit_ids) if scope_unit_ids is not None else None,
            limit=limit,
            offset=offset,
        )
        for item in result["items"]:
            if not publication_svc.has_official_service_access(
                user_id=_require_user_id(user), document_id=int(item["document_id"])
            ):
                for field in ("registration_number", "registration_year", "registration_date",
                              "signing_authority_id", "signatory_display_name",
                              "signatory_party_reference", "signatory_position"):
                    item[field] = None
        return mappers.to_document_list_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/service-metadata")
def get_document_service_metadata(document_id: int,
                                  user: dict[str, Any] = Depends(get_current_user)):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        doc = detail["document"]
        if not can_read_document(user, doc):
            raise OperationalOrderForbiddenError("Access denied.")
        return {key: doc.get(key) for key in (
            "document_id", "workspace_id", "document_kind", "status",
            "created_at", "ready_for_signature_at", "signed_at", "registered_at",
            "published_at", "submitting_org_unit_id",
        )}
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}", response_model=DocumentDetailOut)
def get_document_endpoint(
    document_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        if lifecycle_available():
            detail = call_service(lifecycle_svc.get_document_detail, document_id=document_id)
        else:
            detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_read_document(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        detail["document"]["effective_date"] = publication_svc.get_approved_effective_date(
            document_id=document_id)
        response = mappers.to_document_detail_out(detail)
        response.can_register = lifecycle_available() and can_register_document(user, detail["document"])
        return response
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/signature-readiness", response_model=SignatureReadinessOut)
def get_signature_readiness_endpoint(
    document_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_read_signature_readiness(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        result = call_service(lifecycle_svc.get_signature_readiness, document_id=document_id)
        return mappers.to_signature_readiness_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/signing-authority", response_model=SigningAuthorityResultOut)
def get_signing_authority_endpoint(
    document_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_read_signature_readiness(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        result = call_service(lifecycle_svc.get_signing_authority, document_id=document_id)
        return SigningAuthorityResultOut(
            document_id=int(result["document_id"]),
            signing_authority=mappers.to_signing_authority_result_out(
                {"document_id": result["document_id"], "signing_authority": result.get("signing_authority")}
            ).signing_authority,
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/signing-authority", response_model=SigningAuthorityResultOut)
def assign_signing_authority_endpoint(
    document_id: int,
    body: SigningAuthorityAssignIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_assign_signing_authority(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        scope_unit_ids = resolve_user_scope_unit_ids(user)
        result = call_service(
            lifecycle_svc.assign_signing_authority,
            document_id=document_id,
            authority_party_type=body.authority.reference_type,
            authority_party_reference=body.authority.reference,
            authority_display_name=body.authority.display_name,
            authority_position_id=body.authority_position_id,
            authority_org_unit_id=body.authority_org_unit_id,
            authority_basis=body.authority_basis,
            assigned_by_user_id=_require_user_id(user),
            expected_document_version=body.expected_document_version,
            scope_unit_ids=scope_unit_ids,
        )
        return mappers.to_signing_authority_result_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/validate-ready-for-signature", response_model=SignatureReadinessOut)
def validate_ready_for_signature_endpoint(
    document_id: int,
    body: VersionedDocumentActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_read_signature_readiness(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(
            lifecycle_svc.validate_ready_for_signature_command,
            document_id=document_id,
            expected_document_version=body.expected_document_version,
            actor_user_id=_require_user_id(user),
            record_audit=False,
        )
        return SignatureReadinessOut(
            document_id=int(result["document_id"]),
            status=str(result["status"]),
            aggregate_version=int(result["aggregate_version"]),
            signing_authority=mappers.to_signing_authority_result_out(
                {"document_id": result["document_id"], "signing_authority": result.get("signing_authority")}
            ).signing_authority,
            readiness_validation=mappers._validation_out(result["validation"]),
        )
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/ready-for-signature", response_model=ReadyForSignatureResultOut)
def mark_ready_for_signature_endpoint(
    document_id: int,
    body: VersionedDocumentActionIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_mark_ready_for_signature(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        from app.internal_memos.order_workflow import assert_approved_for_signature
        assert_approved_for_signature(document_id)
        result = call_service(
            lifecycle_svc.mark_ready_for_signature,
            document_id=document_id,
            actor_user_id=_require_user_id(user),
            expected_document_version=body.expected_document_version,
        )
        return mappers.to_ready_for_signature_result_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/sign", response_model=SignDocumentResultOut)
def sign_document_endpoint(
    document_id: int,
    body: SignDocumentIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_sign_document(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        from app.internal_memos.order_workflow import assert_approved_for_signature
        assert_approved_for_signature(document_id)
        result = call_service(
            lifecycle_svc.sign_document,
            document_id=document_id,
            actor_user=user,
            idempotency_key=body.idempotency_key,
            override_reason=body.override_reason,
            expected_document_version=body.expected_document_version,
        )
        return mappers.to_sign_document_result_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/register", response_model=DocumentDetailOut)
def register_document_endpoint(
    document_id: int,
    body: RegisterDocumentIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(lifecycle_svc.get_document_detail, document_id=document_id)
        if not can_register_document(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(
            lifecycle_svc.register_document,
            document_id=document_id,
            actor_user_id=_require_user_id(user),
            **body.model_dump(),
        )
        return mappers.to_document_detail_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/return-to-created", response_model=ReturnToCreatedResultOut)
def return_to_created_endpoint(
    document_id: int,
    body: ReturnToCreatedIn,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_return_from_signature(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        result = call_service(
            lifecycle_svc.return_to_created,
            document_id=document_id,
            actor_user_id=_require_user_id(user),
            reason=body.reason,
            expected_document_version=body.expected_document_version,
        )
        return mappers.to_return_to_created_result_out(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/versions")
def list_document_versions_endpoint(
    document_id: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        result = call_service(promotion_svc.list_document_versions, document_id=document_id)
        if not can_read_document(user, result["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        return result
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/versions/{version_number}", response_model=DocumentVersionDetailOut)
def get_document_version_endpoint(
    document_id: int,
    version_number: int,
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        result = call_service(
            promotion_svc.get_document_version,
            document_id=document_id,
            version_number=version_number,
        )
        if not can_read_document(user, result["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        return DocumentVersionDetailOut.model_validate(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/localizations", response_model=DocumentLocalizationListOut)
def list_document_localizations_endpoint(
    document_id: int,
    version_number: int | None = Query(default=None),
    user: dict[str, Any] = Depends(get_current_user),
):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_read_document(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        result = call_service(
            promotion_svc.list_document_localizations,
            document_id=document_id,
            version_number=version_number,
        )
        return DocumentLocalizationListOut.model_validate(result)
    except Exception as exc:
        raise _domain_http(exc) from exc


class IssuerConfirmationIn(BaseModel):
    issuer_org_unit_id: int = Field(ge=1)
    signed_version_id: int = Field(ge=1)
    basis: str = Field(min_length=1)


class AudienceEntryIn(BaseModel):
    audience_type: str
    org_unit_id: int | None = None
    reader_user_id: int | None = None
    basis: str = Field(min_length=1)
    expires_at: datetime | None = None


class AudienceRevokeIn(BaseModel):
    basis: str = Field(min_length=1)


class PublishIn(BaseModel):
    expected_version: int = Field(ge=1)
    reader_user_ids: list[int] | None = None


@router.get("/documents/{document_id}/publication")
def get_publication_state_endpoint(document_id: int,
                                   user: dict[str, Any] = Depends(get_current_user)):
    try:
        detail = call_service(promotion_svc.get_document, document_id=document_id)
        if not can_read_document(user, detail["document"]):
            raise OperationalOrderForbiddenError("Access denied.")
        if not publication_svc.has_official_service_access(
            user_id=_require_user_id(user), document_id=document_id
        ):
            raise OperationalOrderForbiddenError("Official content requires an exact service grant.")
        return publication_svc.get_publication_state(document_id=document_id)
    except Exception as exc:
        raise _domain_http(exc) from exc


def _assert_registrar_document_scope(user: dict[str, Any], document_id: int) -> None:
    detail = call_service(promotion_svc.get_document, document_id=document_id)
    assert_document_in_scope(user, detail["document"])


@router.post("/documents/{document_id}/issuer-confirmation")
def confirm_document_issuer(document_id: int, body: IssuerConfirmationIn,
                            user: dict[str, Any] = Depends(get_current_user)):
    try:
        _assert_registrar_document_scope(user, document_id)
        return publication_svc.confirm_issuer(document_id=document_id, actor=_require_user_id(user),
                                              **body.model_dump())
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/audience")
def add_document_audience(document_id: int, body: AudienceEntryIn,
                          user: dict[str, Any] = Depends(get_current_user)):
    try:
        return publication_svc.add_audience(document_id=document_id, actor=_require_user_id(user),
                                            **body.model_dump())
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/audience/{entry_id}/revoke")
def revoke_document_audience(document_id: int, entry_id: int, body: AudienceRevokeIn,
                             user: dict[str, Any] = Depends(get_current_user)):
    try:
        return publication_svc.revoke_audience(document_id=document_id, entry_id=entry_id,
                                               actor=_require_user_id(user), basis=body.basis)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/official-pdf/generate")
def generate_document_pdf(document_id: int, user: dict[str, Any] = Depends(get_current_user)):
    try:
        _assert_registrar_document_scope(user, document_id)
        return publication_svc.generate_official_pdf(document_id=document_id, actor=_require_user_id(user))
    except Exception as exc:
        raise _domain_http(exc) from exc


def _assert_service_file_access(user: dict[str, Any], document_id: int) -> None:
    detail = call_service(promotion_svc.get_document, document_id=document_id)
    if not can_read_document(user, detail["document"]):
        raise OperationalOrderForbiddenError("Access denied.")
    if not publication_svc.has_official_service_access(
        user_id=_require_user_id(user), document_id=document_id
    ):
        raise OperationalOrderForbiddenError("Official content requires an exact service grant.")


@router.get("/documents/{document_id}/official-pdf")
def get_service_official_pdf(document_id: int, user: dict[str, Any] = Depends(get_current_user)):
    try:
        _assert_service_file_access(user, document_id)
        raw = publication_svc.get_service_pdf(document_id=document_id)
        return Response(content=raw, media_type="application/pdf",
                        headers={"Cache-Control": "private, no-store", "Vary": "Authorization",
                                 "X-Content-Type-Options": "nosniff"})
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/attachments/{result_id}/file")
def get_service_order_attachment(document_id: int, result_id: int,
                                 user: dict[str, Any] = Depends(get_current_user)):
    try:
        _assert_service_file_access(user, document_id)
        raw = publication_svc.get_service_attachment(document_id=document_id, result_id=result_id)
        return Response(content=raw,
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Cache-Control": "private, no-store", "Vary": "Authorization",
                                 "X-Content-Type-Options": "nosniff"})
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.post("/documents/{document_id}/publish")
def publish_document_endpoint(document_id: int, body: PublishIn,
                              user: dict[str, Any] = Depends(get_current_user)):
    try:
        _assert_registrar_document_scope(user, document_id)
        return publication_svc.publish_document(document_id=document_id, actor=_require_user_id(user),
                                                expected_version=body.expected_version,
                                                reader_user_ids=body.reader_user_ids)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/documents/{document_id}/eligible-readers")
def search_publication_readers(document_id: int,
                               q: str = Query(default="", max_length=120),
                               user: dict[str, Any] = Depends(get_current_user)):
    try:
        _assert_registrar_document_scope(user, document_id)
        return publication_svc.search_eligible_readers(
            document_id=document_id, actor=_require_user_id(user), query=q)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/official-documents")
def list_employee_official_documents(response: Response,
                                     q: str | None = Query(default=None, max_length=200),
                                     limit: int = Query(default=50, ge=1, le=200),
                                     offset: int = Query(default=0, ge=0),
                                     user: dict[str, Any] = Depends(get_current_user)):
    try:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Authorization"
        return publication_svc.list_employee_documents(user_id=_require_user_id(user),
                                                       search=q, limit=limit, offset=offset)
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/official-documents/{document_id}")
def get_employee_official_document(document_id: int,
                                   response: Response,
                                   user: dict[str, Any] = Depends(get_current_user)):
    try:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Authorization"
        return publication_svc.get_employee_document(document_id=document_id,
                                                     user_id=_require_user_id(user))
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/official-documents/{document_id}/pdf")
def get_employee_official_pdf(document_id: int,
                              user: dict[str, Any] = Depends(get_current_user)):
    try:
        raw = publication_svc.get_employee_pdf(document_id=document_id,
                                               user_id=_require_user_id(user))
        return Response(content=raw, media_type="application/pdf",
                        headers={"Cache-Control": "private, no-store", "Vary": "Authorization",
                                 "X-Content-Type-Options": "nosniff"})
    except Exception as exc:
        raise _domain_http(exc) from exc


@router.get("/official-documents/{document_id}/attachments/{result_id}/file")
def get_employee_official_attachment(document_id: int, result_id: int,
                                     user: dict[str, Any] = Depends(get_current_user)):
    try:
        raw = publication_svc.get_employee_attachment(
            document_id=document_id, result_id=result_id, user_id=_require_user_id(user))
        return Response(content=raw,
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Cache-Control": "private, no-store", "Vary": "Authorization",
                                 "X-Content-Type-Options": "nosniff"})
    except Exception as exc:
        raise _domain_http(exc) from exc
