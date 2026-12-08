# FILE: app/directory/hr_import_routes.py
"""HR control list import staging — analytics and upload (ADR-038 Analytics MVP)."""
from __future__ import annotations

import os
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth import get_current_user
from app.db.engine import engine
from app.directory.rbac import (
    compute_scope,
    require_hr_import_admin_or_403,
    require_personnel_admin_or_403,
    require_personnel_visibility_or_403,
    require_privileged_or_403,
)
from app.services.hr_import_analytics_service import (
    BatchAlreadyArchivedError,
    BatchArchiveNotAllowedError,
    BatchDeleteBlockedError,
    BatchNotFoundError,
    age_distribution,
    assess_batch_delete,
    batch_summary,
    certification_analytics,
    delete_batch,
    department_analytics,
    get_batch,
    list_batch_rows,
    list_batches,
    position_analytics,
    risk_analytics,
    sheet_diagnostics,
    training_analytics,
)
from app.services.hr_import_control_list_storage import ControlListFilenameError
from app.services.hr_import_monthly_diff_service import (
    MonthlyDiffError,
    compute_batch_monthly_diff,
    get_batch_diff_summary,
)
from app.services.hr_canonical_snapshot_export_service import (
    CanonicalSnapshotExportError,
    export_canonical_snapshot_xlsx,
)
from app.services.hr_change_events_export_service import (
    HrChangeEventsExportError,
    export_hr_change_events_xlsx,
)
from app.services.hr_snapshot_comparison_service import (
    SnapshotComparisonError,
    list_hr_change_events,
)
from app.services.hr_import_document_candidate_service import (
    document_candidates_summary,
    education_portfolio,
    employee_training_history,
    list_document_candidates,
    rebuild_document_candidates,
)
from app.services.department_recoding_service import list_recoding_options, seed_department_recoding
from app.services.hr_import_ai_extraction_service import run_ai_extraction
from app.services.hr_import_education_profile_service import (
    archive_education_profile,
    get_education_profile,
    list_education_profiles,
    update_education_profile,
)
from app.services.hr_import_employee_card_service import (
    EmployeeImportCardNotFoundError,
    delete_employee_import_card,
    get_employee_import_card,
    save_employee_import_card,
)
from app.services.personnel_card_read_dispatcher import PersonnelCardReadDispatcher
from app.services.hr_import_row_review_service import (
    get_row_medical_category_history,
    get_row_review_detail,
)

from app.services.hr_import_employee_binding_service import (
    EmployeeBindingDuplicateKeyError,
    EmployeeBindingNotAllowedError,
    NormalizedRecordNotFoundError as BindingNormalizedRecordNotFoundError,
    bind_normalized_record_to_employee,
    repair_batch_employee_bindings,
)
from app.services.hr_import_normalized_record_service import (
    InvalidReviewTransitionError,
    NormalizedRecordNotFoundError,
    ReviewOverrideNotAllowedError,
    _fetch_normalized_record_row,
    _serialize_normalized_record,
    get_review_normalized_record,
    list_review_normalized_records,
    review_normalized_records_summary,
    update_normalized_record_review,
    update_normalized_record_review_override,
)
from app.services.hr_import_promotion_service import PromotionRequestError, promote_normalized_records
from app.services.hr_import_roster_promotion_service import promote_roster_batch
from app.services.hr_import_enroll_employee_service import (
    EnrollEmployeeError,
    EnrollEmployeeRequest,
    OUTCOME_CONFLICT,
    enroll_employee_from_normalized_record,
)
from app.ppr.domain.errors import PprReadLegacyAdapterError, PprReadPathConfigError
from app.services.hr_import_service import import_control_list
from app.services.hr_import_complete_review_service import (
    CompleteImportReviewError,
    assess_complete_import_review,
    assess_import_review_progress_by_batch,
    complete_import_review,
)
from app.services.hr_import_diff_removal_decision_service import (
    DiffRemovalAlreadyDecidedError,
    DiffRemovalNotDecidedError,
    DiffRemovalNotFoundError,
    DiffRemovalRevertBlockedError,
    InvalidDiffRemovalDecisionError,
    record_diff_removal_decision,
    revert_diff_removal_decision,
)
from app.services.hr_import_review_exception_detail_service import (
    InvalidReviewExceptionKeyError,
    InvalidReviewExceptionResolutionError,
    ReviewExceptionAlreadyResolvedError,
    ReviewExceptionNotFoundError,
    correct_review_exception_import,
    get_review_exception_detail,
    list_review_exceptions,
    resolve_review_exception,
    resolve_review_removal_exception,
)
from app.services.hr_import_training_date_quality_service import list_training_date_quality_report
from app.services.hr_import_training_review_service import (
    TrainingReviewAlreadyInCardError,
    TrainingReviewConflictError,
    TrainingReviewNotFoundError,
    TrainingReviewPermissionError,
    TrainingReviewValidationError,
    initialize_training_review_dates,
    list_training_review_records,
    split_training_review,
    submit_employee_training_proposal,
    training_split_preview,
    training_batch_summary_projection,
    undo_training_review_split,
    update_training_review,
)
from app.services.hr_baseline_service import (
    BaselineDeleteError,
    BaselineNotFoundError,
    BaselinePublishError,
    BaselineRestoreError,
    get_baseline,
    hard_delete_baseline,
    list_baselines,
    preview_baseline_publish,
    publish_baseline_from_batch,
    restore_baseline,
    soft_delete_baseline,
)
from app.services.hr_initial_baseline_source_service import (
    InitialBaselineSourceBatchPeriodMismatchError,
    InitialBaselineSourceError,
    InitialBaselineSourceSelectionFrozenError,
    assess_batch_delete_initial_baseline_source_block,
    get_initial_baseline_source_selection,
    list_initial_baseline_source_selections,
    set_initial_baseline_source_selection,
)

