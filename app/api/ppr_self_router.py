"""Authenticated, self-owned PPR read endpoints.

This namespace is intentionally separate from ``/api/ppr/persons/*``: it is
not an alternative personnel-visibility path and accepts no subject ID.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path
from fastapi.responses import Response
from sqlalchemy import text

from app.api.ppr_mappers import composite_to_response
from app.api.ppr_errors import map_ppr_mutation_error
from app.api.ppr_self_schemas import (
    PprSelfCardDataResponse,
    PprSelfCardResponse,
    PprSelfOperationalAssignmentDataResponse,
    PprSelfAssignmentRow,
    PprSelfOperationalAssignmentResponse,
    SelfContactsCommand,
    SelfEducationCreateCommand,
    SelfEducationSupersedeCommand,
    SelfEducationVoidCommand,
    SelfExternalEmploymentCreateCommand,
    SelfExternalEmploymentSupersedeCommand,
    SelfExternalEmploymentVoidCommand,
    SelfForeignLanguagesCommand,
)
from app.auth import get_current_user
from app.db.engine import engine
from app.db.models.person_photos import MIME_TYPE_JPEG
from app.services.ppr_person_photo_read_service import load_verified_person_photo
from app.ppr.application.authorization import SelfPersonalCardAuthorizationAdapter
from app.ppr.application.command_models import MaterializePprPayload, PprCommandEnvelope
from app.ppr.application.config import assert_ppr_read_path_activation_allowed
from app.ppr.application.lifecycle_service import PprLifecycleApplicationService
from app.ppr.application.section_service import PprSectionApplicationService
from app.ppr.domain.errors import PprNotMaterializedError
from app.services.personnel_record_event_service import emit_personnel_record_event
from app.services.self_personal_card_access_service import SelfPersonalCardAccessService
from app.services import person_card_change_request_service as card_requests


router = APIRouter(prefix="/api/ppr", tags=["ppr-self"])
_self_access_service = SelfPersonalCardAccessService()
_SELF_AUDIT_SOURCE = "EMPLOYEE_SELF_SERVICE"


@router.get("/me", response_model=PprSelfCardResponse)
def get_my_ppr_card(
    user: dict[str, Any] = Depends(get_current_user),
) -> PprSelfCardResponse:
    """Read the caller's own card without personnel visibility or HR grants."""
    assert_ppr_read_path_activation_allowed()
    resolution = _self_access_service.resolve_for_user(user)
    if resolution.status != "READY" or resolution.composite is None:
        return PprSelfCardResponse(status=resolution.status)

    # Reuse canonical PPR mappers, but omit identity linkage, event history and
    # read metadata from the browser contract. Full IIN, status facts and
    # restricted military fields remain subject to the existing non-HR policy.
    mapped = composite_to_response(
        resolution.composite,
        read_mode="ppr_self",
        source="self_personal_card",
        include_sensitive_identity=False,
        include_military_restricted=False,
        include_status_facts=False,
    )
    return PprSelfCardResponse(
        status="READY",
        card=PprSelfCardDataResponse(
            materialization=mapped.materialization,
            general=mapped.general,
            sections=mapped.sections,
            additional=mapped.additional,
        ),
    )


