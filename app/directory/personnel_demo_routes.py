# FILE: app/directory/personnel_demo_routes.py
"""Personnel register routes.

Track B (personnel-events) is production-safe when ``employee_events`` exists.

ADR-034 professional documents demo API was retired in WP-CLEAN-005B (CCR-008).
Production documents use ADR-037 ``/directory/employee-documents*``.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.directory.rbac import (
    resolve_personnel_events_scope_or_403,
)
from app.services.directory_service import list_personnel_events as svc_list_personnel_events
from app.services.cabinet_personnel_summary_service import build_cabinet_personnel_summary
from app.services.personnel_applications_feed_service import list_personnel_applications, cabinet_linked_order, cabinet_applications_access
from app.services.cabinet_month_grid_service import (
    apply_schedule_transfer, apply_timesheet_events, get_month_grid,
    preview_schedule_transfer, preview_timesheet_events, save_manual_cell,
)
from app.services.timesheet_approval_service import (
    decide_review, my_review_tasks, preview_submission, review_card,
    submit_timesheet, timesheet_state,
)
from app.services.timesheet_excel_export_service import XLSX_MIME, export_timesheet_xlsx
from app.services.test_surg1_timesheet_reconciliation_service import (
    confirm_night_hours as confirm_surg1_night_hours,
    delete_night_confirmation as delete_surg1_night_confirmation,
    export_reference_csv as export_surg1_reference_csv,
    get_reference_timesheet as get_surg1_reference_timesheet,
    is_available as surg1_reference_available,
)

from .common import as_http500, call_service

router = APIRouter()


@router.get("/personnel-applications")
def personnel_applications_feed(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    group_id: int | None = None, unit_id: int | None = None,
    position_id: int | None = None, employee_id: int | None = None,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return list_personnel_applications(user, month=month, cabinet=False,
        group_id=group_id, unit_id=unit_id, position_id=position_id, employee_id=employee_id)


@router.get("/cabinet-personnel-applications")
def cabinet_personnel_applications_feed(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    group_id: int | None = None, unit_id: int | None = None,
    position_id: int | None = None, employee_id: int | None = None,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return list_personnel_applications(user, month=month, cabinet=True,
        group_id=group_id, unit_id=unit_id, position_id=position_id, employee_id=employee_id)


@router.get("/cabinet-personnel-applications/availability")
def cabinet_personnel_applications_availability(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    try:
        return cabinet_applications_access(user)
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"available": False, "assigned_unit": None}
        raise


@router.get("/cabinet-personnel-orders/{order_id}")
def cabinet_personnel_order_detail(order_id: int,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return cabinet_linked_order(user, order_id)


class Surg1NightConfirmationIn(BaseModel):
    excel_row: int
    work_day: int = Field(ge=1, le=30)
    start_at: datetime | None = None
    end_at: datetime | None = None
    night_hours: Decimal | None = None
    basis: str = Field(min_length=3, max_length=500)


@router.get("/test-surg1-nov2026-timesheet/availability")
def test_surg1_nov2026_availability(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, bool]:
    return {"available": surg1_reference_available(user)}


@router.get("/test-surg1-nov2026-timesheet")
def test_surg1_nov2026_timesheet(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return get_surg1_reference_timesheet(user)


@router.put("/test-surg1-nov2026-timesheet/night-confirmation")
def put_test_surg1_night_confirmation(body: Surg1NightConfirmationIn,
                                     user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return confirm_surg1_night_hours(user, excel_row=body.excel_row, work_day=body.work_day,
                                     start_at=body.start_at, end_at=body.end_at,
                                     night_hours=body.night_hours, basis=body.basis)


@router.delete("/test-surg1-nov2026-timesheet/night-confirmation/{excel_row}/{work_day}")
def delete_test_surg1_night_confirmation(excel_row: int, work_day: int,
                                        user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return delete_surg1_night_confirmation(user, excel_row=excel_row, work_day=work_day)


@router.get("/test-surg1-nov2026-timesheet/export")
def export_test_surg1_nov2026_timesheet(user: Dict[str, Any] = Depends(get_current_user)) -> Response:
    content = export_surg1_reference_csv(user)
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="surg1-nov2026-reconciliation.csv"'})


@router.get("/cabinet-personnel-summary")
def cabinet_personnel_summary(
    month: str = Query(default_factory=lambda: date.today().strftime("%Y-%m"), pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Applied personnel actions for the caller's own admission cabinet."""
    return build_cabinet_personnel_summary(user, date.fromisoformat(f"{month}-01"))


@router.get("/cabinet-personnel-summary-availability")
def cabinet_personnel_summary_availability(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, bool]:
    try:
        build_cabinet_personnel_summary(user, date.today())
    except HTTPException as exc:
        if exc.status_code == 403:
            return {"available": False}
        raise
    return {"available": True}


class CabinetGridCellIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    employee_id: int = Field(ge=1)
    work_date: date
    shift_code: str | None = None
    hours: Decimal | None = None
    night_hours: Decimal | None = None
    absence_code: str | None = None
    shift_start_at: datetime | None = None
    shift_end_at: datetime | None = None
    expected_revision: int = Field(ge=0)


class CabinetTimesheetPreviewIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    event_ids: list[int] = Field(min_length=1, max_length=50)


class CabinetTimesheetApplyIn(CabinetTimesheetPreviewIn):
    expected_revision: int = Field(ge=0)
    choices: dict[str, str] = Field(default_factory=dict)


class CabinetScheduleTransferIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class CabinetScheduleApplyIn(CabinetScheduleTransferIn):
    selected_keys: list[str] = Field(max_length=1000)
    schedule_revision: int = Field(ge=0)
    previous_schedule_revision: int = Field(ge=0)
    timesheet_revision: int = Field(ge=0)
    choices: dict[str, str] = Field(default_factory=dict)


@router.get("/cabinet-grids/{kind}")
def get_cabinet_grid(kind: str, month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                     user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return get_month_grid(user, kind=kind, month=month)


class TimesheetSendIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    expected_revision: int = Field(ge=0)


class TimesheetDecisionIn(BaseModel):
    decision: str
    reason: str | None = None


@router.get("/cabinet-timesheet/export")
def get_cabinet_timesheet_excel(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    language: str = Query(default="ru", pattern=r"^(ru|kk)$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    content, filename = export_timesheet_xlsx(user, month, language)
    return Response(content=content, media_type=XLSX_MIME, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "private, no-store",
    })


@router.get("/cabinet-timesheet/approval")
def get_timesheet_approval(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                           user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return timesheet_state(user, month)


@router.get("/cabinet-timesheet/approval/preview")
def get_timesheet_approval_preview(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_submission(user, month)


@router.post("/cabinet-timesheet/approval/send")
def post_timesheet_approval_send(body: TimesheetSendIn,
                                 user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return submit_timesheet(user, body.month, body.expected_revision)


@router.get("/timesheet-review-tasks")
def get_my_timesheet_review_tasks(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return {"tasks": my_review_tasks(user)}


@router.get("/timesheet-review-tasks/{task_id}")
def get_timesheet_review_card(task_id: int,
                              user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return review_card(user, task_id)


@router.post("/timesheet-review-tasks/{task_id}/decision")
def post_timesheet_review_decision(task_id: int, body: TimesheetDecisionIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return decide_review(user, task_id, body.decision, body.reason)


@router.put("/cabinet-grids/{kind}/cell")
def put_cabinet_grid_cell(kind: str, body: CabinetGridCellIn,
                          user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return save_manual_cell(user, kind=kind, month=body.month, employee_id=body.employee_id,
                            work_date=body.work_date, shift_code=body.shift_code,
                            hours=body.hours, night_hours=body.night_hours,
                            absence_code=body.absence_code,
                            shift_start_at=body.shift_start_at, shift_end_at=body.shift_end_at,
                            expected_revision=body.expected_revision)


@router.post("/cabinet-timesheet/preview")
def post_cabinet_timesheet_preview(body: CabinetTimesheetPreviewIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_timesheet_events(user, month=body.month, event_ids=body.event_ids)


@router.post("/cabinet-timesheet/apply")
def post_cabinet_timesheet_apply(body: CabinetTimesheetApplyIn,
                                 user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_timesheet_events(user, month=body.month, event_ids=body.event_ids,
                                  expected_revision=body.expected_revision, choices=body.choices)


@router.post("/cabinet-timesheet/schedule-preview")
def post_cabinet_schedule_preview(body: CabinetScheduleTransferIn,
                                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_schedule_transfer(user, month=body.month)


@router.post("/cabinet-timesheet/schedule-apply")
def post_cabinet_schedule_apply(body: CabinetScheduleApplyIn,
                                user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_schedule_transfer(user, month=body.month, selected_keys=body.selected_keys,
                                   schedule_revision=body.schedule_revision,
                                   previous_schedule_revision=body.previous_schedule_revision,
                                   timesheet_revision=body.timesheet_revision, choices=body.choices)


@router.get("/personnel-events")
def list_personnel_events_register(
    event_category: Optional[str] = Query(default=None),

    event_type: Optional[str] = Query(default=None),

    leave_kind: Optional[str] = Query(default=None),

    leave_operation: Optional[str] = Query(default=None),
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    org_group_id: Optional[int] = Query(default=None, ge=1),
    org_unit_id: Optional[int] = Query(default=None, ge=1),
    position_id: Optional[int] = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Track B: organization-wide personnel event register."""
    try:
        scope_unit_ids = resolve_personnel_events_scope_or_403(user)

        return call_service(
            svc_list_personnel_events,
            event_category=event_category,

            event_type=event_type,

            leave_kind=leave_kind,

            leave_operation=leave_operation,
            date_from=date_from,
            date_to=date_to,
            org_group_id=org_group_id,
            org_unit_id=org_unit_id,
            position_id=position_id,
            scope_unit_ids=scope_unit_ids,
            limit=limit,
            offset=offset,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise as_http500(e)
