"""PPR composite read REST API (R7 — read-only)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import text

from app.api.ppr_errors import map_ppr_query_error
from app.api.ppr_mappers import composite_to_response, summary_to_response
from app.api.ppr_schemas import (
    PprCompositeReadResponse,
    PprCompositeSummaryResponse,
    PprHireDefaultsResponse,
    PprIntendedEmploymentResponse,
    PprOperationalAssignmentResponse,
    PprIntendedEmploymentUpdateRequest,
    PprPersonnelApplicationHistoryResponse,
    PprPersonnelApplicationItemResponse,
)
from app.auth import get_current_user
from app.db.engine import engine
from app.personnel_files.access import self_person
from app.db.models.person_photos import MAX_PHOTO_BYTE_SIZE, MIME_TYPE_JPEG
from app.security.personnel_card_edit import require_personnel_card_edit_for_person
from app.security.personnel_admin_guard import evaluate_personnel_admin_access
from app.directory.common import as_http500
from app.personnel_intake.domain.errors import PersonnelIntakeValidationError
from app.ppr.application.config import assert_ppr_read_path_activation_allowed
from app.ppr.domain.models import HR_RELATIONSHIP_CANDIDATE
from app.ppr.read.query_service import PprQueryApplicationService
from app.services.ppr_candidate_service import load_hire_defaults, save_intended_employment
from app.services.ppr_person_photo_read_service import load_verified_person_photo
from app.services.ppr_query_access_service import (
    assert_ppr_read_allowed_for_employee,
    assert_ppr_read_allowed_for_person,
    include_military_restricted_fields,
    include_sensitive_identity_fields,
    require_ppr_write_for_person,
    load_current_operational_assignment_for_person,
    require_personnel_card_reader,
    assert_personnel_card_scope_for_person,
    is_full_personnel_card_reader,
)

router = APIRouter(prefix="/api/ppr", tags=["ppr"])

_query_service = PprQueryApplicationService()


def _certificate_card_items(person_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        rows = [dict(row) for row in conn.execute(text("""SELECT d.document_id,t.code kind,t.name kind_name,
            d.specialty_name_at_issue specialty,d.document_number number,d.issued_at,d.valid_until,
            d.training_title,d.file_url,d.lifecycle_status,d.verification_status,d.comment
            FROM public.employee_documents d JOIN public.employees e USING(employee_id)
            JOIN public.document_types t USING(document_type_id)
            LEFT JOIN public.document_kinds k USING(document_kind_id)
            WHERE e.person_id=:person AND (t.code='SPECIALIST_CERTIFICATION' OR k.code='CERTIFICATE')
              AND d.lifecycle_status IN ('ACTIVE','DRAFT')
            ORDER BY d.valid_until DESC NULLS LAST,d.document_id DESC"""), {"person":person_id}).mappings()]
        sources = {}
        for payload in conn.execute(text("""SELECT event_payload FROM public.personnel_record_events
            WHERE person_id=:person AND event_type='PPR_CONTROL_LIST_SUPPLEMENT_SAVED'"""), {"person":person_id}).scalars():
            for change in (payload or {}).get("changes") or []:
                if change.get("section") == "certificate" and change.get("record_id") is not None:
                    sources[int(change["record_id"])] = change
        conn.rollback()
    for row in rows:
        comment = row.pop("comment") or ""
        source = sources.get(int(row["document_id"])) or {}
        row["control_list_source_id"] = (source.get("source") or {}).get("normalized_record_id")
        row["source_text"] = source.get("source_fragment") or source.get("source_text")
        row["control_list_document_checked"] = (True if comment == "Сверено с документом" else
            False if comment == "Из контрольного списка · требует сверки с документом" else None)
    return {"items":rows}


@router.get("/persons/{person_id}/certificates")
def get_person_card_certificates(person_id: int = Path(..., ge=1), user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    assert_ppr_read_path_activation_allowed()
    full_reader = require_personnel_card_reader(user)
    composite = _query_service.load_by_person_id(person_id)
    assert_personnel_card_scope_for_person(user, composite.person_id,
                                           employee_id=composite.employee_id, full_reader=full_reader)
    return _certificate_card_items(composite.person_id)


@router.get("/me/certificates")
def get_my_card_certificates(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    assert_ppr_read_path_activation_allowed()
    return _certificate_card_items(self_person(user))


def _card_response(composite, user: dict[str, Any], *, full_reader: bool) -> PprCompositeReadResponse:
    mapped = composite_to_response(
        composite,
        read_mode="ppr" if full_reader else "ppr_manager",
        source="ppr_query_api",
        include_sensitive_identity=full_reader and include_sensitive_identity_fields(user),
        include_military_restricted=full_reader and include_military_restricted_fields(user),
        include_status_facts=full_reader and _include_additional_status_facts(user),
    )
    if full_reader:
        return mapped
    sections = {}
    for code, section in mapped.sections.items():
        active = [] if code == "PPR-MILITARY" else [
            record.model_copy(update={
                key: None for key in (
                    "notes", "provenance", "metadata", "document_reference",
                    "source_id", "employee_context_id",
                ) if key in type(record).model_fields
            }) for record in section.active
        ]
        sections[code] = section.model_copy(update={"active": active, "superseded": [], "voided": []})
    return mapped.model_copy(update={
        "sections": sections,
        "events": None,
        "identity": mapped.identity.model_copy(update={"match_key": "", "merge_chain": []}),
        "additional": mapped.additional.model_copy(update={
            "qualification_categories": [
                category.model_copy(update={"source_fingerprint": None, "review_reason": None})
                for category in mapped.additional.qualification_categories
            ],
        }),
    })


def _include_additional_status_facts(user: dict[str, Any]) -> bool:
    """The personnel-admin gate already authorizes note editing and its source hint."""
    return include_sensitive_identity_fields(user) or evaluate_personnel_admin_access(user)


@router.get("/persons/{person_id}/photo")
def get_ppr_person_photo(
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
    for_export: bool = Query(False),
) -> Response:
    """Return the active canonical Person photo through the protected PPR read path."""
    try:
        assert_ppr_read_path_activation_allowed()
        full_reader = require_personnel_card_reader(user)
        summary = _query_service.load_summary(person_id=person_id)
        assert_personnel_card_scope_for_person(
            user, summary.person_id, employee_id=summary.employee_id, full_reader=full_reader,
        )

        content = load_verified_person_photo(summary.person_id, user=user)
        if content is None:
            raise HTTPException(status_code=404, detail="Person photo not found.")

        if for_export:
            from app.personnel_files.service import authorize_photo_export
            authorize_photo_export(user, summary.person_id)

        return Response(
            content=content,
            media_type=MIME_TYPE_JPEG,
            headers={
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.post("/persons/{person_id}/photo")
async def post_ppr_person_photo(
    person_id: int = Path(..., ge=1),
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Submit a JPEG for review for this exact Person card.

    The target is intentionally taken only from the route's ``person_id``;
    neither an employee identifier nor the client filename participates in
    identity resolution.
    """
    try:
        assert_ppr_read_path_activation_allowed()
        require_personnel_card_edit_for_person(user, person_id)
        summary = _query_service.load_summary(person_id=person_id)

        if (file.content_type or "").strip().lower() != MIME_TYPE_JPEG:
            raise HTTPException(status_code=422, detail="Only JPEG photos are accepted.")
        content = await file.read(MAX_PHOTO_BYTE_SIZE + 1)
        if len(content) > MAX_PHOTO_BYTE_SIZE:
            raise HTTPException(status_code=422, detail="Photo exceeds 500 KB limit.")

        from app.personnel_files.service import submit
        result = submit(user, summary.person_id, kind="photo", title="Фото лица",
                        content=content, mime=MIME_TYPE_JPEG, filename=file.filename or "photo.jpg")
        return {"person_id": summary.person_id, "version_id": result["version_id"], "status": "pending"}

    except PersonnelIntakeValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.get("/persons/{person_id}", response_model=PprCompositeReadResponse)
