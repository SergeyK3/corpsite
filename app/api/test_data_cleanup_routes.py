"""SYSADMIN-only plans for deleting independently confirmed test records."""
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field

from app.api.admin_org_units_routes import _canonical_sysadmin
from app.security.admin_guard import require_sysadmin_api
from app.services import test_data_cleanup_service as cleanup

router = APIRouter(prefix='/test-data-cleanup', tags=['test-data-cleanup'])
Kind = Literal['task', 'org_unit', 'department_group', 'medical_specialty',
               'user', 'classifier_entry']


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    object_ids: list[int] = Field(min_length=1, max_length=100)
    evidence: dict[str, str] = Field(default_factory=dict)


class MarkRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    evidence: str | None = Field(default=None, max_length=2000)
    confirmed_test_origin: bool


class DeleteRequest(Selection):
    snapshot_hash: str = Field(min_length=64, max_length=64)
    confirmed: bool


def _raise_error(exc: Exception) -> None:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post('/{kind}/preview')
def preview_test_data(kind: Kind, body: Selection,
                      admin: dict[str, Any] = Depends(require_sysadmin_api)) -> dict[str, Any]:
    _canonical_sysadmin(admin)
    try:
        return cleanup.preview(kind, body.object_ids, body.evidence)
    except (LookupError, ValueError) as exc:
        _raise_error(exc)


@router.post('/{kind}/{object_id}/mark')
def mark_test_data(kind: Kind, body: MarkRequest, object_id: int = Path(ge=1),
                   admin: dict[str, Any] = Depends(require_sysadmin_api)) -> dict[str, Any]:
    actor = _canonical_sysadmin(admin)
    try:
        return cleanup.mark(kind=kind, object_id=object_id, actor_user_id=actor,
                            evidence=body.evidence,
                            confirmed_test_origin=body.confirmed_test_origin)
    except (LookupError, ValueError) as exc:
        _raise_error(exc)


@router.post('/{kind}/delete')
def delete_test_data(kind: Kind, body: DeleteRequest,
                     admin: dict[str, Any] = Depends(require_sysadmin_api)) -> dict[str, Any]:
    actor = _canonical_sysadmin(admin)
    try:
        return cleanup.delete(kind=kind, object_ids=body.object_ids, actor_user_id=actor,
                              snapshot_hash=body.snapshot_hash, confirmed=body.confirmed,
                              evidence=body.evidence)
    except (LookupError, ValueError) as exc:
        _raise_error(exc)
