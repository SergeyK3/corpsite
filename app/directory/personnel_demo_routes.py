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
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.auth import get_current_user
from app.directory.rbac import (
    resolve_personnel_events_scope_or_403,
)
from app.services.directory_service import list_personnel_events as svc_list_personnel_events
from app.services.cabinet_personnel_summary_service import build_cabinet_personnel_summary
from app.services.cabinet_month_grid_service import (
    apply_schedule_transfer, apply_timesheet_events, get_month_grid, get_timesheet_approval,
    preview_schedule_transfer, preview_timesheet_events, save_manual_cell,
)
from app.services.cabinet_document_month_service import get_document_month, set_document_month
from app.services.cabinet_day_mode_service import set_day_mode, preview_day_copy, apply_day_copy
from app.services.cabinet_timesheet_assignment_cell_service import save_secondary_timesheet_cell
from app.services.cabinet_timesheet_export_service import export_timesheet_xlsx_with_filename
from app.services.cabinet_timesheet_approval_test_service import (
    preview_timesheet_submission, send_timesheet, approve_timesheet_as_head,
)
from app.services.test_surg1_timesheet_reconciliation_service import (
    confirm_night_hours as confirm_surg1_night_hours,
    delete_night_confirmation as delete_surg1_night_confirmation,
    export_reference_csv as export_surg1_reference_csv,
    get_reference_timesheet as get_surg1_reference_timesheet,
    is_available as surg1_reference_available,
)
from app.services.test_surg1_aug2026_schedule_service import (
    get_schedule as get_test_surg1_aug2026_schedule,
    export_schedule_xlsx as export_test_surg1_aug2026_schedule_xlsx,
)
from app.services.test_surg1_aug2026_source_import_service import (
    preview_source_absences, apply_source_absences,
)
from app.services.cabinet_schedule_view_service import (
    get_schedule_view, export_schedule_view_xlsx,
)
from app.services.cabinet_schedule_roster_service import (
    preview_roster, refresh_roster, preview_add_roster_row, add_roster_row,
    preview_remove_row, remove_roster_row,
)
from app.services.cabinet_schedule_draft_service import (
    preview_draft, apply_draft, get_day_approvals, set_day_approval, approve_all_days,
    save_assignment_cell,
)
from app.services.cabinet_extra_schedule_service import (
    get_extra_schedule_view, create_extra_schedule, search_extra_candidates,
    add_extra_row, remove_extra_row, refresh_extra_rows,
)

from .common import as_http500, call_service

router = APIRouter()


class CabinetDocumentMonthIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


