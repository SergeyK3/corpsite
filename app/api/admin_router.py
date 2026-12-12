"""ADR-042 Phase B4 — sysadmin REST API (no UI, no enforcement)."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.admin_schemas import (
    DocumentationAccountCreate,
    PersonnelCategorySamplePreview,
    AccessGrantCreate,
    AccessGrantResponse,
    AccessRoleRefResponse,
    AccessTargetSearchResponse,
    AdminUserResponse,
    AssignmentDriftResponse,
    EffectiveAccessResponse,
    EnrollmentDecisionRequest,
    EnrollmentDetectRequest,
    BulkEnrollmentRequest,
    BulkReconcileRequest,
    EnrollmentQueueItemResponse,
    GuardModeResponse,
    SecurityAuditEventResponse,
    PersonnelOrderTemplateCatalogResponse,
    PersonnelOrderTemplateDraftOut,
    PersonnelOrderTemplateDraftPreview,
    PersonnelOrderTemplateDraftSave,
    PersonnelOrderTemplateWorkingCopySave,
    PersonnelOrderTemplateEditorBase,
    PersonnelOrderTemplatePublish,
)
from app.api.telegram_health_schemas import TelegramHealthResponse
from app.security.admin_guard import require_sysadmin_api
from app.services.access_grant_service import grant_access, list_access_grants, revoke_access
from app.services.access_resolver_service import explain_effective_access, resolve_effective_access
from app.services.admin_users_service import (
    force_password_change,
    get_admin_user,
    list_admin_users,
    lock_user,
    unlock_user,
)
from app.services.assignment_reconciliation_service import (
    list_assignment_drift,
    reconcile_employee_primary_assignment,
    reconcile_employees_bulk,
)
from app.services.enrollment_detector_service import detect_enrollment_candidates, explain_candidate
from app.services.enrollment_service import (
    apply_enrollment,
    approve_enrollment,
    approve_enrollment_bulk,
    list_enrollment_queue,
    reject_enrollment,
    reject_enrollment_bulk,
)
from app.services.admin_reference_service import (
    get_guard_mode_info,
    list_access_roles,
    search_access_targets,
)
from app.api.personnel_visibility_schemas import (
    EffectivePersonnelVisibilityResponse,
    PersonnelVisibilityAssignmentCreate,
    PersonnelVisibilityAssignmentListResponse,
    PersonnelVisibilityAssignmentResponse,
    PersonnelVisibilityRevokeRequest,
)
from app.services.personnel_visibility_resolver_service import (
    resolve_effective_personnel_visibility,
)
from app.services.personnel_visibility_service import (
    create_visibility_assignment,
    list_visibility_assignments,
    revoke_visibility_assignment,
)
from app.services.security_audit_service import list_security_events
from app.services.telegram_health_service import get_telegram_health
from app.api.admin_org_units_routes import router as admin_org_units_router
from app.api.test_data_cleanup_routes import router as test_data_cleanup_router
from app.api.admin_hire_approval_routes import router as admin_hire_approval_router
from app.api.admin_production_calendar_routes import router as admin_production_calendar_router
from app.services.personnel_order_template_catalog_service import list_personnel_order_template_catalog
from app.services.personnel_order_template_draft_service import TemplateDraftError, copy_template, list_templates, list_versions, create_draft_from_working_copy, get_draft, get_published, get_editor_base, preview_draft, save_draft, publish_draft

from app.api.admin_schemas import PersonnelOrderTemplateCopy, PersonnelOrderTemplateRemove
from app.services.personnel_order_template_draft_service import remove_template, change_template_type
from app.api.admin_schemas import PersonnelOrderTemplateTypeChange

from app.services.personnel_application_template_service import (
    ApplicationTemplateError,
    get_template as get_application_template,
    get_published_template as get_published_application_template,
    list_templates as list_application_templates,
    copy_template as copy_application_template,
    save_draft as save_application_template_draft,
    publish_draft as publish_application_template_draft,
    get_template_by_id as get_application_template_by_id,
    list_versions_by_id as list_application_template_versions_by_id,
    get_version_by_id as get_application_template_version_by_id,
    create_template_from_version as create_application_template_from_version,
    rename_draft_template as rename_application_template_draft,
)

router = APIRouter(prefix="/admin", tags=["admin"])
router.include_router(admin_org_units_router)
router.include_router(test_data_cleanup_router)
router.include_router(admin_hire_approval_router)
router.include_router(admin_production_calendar_router)


class ApplicationTemplateText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    header_ru: str = Field(min_length=1, max_length=20000)
    header_kk: str = Field(min_length=1, max_length=20000)
    title_ru: str = Field(min_length=1, max_length=20000)
    title_kk: str = Field(min_length=1, max_length=20000)
    body_ru: str = Field(min_length=1, max_length=20000)
    body_kk: str = Field(min_length=1, max_length=20000)
    signature_ru: str = Field(min_length=1, max_length=20000)
    signature_kk: str = Field(min_length=1, max_length=20000)


class ApplicationTemplateDraftSave(ApplicationTemplateText):
    expected_version_id: int | None = Field(default=None, ge=1)
    expected_revision: int | None = Field(default=None, ge=1)
    expected_published_version_id: int | None = Field(default=None, ge=1)


class ApplicationTemplatePublish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_id: int = Field(ge=1)
    expected_revision: int = Field(ge=1)


class ApplicationTemplateCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_type_code: str
    source_version_id: int = Field(ge=1)
    expected_revision: int = Field(ge=1)


class ApplicationTemplateVariantCopy(ApplicationTemplateText):
    model_config = ConfigDict(extra="forbid")
    source_version_id: int = Field(ge=1)
    expected_revision: int = Field(ge=1)
    target_type_code: str
    name_ru: str = Field(min_length=1, max_length=250)
    name_kk: str = Field(min_length=1, max_length=250)


class ApplicationTemplateVariantRename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name_ru: str = Field(min_length=1, max_length=250)
    name_kk: str = Field(min_length=1, max_length=250)
    expected_version_id: int = Field(ge=1)
    expected_revision: int = Field(ge=1)


def _application_template_error(exc: ApplicationTemplateError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)})


@router.get("/application-templates")
def admin_list_application_templates(_admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> list[Dict[str, Any]]:
    try:
        return list_application_templates()
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.get("/application-templates/{type_code}")
def admin_get_application_template(type_code: str, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return get_application_template(type_code)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.post("/application-templates/{type_code}/copies", status_code=201)
def admin_copy_application_template(type_code: str, body: ApplicationTemplateCopy, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return copy_application_template(type_code, body.source_type_code, body.source_version_id,
                                         body.expected_revision, int(admin["user_id"]))
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.get("/application-templates/{type_code}/published")
def admin_get_published_application_template(type_code: str, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any] | None:
    try:
        return get_published_application_template(type_code)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.put("/application-templates/{type_code}/draft")
def admin_save_application_template_draft(type_code: str, body: ApplicationTemplateDraftSave, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return save_application_template_draft(
            type_code, body.model_dump(include=set(ApplicationTemplateText.model_fields)),
            int(admin["user_id"]),
            expected_version_id=body.expected_version_id,
            expected_revision=body.expected_revision,
            expected_published_version_id=body.expected_published_version_id,
        )
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.post("/application-templates/{type_code}/draft/publish")
def admin_publish_application_template_draft(type_code: str, body: ApplicationTemplatePublish, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return publish_application_template_draft(type_code, body.version_id, body.expected_revision, int(admin["user_id"]))
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.post("/application-template-variants/copies", status_code=201)
def admin_create_application_template_variant(body: ApplicationTemplateVariantCopy, response: Response,
    dry_run: bool = Query(False), admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        if dry_run:
            response.status_code = 200
        return create_application_template_from_version(body.source_version_id, body.expected_revision,
            body.target_type_code, body.name_ru, body.name_kk, int(admin["user_id"]),
            body.model_dump(include=set(ApplicationTemplateText.model_fields)), dry_run=dry_run)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.get("/application-template-variants/versions/{version_id}")
def admin_get_application_template_variant_version(version_id: int, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return get_application_template_version_by_id(version_id)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.get("/application-template-variants/{template_id}")
def admin_get_application_template_variant(template_id: int, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return get_application_template_by_id(template_id)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.put("/application-template-variants/{template_id}/name")
def admin_rename_application_template_variant(template_id: int, body: ApplicationTemplateVariantRename,
    admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return rename_application_template_draft(template_id, body.name_ru, body.name_kk,
            body.expected_version_id, body.expected_revision, int(admin["user_id"]))
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.get("/application-template-variants/{template_id}/versions")
def admin_list_application_template_variant_versions(template_id: int, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> list[Dict[str, Any]]:
    try:
        return list_application_template_versions_by_id(template_id)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.put("/application-template-variants/{template_id}/draft")
def admin_save_application_template_variant_draft(template_id: int, body: ApplicationTemplateDraftSave, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        current = get_application_template_by_id(template_id)
        return save_application_template_draft(current["type_code"], body.model_dump(include=set(ApplicationTemplateText.model_fields)),
            int(admin["user_id"]), expected_version_id=body.expected_version_id, expected_revision=body.expected_revision,
            expected_published_version_id=body.expected_published_version_id, template_id=template_id)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


@router.post("/application-template-variants/{template_id}/draft/publish")
def admin_publish_application_template_variant_draft(template_id: int, body: ApplicationTemplatePublish, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        current = get_application_template_by_id(template_id)
        return publish_application_template_draft(current["type_code"], body.version_id, body.expected_revision,
            int(admin["user_id"]), template_id=template_id)
    except ApplicationTemplateError as exc:
        raise _application_template_error(exc) from exc


def _value_error_to_http(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/personnel-order-templates", response_model=PersonnelOrderTemplateCatalogResponse)
def admin_list_personnel_order_templates(
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return {"items": list_personnel_order_template_catalog(include_saved_names=True)}


def _template_draft_error(exc: TemplateDraftError) -> HTTPException:
    return HTTPException(status_code=503 if exc.code == "TEMPLATE_SCHEMA_REQUIRED" else 409 if exc.conflict else 400, detail={"code": exc.code, "message": str(exc)})


@router.get("/personnel-order-templates/{item_type_code}/templates")
def admin_list_independent_personnel_templates(item_type_code: str, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try: return {"items": list_templates(item_type_code)}
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.get("/personnel-order-templates/{item_type_code}/versions")
def admin_list_personnel_template_versions(item_type_code: str, template_id: int = Query(..., ge=1), _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try: return {"items": list_versions(item_type_code, template_id)}
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.delete("/personnel-order-templates/{item_type_code}/templates/{template_id}")
def admin_remove_personnel_template(item_type_code: str, template_id: int, body: PersonnelOrderTemplateRemove, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try: return remove_template(item_type_code, template_id, body.name_ru, body.name_kk, int(admin["user_id"]))
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.post("/personnel-order-templates/{item_type_code}/templates/{template_id}/archive")
def admin_archive_personnel_template(item_type_code: str, template_id: int, body: PersonnelOrderTemplateRemove, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try: return remove_template(item_type_code, template_id, body.name_ru, body.name_kk, int(admin["user_id"]), archive=True)
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.post("/personnel-order-templates/{item_type_code}/templates/{template_id}/type", response_model=PersonnelOrderTemplateDraftOut)
def admin_change_personnel_template_type(item_type_code: str, template_id: int, body: PersonnelOrderTemplateTypeChange, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        return change_template_type(item_type_code, template_id, body.target_type_code, body.expected_template_version_id, body.expected_revision, int(admin['user_id']))
    except TemplateDraftError as exc:
        raise _template_draft_error(exc) from exc


@router.post("/personnel-order-templates/{item_type_code}/copies", response_model=PersonnelOrderTemplateDraftOut, status_code=201)
def admin_copy_personnel_template(item_type_code: str, body: PersonnelOrderTemplateCopy, admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try: return copy_template(item_type_code, body.source_version_id, body.name_ru, body.name_kk, int(admin["user_id"]), body.expected_revision, base_source=body.base_source, source_type_code=body.source_type_code)
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.get("/personnel-order-templates/{item_type_code}/draft", response_model=Optional[PersonnelOrderTemplateDraftOut])
def admin_get_personnel_order_template_draft(item_type_code: str, _admin: Dict[str, Any] = Depends(require_sysadmin_api), template_id: Annotated[int | None, Query(ge=1)] = None) -> Optional[Dict[str, Any]]:
    try: return get_draft(item_type_code, template_id) if template_id is not None else get_draft(item_type_code)
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.get("/personnel-order-templates/{item_type_code}/published", response_model=Optional[PersonnelOrderTemplateDraftOut])
def admin_get_personnel_order_template_published(item_type_code: str, _admin: Dict[str, Any] = Depends(require_sysadmin_api), template_id: Annotated[int | None, Query(ge=1)] = None) -> Optional[Dict[str, Any]]:
    try: return get_published(item_type_code, template_id) if template_id is not None else get_published(item_type_code)
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.get("/personnel-order-templates/{item_type_code}/editor-base", response_model=PersonnelOrderTemplateEditorBase)
def admin_get_personnel_order_template_editor_base(item_type_code: str, _admin: Dict[str, Any] = Depends(require_sysadmin_api), template_id: Annotated[int | None, Query(ge=1)] = None) -> Dict[str, Any]:
    try: return get_editor_base(item_type_code, template_id) if template_id is not None else get_editor_base(item_type_code)
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.post("/personnel-order-templates/{item_type_code}/draft", response_model=PersonnelOrderTemplateDraftOut)
def admin_create_personnel_order_template_draft(item_type_code: str, body: PersonnelOrderTemplateWorkingCopySave, admin: Dict[str, Any] = Depends(require_sysadmin_api), template_id: Annotated[int | None, Query(ge=1)] = None) -> Dict[str, Any]:
    try: return create_draft_from_working_copy(item_type_code, body.base_source, body.base_published_template_version_id, body.base_published_revision, body.model_dump(exclude_none=True, exclude={"base_source", "base_published_template_version_id", "base_published_revision"}), int(admin["user_id"]), **({"template_id": template_id} if template_id is not None else {}))
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.put("/personnel-order-templates/{item_type_code}/draft", response_model=PersonnelOrderTemplateDraftOut)
def admin_save_personnel_order_template_draft(item_type_code: str, body: PersonnelOrderTemplateDraftSave, admin: Dict[str, Any] = Depends(require_sysadmin_api), template_id: Annotated[int | None, Query(ge=1)] = None) -> Dict[str, Any]:
    try: return save_draft(item_type_code, body.expected_revision, body.model_dump(exclude_none=True, exclude={"expected_revision", "expected_template_version_id"}), int(admin["user_id"]), **({"template_id": template_id} if template_id is not None else {}), **({"expected_template_version_id": body.expected_template_version_id} if body.expected_template_version_id is not None else {}))
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.post("/personnel-order-templates/{item_type_code}/draft/publish", response_model=PersonnelOrderTemplateDraftOut)
def admin_publish_personnel_order_template_draft(item_type_code: str, body: PersonnelOrderTemplatePublish, admin: Dict[str, Any] = Depends(require_sysadmin_api), template_id: Annotated[int | None, Query(ge=1)] = None) -> Dict[str, Any]:
    try: return publish_draft(item_type_code, body.expected_revision, int(admin["user_id"]), **({"template_id": template_id} if template_id is not None else {}))
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.post("/personnel-order-templates/{item_type_code}/draft/preview")
def admin_preview_personnel_order_template_draft(item_type_code: str, body: PersonnelOrderTemplateDraftPreview, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try: return {"previews": preview_draft(item_type_code, body.model_dump())}
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


@router.get("/personnel-order-templates/{item_type_code}/draft/preview")
def admin_preview_saved_personnel_template(item_type_code: str, expected_revision: int = Query(..., ge=1), template_id: int = Query(..., ge=1), _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    try:
        draft = get_draft(item_type_code, template_id)
        if draft is None:
            raise TemplateDraftError("TEMPLATE_DRAFT_NOT_FOUND", "Черновик не найден.")
        if draft["revision"] != expected_revision:
            raise TemplateDraftError("TEMPLATE_REVISION_CONFLICT", "Черновик изменился. Обновите его перед просмотром.", conflict=True)
        return {"template_id": draft["template_id"], "template_version_id": draft["template_version_id"], "revision": draft["revision"],
                "previews": preview_draft(item_type_code, {field: draft.get(field) for field in ("title_ru", "title_kk", "print_title_ru", "print_title_kk", "preamble_ru", "preamble_kk", "body_template_ru", "body_template_kk", "basis_template_ru", "basis_template_kk")})}
    except TemplateDraftError as exc: raise _template_draft_error(exc) from exc


from app.api.admin_schemas import PersonnelReplacementPreview


@router.post("/personnel-order-templates/{item_type_code}/templates/{template_id}/replacement-preview")
def admin_preview_replacement(item_type_code: str, template_id: int, body: PersonnelReplacementPreview, _admin: Dict[str, Any] = Depends(require_sysadmin_api)) -> Dict[str, Any]:
    from app.services.personnel_order_replacement_contract import variant, replacement_values, validate_bodies, optional_placement
    from app.services.personnel_order_template_application_service import _render
    try:
        draft = get_draft(item_type_code, template_id)
        if draft is None:
            raise TemplateDraftError("TEMPLATE_DRAFT_NOT_FOUND", "Черновик не найден.")
        if draft["revision"] != body.expected_revision:
            raise TemplateDraftError("TEMPLATE_REVISION_CONFLICT", "Черновик изменился. Обновите его перед просмотром.", conflict=True)
        mode = variant(draft)
        if item_type_code != "CONCURRENT_DUTY_START" or mode is None:
            raise ValueError("Выбранный шаблон не содержит данных замещения.")
        validate_bodies(draft)
        from app.services.personnel_order_service_area_contract import enabled,values as area_values
        values = area_values(body.concurrent,body.replacement,body.effective_date,body.allowance_recipient) if enabled(draft) else replacement_values(body.concurrent, body.replacement, body.effective_date, mode, optional_placement=optional_placement(draft))
        rendered = _render(draft, values, draft_preview=True)
        previews = {locale: {"title": rendered["title_"+locale], "preamble": rendered["preamble_"+locale], "directive": "ПРИКАЗЫВАЮ:" if locale == "ru" else "БҰЙЫРАМЫН:", "body": rendered["body_template_"+locale], "basis": rendered["basis_template_"+locale]} for locale in ("ru", "kk")}
        return {"template_id": template_id, "template_version_id": draft["template_version_id"], "revision": draft["revision"], "previews": previews}
    except TemplateDraftError as exc:
        raise _template_draft_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "REPLACEMENT_DATA_REQUIRED", "message": str(exc)}) from exc


@router.get("/access/roles", response_model=List[AccessRoleRefResponse])
def admin_list_access_roles(
    active_only: bool = Query(default=True),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> List[Dict[str, Any]]:
    return list_access_roles(active_only=active_only)


@router.get("/access/guard-mode", response_model=GuardModeResponse)
def admin_get_guard_mode(
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return get_guard_mode_info()


@router.get("/access/targets/search", response_model=AccessTargetSearchResponse)
def admin_search_access_targets(
    target_type: str = Query(..., min_length=1),
    q: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=50),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return search_access_targets(q=q, target_type=target_type, limit=limit)
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get("/access/effective", response_model=List[EffectiveAccessResponse])
def admin_list_effective_access(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> List[Dict[str, Any]]:
    users = list_admin_users(limit=limit, offset=offset)
    items: List[Dict[str, Any]] = []
    for user in users["items"]:
        uid = int(user["user_id"])
        try:
            resolved = explain_effective_access(user_id=uid)
        except ValueError:
            continue
        items.append(resolved)
    return items


@router.get("/access/effective/{user_id}", response_model=EffectiveAccessResponse)
def admin_get_effective_access(
    user_id: int,
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return explain_effective_access(user_id=int(user_id))
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get("/access/grants")
def admin_list_access_grants(
    target_type: Optional[str] = Query(default=None),
    target_id: Optional[int] = Query(default=None, ge=1),
    active_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return list_access_grants(
        target_type=target_type,
        target_id=target_id,
        active_only=active_only,
        limit=limit,
        offset=offset,
    )


@router.post("/access/grants", response_model=AccessGrantResponse)
def admin_create_access_grant(
    body: AccessGrantCreate,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return grant_access(
            access_role_id=body.access_role_id,
            target_type=body.target_type,
            target_id=body.target_id,
            granted_by_user_id=int(admin["user_id"]),
            resource_key=body.resource_key,
            scope_type=body.scope_type,
            scope_id=body.scope_id,
            include_subtree=body.include_subtree,
            starts_at=body.starts_at,
            ends_at=body.ends_at,
            reason=body.reason,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.delete("/access/grants/{grant_id}", response_model=AccessGrantResponse)
def admin_revoke_access_grant(
    grant_id: int,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
    reason: Optional[str] = Query(default=None, max_length=500),
) -> Dict[str, Any]:
    try:
        return revoke_access(
            grant_id=int(grant_id),
            revoked_by_user_id=int(admin["user_id"]),
            reason=reason,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get("/enrollment/queue")
def admin_list_enrollment_queue(
    queue_status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return list_enrollment_queue(queue_status=queue_status, limit=limit, offset=offset)


@router.post("/enrollment/detect")
def admin_detect_enrollment(
    body: EnrollmentDetectRequest,
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return detect_enrollment_candidates(
        batch_id=body.batch_id,
        dry_run=body.dry_run,
        limit=body.limit,
    )


@router.post("/enrollment/queue/{queue_id}/approve", response_model=EnrollmentQueueItemResponse)
def admin_approve_enrollment(
    queue_id: int,
    body: EnrollmentDecisionRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return approve_enrollment(
            queue_id=int(queue_id),
            actor_user_id=int(admin["user_id"]),
            comment=body.comment,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post("/enrollment/queue/{queue_id}/reject", response_model=EnrollmentQueueItemResponse)
def admin_reject_enrollment(
    queue_id: int,
    body: EnrollmentDecisionRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return reject_enrollment(
            queue_id=int(queue_id),
            actor_user_id=int(admin["user_id"]),
            comment=body.comment,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post("/enrollment/queue/{queue_id}/apply")
def admin_apply_enrollment(
    queue_id: int,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return apply_enrollment(
            queue_id=int(queue_id),
            actor_user_id=int(admin["user_id"]),
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post("/enrollment/approve/bulk")
def admin_approve_enrollment_bulk(
    body: BulkEnrollmentRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return approve_enrollment_bulk(
        queue_ids=body.queue_ids,
        actor_user_id=int(admin["user_id"]),
        comment=body.comment,
    )


@router.post("/enrollment/reject/bulk")
def admin_reject_enrollment_bulk(
    body: BulkEnrollmentRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return reject_enrollment_bulk(
        queue_ids=body.queue_ids,
        actor_user_id=int(admin["user_id"]),
        comment=body.comment,
    )


@router.get("/enrollment/queue/{queue_id}/explain")
def admin_explain_enrollment_queue_item(
    queue_id: int,
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return explain_candidate(queue_id=int(queue_id))
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get("/assignments/drift", response_model=AssignmentDriftResponse)
def admin_list_assignment_drift(
    limit: int = Query(default=100, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return list_assignment_drift(limit=limit, offset=offset)


@router.post("/assignments/reconcile/bulk")
def admin_reconcile_assignments_bulk(
    body: BulkReconcileRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return reconcile_employees_bulk(
            employee_ids=body.employee_ids if not body.all_drift else None,
            all_drift=body.all_drift,
            dry_run=body.dry_run,
            actor_user_id=int(admin["user_id"]),
            limit=body.limit,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post("/assignments/reconcile/{employee_id}")
def admin_reconcile_assignment(
    employee_id: int,
    dry_run: bool = Query(default=True),
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return reconcile_employee_primary_assignment(
            int(employee_id),
            dry_run=dry_run,
            actor_user_id=int(admin["user_id"]),
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get("/security-audit")
def admin_list_security_audit(
    event_type: Optional[str] = Query(default=None),
    actor_user_id: Optional[int] = Query(default=None, ge=1),
    target_user_id: Optional[int] = Query(default=None, ge=1),
    target_person_id: Optional[int] = Query(default=None, ge=1),
    target_employee_id: Optional[int] = Query(default=None, ge=1),
    date_from: Optional[datetime] = Query(default=None),
    date_to: Optional[datetime] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return list_security_events(
        event_type=event_type,
        actor_user_id=actor_user_id,
        target_user_id=target_user_id,
        target_person_id=target_person_id,
        target_employee_id=target_employee_id,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/users", response_model=List[AdminUserResponse])
def admin_list_users(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> List[Dict[str, Any]]:
    result = list_admin_users(limit=limit, offset=offset)
    return result["items"]


@router.post("/users", response_model=AdminUserResponse, status_code=201)
def admin_create_documentation_user(
    body: DocumentationAccountCreate,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    if int(admin.get("role_id") or 0) != 2:
        raise HTTPException(403, "System administrator required.")
    from app.services.documentation_accounts_service import create_documentation_account
    try:
        return create_documentation_account(**body.model_dump(), actor_user_id=int(admin["user_id"]))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/users/{user_id}", response_model=AdminUserResponse)
def admin_get_user(
    user_id: int,
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return get_admin_user(int(user_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class TestAccountDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(min_length=64, max_length=64)
    confirm: bool


@router.get("/users/{user_id}/test-deletion-preview")
def admin_test_account_deletion_preview(
    user_id: int, admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    if int(admin.get("role_id") or 0) != 2:
        raise HTTPException(403, "System administrator required.")
    from app.services.test_account_lifecycle_service import preview_test_account_deletion
    try:
        return preview_test_account_deletion(int(user_id))
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/users/{user_id}/test-deletion")
def admin_delete_test_account(
    user_id: int, body: TestAccountDeleteRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    if int(admin.get("role_id") or 0) != 2:
        raise HTTPException(403, "System administrator required.")
    from app.services.test_account_lifecycle_service import delete_test_account
    try:
        return delete_test_account(user_id=int(user_id), actor_user_id=int(admin["user_id"]),
                                   fingerprint=body.fingerprint, confirm=body.confirm)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/users/{user_id}/lock", response_model=AdminUserResponse)
def admin_lock_user(
    user_id: int,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
    reason: str = Query(default="admin"),
) -> Dict[str, Any]:
    try:
        return lock_user(
            user_id=int(user_id),
            actor_user_id=int(admin["user_id"]),
            reason=reason,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post("/users/{user_id}/unlock", response_model=AdminUserResponse)
def admin_unlock_user(
    user_id: int,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return unlock_user(
            user_id=int(user_id),
            actor_user_id=int(admin["user_id"]),
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post("/users/{user_id}/force-password-change", response_model=AdminUserResponse)
def admin_force_password_change(
    user_id: int,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return force_password_change(
            user_id=int(user_id),
            actor_user_id=int(admin["user_id"]),
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get(
    "/personnel/visibility/assignments",
    response_model=PersonnelVisibilityAssignmentListResponse,
)
def admin_list_personnel_visibility_assignments(
    active_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    return list_visibility_assignments(active_only=active_only, limit=limit, offset=offset)


@router.post(
    "/personnel/visibility/assignments",
    response_model=PersonnelVisibilityAssignmentResponse,
)
def admin_create_personnel_visibility_assignment(
    body: PersonnelVisibilityAssignmentCreate,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return create_visibility_assignment(
            target_type=body.target_type,
            target_user_id=body.target_user_id,
            target_position_id=body.target_position_id,
            target_department_id=body.target_department_id,
            scope_type=body.scope_type,
            scope_department_id=body.scope_department_id,
            scope_department_group_id=body.scope_department_group_id,
            can_view_personnel=body.can_view_personnel,
            can_view_tasks=body.can_view_tasks,
            created_by_user_id=int(admin["user_id"]),
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.post(
    "/personnel/visibility/assignments/{assignment_id}/revoke",
    response_model=PersonnelVisibilityAssignmentResponse,
)
def admin_revoke_personnel_visibility_assignment(
    assignment_id: int,
    body: PersonnelVisibilityRevokeRequest,
    admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return revoke_visibility_assignment(
            assignment_id=int(assignment_id),
            revoked_by_user_id=int(admin["user_id"]),
            reason=body.reason,
        )
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get(
    "/personnel/visibility/effective",
    response_model=EffectivePersonnelVisibilityResponse,
)
def admin_get_effective_personnel_visibility(
    user_id: int = Query(..., ge=1),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    try:
        return resolve_effective_personnel_visibility(int(user_id))
    except ValueError as exc:
        raise _value_error_to_http(exc) from exc


@router.get("/system/telegram-health", response_model=TelegramHealthResponse)
def admin_get_telegram_health(
    channel: str = Query(default="telegram", min_length=1, max_length=32),
    window_hours: int = Query(default=24, ge=1, le=168),
    _admin: Dict[str, Any] = Depends(require_sysadmin_api),
) -> Dict[str, Any]:
    """Aggregated Telegram delivery diagnostics for sysadmin (OPS-026.2)."""
    return get_telegram_health(channel=channel, window_hours=window_hours)


@router.post("/personnel-order-templates/QUALIFICATION_CATEGORY/draft/sample-preview")
def admin_category_sample_preview(body: PersonnelCategorySamplePreview, template_id: int = Query(..., ge=1), _admin: Dict[str, Any] = Depends(require_sysadmin_api)):
    from app.services.personnel_order_category_preview import preview_saved_category
    try:
        return preview_saved_category(template_id, body.expected_template_version_id, body.expected_revision, body.sample)
    except TemplateDraftError as exc:
        raise _template_draft_error(exc) from exc