from .common import as_http500, call_service

router = APIRouter()


def _with_conn(fn, **kwargs):
    with engine.begin() as conn:
        return fn(conn, **kwargs)


def _training_review_scope(user: Dict[str, Any]) -> dict[str, Any]:
    require_personnel_admin_or_403(user)
    scope = compute_scope(int(user["user_id"]), user, include_inactive=False)
    require_personnel_visibility_or_403(user, scope)
    return scope


def _require_training_review_employee_scope(conn, *, employee_id: int, scope: dict[str, Any]) -> None:
    if scope.get("privileged") or scope.get("scope_unit_ids") is None:
        return
    unit_id = conn.execute(
        text("SELECT org_unit_id FROM public.employees WHERE employee_id=:employee_id"),
        {"employee_id": int(employee_id)},
    ).scalar_one_or_none()
    allowed = {int(value) for value in scope.get("scope_unit_ids") or []}
    if unit_id is None or int(unit_id) not in allowed:
        raise HTTPException(status_code=403, detail="Training review record is outside your organizational scope.")


def _training_review_employee_id(conn, record_id: int) -> int:
    employee_id = conn.execute(
        text(
            "SELECT employee_id FROM public.hr_import_normalized_records "
            "WHERE normalized_record_id=:record_id AND record_kind='training'"
        ),
        {"record_id": int(record_id)},
    ).scalar_one_or_none()
    if employee_id is None:
        raise HTTPException(status_code=404, detail="training record not found")
    return int(employee_id)


_import_card_dispatcher = PersonnelCardReadDispatcher()


