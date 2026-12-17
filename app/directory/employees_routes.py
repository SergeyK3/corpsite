# FILE: app/directory/employees_routes.py
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Dict, Optional, List, Literal, Union

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth import get_current_user
from app.db.engine import engine
from app.security.directory_scope import is_privileged as _is_privileged
from app.security.admin_permissions import HR_ENROLLMENT_MANAGER_CODE, has_admin_permission
from app.security.personnel_admin_guard import evaluate_personnel_admin_access
from app.services.ppr_query_access_service import include_sensitive_identity_fields
from app.services.employee_hard_delete_service import (
    BULK_HARD_DELETE_MAX,
)

from app.services.directory_service import (
    list_departments as svc_list_departments,
    list_employees as svc_list_employees,
    get_employee as svc_get_employee,
    create_employee as svc_create_employee,
    terminate_employee as svc_terminate_employee,
    update_employee as svc_update_employee,
    transfer_employee as svc_transfer_employee,
    correct_employee_org_unit as svc_correct_employee_org_unit,
    correct_employee as svc_correct_employee,
    list_employee_events as svc_list_employee_events,
)
from app.services.hr_event_registry import HR_EVENT_REGISTRY_VERSION, list_journal_registry_for_ui
from app.services.personnel_events_service import create_personnel_event
from app.services.employee_termination_verification_service import (
    TerminationVerificationError,
    verify_employee_termination,
)
from app.services.manual_assignment_change_service import (
    ManualAssignmentChangeError,
    change_employee_assignment,
)
from app.services.assignment_type_service import set_current_assignment_manual_type
from app.services.current_assignment_position_correction import correct_current_assignment_position
from app.services.first_primary_assignment_service import (
    FirstPrimaryAssignmentError, create_first_primary_assignment,
    first_primary_assignment_eligibility,
)

from .common import as_http500, call_service
from .rbac import (
    compute_scope,
    require_personnel_admin_or_403,
    resolve_personnel_events_scope_or_403,
    require_privileged_or_403,
    require_personnel_visibility_or_403,
)

router = APIRouter()


class DepartmentGroupCreateIn(BaseModel):
    code: Optional[str] = None
    group_name: str
    description: Optional[str] = None
    is_active: bool = True


class DepartmentGroupPatchIn(BaseModel):
    code: Optional[str] = None
    group_name: str
    description: Optional[str] = None
    is_active: bool = True


class EmployeeCreateIn(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=500)
    org_unit_id: int = Field(..., ge=1)
    position_id: int = Field(..., ge=1)
    date_from: Optional[date] = None
    employment_rate: Optional[float] = Field(default=None, gt=0, le=2)
    department_id: Optional[int] = Field(default=None, ge=1)


class EmployeeBulkDeleteIn(BaseModel):
    employee_ids: List[int] = Field(..., min_length=1, max_length=BULK_HARD_DELETE_MAX)


class EmployeeTerminateIn(BaseModel):
    date_to: Optional[date] = None


class EmployeeTerminationVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    termination_date: date
    order_number: str = Field(..., min_length=1, max_length=500)
    order_date: date


class EmployeeUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: Optional[str] = Field(default=None, min_length=1, max_length=500)


class EmployeePersonnelNumberIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    personnel_number: str = Field(..., min_length=1, max_length=64)

    @field_validator("personnel_number")
    @classmethod
    def validate_number(cls, value: str) -> str:
        number = value.strip()
        if not number:
            raise ValueError("Укажите табельный номер.")
        return number


class EmployeeTransferIn(BaseModel):
    to_org_unit_id: int = Field(..., ge=1)
    to_position_id: Optional[int] = Field(default=None, ge=1)
    to_employment_rate: Optional[float] = Field(default=None, gt=0, le=2)
    effective_date: date
    order_ref: Optional[str] = Field(default=None, max_length=500)
    comment: Optional[str] = Field(default=None, max_length=2000)


class EmployeeAssignmentChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_assignment_id: int = Field(..., ge=1)
    org_unit_id: int = Field(..., ge=1)
    position_id: int = Field(..., ge=1)
    start_date: date
    idempotency_key: str = Field(..., min_length=1, max_length=128)
    comment: Optional[str] = Field(default=None, max_length=2000)


class FirstPrimaryAssignmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_person_id: int = Field(..., ge=1)
    org_unit_id: int = Field(..., ge=1)
    position_id: int = Field(..., ge=1)
    rate: Decimal = Field(..., gt=0, le=Decimal("1.5"))
    start_date: date
    reason: str = Field(..., min_length=1, max_length=500)


class EmployeeAssignmentTypeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manual_type_code: Optional[int] = Field(..., ge=1, le=4)


class EmployeePositionCorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_assignment_id: int = Field(..., ge=1)
    expected_position_id: int = Field(..., ge=1)
    position_id: int = Field(..., ge=1)
    reason: str = Field(..., min_length=1, max_length=500)


class EmployeeCorrectOrgUnitIn(BaseModel):
    to_org_unit_id: int = Field(..., ge=1)
    to_position_id: Optional[int] = Field(default=None, ge=1)
    effective_date: date
    comment: str = Field(..., min_length=1, max_length=2000)


class EmployeeCorrectGeneralIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: Literal["general"]
    full_name: str = Field(..., min_length=1, max_length=500)
    effective_date: date
    reason: str = Field(..., min_length=1, max_length=500)
    comment: str = Field(..., min_length=1, max_length=2000)


class EmployeeCorrectAssignmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: Literal["assignment"]
    org_unit_id: int = Field(..., ge=1)
    position_id: Optional[int] = Field(default=None, ge=1)
    employment_rate: Optional[float] = Field(default=None, gt=0, le=2)
    date_from: Optional[date] = Field(...)
    date_to: Optional[date] = None
    status: Optional[Literal["active", "inactive"]] = None
    effective_date: date
    reason: str = Field(..., min_length=1, max_length=500)
    comment: str = Field(..., min_length=1, max_length=2000)


class EmployeeCorrectCombinedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain: Literal["combined"]
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=500)
    org_unit_id: Optional[int] = Field(default=None, ge=1)
    position_id: Optional[int] = Field(default=None, ge=1)
    employment_rate: Optional[float] = Field(default=None, gt=0, le=2)
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    status: Optional[Literal["active", "inactive"]] = None
    effective_date: date
    reason: str = Field(..., min_length=1, max_length=500)
    comment: str = Field(..., min_length=1, max_length=2000)


EmployeeCorrectIn = Union[EmployeeCorrectGeneralIn, EmployeeCorrectAssignmentIn, EmployeeCorrectCombinedIn]


