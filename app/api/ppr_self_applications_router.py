"""Personal leave application draft endpoints; all subjects come from the session."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.auth import get_current_user
from app.services.personnel_employee_application_service import (
    EmployeeApplicationError,
    context_for_user,
    create_draft,
    get_draft,
    list_drafts,
    published_templates,
    transfer_options,
    concurrent_options,
    cessation_options,
    cessation_preview,
    update_draft,
)
from app.services.leave_application_visa_service import (
    approve, decide_substitution, inbox, inbox_detail, return_for_rework,
    reject_application, withdraw_application,
    route_preview, submit, substitute_candidates, substitution_inbox,
)
from app.services.leave_application_order_service import (
    create_order_from_approved_application,
    order_action_state,
)
from app.services.personnel_orders_command_service import PersonnelOrderConflictError
from app.services.personnel_orders_query_service import PersonnelOrderValidationError

router = APIRouter(prefix="/api/ppr/me/applications", tags=["ppr-self-applications"])


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type_code: str
    template_version_id: int = Field(ge=1)
    language: Literal["ru", "kk"]
    leave_start_date: date | None = None
    leave_end_date: date | None = None
    transfer_date: date | None = None
    target_org_unit_id: int | None = Field(default=None, ge=1)
    target_position_id: int | None = Field(default=None, ge=1)
    transfer_rate: Decimal | None = None
    concurrent_start_date: date | None = None
    base_assignment_id: int | None = Field(default=None, ge=1)
    additional_rate: Decimal | None = None
    replacement_employee_id: int | None = Field(default=None, ge=1)
    replacement_end_date: date | None = None
    allowance_percent: Decimal | None = None
    allowance_basis_ru: str | None = Field(default=None, max_length=500)
    allowance_basis_kk: str | None = Field(default=None, max_length=500)
    source_order_item_id: int | None = Field(default=None, ge=1)
    cessation_date: date | None = None
    effective_date: date | None = None
    supplementary_percent: Decimal | None = None
    supplementary_basis_ru: str | None = Field(default=None, max_length=500)
    supplementary_basis_kk: str | None = Field(default=None, max_length=500)
    birth_certificate_date: date | None = None
    birth_certificate_number: str | None = Field(default=None, max_length=100)
    application_fields: dict[str, str] | None = None


class PersonnelOrderFromApplicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_tenge: Decimal | None = None


class ApplicationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    language: Literal["ru", "kk"]
    leave_start_date: date | None = None
    leave_end_date: date | None = None
    transfer_date: date | None = None
    target_org_unit_id: int | None = Field(default=None, ge=1)
    target_position_id: int | None = Field(default=None, ge=1)
    transfer_rate: Decimal | None = None
    concurrent_start_date: date | None = None
    base_assignment_id: int | None = Field(default=None, ge=1)
    additional_rate: Decimal | None = None
    replacement_employee_id: int | None = Field(default=None, ge=1)
    replacement_end_date: date | None = None
    allowance_percent: Decimal | None = None
    allowance_basis_ru: str | None = Field(default=None, max_length=500)
    allowance_basis_kk: str | None = Field(default=None, max_length=500)
    source_order_item_id: int | None = Field(default=None, ge=1)
    cessation_date: date | None = None
    effective_date: date | None = None
    supplementary_percent: Decimal | None = None
    supplementary_basis_ru: str | None = Field(default=None, max_length=500)
    supplementary_basis_kk: str | None = Field(default=None, max_length=500)
    birth_certificate_date: date | None = None
    birth_certificate_number: str | None = Field(default=None, max_length=100)
    application_fields: dict[str, str] | None = None
    refresh_context: bool = False
    explanation: str | None = Field(default=None, max_length=2000)
    substitute_employee_id: int | None = Field(default=None, ge=1)


class ApplicationSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)


class ReturnForRework(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)


class SubstituteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agree: bool
    comment: str | None = Field(default=None, max_length=2000)


def _error(exc: EmployeeApplicationError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)})


@router.get("/context")
def my_application_context(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return context_for_user(user)


@router.get("/templates")
def my_application_templates(_user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    return published_templates()


@router.get("/transfer-options")
def my_transfer_application_options(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return transfer_options()


@router.get("/concurrent-options")
def my_concurrent_application_options(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return concurrent_options(user)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/cessation-options")
def my_cessation_application_options(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    try:
        return cessation_options(user)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/cessation-preview")
def my_cessation_application_preview(
    source_order_item_id: int = Query(..., ge=1),
    cessation_date: date = Query(...),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return cessation_preview(user, source_order_item_id=source_order_item_id,
            cessation_date=cessation_date)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("")
def my_applications(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    try:
        return list_drafts(user)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.post("", status_code=201)
def create_my_application(body: ApplicationCreate, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return create_draft(user, **body.model_dump())
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/visa/inbox")
def my_visa_inbox(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    return inbox(user)


@router.get("/visa/inbox/{application_id}")
def my_visa_detail(application_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return {**inbox_detail(user, application_id), **order_action_state(user, application_id)}
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.post("/visa/inbox/{application_id}/personnel-order")
def create_my_visa_personnel_order(application_id: int,
                                   payload: PersonnelOrderFromApplicationIn | None = None,
                                   user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return create_order_from_approved_application(user, application_id,
            amount_tenge=payload.amount_tenge if payload else None)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc
    except PersonnelOrderValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": "PERSONNEL_ORDER_INVALID", "message": str(exc)}) from exc
    except PersonnelOrderConflictError as exc:
        raise HTTPException(status_code=409, detail={"code": "PERSONNEL_ORDER_CONFLICT", "message": str(exc)}) from exc


@router.post("/visa/inbox/{application_id}/approve")
def approve_my_visa(application_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return approve(user, application_id)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.post("/visa/inbox/{application_id}/return")
def return_my_visa(application_id: int, body: ReturnForRework,
                   user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return return_for_rework(user, application_id, body.reason)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.post("/visa/inbox/{application_id}/reject")
def reject_my_visa(application_id: int, body: ReturnForRework,
                   user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return reject_application(user, application_id, body.reason)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/substitutes")
def my_substitute_candidates(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    try:
        return substitute_candidates(user)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/substitution/inbox")
def my_substitution_inbox(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    return substitution_inbox(user)


@router.post("/substitution/inbox/{application_id}/decision")
def decide_my_substitution(application_id: int, body: SubstituteDecision,
                           user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return decide_substitution(user, application_id, **body.model_dump())
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/{application_id}")
def get_my_application(application_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return {**get_draft(user, application_id), **order_action_state(user, application_id)}
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.put("/{application_id}")
def update_my_application(application_id: int, body: ApplicationUpdate,
                          user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return update_draft(user, application_id, **body.model_dump())
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.get("/{application_id}/route")
def my_application_route(application_id: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return route_preview(user, application_id)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.post("/{application_id}/submit")
def submit_my_application(application_id: int, body: ApplicationSubmit,
                          user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return submit(user, application_id, body.expected_revision)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc


@router.post("/{application_id}/withdraw")
def withdraw_my_application(application_id: int,
                            user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    try:
        return withdraw_application(user, application_id)
    except EmployeeApplicationError as exc:
        raise _error(exc) from exc