def get_ppr_composite_by_person(
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprCompositeReadResponse:
    """Canonical PPR composite read by person_id (always PPR-native path)."""
    try:
        assert_ppr_read_path_activation_allowed()
        full_reader = require_personnel_card_reader(user)
        composite = _query_service.load_by_person_id(person_id)
        assert_personnel_card_scope_for_person(
            user, composite.person_id, employee_id=composite.employee_id, full_reader=full_reader,
        )
        return _card_response(composite, user, full_reader=full_reader)
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.get("/persons/{person_id}/operational-assignment", response_model=PprOperationalAssignmentResponse)
def get_ppr_person_operational_assignment(
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprOperationalAssignmentResponse:
    """Protected current operational assignment projection, rooted exclusively at Person."""
    try:
        assert_ppr_read_path_activation_allowed()
        full_reader = require_personnel_card_reader(user)
        # Resolve/read authorization first; the projection performs the same
        # scoped employee read used by the operational assignment screen.
        composite = _query_service.load_by_person_id(person_id)
        assert_personnel_card_scope_for_person(
            user, composite.person_id, employee_id=composite.employee_id, full_reader=full_reader,
        )
        return PprOperationalAssignmentResponse(
            **load_current_operational_assignment_for_person(user, composite.person_id)
        )
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.get("/persons/{person_id}/summary", response_model=PprCompositeSummaryResponse)
def get_ppr_summary_by_person(
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprCompositeSummaryResponse:
    """Lightweight PPR summary by person_id."""
    try:
        assert_ppr_read_path_activation_allowed()
        summary = _query_service.load_summary(person_id=person_id)
        assert_ppr_read_allowed_for_person(
            user,
            summary.person_id,
            resolved_employee_id=summary.employee_id,
        )
        return summary_to_response(
            summary,
            read_mode="ppr",
            source="ppr_query_api",
            include_sensitive_identity=include_sensitive_identity_fields(user),
        )
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.get("/persons/{person_id}/hire-defaults", response_model=PprHireDefaultsResponse)
def get_ppr_hire_defaults_by_person(
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprHireDefaultsResponse:
    """Default HIRE order placement from intended employment (read-only)."""
    try:
        assert_ppr_read_path_activation_allowed()
        if not is_full_personnel_card_reader(user):
            raise HTTPException(status_code=403, detail="Personnel administration access required.")
        composite = _query_service.load_by_person_id(person_id)
        assert_ppr_read_allowed_for_person(
            user,
            composite.person_id,
            resolved_employee_id=composite.employee_id,
        )
        from app.db.engine import engine

        if composite.hr_relationship_context != HR_RELATIONSHIP_CANDIDATE:
            raise HTTPException(
                status_code=404,
                detail="Hire defaults are only available for applicants.",
            )
        with engine.begin() as conn:
            defaults = load_hire_defaults(conn, person_id=composite.person_id)
        if defaults is None:
            raise HTTPException(status_code=404, detail="Hire defaults not found.")
        return PprHireDefaultsResponse(**defaults)
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.patch("/persons/{person_id}/intended-employment", response_model=PprIntendedEmploymentResponse)
def patch_ppr_intended_employment(
    body: PprIntendedEmploymentUpdateRequest,
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprIntendedEmploymentResponse:
    """Update intended employment block on PPR envelope (HR only)."""
    try:
        assert_ppr_read_path_activation_allowed()
        require_ppr_write_for_person(user, person_id)
        composite = _query_service.load_by_person_id(person_id)
        if composite.hr_relationship_context != HR_RELATIONSHIP_CANDIDATE:
            raise HTTPException(
                status_code=409,
                detail="Intended employment can only be edited for applicants.",
            )
        from app.db.engine import engine

        with engine.begin() as conn:
            saved = save_intended_employment(
                conn,
                person_id=person_id,
                org_group_id=body.org_group_id,
                org_unit_id=body.org_unit_id,
                position_id=body.position_id,
                employment_rate=body.employment_rate,
            )
        return PprIntendedEmploymentResponse(
            org_group_id=saved.org_group_id,
            org_unit_id=saved.org_unit_id,
            position_id=saved.position_id,
            employment_rate=saved.employment_rate,
            org_group_name=saved.org_group_name,
            org_unit_name=saved.org_unit_name,
            position_name=saved.position_name,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="PPR envelope not found.")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise as_http500(exc)


@router.get(
    "/persons/{person_id}/applications",
    response_model=PprPersonnelApplicationHistoryResponse,
)
def get_ppr_person_applications(
    person_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprPersonnelApplicationHistoryResponse:
    """Personnel Application episode history for a person (read-only)."""
    try:
        assert_ppr_read_path_activation_allowed()
        if not is_full_personnel_card_reader(user):
            raise HTTPException(status_code=403, detail="Personnel administration access required.")
        composite = _query_service.load_by_person_id(person_id)
        assert_ppr_read_allowed_for_person(
            user,
            composite.person_id,
            resolved_employee_id=composite.employee_id,
        )
        from app.db.engine import engine
        from app.directory.personnel_applications_schemas import snapshot_to_detail
        from app.personnel_applications.infrastructure.repository import (
            SqlAlchemyPersonnelApplicationRepository,
        )

        with engine.connect() as conn:
            repo = SqlAlchemyPersonnelApplicationRepository(conn)
            items = repo.list_history_by_person_id(composite.person_id)
        return PprPersonnelApplicationHistoryResponse(
            person_id=composite.person_id,
            items=[
                PprPersonnelApplicationItemResponse.model_validate(
                    snapshot_to_detail(item).model_dump()
                )
                for item in items
            ],
        )
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)


@router.get("/employees/{employee_id}", response_model=PprCompositeReadResponse)
def get_ppr_composite_by_employee(
    employee_id: int = Path(..., ge=1),
    user: dict[str, Any] = Depends(get_current_user),
) -> PprCompositeReadResponse:
    """Transitional PPR composite read by employee_id (identity resolution applied)."""
    try:
        assert_ppr_read_path_activation_allowed()
        full_reader = require_personnel_card_reader(user)
        assert_ppr_read_allowed_for_employee(user, employee_id)
        composite = _query_service.load_by_employee_id(employee_id)
        return _card_response(composite, user, full_reader=full_reader)
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_query_error(exc)
        if mapped is not None:
            raise mapped
        raise as_http500(exc)
