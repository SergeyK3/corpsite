"""Administrator API for durable, manually confirmed deletion jobs."""
from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.services import manual_batch_delete_service as batches
from app.services import test_operational_workspace_cleanup_service as workspace_cleanup
from app.services import test_operational_order_cleanup_service as order_cleanup


router = APIRouter(prefix="/admin/manual-batch-delete", tags=["admin"])


class DeleteItem(BaseModel):
    record_id: int = Field(gt=0)
    expected_snapshot_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class StartDeleteJob(BaseModel):
    record_type: str = Field(min_length=1, max_length=80, pattern=r"^[a-z_]+$")
    idempotency_key: UUID
    confirmation: Literal["УДАЛИТЬ"]
    workspace_test_confirmed: bool = False
    order_test_confirmed: bool = False
    items: list[DeleteItem] = Field(min_length=1, max_length=100)


def _error(exc: batches.BatchDeleteError) -> HTTPException:
    return HTTPException(exc.status_code, detail={
        "code": exc.code, "message": exc.message,
        **({"job_id": exc.job_id} if exc.job_id else {}),
    })


@router.get("/operational-workspaces/{workspace_id}/preview")
def preview_operational_workspace(workspace_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return workspace_cleanup.preview(workspace_id=workspace_id, actor_user_id=int(user["user_id"]))
    except workspace_cleanup.TestWorkspaceCleanupError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from None


class WorkspacePagePreview(BaseModel):
    workspace_ids: list[int] = Field(min_length=1, max_length=50)


@router.post('/operational-workspaces/previews')
def preview_operational_workspace_page(body: WorkspacePagePreview,
                                       user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return {'items': workspace_cleanup.preview_page(
            workspace_ids=body.workspace_ids, actor_user_id=int(user['user_id']),
        )}
    except workspace_cleanup.TestWorkspaceCleanupError as exc:
        raise HTTPException(exc.status_code, detail={'code': exc.code, 'message': exc.message}) from None


@router.get('/operational-orders/{source}/{record_id}/preview')
def preview_operational_order(source: str, record_id: int,
                              user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return order_cleanup.preview(source=source, record_id=record_id,
                                     actor_user_id=int(user['user_id']))
    except order_cleanup.TestOperationalOrderCleanupError as exc:
        raise HTTPException(exc.status_code, detail={'code': exc.code, 'message': exc.message}) from None


class OperationalOrderPreviewItem(BaseModel):
    source: Literal['SYSTEM', 'ARCHIVE']
    record_id: int = Field(gt=0)


class OperationalOrderPagePreview(BaseModel):
    items: list[OperationalOrderPreviewItem] = Field(min_length=1, max_length=50)


@router.post('/operational-orders/previews')
def preview_operational_order_page(body: OperationalOrderPagePreview,
                                   user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return {'items': order_cleanup.preview_page(
            items=[(item.source, item.record_id) for item in body.items],
            actor_user_id=int(user['user_id']),
        )}
    except order_cleanup.TestOperationalOrderCleanupError as exc:
        raise HTTPException(exc.status_code, detail={'code': exc.code, 'message': exc.message}) from None


class ConfirmWorkspaceTestOrigin(BaseModel):
    confirmed_title: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=20, max_length=1000)
    expected_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmation: Literal["ПОДТВЕРДИТЬ"]


@router.post("/operational-workspaces/{workspace_id}/confirm-test-origin")
def confirm_operational_workspace_test_origin(workspace_id: int, body: ConfirmWorkspaceTestOrigin,
                                              user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return workspace_cleanup.confirm_test_origin(
            workspace_id=workspace_id, actor_user_id=int(user["user_id"]),
            confirmed_title=body.confirmed_title, evidence=body.evidence,
            expected_snapshot_hash=body.expected_snapshot_hash,
        )
    except workspace_cleanup.TestWorkspaceCleanupError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, "message": exc.message}) from None


@router.post("/jobs", status_code=202)
def start_delete_job(body: StartDeleteJob, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return batches.start_job(
            actor_user_id=int(user["user_id"]), record_type=body.record_type,
            idempotency_key=body.idempotency_key,
            items=[batches.ConfirmedItem(record_id=item.record_id,
                                         expected_snapshot_hash=item.expected_snapshot_hash)
                   for item in body.items],
            workspace_test_confirmed=body.workspace_test_confirmed,
            order_test_confirmed=body.order_test_confirmed,
        )
    except batches.BatchDeleteError as exc:
        raise _error(exc) from None


@router.get("/jobs/active")
def active_delete_job(record_type: str = Query(min_length=1, max_length=80),
                      user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any] | None:
    try:
        return batches.active_job(actor_user_id=int(user["user_id"]), record_type=record_type)
    except batches.BatchDeleteError as exc:
        raise _error(exc) from None


@router.get("/jobs/by-key/{idempotency_key}")
def delete_job_by_key(idempotency_key: UUID,
                      user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return batches.job_by_key(actor_user_id=int(user["user_id"]), idempotency_key=idempotency_key)
    except batches.BatchDeleteError as exc:
        raise _error(exc) from None


@router.get("/jobs/{job_id}")
def delete_job_status(job_id: UUID, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return batches.job_status(actor_user_id=int(user["user_id"]), job_id=job_id)
    except batches.BatchDeleteError as exc:
        raise _error(exc) from None