class EmployeeStatusCorrectionIn(BaseModel):
    """Administrative employment-status correction; intentionally order-free."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["working", "not_working"]
    expected_assignment_id: Optional[int] = Field(default=None, ge=1)
    expected_assignment_rate: Optional[float] = None
    employment_rate: Optional[float] = Field(default=None, gt=0, le=1.5)
    appointment_order_number: Optional[str] = Field(default=None, max_length=200)
    appointment_order_date: Optional[date] = None
    reason: Optional[str] = Field(default=None, max_length=500)
    comment: Optional[str] = Field(default=None, max_length=2000)


class PersonnelEventCreateIn(BaseModel):
    event_type: str = Field(..., min_length=1, max_length=50)
    to_org_unit_id: Optional[int] = Field(default=None, ge=1)
    to_position_id: Optional[int] = Field(default=None, ge=1)
    to_rate: Optional[float] = Field(default=None, gt=0, le=2)
    to_employment_rate: Optional[float] = Field(default=None, gt=0, le=2)
    effective_date: date
    order_ref: Optional[str] = Field(default=None, max_length=500)
    comment: Optional[str] = Field(default=None, max_length=2000)
    metadata: Optional[Dict[str, Any]] = None


def _map_department_group_row(row: Dict[str, Any]) -> Dict[str, Any]:
    from app.medical_org_groups import department_group_api_row

    return department_group_api_row(
        int(row["group_id"]),
        db_group_name=str(row["group_name"]) if row.get("group_name") is not None else None,
    )


@router.get("/departments")
def list_departments(
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        uid = int(user["user_id"])
        scope = compute_scope(uid, user)
        require_personnel_visibility_or_403(user, scope)

        dept_scope_id: Optional[int] = scope["scope_unit_id"]
        dept_scope_ids: Optional[List[int]] = scope["scope_unit_ids"]

        return call_service(
            svc_list_departments,
            limit=limit,
            offset=offset,
            dept_scope_id=dept_scope_id,
            dept_scope_ids=dept_scope_ids,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/department-groups")
def list_department_groups(
    status: str = Query(default="active", pattern="^(active|inactive|all)$"),
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        _ = int(user["user_id"])
        _ = (status or "").strip().lower()

        sql = text(
            """
            SELECT group_id, group_name
            FROM public.deps_group
            ORDER BY group_id
            LIMIT :limit OFFSET :offset
            """
        )

        sql_total = text(
            """
            SELECT COUNT(*) AS cnt
            FROM public.deps_group
            """
        )

        with engine.begin() as c:
            rows = c.execute(sql, {"limit": int(limit), "offset": int(offset)}).mappings().all()
            total = int(c.execute(sql_total).scalar_one())

        return {
            "items": [_map_department_group_row(r) for r in rows],
            "total": total,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/department-groups")
def create_department_group(
    body: DepartmentGroupCreateIn,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        require_privileged_or_403(user)
        _ = int(user["user_id"])

        group_name = (body.group_name or "").strip()
        if not group_name:
            raise HTTPException(status_code=400, detail="group_name is required")

        sql = text(
            """
            INSERT INTO public.deps_group (group_name)
            VALUES (:group_name)
            RETURNING group_id, group_name
            """
        )

        with engine.begin() as c:
            row = c.execute(sql, {"group_name": group_name}).mappings().first()

        if not row:
            raise HTTPException(status_code=500, detail="create department group failed")

        return {"item": _map_department_group_row(row)}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Конфликт данных при создании группы отделений.")
    except Exception as e:
        raise as_http500(e)


@router.patch("/department-groups/{group_id}")
def update_department_group(
    group_id: int = Path(..., ge=1),
    body: DepartmentGroupPatchIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        require_privileged_or_403(user)
        _ = int(user["user_id"])

        group_name = (body.group_name or "").strip()
        if not group_name:
            raise HTTPException(status_code=400, detail="group_name is required")

        sql = text(
            """
            UPDATE public.deps_group
            SET group_name = :group_name
            WHERE group_id = :group_id
            RETURNING group_id, group_name
            """
        )

        with engine.begin() as c:
            row = c.execute(
                sql,
                {
                    "group_id": int(group_id),
                    "group_name": group_name,
                },
            ).mappings().first()

        if not row:
            raise HTTPException(status_code=404, detail=f"department group not found: group_id={group_id}")

        return {"item": _map_department_group_row(row)}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Конфликт данных при обновлении группы отделений.")
    except Exception as e:
        raise as_http500(e)


@router.delete("/department-groups/{group_id}")
def delete_department_group(
    group_id: int = Path(..., ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        require_privileged_or_403(user)
        _ = int(user["user_id"])

        sql_exists = text(
            """
            SELECT 1
            FROM public.deps_group
            WHERE group_id = :group_id
            LIMIT 1
            """
        )

        sql_delete = text(
            """
            DELETE FROM public.deps_group
            WHERE group_id = :group_id
            """
        )

        with engine.begin() as c:
            exists = c.execute(sql_exists, {"group_id": int(group_id)}).first()
            if exists is None:
                raise HTTPException(status_code=404, detail=f"department group not found: group_id={group_id}")

            result = c.execute(sql_delete, {"group_id": int(group_id)})

        if not result.rowcount:
            raise HTTPException(status_code=404, detail=f"department group not found: group_id={group_id}")

        return {"ok": True}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(
            status_code=409,
            detail="Нельзя удалить группу отделений, пока она используется в отделениях.",
        )
    except Exception as e:
        raise as_http500(e)


@router.get("/employees")
def list_employees(
    status: str = Query(default="active", pattern="^(active|inactive|all)$"),
    q: Optional[str] = Query(default=None),
    department_id: Optional[int] = Query(default=None, ge=1),
    position_id: Optional[int] = Query(default=None, ge=1),
    org_group_id: Optional[int] = Query(
        default=None,
        ge=1,
        description="Filter by top-level org group of employee's org unit.",
    ),
    org_unit_id: Optional[int] = Query(default=None, ge=1),
    include_children: bool = Query(default=False),
    include_applicants: bool = Query(
        default=False,
        description="Include PPR applicants (CANDIDATE without active employee) in roster.",
    ),
    has_login: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    sort: Optional[str] = Query(default=None),
    order: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        uid = int(user["user_id"])
        scope = compute_scope(uid, user)
        require_personnel_visibility_or_403(user, scope)

        scope_unit_id: Optional[int] = scope["scope_unit_id"]
        scope_unit_ids: Optional[List[int]] = scope["scope_unit_ids"]

        return call_service(
            svc_list_employees,
            scope_unit_id=scope_unit_id,
            scope_unit_ids=scope_unit_ids,
            status=status,
            q=q,
            department_id=department_id,
            position_id=position_id,
            org_group_id=org_group_id,
            org_unit_id=org_unit_id,
            include_children=include_children,
            include_applicants=include_applicants,
            has_login=has_login,
            include_test_marks=(int(user.get("role_id") or 0) == 2 and not user.get("is_sysadmin_assistant")),
            limit=limit,
            offset=offset,
            sort=sort,
            order=order,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.get("/employees/export.xlsx")
def export_employees(
    status: str = Query(default="all", pattern="^(active|inactive|all)$"),
    q: Optional[str] = Query(default=None),
    department_id: Optional[int] = Query(default=None, ge=1),
    position_id: Optional[int] = Query(default=None, ge=1),
    org_group_id: Optional[int] = Query(default=None, ge=1),
    org_unit_id: Optional[int] = Query(default=None, ge=1),
    include_children: bool = Query(default=False),
    has_login: bool = Query(default=False),
    sort: Optional[str] = Query(default=None),
    order: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    from app.services.staff_export import build_staff_workbook, fetch_staff_logins

    # Use the roster route itself so visibility, filtering and ordering stay identical.
    items: List[Dict[str, Any]] = []
    while True:
        result = list_employees(
            status=status, q=q, department_id=department_id, position_id=position_id,
            org_group_id=org_group_id, org_unit_id=org_unit_id,
            include_children=include_children, include_applicants=False,
            has_login=has_login,
            limit=200, offset=len(items), sort=sort, order=order, user=user,
        )
        page = result["items"]
        items.extend(page)
        if len(items) >= result["total"] or not page:
            break
    if not items:
        raise HTTPException(status_code=404, detail="Нет записей для выгрузки по текущим фильтрам.")
    logins_by_employee_id = fetch_staff_logins([int(item["id"]) for item in items])
    return Response(
        content=build_staff_workbook(items, logins_by_employee_id),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="staff.xlsx"', "Cache-Control": "no-store"},
    )


@router.get("/employees/reconciliation.xlsx")
def export_staff_reconciliation(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    """Full current-assignment workbook under the same roster visibility scope."""
    from app.services.staff_reconciliation_export import (
        build_reconciliation_workbook, fetch_current_assignments,
    )

    try:
        scope = compute_scope(int(user["user_id"]), user)
        require_personnel_visibility_or_403(user, scope)
        as_of, rows = fetch_current_assignments(
            engine,
            scope_unit_id=scope["scope_unit_id"],
            scope_unit_ids=scope["scope_unit_ids"],
        )
        return Response(
            content=build_reconciliation_workbook(rows, as_of=as_of),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": 'attachment; filename="staff-reconciliation.xlsx"',
                "Cache-Control": "no-store",
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise as_http500(exc)


@router.post("/employees", status_code=201)
def create_employee(
    body: EmployeeCreateIn,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        if not _is_privileged(user):
            raise HTTPException(status_code=403, detail="Forbidden.")

        q_org_unit = text(
            """
            SELECT unit_id
            FROM public.org_units
            WHERE unit_id = :org_unit_id
            LIMIT 1
            """
        )
        q_position = text(
            """
            SELECT position_id
            FROM public.positions
            WHERE position_id = :position_id AND record_kind <> 'search_synonym'
            LIMIT 1
            """
        )
        q_department = text(
            """
            SELECT department_id
            FROM public.departments
            WHERE department_id = :department_id
            LIMIT 1
            """
        )

        with engine.begin() as conn:
            org_row = conn.execute(q_org_unit, {"org_unit_id": int(body.org_unit_id)}).first()
            if org_row is None:
                raise HTTPException(status_code=404, detail="Org unit not found.")

            pos_row = conn.execute(q_position, {"position_id": int(body.position_id)}).first()
            if pos_row is None:
                raise HTTPException(status_code=404, detail="Position not found.")

            if body.department_id is not None:
                dept_row = conn.execute(
                    q_department,
                    {"department_id": int(body.department_id)},
                ).first()
                if dept_row is None:
                    raise HTTPException(status_code=404, detail="Department not found.")

        new_employee_id = call_service(
            svc_create_employee,
            full_name=body.full_name,
            org_unit_id=body.org_unit_id,
            position_id=body.position_id,
            date_from=body.date_from,
            employment_rate=body.employment_rate,
            department_id=body.department_id,
            created_by=int(user["user_id"]),
        )

        return call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=new_employee_id,
        )

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to create employee.")
    except Exception as e:
        raise as_http500(e)


@router.post("/employees/bulk-delete")
def bulk_hard_delete_employees_route(
    body: EmployeeBulkDeleteIn,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    raise HTTPException(
        status_code=410,
        detail={"code": "TD_LEGACY_HARD_DELETE_DISABLED", "message": "Legacy personnel hard-delete is disabled."},
    )


@router.patch("/employees/{employee_id}")
def update_employee(
    employee_id: str = Path(..., min_length=1),
    body: EmployeeUpdateIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        if not _is_privileged(user):
            raise HTTPException(status_code=403, detail="Forbidden.")

        if body.model_dump(exclude_unset=True) == {}:
            raise HTTPException(status_code=422, detail="At least one field is required.")

        updates = body.model_dump(exclude_unset=True)

        call_service(
            svc_update_employee,
            employee_id=employee_id,
            full_name=updates.get("full_name"),
            employment_rate=None,
            date_from=None,
            position_id=None,
        )

        return call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to update employee.")
    except Exception as e:
        raise as_http500(e)


@router.patch("/employees/{employee_id}/personnel-number")
def fill_employee_personnel_number(
    employee_id: int = Path(..., ge=1),
    body: EmployeePersonnelNumberIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    if not (_is_privileged(user) or evaluate_personnel_admin_access(user)
            or has_admin_permission(int(user["user_id"]), HR_ENROLLMENT_MANAGER_CODE)):
        raise HTTPException(status_code=403, detail="Forbidden.")

    try:
        scope = compute_scope(int(user["user_id"]), user)
        call_service(svc_get_employee, scope_unit_id=scope["scope_unit_id"],
                     scope_unit_ids=scope["scope_unit_ids"], employee_id=str(employee_id))
        with engine.begin() as conn:
            current = conn.execute(
                text("SELECT employee_id, personnel_number FROM public.employees WHERE employee_id=:employee_id FOR UPDATE"),
                {"employee_id": employee_id},
            ).mappings().one_or_none()
            if current is None:
                raise HTTPException(status_code=404, detail="Сотрудник не найден.")
            old_number = current["personnel_number"]
            if old_number == body.personnel_number:
                raise HTTPException(status_code=409, detail="Укажите другой табельный номер.")
            result = conn.execute(
                text("""
                    UPDATE public.employees
                    SET personnel_number=:number, updated_at=now()
                    WHERE employee_id=:employee_id
                    RETURNING employee_id
                """),
                {"employee_id": employee_id, "number": body.personnel_number},
            ).scalar_one_or_none()
            if result != employee_id:
                raise HTTPException(status_code=409, detail="Карточка изменилась. Обновите страницу.")
            conn.execute(
                text("""
                    INSERT INTO public.audit_log(actor_user_id, entity, entity_id, action, before_data, after_data)
                    VALUES (:actor, 'employees', :employee_id, 'personnel_number_corrected',
                            jsonb_build_object('personnel_number', :old_number),
                            jsonb_build_object('personnel_number', :new_number))
                """),
                {"actor": int(user["user_id"]), "employee_id": employee_id,
                 "old_number": old_number, "new_number": body.personnel_number},
            )
        return call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=str(employee_id),
        )
    except HTTPException:
        raise
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Не удалось сохранить табельный номер.") from exc
    except Exception as exc:
        raise as_http500(exc)


@router.post("/employees/{employee_id}/terminate")
def terminate_employee(
    employee_id: str = Path(..., min_length=1),
    body: Optional[EmployeeTerminateIn] = None,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        if not _is_privileged(user):
            raise HTTPException(status_code=403, detail="Forbidden.")

        date_to = body.date_to if body is not None else None

        call_service(
            svc_terminate_employee,
            employee_id=employee_id,
            date_to=date_to,
            created_by=int(user["user_id"]),
        )

        return call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.patch("/employees/{employee_id}/termination-verification")
def verify_termination_details(
    employee_id: int = Path(..., ge=1),
    body: EmployeeTerminationVerifyIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    if not _is_privileged(user):
        raise HTTPException(status_code=403, detail="Forbidden.")
    try:
        with engine.begin() as conn:
            verify_employee_termination(
                conn,
                employee_id=int(employee_id),
                termination_date=body.termination_date,
                order_number=body.order_number,
                order_date=body.order_date,
                actor_user_id=int(user["user_id"]),
            )
        return svc_get_employee(
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=str(employee_id),
        )
    except TerminationVerificationError as exc:
        status_code = 404 if exc.code in {"EMPLOYEE_NOT_FOUND", "TERMINATION_RECORD_NOT_FOUND"} else 409
        raise HTTPException(status_code=status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get("/hr-event-registry")
def get_hr_event_registry(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        resolve_personnel_events_scope_or_403(user)
        return {"version": HR_EVENT_REGISTRY_VERSION, "items": list_journal_registry_for_ui()}
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.post("/employees/{employee_id}/personnel-events")
def create_personnel_event_route(
    employee_id: str = Path(..., min_length=1),
    body: PersonnelEventCreateIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        if not _is_privileged(user):
            raise HTTPException(status_code=403, detail="Forbidden.")

        payload = body.model_dump(exclude={"event_type"}, exclude_none=False)
        event = call_service(
            create_personnel_event,
            employee_id=employee_id,
            event_type=body.event_type,
            payload=payload,
            created_by=int(user["user_id"]),
        )

        item = call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )

        return {"item": item, "event": event}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to create personnel event.")
    except Exception as e:
        raise as_http500(e)


@router.get("/employees/{employee_id}/first-primary-assignment/eligibility")
def first_primary_assignment_eligibility_route(
    employee_id: int = Path(..., ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    actor_user_id = int(user["user_id"])
    if not (_is_privileged(user) or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)):
        raise HTTPException(status_code=403, detail="HR enrollment management access required.")
    try:
        with engine.connect() as conn:
            return first_primary_assignment_eligibility(conn, employee_id=employee_id)
    except FirstPrimaryAssignmentError as exc:
        raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)}) from None


@router.post("/employees/{employee_id}/first-primary-assignment")
def first_primary_assignment_route(
    employee_id: int = Path(..., ge=1),
    body: FirstPrimaryAssignmentIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    actor_user_id = int(user["user_id"])
    if not (_is_privileged(user) or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)):
        raise HTTPException(status_code=403, detail="HR enrollment management access required.")
    try:
        with engine.begin() as conn:
            return create_first_primary_assignment(
                conn, employee_id=employee_id, expected_person_id=body.expected_person_id,
                org_unit_id=body.org_unit_id, position_id=body.position_id, rate=body.rate,
                start_date=body.start_date, reason=body.reason, actor_user_id=actor_user_id,
            )
    except FirstPrimaryAssignmentError as exc:
        raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": str(exc)}) from None
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="First assignment conflicted with current data.") from exc


@router.post("/employees/{employee_id}/assignment-change")
def change_employee_assignment_route(
    employee_id: int = Path(..., ge=1),
    body: EmployeeAssignmentChangeIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    actor_user_id = int(user["user_id"])
    if not has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE):
        raise HTTPException(
            status_code=403,
            detail=f"Permission required: {HR_ENROLLMENT_MANAGER_CODE}",
        )
    try:
        result = change_employee_assignment(
            employee_id=int(employee_id),
            expected_assignment_id=body.expected_assignment_id,
            org_unit_id=body.org_unit_id,
            position_id=body.position_id,
            start_date=body.start_date,
            actor_user_id=actor_user_id,
            idempotency_key=body.idempotency_key,
            comment=body.comment,
        )
        return {"result": result.to_dict()}
    except ManualAssignmentChangeError as exc:
        conflict_codes = {
            "ACTIVE_ASSIGNMENT_CARDINALITY_INVALID",
            "ACTIVE_ASSIGNMENT_STALE",
            "EMPLOYEE_ASSIGNMENT_LINK_CONFLICT",
            "EMPLOYEE_ASSIGNMENT_PROJECTION_STALE",
            "MANUAL_ASSIGNMENT_IDEMPOTENCY_CONFLICT",
            "ACTIVE_ASSIGNMENT_POSTCONDITION_FAILED",
            "ASSIGNMENT_AUDIT_WRITE_FAILED",
        }
        not_found_codes = {"EMPLOYEE_NOT_FOUND"}
        status_code = 404 if exc.code in not_found_codes else 409 if exc.code in conflict_codes else 422
        raise HTTPException(
            status_code=status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "ASSIGNMENT_CHANGE_INTEGRITY_CONFLICT", "message": "Assignment change conflicted with current state."},
        ) from exc
    except Exception as exc:
        raise as_http500(exc)


@router.patch("/employees/{employee_id}/assignments/{assignment_id}/type")
def update_employee_assignment_type(
    employee_id: int = Path(..., ge=1),
    assignment_id: int = Path(..., ge=1),
    body: EmployeeAssignmentTypeIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    actor_user_id = int(user["user_id"])
    if not (
        _is_privileged(user)
        or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)
    ):
        raise HTTPException(status_code=403, detail="Forbidden.")

    try:
        with engine.begin() as conn:
            set_current_assignment_manual_type(
                conn, employee_id=employee_id, assignment_id=assignment_id,
                manual_type_code=body.manual_type_code,
            )

        item = svc_get_employee(
            employee_id=str(employee_id), scope_unit_id=None, scope_unit_ids=None,
        )
        return {"item": item, "assignment_id": assignment_id}
    except HTTPException:
        raise
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Position type update conflicted with current state.") from exc
    except Exception as exc:
        raise as_http500(exc)


@router.post("/employees/{employee_id}/transfer")
def transfer_employee(
    employee_id: str = Path(..., min_length=1),
    body: EmployeeTransferIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        if not _is_privileged(user):
            raise HTTPException(status_code=403, detail="Forbidden.")

        event = call_service(
            svc_transfer_employee,
            employee_id=employee_id,
            to_org_unit_id=body.to_org_unit_id,
            to_position_id=body.to_position_id,
            to_employment_rate=body.to_employment_rate,
            effective_date=body.effective_date,
            order_ref=body.order_ref,
            comment=body.comment,
            created_by=int(user["user_id"]),
        )

        item = call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )

        return {"item": item, "event": event}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to transfer employee.")
    except Exception as e:
        raise as_http500(e)


@router.post("/employees/{employee_id}/correct-position")
def correct_employee_position(
    employee_id: int = Path(..., ge=1),
    body: EmployeePositionCorrectionIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    actor_user_id = int(user["user_id"])
    role_code = str(user.get("role_code") or "").strip().upper()
    if not (
        _is_privileged(user)
        or role_code in {"ADMIN", "HR_HEAD"}
        or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)
    ):
        raise HTTPException(status_code=403, detail="Forbidden.")
    try:
        with engine.begin() as conn:
            event = correct_current_assignment_position(
                conn,
                employee_id=employee_id,
                expected_assignment_id=body.expected_assignment_id,
                expected_position_id=body.expected_position_id,
                position_id=body.position_id,
                reason=body.reason,
                actor_user_id=actor_user_id,
            )
        item = svc_get_employee(
            employee_id=str(employee_id), scope_unit_id=None, scope_unit_ids=None,
        )
        return {"item": item, "event": event}
    except HTTPException:
        raise
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Position correction conflicted with current state.") from exc
    except Exception as exc:
        raise as_http500(exc)


@router.post("/employees/{employee_id}/correct")
def correct_employee(
    employee_id: str = Path(..., min_length=1),
    body: EmployeeCorrectGeneralIn | EmployeeCorrectAssignmentIn | EmployeeCorrectCombinedIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        actor_user_id = int(user["user_id"])
        if not (
            _is_privileged(user)
                or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)
        ):
            raise HTTPException(status_code=403, detail="Forbidden.")

        if isinstance(body, EmployeeCorrectGeneralIn):
            event = call_service(
                svc_correct_employee,
                employee_id=employee_id,
                domain="general",
                full_name=body.full_name,
                effective_date=body.effective_date,
                reason=body.reason,
                comment=body.comment,
                created_by=int(user["user_id"]),
            )
        elif isinstance(body, EmployeeCorrectAssignmentIn):
            event = call_service(
                svc_correct_employee,
                employee_id=employee_id,
                domain="assignment",
                org_unit_id=body.org_unit_id,
                position_id=body.position_id,
                employment_rate=body.employment_rate,
                date_from=body.date_from,
                date_to=body.date_to,
                status=body.status,
                effective_date=body.effective_date,
                reason=body.reason,
                comment=body.comment,
                created_by=int(user["user_id"]),
            )
        else:
            event = call_service(
                svc_correct_employee,
                employee_id=employee_id,
                domain="combined",
                full_name=body.full_name,
                org_unit_id=body.org_unit_id,
                position_id=body.position_id,
                employment_rate=body.employment_rate,
                date_from=body.date_from,
                date_to=body.date_to,
                status=body.status,
                provided_fields=set(body.model_fields_set),
                effective_date=body.effective_date,
                reason=body.reason,
                comment=body.comment,
                created_by=int(user["user_id"]),
            )

        item = call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )

        return {"item": item, "event": event}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to correct employee.")
    except Exception as e:
        raise as_http500(e)


@router.post("/employees/{employee_id}/correct-status")
def correct_employee_status(
    employee_id: str = Path(..., min_length=1),
    body: EmployeeStatusCorrectionIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Correct operational employment status without creating a personnel order."""
    try:
        actor_user_id = int(user["user_id"])
        role_code = str(user.get("role_code") or "").strip().upper()
        allowed = (
            _is_privileged(user)
            or role_code in {"ADMIN", "HR_HEAD"}
                or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Employee status correction access required.")

        from app.services.directory_service import correct_employee_status as svc_correct_employee_status

        event = call_service(
            svc_correct_employee_status,
            employee_id=employee_id,
            status=body.status,
            reason=body.reason,
            expected_assignment_id=body.expected_assignment_id,
            expected_assignment_rate=body.expected_assignment_rate,
            employment_rate=body.employment_rate,
            appointment_order_number=body.appointment_order_number,
            appointment_order_date=body.appointment_order_date,
            appointment_order_provided=bool({"appointment_order_number", "appointment_order_date"} & body.model_fields_set),
            comment=body.comment,
            created_by=actor_user_id,
        )
        item = call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )
        return {"item": item, "event": event}
    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to correct employee status.")
    except Exception as e:
        raise as_http500(e)