@router.get("/me/photo")
def get_my_ppr_photo(user: dict[str, Any] = Depends(get_current_user)) -> Response:
    assert_ppr_read_path_activation_allowed()
    resolution = _self_access_service.resolve_for_user(user)
    if resolution.status != "READY" or resolution.composite is None:
        raise HTTPException(404, "Person photo not found.")
    content = load_verified_person_photo(int(resolution.composite.person_id), user=user)
    if content is None:
        raise HTTPException(404, "Person photo not found.")
    return Response(content, media_type=MIME_TYPE_JPEG, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/me/operational-assignment", response_model=PprSelfOperationalAssignmentResponse)
def get_my_operational_assignment(
    user: dict[str, Any] = Depends(get_current_user),
) -> PprSelfOperationalAssignmentResponse:
    """Return the caller's current Employee assignment, resolved server-side.

    The Employee and Person IDs come only from the self resolver. Assignment
    rows are limited to that resolved Person and never expose either ID.
    """
    assert_ppr_read_path_activation_allowed()
    resolution = _self_access_service.resolve_for_user(user)
    if resolution.status != "READY" or resolution.composite is None:
        return PprSelfOperationalAssignmentResponse(status=resolution.status)

    employee_id = int(resolution.composite.employee_id)
    person_id = int(resolution.composite.person_id)
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT dg.group_name AS department_group_name,
                       ou.name AS org_unit_name,
                       pos.name AS position_name,
                       e.operational_status,
                       e.employment_rate,
                       (
                           SELECT ei.identity_value
                           FROM public.employee_identities ei
                           WHERE ei.employee_id = e.employee_id
                             AND ei.identity_type = 'IIN'
                             AND ei.valid_to IS NULL
                           ORDER BY ei.is_primary DESC, ei.identity_id ASC
                           LIMIT 1
                       ) AS iin
                FROM public.employees e
                LEFT JOIN public.org_units ou ON ou.unit_id = e.org_unit_id
                LEFT JOIN public.deps_group dg ON dg.group_id = ou.group_id
                LEFT JOIN public.positions pos ON pos.position_id = e.position_id
                WHERE e.employee_id = :employee_id
                """
            ),
            {"employee_id": employee_id},
        ).mappings().one_or_none()
        assignment_rows = conn.execute(text("""
            SELECT pa.assignment_id, dg.group_name AS department_group_name,
                   ou.name AS org_unit_name, pos.name AS position_name,
                   pa.employment_type, pa.rate, pa.start_date, pa.assignment_key
            FROM public.person_assignments pa
            JOIN public.org_units ou ON ou.unit_id = pa.org_unit_id
            JOIN public.positions pos ON pos.position_id = pa.position_id
            LEFT JOIN public.deps_group dg ON dg.group_id = ou.group_id
            WHERE pa.person_id = :person_id AND pa.active_flag IS TRUE
              AND pa.lifecycle_status = 'active' AND pa.start_date <= CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date >= CURRENT_DATE)
            ORDER BY pa.is_primary DESC, pa.start_date DESC, pa.assignment_id
        """), {"person_id": person_id}).mappings().all()

    if row is None:
        # The resolver just established this link, so avoid leaking an internal
        # identifier if the operational row disappears concurrently.
        return PprSelfOperationalAssignmentResponse(status="IDENTITY_AMBIGUOUS")
    assignments = []
    for assignment in assignment_rows:
        match = re.fullmatch(r"hire:order:(\d+):item:\d+", assignment["assignment_key"] or "")
        assignments.append(PprSelfAssignmentRow(
            assignment_id=assignment["assignment_id"],
            department_group_name=assignment["department_group_name"],
            org_unit_name=assignment["org_unit_name"],
            position_name=assignment["position_name"],
            employment_type=assignment["employment_type"],
            operational_status=row["operational_status"],
            employment_rate=float(assignment["rate"]),
            start_date=assignment["start_date"],
            order_id=int(match.group(1)) if match else None,
        ))
    return PprSelfOperationalAssignmentResponse(
        status="READY",
        assignments=assignments,
        operational_assignment=PprSelfOperationalAssignmentDataResponse(
            department_group_name=row["department_group_name"],
            org_unit_name=row["org_unit_name"],
            position_name=row["position_name"],
            operational_status=row["operational_status"],
            employment_rate=float(row["employment_rate"]) if row["employment_rate"] is not None else None,
            iin=row["iin"],
        ),
    )


def _resolved_subject(user: dict[str, Any]):
    """Resolve the write subject exactly once, never from request data."""
    resolution = _self_access_service.resolve_for_user(user)
    if resolution.status != "READY" or resolution.composite is None:
        raise HTTPException(status_code=403, detail="Self personal card is unavailable")
    return int(resolution.composite.person_id), int(resolution.composite.employee_id)


def _section_service(user: dict[str, Any], person_id: int) -> PprSectionApplicationService:
    return PprSectionApplicationService(
        authorization=SelfPersonalCardAuthorizationAdapter(user, person_id=person_id),
    )


def _envelope(
    user: dict[str, Any], person_id: int, employee_id: int, body: Any, command_type: str, payload: dict[str, Any],
) -> PprCommandEnvelope:
    return PprCommandEnvelope(
        command_id=body.command_id,
        command_type=command_type,
        actor_id=str(user["user_id"]),
        requested_at=datetime.now(UTC),
        payload=payload,
        person_id=person_id,
        employee_context_id=employee_id,
        correlation_id=body.correlation_id,
        audit_source=_SELF_AUDIT_SOURCE,
    )


def _run_mutation(action):
    try:
        return action()
    except HTTPException:
        raise
    except Exception as exc:
        mapped = map_ppr_mutation_error(exc)
        if mapped is not None:
            raise mapped
        raise


def _materialize_then_retry(user: dict[str, Any], person_id: int, employee_id: int, body: Any, action):
    """Turn first self-edit into a controlled lifecycle flow, never raw 409."""
    try:
        return action()
    except PprNotMaterializedError:
        PprLifecycleApplicationService(authorization=SelfPersonalCardAuthorizationAdapter(user, person_id=person_id)).materialize_ppr(
            PprCommandEnvelope(command_id=f"{body.command_id}:materialize", command_type="MaterializePPR", actor_id=str(user["user_id"]), requested_at=datetime.now(UTC), payload=MaterializePprPayload(), person_id=person_id, employee_context_id=employee_id, correlation_id=body.correlation_id, audit_source=_SELF_AUDIT_SOURCE)
        )
        return action()
    except Exception as exc:
        mapped = map_ppr_mutation_error(exc)
        if mapped:
            raise mapped
        raise


def _clean(value: str | None) -> str | None:
    value = " ".join((value or "").split())
    return value or None


def _phone(value: str | None) -> str | None:
    value = _clean(value)
    if value is None:
        return None
    normalized = re.sub(r"[^0-9+]", "", value)
    digits = normalized[1:] if normalized.startswith("+") else normalized
    if len(digits) < 7 or len(digits) > 15:
        raise HTTPException(422, "Invalid mobile_phone")
    return "+" + digits


@router.get("/me/contacts")
def get_my_contacts(user: dict[str, Any] = Depends(get_current_user)):
    person_id, _ = _resolved_subject(user)
    with engine.connect() as conn:
        row = conn.execute(text("""SELECT mobile_phone,email,registration_address,residence_address,version,updated_at
            FROM person_contacts WHERE person_id=:person_id"""), {"person_id": person_id}).mappings().one_or_none()
        fallback = None
        if row is None:
            application = conn.execute(text("""SELECT contact_mobile_phone AS mobile_phone, contact_email AS email
                FROM personnel_applications WHERE person_id=:person_id
                ORDER BY updated_at DESC NULLS LAST, application_id DESC LIMIT 1"""), {"person_id": person_id}).mappings().one_or_none()
            operational = conn.execute(text("""SELECT phone AS mobile_phone FROM contacts
                WHERE person_id=:person_id AND COALESCE(is_deleted,false)=false
                ORDER BY updated_at DESC NULLS LAST LIMIT 1"""), {"person_id": person_id}).mappings().one_or_none()
            if application or operational:
                fallback = {"mobile_phone": (application or {}).get("mobile_phone") or (operational or {}).get("mobile_phone"),
                    "email": (application or {}).get("email"), "registration_address": None,
                    "residence_address": None, "source": "intake_or_operational_unconfirmed"}
    return {"canonical": dict(row) if row else None, "fallback": fallback}


@router.put("/me/contacts")
def save_my_contacts(body: SelfContactsCommand, user: dict[str, Any] = Depends(get_current_user)):
    return card_requests.submit(user, "contacts", "correction", None,
        body.model_dump(include={"mobile_phone", "email", "registration_address", "residence_address"}),
        expected_version=body.expected_version)


@router.post("/me/education/records")
def add_my_education(body: SelfEducationCreateCommand, user: dict[str, Any] = Depends(get_current_user)):
    return card_requests.submit(user, "education", "addition", None, body.record.model_dump(mode="json"))


@router.post("/me/education/records/{record_id}/supersede")
def supersede_my_education(record_id: int = Path(ge=1), body: SelfEducationSupersedeCommand = None, user: dict[str, Any] = Depends(get_current_user)):
    return card_requests.submit(user, "education", "correction", record_id,
        body.replacement.model_dump(mode="json"), expected_updated_at=body.expected_updated_at)


@router.post("/me/education/records/{record_id}/void")
def void_my_education(record_id: int = Path(ge=1), body: SelfEducationVoidCommand = None, user: dict[str, Any] = Depends(get_current_user)):
    raise HTTPException(403, "Удаление сведений из кабинета сотрудника требует обращения к кадровику.")


@router.post("/me/employment-biography/records")
def add_my_external_employment(body: SelfExternalEmploymentCreateCommand, user: dict[str, Any] = Depends(get_current_user)):
    return card_requests.submit(user, "employment_biography", "addition", None, body.record.model_dump(mode="json"))


@router.post("/me/employment-biography/records/{record_id}/supersede")
def supersede_my_external_employment(
    record_id: int = Path(ge=1),
    body: SelfExternalEmploymentSupersedeCommand = None,
    user: dict[str, Any] = Depends(get_current_user),
):
    return card_requests.submit(user, "employment_biography", "correction", record_id,
        body.replacement.model_dump(mode="json"), expected_updated_at=body.expected_updated_at)


@router.post("/me/employment-biography/records/{record_id}/void")
def void_my_external_employment(record_id: int = Path(ge=1), body: SelfExternalEmploymentVoidCommand = None, user: dict[str, Any] = Depends(get_current_user)):
    raise HTTPException(403, "Удаление сведений из кабинета сотрудника требует обращения к кадровику.")


@router.get("/me/foreign-languages")
def get_my_foreign_languages(user: dict[str, Any] = Depends(get_current_user)):
    person_id, _ = _resolved_subject(user)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT additional_profile,updated_at FROM personnel_record_metadata WHERE person_id=:person_id"), {"person_id": person_id}).mappings().one_or_none()
    profile = dict((row or {}).get("additional_profile") or {})
    return {"foreign_languages": profile.get("foreign_languages", []), "updated_at": (row or {}).get("updated_at")}


@router.put("/me/foreign-languages")
def save_my_foreign_languages(body: SelfForeignLanguagesCommand, user: dict[str, Any] = Depends(get_current_user)):
    raise HTTPException(403, "Отправьте заявку на конкретную запись о языке.")