def _batch_not_found(exc: BatchNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _employee_import_card_not_found(exc: EmployeeImportCardNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _normalized_record_not_found(exc: NormalizedRecordNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _invalid_review_transition(exc: InvalidReviewTransitionError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _review_override_not_allowed(exc: ReviewOverrideNotAllowedError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/personnel/employees/{employee_id}/import-card")
def get_personnel_employee_import_card(
    employee_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            _import_card_dispatcher.load_import_card,
            employee_id=employee_id,
            user_ctx=user,
        )
    except EmployeeImportCardNotFoundError as e:
        raise _employee_import_card_not_found(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except (PprReadPathConfigError, PprReadLegacyAdapterError) as e:
        raise HTTPException(status_code=503, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.patch("/personnel/employees/{employee_id}/import-card")
def patch_personnel_employee_import_card(
    employee_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    profile = body.get("profile")
    if not isinstance(profile, dict):
        raise HTTPException(status_code=422, detail="profile object is required")
    try:
        return _with_conn(
            save_employee_import_card,
            employee_id=employee_id,
            profile=profile,
            updated_by=int(user["user_id"]),
        )
    except EmployeeImportCardNotFoundError as e:
        raise _employee_import_card_not_found(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.delete("/personnel/employees/{employee_id}/import-card")
def delete_personnel_employee_import_card(
    employee_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            delete_employee_import_card,
            employee_id=employee_id,
            updated_by=int(user["user_id"]),
        )
    except EmployeeImportCardNotFoundError as e:
        raise _employee_import_card_not_found(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


def _batch_archive_not_allowed(exc: BatchArchiveNotAllowedError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


def _batch_already_archived(exc: BatchAlreadyArchivedError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


def _batch_delete_blocked(exc: BatchDeleteBlockedError) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "message": str(exc),
            "reasons": exc.reasons,
            "recommendation": exc.recommendation,
        },
    )


def _control_list_filename_error(exc: ControlListFilenameError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _complete_import_review_blocked(exc: CompleteImportReviewError) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "message": str(exc),
            "blockers": exc.blockers,
        },
    )


def _diff_removal_not_found(exc: DiffRemovalNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _diff_removal_conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


def _diff_removal_revert_blocked(exc: DiffRemovalRevertBlockedError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


def _review_exception_not_found(exc: ReviewExceptionNotFoundError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc))


def _review_exception_conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


def _review_exception_bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/personnel/import/batches/{import_code}/complete-review")
def get_import_batch_complete_review(
    import_code: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(assess_complete_import_review, import_code=import_code)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{import_code}/complete-review")
def post_import_batch_complete_review(
    import_code: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            complete_import_review,
            import_code=import_code,
            completed_by=int(user["user_id"]),
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except CompleteImportReviewError as e:
        raise _complete_import_review_blocked(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}")
def get_import_batch(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_batch, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/delete-assessment")
def get_import_batch_delete_assessment(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(assess_batch_delete, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches")
def get_import_batches(
    with_normalized_records: bool = Query(default=False),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_batches,
            with_normalized_record_count=with_normalized_records,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/initial-baseline-source")
def get_initial_baseline_source_selections(
    report_period: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        if report_period:
            selection = _with_conn(get_initial_baseline_source_selection, report_period=report_period)
            return {"item": selection}
        return _with_conn(list_initial_baseline_source_selections)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/initial-baseline-source")
def post_initial_baseline_source_selection(
    payload: Dict[str, Any] = Body(...),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            set_initial_baseline_source_selection,
            report_period=str(payload["report_period"]),
            source_batch_id=int(payload["source_batch_id"]),
            selected_by=int(user["user_id"]),
        )
    except InitialBaselineSourceBatchPeriodMismatchError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except InitialBaselineSourceSelectionFrozenError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except InitialBaselineSourceError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=422, detail=f"Missing field: {e.args[0]}")
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.delete("/personnel/import/batches/{batch_id}")
def delete_import_batch(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(delete_batch, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except BatchAlreadyArchivedError as e:
        raise _batch_already_archived(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/baselines")
def get_control_list_baselines(
    report_period: Optional[str] = Query(default=None),
    include_deleted: bool = Query(default=False),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    period = date.fromisoformat(report_period) if report_period else None
    return _with_conn(list_baselines, report_period=period, include_deleted=include_deleted)


@router.get("/personnel/baselines/{baseline_id}")
def get_control_list_baseline(
    baseline_id: int,
    include_deleted: bool = Query(default=False),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_baseline, baseline_id=baseline_id, include_deleted=include_deleted)
    except BaselineNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/personnel/baselines/publish/preview")
def preview_control_list_baseline_publish(
    payload: Dict[str, Any] = Body(...),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    batch_id = int(payload["batch_id"])
    try:
        return _with_conn(preview_baseline_publish, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)


@router.post("/personnel/baselines/publish")
def publish_control_list_baseline(
    payload: Dict[str, Any] = Body(...),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    batch_id = int(payload["batch_id"])
    force = bool(payload.get("force", False))
    notes = payload.get("publication_notes")
    try:
        return _with_conn(
            publish_baseline_from_batch,
            batch_id=batch_id,
            published_by=int(user["user_id"]),
            force=force,
            publication_notes=notes,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except BaselinePublishError as e:
        raise HTTPException(status_code=409, detail={"message": str(e), "blockers": e.blockers})


@router.post("/personnel/baselines/{baseline_id}/soft-delete")
def soft_delete_control_list_baseline(
    baseline_id: int,
    payload: Dict[str, Any] = Body(default_factory=dict),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_hr_import_admin_or_403(user)
    try:
        return _with_conn(
            soft_delete_baseline,
            baseline_id=baseline_id,
            deleted_by=int(user["user_id"]),
            deletion_reason=payload.get("deletion_reason"),
        )
    except BaselineNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BaselineDeleteError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/personnel/baselines/{baseline_id}/restore")
def restore_control_list_baseline(
    baseline_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_hr_import_admin_or_403(user)
    try:
        return _with_conn(restore_baseline, baseline_id=baseline_id, restored_by=int(user["user_id"]))
    except BaselineNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BaselineRestoreError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/personnel/baselines/{baseline_id}")
def hard_delete_control_list_baseline(
    baseline_id: int,
    payload: Dict[str, Any] = Body(default_factory=dict),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_privileged_or_403(user)
    try:
        return _with_conn(
            hard_delete_baseline,
            baseline_id=baseline_id,
            deleted_by=int(user["user_id"]),
            deletion_reason=payload.get("deletion_reason"),
        )
    except BaselineNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except BaselineDeleteError as e:
        raise HTTPException(status_code=409, detail=str(e))


def _employee_binding_not_allowed(exc: EmployeeBindingNotAllowedError) -> HTTPException:
    return HTTPException(status_code=409, detail=exc.message)


def _employee_binding_duplicate_key(exc: EmployeeBindingDuplicateKeyError) -> HTTPException:
    return HTTPException(status_code=409, detail=exc.message)


def _employee_binding_integrity_error(exc: IntegrityError) -> HTTPException:
    message = str(exc)
    if "uq_hinr_employee_source_key_open" in message:
        return HTTPException(
            status_code=409,
            detail=(
                "Запись с таким source_record_key уже привязана к этому сотруднику. "
                "Обновите страницу или запустите «Восстановить привязки» для batch."
            ),
        )
    return as_http500(exc)


@router.get("/personnel/import/batches/{batch_id}/summary")
def get_import_batch_summary(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(batch_summary, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/diff-summary")
def get_import_batch_diff_summary(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_batch_diff_summary, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/review-progress")
def get_import_batch_review_progress(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(assess_import_review_progress_by_batch, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/review-exceptions")
def get_import_batch_review_exceptions(
    batch_id: int,
    diff_status: Optional[str] = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_review_exceptions,
            batch_id=batch_id,
            diff_status=diff_status,
            limit=limit,
            offset=offset,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/review-exceptions/{exception_key:path}")
def get_import_batch_review_exception_detail(
    batch_id: int,
    exception_key: str,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_review_exception_detail, batch_id=batch_id, exception_key=exception_key)
    except ReviewExceptionNotFoundError as e:
        raise _review_exception_not_found(e)
    except ReviewExceptionAlreadyResolvedError as e:
        raise _review_exception_conflict(e)
    except InvalidReviewExceptionKeyError as e:
        raise _review_exception_bad_request(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/review-exceptions/{exception_key:path}/accept-import")
def post_import_batch_review_exception_accept_import(
    batch_id: int,
    exception_key: str,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            resolve_review_exception,
            batch_id=batch_id,
            exception_key=exception_key,
            resolution="accept_import",
            actor_user_id=int(user["user_id"]),
            basis=str(body.get("basis")).strip() if body.get("basis") is not None else None,
        )
    except ReviewExceptionNotFoundError as e:
        raise _review_exception_not_found(e)
    except ReviewExceptionAlreadyResolvedError as e:
        raise _review_exception_conflict(e)
    except InvalidReviewExceptionKeyError as e:
        raise _review_exception_bad_request(e)
    except InvalidReviewExceptionResolutionError as e:
        raise _review_exception_bad_request(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/review-exceptions/{exception_key:path}/keep-baseline")
def post_import_batch_review_exception_keep_baseline(
    batch_id: int,
    exception_key: str,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            resolve_review_exception,
            batch_id=batch_id,
            exception_key=exception_key,
            resolution="keep_baseline",
            actor_user_id=int(user["user_id"]),
            basis=str(body.get("basis")).strip() if body.get("basis") is not None else None,
        )
    except ReviewExceptionNotFoundError as e:
        raise _review_exception_not_found(e)
    except ReviewExceptionAlreadyResolvedError as e:
        raise _review_exception_conflict(e)
    except InvalidReviewExceptionKeyError as e:
        raise _review_exception_bad_request(e)
    except InvalidReviewExceptionResolutionError as e:
        raise _review_exception_bad_request(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/review-exceptions/{exception_key:path}/correct-import")
def post_import_batch_review_exception_correct_import(
    batch_id: int,
    exception_key: str,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            correct_review_exception_import,
            batch_id=batch_id,
            exception_key=exception_key,
            corrections=body,
            actor_user_id=int(user["user_id"]),
        )
    except ReviewExceptionNotFoundError as e:
        raise _review_exception_not_found(e)
    except ReviewExceptionAlreadyResolvedError as e:
        raise _review_exception_conflict(e)
    except InvalidReviewExceptionKeyError as e:
        raise _review_exception_bad_request(e)
    except InvalidReviewExceptionResolutionError as e:
        raise _review_exception_bad_request(e)
    except ReviewOverrideNotAllowedError as e:
        raise _review_override_not_allowed(e)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/training-date-quality")
def get_import_batch_training_date_quality(
    batch_id: int,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_training_date_quality_report,
            batch_id=batch_id,
            limit=limit,
            offset=offset,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/review-exceptions/removals/{removal_id}/decision")
def post_import_batch_review_removal_exception_decision(
    batch_id: int,
    removal_id: int,
    body: Dict[str, Any] = Body(...),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    decision = body.get("decision")
    basis = body.get("basis")
    try:
        return _with_conn(
            resolve_review_removal_exception,
            batch_id=batch_id,
            removal_id=removal_id,
            decision=str(decision or ""),
            actor_user_id=int(user["user_id"]),
            basis=str(basis).strip() if basis is not None else None,
        )
    except ReviewExceptionNotFoundError as e:
        raise _review_exception_not_found(e)
    except ReviewExceptionAlreadyResolvedError as e:
        raise _review_exception_conflict(e)
    except InvalidReviewExceptionResolutionError as e:
        raise _review_exception_bad_request(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/diff-removals/{removal_id}/decision")
def post_diff_removal_decision(
    batch_id: int,
    removal_id: int,
    body: Dict[str, Any] = Body(...),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    decision = body.get("decision")
    basis = body.get("basis")
    try:
        return _with_conn(
            record_diff_removal_decision,
            removal_id=removal_id,
            decision=str(decision or ""),
            decided_by=int(user["user_id"]),
            decision_basis=str(basis).strip() if basis is not None else None,
            expected_batch_id=batch_id,
        )
    except DiffRemovalNotFoundError as e:
        raise _diff_removal_not_found(e)
    except DiffRemovalAlreadyDecidedError as e:
        raise _diff_removal_conflict(e)
    except InvalidDiffRemovalDecisionError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/diff-removals/{removal_id}/revert")
def post_diff_removal_decision_revert(
    batch_id: int,
    removal_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            revert_diff_removal_decision,
            removal_id=removal_id,
            reverted_by=int(user["user_id"]),
            expected_batch_id=batch_id,
        )
    except DiffRemovalNotFoundError as e:
        raise _diff_removal_not_found(e)
    except DiffRemovalNotDecidedError as e:
        raise _diff_removal_conflict(e)
    except DiffRemovalRevertBlockedError as e:
        raise _diff_removal_revert_blocked(e)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/hr-change-events")
def list_hr_change_events_route(
    employee_id: Optional[int] = Query(default=None),
    department: Optional[str] = Query(default=None),
    org_unit_id: Optional[int] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    prior_snapshot_id: Optional[int] = Query(default=None),
    new_snapshot_id: Optional[int] = Query(default=None),
    source_batch_id: Optional[int] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_hr_change_events,
            employee_id=employee_id,
            department=department,
            org_unit_id=org_unit_id,
            event_type=event_type,
            date_from=date_from,
            date_to=date_to,
            prior_snapshot_id=prior_snapshot_id,
            new_snapshot_id=new_snapshot_id,
            source_batch_id=source_batch_id,
            limit=limit,
            offset=offset,
        )
    except SnapshotComparisonError as e:
        raise HTTPException(status_code=503, detail=e.message)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/hr-change-events/export.xlsx")
def get_hr_change_events_export(
    employee_id: Optional[int] = Query(default=None),
    department: Optional[str] = Query(default=None),
    org_unit_id: Optional[int] = Query(default=None),
    event_type: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    prior_snapshot_id: Optional[int] = Query(default=None),
    new_snapshot_id: Optional[int] = Query(default=None),
    source_batch_id: Optional[int] = Query(default=None),
    q: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    require_personnel_admin_or_403(user)
    try:
        with engine.begin() as conn:
            content, filename = export_hr_change_events_xlsx(
                conn,
                employee_id=employee_id,
                department=department,
                org_unit_id=org_unit_id,
                event_type=event_type,
                date_from=date_from,
                date_to=date_to,
                prior_snapshot_id=prior_snapshot_id,
                new_snapshot_id=new_snapshot_id,
                source_batch_id=source_batch_id,
                q=q,
            )
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except HrChangeEventsExportError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except SnapshotComparisonError as e:
        raise HTTPException(status_code=503, detail=e.message)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/canonical-snapshot/export.xlsx")
def get_canonical_snapshot_export(
    source_type: str = Query(default="roster"),
    snapshot_id: Optional[int] = Query(default=None, ge=1),
    include_metadata: bool = Query(default=False),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    require_personnel_admin_or_403(user)
    try:
        with engine.begin() as conn:
            content, filename = export_canonical_snapshot_xlsx(
                conn,
                source_type=source_type,
                snapshot_id=snapshot_id,
                include_metadata=include_metadata,
            )
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except CanonicalSnapshotExportError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/compute-diff")
def post_import_batch_compute_diff(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(compute_batch_monthly_diff, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except MonthlyDiffError as e:
        raise HTTPException(status_code=400, detail=e.message)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/age-distribution")
def get_import_batch_age_distribution(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(age_distribution, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/departments")
def get_import_batch_departments(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(department_analytics, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/positions")
def get_import_batch_positions(
    batch_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(position_analytics, batch_id=batch_id, limit=limit)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/training")
def get_import_batch_training(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(training_analytics, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/certification")
def get_import_batch_certification(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(certification_analytics, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/risks")
def get_import_batch_risks(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(risk_analytics, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/sheet-diagnostics")
def get_import_batch_sheet_diagnostics(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(sheet_diagnostics, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/document-candidates")
def get_import_batch_document_candidates(
    batch_id: int,
    document_kind: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    department: Optional[str] = Query(default=None),
    q_name: Optional[str] = Query(default=None),
    has_hours: Optional[bool] = Query(default=None),
    has_valid_until: Optional[bool] = Query(default=None),
    no_link: Optional[bool] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_document_candidates,
            batch_id=batch_id,
            document_kind=document_kind,
            status=status,
            department=department,
            q_name=q_name,
            has_hours=has_hours,
            has_valid_until=has_valid_until,
            no_link=no_link,
            limit=limit,
            offset=offset,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/document-candidates/summary")
def get_import_batch_document_candidates_summary(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(document_candidates_summary, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/document-candidates/rebuild")
def post_import_batch_rebuild_document_candidates(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(rebuild_document_candidates, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/document-candidates/employees/{row_id}")
def get_import_batch_employee_training_history(
    batch_id: int,
    row_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(employee_training_history, batch_id=batch_id, row_id=row_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/department-recoding/options")
def get_department_recoding_options(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(list_recoding_options)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/department-recoding/seed")
def post_department_recoding_seed(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(seed_department_recoding)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/education-portfolio")
def get_import_batch_education_portfolio(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(education_portfolio, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/education-profiles")
def get_import_batch_education_profiles(
    batch_id: int,
    department_group: Optional[str] = Query(default=None),
    org_group_id: Optional[int] = Query(default=None, ge=1),
    effective_log_group: Optional[str] = Query(default=None),
    org_unit_id: Optional[int] = Query(default=None),
    org_unit_name: Optional[str] = Query(default=None),
    q_name: Optional[str] = Query(default=None),
    content_filter: Optional[str] = Query(default=None),
    include_archived: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_education_profiles,
            batch_id=batch_id,
            department_group=department_group,
            org_group_id=org_group_id,
            effective_log_group=effective_log_group,
            org_unit_id=org_unit_id,
            org_unit_name=org_unit_name,
            q_name=q_name,
            content_filter=content_filter,
            include_archived=include_archived,
            limit=limit,
            offset=offset,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/education-profiles/{profile_id}")
def get_import_batch_education_profile_detail(
    batch_id: int,
    profile_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_education_profile, batch_id=batch_id, profile_id=profile_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.patch("/personnel/import/batches/{batch_id}/education-profiles/{profile_id}")
def patch_import_batch_education_profile(
    batch_id: int,
    profile_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            update_education_profile,
            batch_id=batch_id,
            profile_id=profile_id,
            profile=body.get("profile"),
            review_status=body.get("review_status"),
            profile_status=body.get("profile_status"),
            updated_by=int(user["user_id"]),
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/education-profiles/{profile_id}/archive")
def post_import_batch_education_profile_archive(
    batch_id: int,
    profile_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(archive_education_profile, batch_id=batch_id, profile_id=profile_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/rows/{row_id}/review")
def get_import_batch_row_review(
    batch_id: int,
    row_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_row_review_detail, batch_id=batch_id, row_id=row_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/rows/{row_id}/ai-extraction")
def post_import_batch_row_ai_extraction(
    batch_id: int,
    row_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(run_ai_extraction, batch_id=batch_id, row_id=row_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/rows")
def get_import_batch_rows(
    batch_id: int,
    department: Optional[str] = Query(default=None),
    sheet_type: Optional[str] = Query(default=None),
    age_bucket: Optional[str] = Query(default=None),
    has_training: Optional[bool] = Query(default=None),
    has_certification: Optional[bool] = Query(default=None),
    risk_type: Optional[str] = Query(default=None),
    roster_scope: Optional[str] = Query(default=None),
    q_name: Optional[str] = Query(default=None),
    q_position: Optional[str] = Query(default=None),
    department_group: Optional[str] = Query(default=None),
    org_group_id: Optional[int] = Query(default=None, ge=1),
    effective_log_group: Optional[str] = Query(default=None),
    org_unit_id: Optional[int] = Query(default=None),
    org_unit_name: Optional[str] = Query(default=None),
    certification_category: Optional[str] = Query(default=None),
    staff_type: Optional[str] = Query(default=None),
    staff_types: Optional[str] = Query(default=None),
    part_time: Optional[str] = Query(default=None),
    hide_unchanged: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_batch_rows,
            batch_id=batch_id,
            department=department,
            sheet_type=sheet_type,
            age_bucket=age_bucket,
            has_training=has_training,
            has_certification=has_certification,
            risk_type=risk_type,
            roster_scope=roster_scope,
            q_name=q_name,
            q_position=q_position,
            department_group=department_group,
            org_group_id=org_group_id,
            effective_log_group=effective_log_group,
            org_unit_id=org_unit_id,
            org_unit_name=org_unit_name,
            certification_category=certification_category,
            staff_type=staff_type,
            staff_types=staff_types,
            part_time=part_time,
            hide_unchanged=hide_unchanged,
            limit=limit,
            offset=offset,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/rows/{row_id}/medical-categories")
def get_import_batch_row_medical_categories(
    batch_id: int,
    row_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_row_medical_category_history, batch_id=batch_id, row_id=row_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/upload")
async def upload_import_control_list(
    file: UploadFile = File(...),
    source_last_modified_ms: Optional[int] = Form(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Stage HR control list Excel — no apply, no employee writes."""
    require_personnel_admin_or_403(user)
    filename = (file.filename or "").strip()
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="Expected .xlsx control list file.")

    source_last_modified_at: Optional[datetime] = None
    if source_last_modified_ms is not None:
        try:
            source_last_modified_at = datetime.fromtimestamp(
                source_last_modified_ms / 1000.0,
                tz=timezone.utc,
            )
        except (OverflowError, OSError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid source_last_modified_ms.")

    suffix = Path(filename).suffix or ".xlsx"
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            content = await file.read()
            if not content:
                raise HTTPException(status_code=400, detail="Empty file.")
            tmp.write(content)

        imported_by = int(user["user_id"])
        with engine.begin() as conn:
            batch_id, summary, warnings = import_control_list(
                conn,
                file_path=tmp_path,
                imported_by=imported_by,
                source_last_modified_at=source_last_modified_at,
                original_filename=filename,
            )
        return {
            "batch_id": batch_id,
            "import_code": summary.get("import_code"),
            "file_name": filename,
            "summary": summary,
            "warnings": warnings,
        }
    except ControlListFilenameError as e:
        raise _control_list_filename_error(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@router.get("/personnel/import/normalized-records/summary")
def get_import_normalized_records_summary(
    batch_id: Optional[int] = Query(default=None, ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(review_normalized_records_summary, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/normalized-records")
def get_import_normalized_records(
    batch_id: Optional[int] = Query(default=None, ge=1),
    employee_id: Optional[int] = Query(default=None, ge=1),
    review_status: Optional[str] = Query(default=None),
    record_kind: Optional[str] = Query(default=None),
    q_name: Optional[str] = Query(default=None),
    q_iin: Optional[str] = Query(default=None),
    binding_status: Optional[str] = Query(default=None),
    hide_unchanged: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(
            list_review_normalized_records,
            batch_id=batch_id,
            employee_id=employee_id,
            review_status=review_status,
            record_kind=record_kind,
            q_name=q_name,
            q_iin=q_iin,
            binding_status=binding_status,
            hide_unchanged=hide_unchanged,
            limit=limit,
            offset=offset,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/training-review")
def get_import_training_review_records(
    employee_id: int = Query(..., ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Staging-only review projection for the Training tab; canonical training is untouched."""
    scope = _training_review_scope(user)
    try:
        def _list(conn):
            _require_training_review_employee_scope(conn, employee_id=employee_id, scope=scope)
            return list_training_review_records(conn, employee_id=employee_id)

        return _with_conn(_list)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/batches/{batch_id}/training-review-summary")
def get_import_training_review_summary(batch_id: int, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Read-only per-employee training section for the import summary."""
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(training_batch_summary_projection, batch_id=batch_id)
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/training-review/batches/{batch_id}/initialize-dates")
def post_import_training_review_initialize_dates(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Persist date-quality metadata for a local/staging batch; safe to repeat."""
    scope = _training_review_scope(user)
    try:
        def _initialize(conn):
            employee_ids = conn.execute(
                text(
                    "SELECT DISTINCT employee_id FROM public.hr_import_normalized_records "
                    "WHERE batch_id=:batch_id AND record_kind='training' AND employee_id IS NOT NULL"
                ),
                {"batch_id": batch_id},
            ).scalars().all()
            for employee_id in employee_ids:
                _require_training_review_employee_scope(conn, employee_id=int(employee_id), scope=scope)
            return initialize_training_review_dates(conn, batch_id=batch_id)

        return {"updated": _with_conn(_initialize)}
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.patch("/personnel/import/training-review/{record_id}")
def patch_import_training_review_record(
    record_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    scope = _training_review_scope(user)
    action = body.get("action")
    expected_version = body.get("expected_version")
    if not isinstance(action, str) or not isinstance(expected_version, int):
        raise HTTPException(status_code=422, detail="action and expected_version are required")
    values = body.get("values")
    if values is not None and not isinstance(values, dict):
        raise HTTPException(status_code=422, detail="values must be an object")
    comment = body.get("comment")
    if comment is not None and not isinstance(comment, str):
        raise HTTPException(status_code=422, detail="comment must be a string")
    try:
        def _update(conn):
            _require_training_review_employee_scope(
                conn,
                employee_id=_training_review_employee_id(conn, record_id),
                scope=scope,
            )
            return update_training_review(
                conn,
                record_id=record_id,
                expected_version=expected_version,
                action=action,
                actor_user_id=int(user["user_id"]),
                values=values,
                comment=comment,
            )

        return _with_conn(_update)
    except TrainingReviewNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TrainingReviewAlreadyInCardError as e:
        raise HTTPException(status_code=409, detail={"code": "TRAINING_ALREADY_IN_CARD", "message": str(e)})
    except TrainingReviewConflictError as e:
        raise HTTPException(status_code=409, detail={"code": "TRAINING_REVIEW_VERSION_CONFLICT", "message": str(e)})
    except TrainingReviewValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/training-review/{record_id}/split-preview")
def get_import_training_review_split_preview(record_id: int, user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    scope = _training_review_scope(user)
    try:
        def _preview(conn):
            _require_training_review_employee_scope(conn, employee_id=_training_review_employee_id(conn, record_id), scope=scope)
            return training_split_preview(conn, record_id=record_id)
        return _with_conn(_preview)
    except TrainingReviewNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TrainingReviewValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/training-review/{record_id}/split")
def post_import_training_review_split(record_id: int, body: Dict[str, Any] = Body(default={}), user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    scope = _training_review_scope(user); expected_version = body.get("expected_version")
    if not isinstance(expected_version, int):
        raise HTTPException(status_code=422, detail="expected_version is required")
    try:
        def _split(conn):
            _require_training_review_employee_scope(conn, employee_id=_training_review_employee_id(conn, record_id), scope=scope)
            return split_training_review(conn, record_id=record_id, expected_version=expected_version, actor_user_id=int(user["user_id"]), boundary=body.get("boundary"), children=body.get("children"), correlation_id=body.get("correlation_id"))
        return _with_conn(_split)
    except TrainingReviewNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TrainingReviewConflictError as e:
        raise HTTPException(status_code=409, detail={"code":"TRAINING_REVIEW_VERSION_CONFLICT","message":str(e)})
    except TrainingReviewValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/training-review/{record_id}/undo-split")
def post_import_training_review_undo_split(record_id: int, body: Dict[str, Any] = Body(default={}), user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    scope = _training_review_scope(user); expected_version = body.get("expected_version")
    if not isinstance(expected_version, int):
        raise HTTPException(status_code=422, detail="expected_version is required")
    try:
        def _undo(conn):
            _require_training_review_employee_scope(conn, employee_id=_training_review_employee_id(conn, record_id), scope=scope)
            return undo_training_review_split(conn, record_id=record_id, expected_version=expected_version, actor_user_id=int(user["user_id"]))
        return _with_conn(_undo)
    except TrainingReviewNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TrainingReviewConflictError as e:
        raise HTTPException(status_code=409, detail={"code":"TRAINING_REVIEW_VERSION_CONFLICT","message":str(e)})
    except TrainingReviewValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/training-review/{record_id}/employee-proposal")
def post_import_training_review_employee_proposal(
    record_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Self-service proposal endpoint; ownership is verified against users.employee_id."""
    expected_version = body.get("expected_version")
    values = body.get("values")
    if not isinstance(expected_version, int) or not isinstance(values, dict):
        raise HTTPException(status_code=422, detail="expected_version and values are required")
    comment = body.get("comment")
    if comment is not None and not isinstance(comment, str):
        raise HTTPException(status_code=422, detail="comment must be a string")
    try:
        return _with_conn(
            submit_employee_training_proposal,
            record_id=record_id,
            expected_version=expected_version,
            actor_user_id=int(user["user_id"]),
            values=values,
            comment=comment,
        )
    except TrainingReviewNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TrainingReviewPermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except TrainingReviewConflictError as e:
        raise HTTPException(status_code=409, detail={"code": "TRAINING_REVIEW_VERSION_CONFLICT", "message": str(e)})
    except TrainingReviewValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/roster-promotion")
def post_import_batch_roster_promotion(
    batch_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """ADR-039 Phase 3H — create/update directory employees from import roster rows."""
    require_personnel_admin_or_403(user)
    dry_run = bool(body.get("dry_run", True))
    row_ids_raw = body.get("row_ids")
    row_ids: Optional[list[int]] = None
    if row_ids_raw is not None:
        if not isinstance(row_ids_raw, list):
            raise HTTPException(status_code=422, detail="row_ids must be a list")
        row_ids = [int(rid) for rid in row_ids_raw if rid is not None]

    try:
        return _with_conn(
            promote_roster_batch,
            batch_id=batch_id,
            created_by=int(user["user_id"]),
            dry_run=dry_run,
            row_ids=row_ids,
        )
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/normalized-records/promote")
def post_import_normalized_records_promote(
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    record_ids_raw = body.get("record_ids")
    record_ids: Optional[list[int]] = None
    if record_ids_raw is not None:
        if not isinstance(record_ids_raw, list) or not record_ids_raw:
            raise HTTPException(status_code=422, detail="record_ids must be a non-empty list")
        record_ids = [int(record_id) for record_id in record_ids_raw]

    batch_id = body.get("batch_id")
    filters = body.get("filters") if isinstance(body.get("filters"), dict) else {}
    dry_run = bool(body.get("dry_run", False))
    stop_on_first_error = bool(body.get("stop_on_first_error", False))

    try:
        return _with_conn(
            promote_normalized_records,
            promoted_by=int(user["user_id"]),
            dry_run=dry_run,
            record_ids=record_ids,
            batch_id=int(batch_id) if batch_id is not None else None,
            employee_id=int(filters["employee_id"]) if filters.get("employee_id") is not None else None,
            record_kind=str(filters["record_kind"]).strip().lower()
            if filters.get("record_kind")
            else None,
            review_status=str(filters["review_status"]).strip().lower()
            if filters.get("review_status")
            else None,
            stop_on_first_error=stop_on_first_error,
        )
    except PromotionRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/batches/{batch_id}/employee-bindings/repair")
def post_import_batch_employee_bindings_repair(
    batch_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """ADR-039 Phase 3G — auto-bind import rows and propagate employee_id to normalized records."""
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(repair_batch_employee_bindings, batch_id=batch_id)
    except BatchNotFoundError as e:
        raise _batch_not_found(e)
    except HTTPException:
        raise
    except IntegrityError as e:
        raise _employee_binding_integrity_error(e)
    except Exception as e:
        raise as_http500(e)


@router.get("/personnel/import/normalized-records/{record_id}")
def get_import_normalized_record(
    record_id: int,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    try:
        return _with_conn(get_review_normalized_record, record_id=record_id)
    except NormalizedRecordNotFoundError as e:
        raise _normalized_record_not_found(e)
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/personnel/import/normalized-records/{record_id}/enroll-employee")
def post_import_normalized_record_enroll_employee(
    record_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """ADR-039 Phase 3I — create operational employee from normalized import record."""
    require_hr_import_admin_or_403(user)
    dry_run = bool(body.get("dry_run", True))
    link_same_iin_in_batch = bool(body.get("link_same_iin_in_batch", True))

    org_unit_id_raw = body.get("org_unit_id")
    position_id_raw = body.get("position_id")
    org_unit_id: Optional[int] = None
    position_id: Optional[int] = None
    if org_unit_id_raw is not None:
        try:
            org_unit_id = int(org_unit_id_raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="org_unit_id must be an integer")
    if position_id_raw is not None:
        try:
            position_id = int(position_id_raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="position_id must be an integer")

    date_from: Optional[date] = None
    date_from_raw = body.get("date_from")
    if date_from_raw:
        try:
            date_from = date.fromisoformat(str(date_from_raw)[:10])
        except ValueError:
            raise HTTPException(status_code=422, detail="date_from must be YYYY-MM-DD")

    employment_rate: Optional[float] = None
    rate_raw = body.get("employment_rate")
    if rate_raw is not None:
        try:
            employment_rate = float(rate_raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="employment_rate must be a number")

    full_name = body.get("full_name")
    if full_name is not None and not isinstance(full_name, str):
        raise HTTPException(status_code=422, detail="full_name must be a string")

    request = EnrollEmployeeRequest(
        dry_run=dry_run,
        full_name=str(full_name).strip() if isinstance(full_name, str) and full_name.strip() else None,
        org_unit_id=org_unit_id,
        position_id=position_id,
        date_from=date_from,
        employment_rate=employment_rate,
        link_same_iin_in_batch=link_same_iin_in_batch,
    )

    try:
        result = _with_conn(
            enroll_employee_from_normalized_record,
            record_id=record_id,
            created_by=int(user["user_id"]),
            request=request,
        )
        payload = result.to_dict()
        if result.outcome == OUTCOME_CONFLICT:
            raise HTTPException(status_code=409, detail=payload)
        return payload
    except NormalizedRecordNotFoundError as e:
        raise _normalized_record_not_found(e)
    except EnrollEmployeeError as e:
        raise HTTPException(status_code=400, detail={"message": e.message, "code": e.code})
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.patch("/personnel/import/normalized-records/{record_id}")
def patch_import_normalized_record_review(
    record_id: int,
    body: Dict[str, Any] = Body(default={}),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    require_personnel_admin_or_403(user)
    has_review_override = "review_override" in body
    review_status = body.get("review_status")
    employee_id_raw = body.get("employee_id")

    if employee_id_raw is not None:
        if has_review_override or review_status is not None:
            raise HTTPException(
                status_code=400,
                detail="employee_id cannot be combined with review_status or review_override",
            )
        try:
            employee_id = int(employee_id_raw)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="employee_id must be an integer")
        if employee_id < 1:
            raise HTTPException(status_code=422, detail="employee_id must be positive")

        def _bind(conn, *, record_id: int, employee_id: int, bound_by: int):
            bind_normalized_record_to_employee(
                conn,
                record_id,
                employee_id=employee_id,
                bound_by=bound_by,
            )
            row = _fetch_normalized_record_row(conn, record_id)
            if row is None:
                raise NormalizedRecordNotFoundError(record_id)
            return _serialize_normalized_record(row, conn=conn)

        try:
            return _with_conn(
                _bind,
                record_id=record_id,
                employee_id=employee_id,
                bound_by=int(user["user_id"]),
            )
        except BindingNormalizedRecordNotFoundError as e:
            raise _normalized_record_not_found(e)
        except EmployeeBindingNotAllowedError as e:
            raise _employee_binding_not_allowed(e)
        except EmployeeBindingDuplicateKeyError as e:
            raise _employee_binding_duplicate_key(e)
        except IntegrityError as e:
            raise _employee_binding_integrity_error(e)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except HTTPException:
            raise
        except Exception as e:
            raise as_http500(e)

    if has_review_override and review_status is not None:
        raise HTTPException(
            status_code=400,
            detail="review_override and review_status cannot be updated in the same request",
        )

    if has_review_override:
        review_override = body.get("review_override")
        if not isinstance(review_override, dict):
            raise HTTPException(status_code=422, detail="review_override must be an object")
        try:
            return _with_conn(
                update_normalized_record_review_override,
                record_id=record_id,
                review_override=review_override,
                updated_by=int(user["user_id"]),
            )
        except NormalizedRecordNotFoundError as e:
            raise _normalized_record_not_found(e)
        except ReviewOverrideNotAllowedError as e:
            raise _review_override_not_allowed(e)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except HTTPException:
            raise
        except Exception as e:
            raise as_http500(e)

    if not review_status or not isinstance(review_status, str):
        raise HTTPException(status_code=422, detail="review_status or review_override is required")
    try:
        return _with_conn(
            update_normalized_record_review,
            record_id=record_id,
            review_status=review_status.strip().lower(),
            reviewed_by=int(user["user_id"]),
            review_notes=body.get("review_notes"),
        )
    except NormalizedRecordNotFoundError as e:
        raise _normalized_record_not_found(e)
    except InvalidReviewTransitionError as e:
        raise _invalid_review_transition(e)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)