@router.post("/employees/{employee_id}/correct-org-unit")
def correct_employee_org_unit(
    employee_id: str = Path(..., min_length=1),
    body: EmployeeCorrectOrgUnitIn = ...,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        if not _is_privileged(user):
            raise HTTPException(status_code=403, detail="Forbidden.")

        event = call_service(
            svc_correct_employee_org_unit,
            employee_id=employee_id,
            to_org_unit_id=body.to_org_unit_id,
            to_position_id=body.to_position_id,
            effective_date=body.effective_date,
            comment=body.comment,
            created_by=int(user["user_id"]),
        )

        item = call_service(
            svc_get_employee,
            scope_unit_id=None,
            scope_unit_ids=None,
            employee_id=employee_id,
        )

        return {"item": item, "event": event}

    except HTTPException:
        raise
    except IntegrityError:
        raise HTTPException(status_code=409, detail="Unable to correct employee org unit.")
    except Exception as e:
        raise as_http500(e)


@router.get("/employees/{employee_id}/events")
def list_employee_events(
    employee_id: str = Path(..., min_length=1),
    event_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        actor_user_id = int(user["user_id"])
        if not (
            _is_privileged(user)
                or has_admin_permission(actor_user_id, HR_ENROLLMENT_MANAGER_CODE)
        ):
            raise HTTPException(status_code=403, detail="Forbidden.")

        return call_service(
            svc_list_employee_events,
            employee_id=employee_id,
            event_type=event_type,
            limit=limit,
            offset=offset,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)


@router.delete("/employees/{employee_id}")
def hard_delete_employee_route(
    employee_id: str = Path(..., min_length=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    raise HTTPException(
        status_code=410,
        detail={"code": "TD_LEGACY_HARD_DELETE_DISABLED", "message": "Legacy personnel hard-delete is disabled."},
    )


@router.get("/employees/{employee_id}")
def get_employee(
    employee_id: str = Path(..., min_length=1),
    user: Dict[str, Any] = Depends(get_current_user),
    include_assignments: bool = Query(False),
) -> Dict[str, Any]:
    try:
        uid = int(user["user_id"])
        scope = compute_scope(uid, user)
        require_personnel_visibility_or_403(user, scope)

        scope_unit_id: Optional[int] = scope["scope_unit_id"]
        scope_unit_ids: Optional[List[int]] = scope["scope_unit_ids"]

        item = call_service(
            svc_get_employee,
            scope_unit_id=scope_unit_id,
            scope_unit_ids=scope_unit_ids,
            employee_id=employee_id,
            **({"include_assignments": True} if include_assignments else {}),
        )
        with engine.connect() as conn:
            iin = conn.execute(text("""
                SELECT COALESCE(
                    (SELECT p.iin FROM public.persons p WHERE p.person_id=e.person_id),
                    (SELECT ei.identity_value FROM public.employee_identities ei
                     WHERE ei.employee_id=e.employee_id AND ei.identity_type='IIN'
                       AND ei.valid_to IS NULL ORDER BY ei.identity_id DESC LIMIT 1))
                FROM public.employees e WHERE e.employee_id=:employee_id
            """), {"employee_id": int(item["id"])}).scalar_one_or_none()
        if iin and not include_sensitive_identity_fields(user):
            iin = f"********{str(iin)[-4:]}"
        item["iin"] = iin
        return item

    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)