@router.get("/cabinet-document-month")
def cabinet_document_month(response: Response,
                           user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return get_document_month(user)


@router.put("/cabinet-document-month")
def cabinet_document_month_update(body: CabinetDocumentMonthIn, response: Response,
                                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return set_document_month(user, body.month)


@router.get("/cabinet-schedule-view")
def cabinet_schedule_view(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    unit_id: int | None = Query(default=None, ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_schedule_view(user, month, requested_unit=unit_id)


@router.get("/cabinet-schedule-view/export.xlsx")
def cabinet_schedule_view_export(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    language: str = Query(default="ru", pattern="^(ru|kk)$"),
    unit_id: int | None = Query(default=None, ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    return Response(content=export_schedule_view_xlsx(user, month, language, requested_unit=unit_id),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="cabinet-schedule.xlsx"'})


@router.get("/test-surg1-aug2026-schedule")
def test_surg1_aug2026_schedule(
    month: str = Query(default="2026-08", pattern=r"^2026-(08|09)$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_test_surg1_aug2026_schedule(user, month)


@router.get("/test-surg1-aug2026-schedule/source-preview")
def test_surg1_aug2026_source_preview(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_source_absences(user)


class Surg1SourceApplyIn(BaseModel):
    expected_revision: int = Field(ge=0)


@router.post("/test-surg1-aug2026-schedule/source-apply")
def test_surg1_aug2026_source_apply(body: Surg1SourceApplyIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_source_absences(user, body.expected_revision)


@router.get("/test-surg1-aug2026-schedule/availability")
def test_surg1_aug2026_schedule_availability(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, bool]:
    from app.services.test_surg1_timesheet_reconciliation_service import is_available
    return {"available": is_available(user)}


@router.get("/test-surg1-aug2026-schedule/export.xlsx")
def test_surg1_aug2026_schedule_export(
    language: str = Query(default="ru", pattern="^(ru|kk)$"),
    month: str = Query(default="2026-08", pattern=r"^2026-(08|09)$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    content = export_test_surg1_aug2026_schedule_xlsx(user, language, month)
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="surg1-aug2026-schedule-TEST.xlsx"'})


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
    unit_id: int | None = Field(default=None, ge=1)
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
    unit_id: int | None = Field(default=None, ge=1)
    event_ids: list[int] = Field(min_length=1, max_length=50)


class CabinetTimesheetApplyIn(CabinetTimesheetPreviewIn):
    expected_revision: int = Field(ge=0)
    choices: dict[str, str] = Field(default_factory=dict)


class CabinetScheduleTransferIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    unit_id: int | None = Field(default=None, ge=1)


class CabinetScheduleApplyIn(CabinetScheduleTransferIn):
    selected_keys: list[str] = Field(max_length=1000)
    schedule_revision: int = Field(ge=0)
    extra_schedule_revision: int = Field(default=0, ge=0)
    previous_schedule_revision: int = Field(ge=0)
    timesheet_revision: int = Field(ge=0)
    extra_timesheet_revision: int = Field(default=0, ge=0)
    choices: dict[str, str] = Field(default_factory=dict)


class CabinetScheduleDraftIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    unit_id: int | None = None


class CabinetScheduleDraftApplyIn(CabinetScheduleDraftIn):
    expected_revision: int = Field(ge=0)
    previous_revision: int = Field(ge=0)


class CabinetScheduleDayApprovalIn(CabinetScheduleDraftIn):
    work_date: date
    approved: bool
    expected_revision: int = Field(ge=0)


class CabinetDayModeIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    work_date: date
    mode: int = Field(ge=0, le=1)
    expected_revision: int = Field(ge=0)


class CabinetDayCopyIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    work_date: date


class CabinetDayCopyApplyIn(CabinetDayCopyIn):
    source_date: date
    target_revision: int = Field(ge=0)
    source_revision: int = Field(ge=0)


class CabinetScheduleApproveAllIn(CabinetScheduleDraftIn):
    expected_revision: int = Field(ge=0)
    expected_pending_count: int = Field(ge=0, le=31)
    approved: bool = True


class CabinetScheduleAssignmentCellIn(CabinetScheduleDraftIn):
    assignment_id: int = Field(ge=1)
    work_date: date
    expected_revision: int = Field(ge=0)
    shift_code: str | None = None
    hours: Decimal | None = None
    night_hours: Decimal | None = None
    absence_code: str | None = None
    shift_start_at: datetime | None = None
    shift_end_at: datetime | None = None


class CabinetTimesheetAssignmentCellIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    assignment_id: int = Field(ge=1)
    employee_id: int = Field(ge=1)
    work_date: date
    expected_revision: int = Field(ge=0)
    shift_code: str | None = None
    hours: Decimal | None = None
    night_hours: Decimal | None = None
    absence_code: str | None = None


class CabinetScheduleRosterMutationIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    expected_revision: int = Field(ge=0)


class CabinetScheduleRosterAddIn(CabinetScheduleRosterMutationIn):
    employee_id: int | None = Field(default=None, ge=1)
    assignment_id: int | None = Field(default=None, ge=1)
    position_id: int | None = Field(default=None, ge=1)
    rate: Decimal | None = Field(default=None, gt=0, le=2)
    start_date: date | None = None
    draft_name: str | None = Field(default=None, max_length=200)


class CabinetScheduleRosterRemoveIn(CabinetScheduleRosterMutationIn):
    row_key: str = Field(min_length=3, max_length=80)


class CabinetExtraAddIn(CabinetScheduleRosterMutationIn):
    assignment_id: int = Field(ge=1)


@router.get("/cabinet-schedule-extra")
def cabinet_schedule_extra_view(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return get_extra_schedule_view(user, month)


@router.get("/cabinet-schedule-extra/export.xlsx")
def cabinet_schedule_extra_export(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    language: str = Query(default="ru", pattern="^(ru|kk)$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Response:
    return Response(content=export_schedule_view_xlsx(user, month, language, kind="schedule_extra"),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="cabinet-schedule-extra.xlsx"'})


@router.post("/cabinet-schedule-extra/create")
def cabinet_schedule_extra_create(body: CabinetScheduleDraftIn,
                                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return create_extra_schedule(user, body.month)


@router.get("/cabinet-schedule-extra/candidates")
def cabinet_schedule_extra_candidates(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    query: str = Query(default="", max_length=100),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return search_extra_candidates(user, month, query)


@router.post("/cabinet-schedule-extra/rows")
def cabinet_schedule_extra_add(body: CabinetExtraAddIn,
                               user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return add_extra_row(user, body.month, body.assignment_id, body.expected_revision)


@router.post("/cabinet-schedule-extra/rows/remove")
def cabinet_schedule_extra_remove(body: CabinetScheduleRosterRemoveIn,
                                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return remove_extra_row(user, body.month, body.row_key, body.expected_revision)


@router.post("/cabinet-schedule-extra/rows/refresh")
def cabinet_schedule_extra_refresh(body: CabinetScheduleRosterMutationIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return refresh_extra_rows(user, body.month, body.expected_revision)


@router.post("/cabinet-schedule-extra/draft-preview")
def cabinet_schedule_extra_draft_preview(body: CabinetScheduleDraftIn,
                                         user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_draft(user, body.month, kind="schedule_extra")


@router.post("/cabinet-schedule-extra/draft-apply")
def cabinet_schedule_extra_draft_apply(body: CabinetScheduleDraftApplyIn,
                                       user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_draft(user, body.month, body.expected_revision, body.previous_revision,
                       kind="schedule_extra")


@router.post("/cabinet-schedule-extra/approve-all-days")
def cabinet_schedule_extra_approve_all(body: CabinetScheduleApproveAllIn,
                                       user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return approve_all_days(user, body.month, body.expected_revision,
                            body.expected_pending_count, approved=body.approved,
                            kind="schedule_extra")


@router.put("/cabinet-schedule-extra/assignment-cell")
def cabinet_schedule_extra_save_cell(body: CabinetScheduleAssignmentCellIn,
                                     user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return save_assignment_cell(user, body.month, body.assignment_id, body.work_date,
                                body.expected_revision, hours=body.hours,
                                night_hours=body.night_hours, shift_code=body.shift_code,
                                absence_code=body.absence_code, shift_start_at=body.shift_start_at,
                                shift_end_at=body.shift_end_at, kind="schedule_extra")


@router.get("/cabinet-schedule/roster-preview")
def cabinet_schedule_roster_preview(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return preview_roster(user, month)


@router.post("/cabinet-schedule/roster-refresh")
def cabinet_schedule_roster_refresh(body: CabinetScheduleRosterMutationIn,
                                    user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return refresh_roster(user, body.month, body.expected_revision)


@router.post("/cabinet-schedule/roster-add")
def cabinet_schedule_roster_add(body: CabinetScheduleRosterAddIn,
                                user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return add_roster_row(user, body.month, body.expected_revision, body.employee_id,
                          body.assignment_id, body.position_id, body.rate, body.start_date,
                          body.draft_name)


@router.post("/cabinet-schedule/roster-add-preview")
def cabinet_schedule_roster_add_preview(body: CabinetScheduleRosterAddIn,
                                        user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_add_roster_row(user, body.month, body.employee_id,
                                  body.assignment_id, body.position_id, body.rate,
                                  body.start_date, body.draft_name)


@router.get("/cabinet-schedule/roster-remove-preview")
def cabinet_schedule_roster_remove_preview(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    row_key: str = Query(min_length=3, max_length=80),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return preview_remove_row(user, month, row_key)


@router.post("/cabinet-schedule/roster-remove")
def cabinet_schedule_roster_remove(body: CabinetScheduleRosterRemoveIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return remove_roster_row(user, body.month, body.row_key, body.expected_revision)


@router.post("/cabinet-schedule/draft-preview")
def cabinet_schedule_draft_preview(body: CabinetScheduleDraftIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_draft(user, body.month, body.unit_id)


@router.post("/cabinet-schedule/draft-apply")
def cabinet_schedule_draft_apply(body: CabinetScheduleDraftApplyIn,
                                 user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_draft(user, body.month, body.expected_revision, body.previous_revision, body.unit_id)


@router.get("/cabinet-schedule/day-approvals")
def cabinet_schedule_day_approvals(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                                   unit_id: int | None = None,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return get_day_approvals(user, month, unit_id)


@router.put("/cabinet-schedule/day-approval")
def cabinet_schedule_set_day_approval(body: CabinetScheduleDayApprovalIn,
                                      user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return set_day_approval(user, body.month, body.work_date, body.approved,
                            body.expected_revision, body.unit_id)


@router.post("/cabinet-schedule/approve-all-days")
def cabinet_schedule_approve_all_days(body: CabinetScheduleApproveAllIn,
                                      user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return approve_all_days(user, body.month, body.expected_revision,
                            body.expected_pending_count, body.unit_id, body.approved)


@router.put("/cabinet-schedule/assignment-cell")
def cabinet_schedule_save_assignment_cell(body: CabinetScheduleAssignmentCellIn,
                                          user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return save_assignment_cell(user, body.month, body.assignment_id, body.work_date,
                                body.expected_revision, hours=body.hours, night_hours=body.night_hours,
                                shift_code=body.shift_code, absence_code=body.absence_code,
                                shift_start_at=body.shift_start_at, shift_end_at=body.shift_end_at,
                                requested_unit=body.unit_id)


@router.put("/cabinet-timesheet/assignment-cell")
def cabinet_timesheet_save_assignment_cell(body: CabinetTimesheetAssignmentCellIn,
                                           user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return save_secondary_timesheet_cell(user, month=body.month,
                                         assignment_id=body.assignment_id,
                                         employee_id=body.employee_id,
                                         work_date=body.work_date,
                                         expected_revision=body.expected_revision,
                                         shift_code=body.shift_code, hours=body.hours,
                                         night_hours=body.night_hours,
                                         absence_code=body.absence_code)


@router.put("/cabinet-timesheet-extra/assignment-cell")
def cabinet_timesheet_extra_save_assignment_cell(body: CabinetTimesheetAssignmentCellIn,
                                                 user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return save_secondary_timesheet_cell(user, month=body.month,
                                         assignment_id=body.assignment_id,
                                         employee_id=body.employee_id,
                                         work_date=body.work_date,
                                         expected_revision=body.expected_revision,
                                         shift_code=body.shift_code, hours=body.hours,
                                         night_hours=body.night_hours,
                                         absence_code=body.absence_code,
                                         kind="timesheet_extra")


@router.put("/cabinet-grids/{kind}/day-mode")
def put_cabinet_day_mode(kind: str, body: CabinetDayModeIn,
                         user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return set_day_mode(user, kind, body.month, body.work_date, body.mode, body.expected_revision)


@router.post("/cabinet-grids/{kind}/day-copy-preview")
def post_cabinet_day_copy_preview(kind: str, body: CabinetDayCopyIn,
                                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_day_copy(user, kind, body.month, body.work_date)


@router.post("/cabinet-grids/{kind}/day-copy-apply")
def post_cabinet_day_copy_apply(kind: str, body: CabinetDayCopyApplyIn,
                                user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_day_copy(user, kind, body.month, body.work_date, body.source_date,
                          body.target_revision, body.source_revision)


@router.get("/cabinet-grids/{kind}")
def get_cabinet_grid(kind: str, month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                     unit_id: int | None = Query(default=None, ge=1),
                     user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return get_month_grid(user, kind=kind, month=month, requested_unit=unit_id)


@router.get("/cabinet-timesheet/approval")
def cabinet_timesheet_approval(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                               unit_id: int | None = Query(default=None, ge=1),
                               user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return get_timesheet_approval(user, month=month, requested_unit=unit_id)


class CabinetTimesheetSendIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    expected_revision: int = Field(ge=0)
    unit_id: int | None = Field(default=None, ge=1)


class CabinetTimesheetHeadApproveIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    version_id: int = Field(ge=1)
    unit_id: int | None = Field(default=None, ge=1)


@router.get("/cabinet-timesheet/approval/preview")
def cabinet_timesheet_approval_preview(
    month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    unit_id: int | None = Query(default=None, ge=1),
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return preview_timesheet_submission(user, month, unit_id)


@router.post("/cabinet-timesheet/approval/send")
def cabinet_timesheet_approval_send(
    body: CabinetTimesheetSendIn,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return send_timesheet(user, body.month, body.expected_revision, body.unit_id)


@router.post("/cabinet-timesheet/approval/head-approve")
def cabinet_timesheet_approval_head_approve(
    body: CabinetTimesheetHeadApproveIn,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    return approve_timesheet_as_head(user, body.month, body.version_id, body.unit_id)


@router.get("/cabinet-timesheet/export")
def cabinet_timesheet_export(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                             language: str = Query(default="ru", pattern="^(ru|kk)$"),
                             unit_id: int | None = Query(default=None, ge=1),
                             user: Dict[str, Any] = Depends(get_current_user)) -> Response:
    content, filename = export_timesheet_xlsx_with_filename(user, month, language, requested_unit=unit_id)
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":
                             f'attachment; filename="timesheet-{month}.xlsx"; filename*=UTF-8\'\'{quote(filename)}'})


@router.get("/cabinet-timesheet-extra/export")
def cabinet_timesheet_extra_export(month: str = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
                                   language: str = Query(default="ru", pattern="^(ru|kk)$"),
                                   unit_id: int | None = Query(default=None, ge=1),
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Response:
    content, filename = export_timesheet_xlsx_with_filename(
        user, month, language, requested_unit=unit_id, kind="timesheet_extra")
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":
                             f'attachment; filename="timesheet-extra-{month}.xlsx"; filename*=UTF-8\'\'{quote(filename)}'})


@router.put("/cabinet-grids/{kind}/cell")
def put_cabinet_grid_cell(kind: str, body: CabinetGridCellIn,
                          user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return save_manual_cell(user, kind=kind, month=body.month, employee_id=body.employee_id,
                            work_date=body.work_date, shift_code=body.shift_code,
                            hours=body.hours, night_hours=body.night_hours,
                            absence_code=body.absence_code,
                            shift_start_at=body.shift_start_at, shift_end_at=body.shift_end_at,
                            expected_revision=body.expected_revision, requested_unit=body.unit_id)


@router.post("/cabinet-timesheet/preview")
def post_cabinet_timesheet_preview(body: CabinetTimesheetPreviewIn,
                                   user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_timesheet_events(user, month=body.month, event_ids=body.event_ids,
                                    requested_unit=body.unit_id)


@router.post("/cabinet-timesheet/apply")
def post_cabinet_timesheet_apply(body: CabinetTimesheetApplyIn,
                                 user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_timesheet_events(user, month=body.month, event_ids=body.event_ids,
                                   expected_revision=body.expected_revision, choices=body.choices,
                                   requested_unit=body.unit_id)


@router.post("/cabinet-timesheet/schedule-preview")
def post_cabinet_schedule_preview(body: CabinetScheduleTransferIn,
                                  user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return preview_schedule_transfer(user, month=body.month, requested_unit=body.unit_id)


@router.post("/cabinet-timesheet/schedule-apply")
def post_cabinet_schedule_apply(body: CabinetScheduleApplyIn,
                                user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return apply_schedule_transfer(user, month=body.month, selected_keys=body.selected_keys,
                                   schedule_revision=body.schedule_revision,
                                   extra_schedule_revision=body.extra_schedule_revision,
                                   previous_schedule_revision=body.previous_schedule_revision,
                                   timesheet_revision=body.timesheet_revision,
                                   extra_timesheet_revision=body.extra_timesheet_revision,
                                    choices=body.choices, requested_unit=body.unit_id)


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
