"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type GridKind = "schedule" | "schedule_extra" | "timesheet" | "timesheet_extra";
export type GridCell = {
  employee_id: number;
  assignment_id?: number | null;
  row_key?: string;
  date: string;
  shift_code: string | null;
  hours: number | null;
  night_hours: number | null;
  absence_code: string | null;
  shift_start_at: string | null;
  shift_end_at: string | null;
  source: "MANUAL" | "HR_EVENT";
  source_event_id: number | null;
};
export type SavedExcludedCell = { grid_id: number; kind: GridKind; employee_id: number; date: string; source: string; reason: string };
export type GridDisplayRow = {
  employee_id: number | null; employee_name: string; assignment_id?: number | null;
  position_name?: string | null; position_name_kk?: string | null;
  position_group?: string; position_group_kk?: string;
  source_row?: number | null; row_number?: number | null; block?: string;
  source_row_key?: string | null;
  row_key?: string; start_date?: string | null; end_date?: string | null;
  employee_order_key?: string;
  show_employee_move?: boolean;
  can_move_employee_up?: boolean; can_move_employee_down?: boolean;
  can_move_line_up?: boolean; can_move_line_down?: boolean;
  replacement_employee_id?: number | null;
  replacement_row_key?: string | null;
  replacement_employee_name?: string | null;
  replacement_position_name?: string | null; replacement_unit_name?: string | null;
  replacement_caption_ru?: string | null;
  replacement_caption_kk?: string | null;
  basis_order_id?: number | null; basis_order_number?: string | null;
  basis_order_date?: string | null; basis_external_number?: string | null;
  basis_external_date?: string | null;
  is_draft?: boolean;
  is_reference?: boolean; repeat_display_only?: boolean;
  is_secondary_timesheet?: boolean;
  days_display?: Array<string | number | null>; rate_raw?: string | null;
  display_number?: number | null; short_name?: string; name_source?: string;
  personnel_number?: string | null; rate_display?: number | string | null;
  totals_display?: Record<string, number | null>;
  basis_index?: string | null; status?: string; note?: string | null;
};
export type MonthGrid = {
  kind: GridKind;
  month: string;
  unit_id: number;
  unit_name: string;
  revision: number;
  calendar_year: number | null;
  available_calendar_year: number | null;
  included_holidays: string[];
  working_weekend_dates: string[];
  calendar_message: string | null;
  days: string[];
  employees: Array<{ employee_id: number; employee_name: string; position_name?: string;
    position_name_kk?: string | null;
    position_group?: string; position_group_kk?: string; assignment_id?: number | null }>;
  display_rows?: GridDisplayRow[];
  cells: GridCell[];
  assignment_cells?: GridCell[];
  suppressed_absence_keys?: string[];
  excluded_saved_cells: SavedExcludedCell[];
  day_approvals?: Array<{ date: string; mode: 0 | 1 | 2; approved: boolean; grid_revision: number | null }>;
  roster_edit_available?: boolean;
  extra_timesheet_available?: boolean;
  exists?: boolean;
};

export function gridErrorMessage(reason: unknown): string {
  if (reason && typeof reason === "object") {
    const error = reason as { details?: { detail?: unknown }; message?: unknown };
    if (typeof error.details?.detail === "string" && error.details.detail.trim())
      return error.details.detail;
    if (typeof error.message === "string" && error.message.trim())
      return error.message;
  }
  return String(reason);
}

export type PreviewChange = {
  key: string;
  employee_id: number;
  date: string;
  before: GridCell | null;
  after: { hours: number; absence_code: string };
  conflict: boolean;
  unchanged: boolean;
};
export type PreviewEvent = {
  event_id: number;
  employee_id: number;
  employee_name: string;
  event_type: string;
  event_label: string;
  effective_date: string;
  period_start: string | null;
  period_end: string | null;
  already_applied: boolean;
  excluded: boolean;
  note: string;
  changes: PreviewChange[];
};
export type TimesheetPreview = {
  month: string;
  unit_id: number;
  unit_name: string;
  revision: number;
  events: PreviewEvent[];
  excluded_saved_cells: SavedExcludedCell[];
};
export type TimesheetApplyResult = {
  revision: number;
  applied_event_ids: number[];
  already_applied_event_ids: number[];
  excluded_event_ids: number[];
  written_cells: number;
  kept_cells: number;
};

export type ScheduleTransferChange = {
  key: string;
  employee_id: number;
  employee_name: string;
  assignment_id?: number;
  row_key?: string;
  position_name?: string;
  rate?: number;
  rate_display?: string | null;
  replacement_employee_name?: string | null;
  date: string;
  before: GridCell | null;
  after: { shift_code: string | null; hours: number | null; night_hours: number | null; absence_code: string | null };
  source_times: string | null;
  conflict: boolean;
  unchanged: boolean;
  source_grid?: "main" | "extra";
  recipient_grid?: "main" | "extra";
  source_group?: string;
  source_conflict?: boolean;
};
export type ScheduleTransferPreview = {
  month: string;
  unit_id: number;
  unit_name: string;
  schedule_revision: number;
  extra_schedule_revision: number;
  previous_schedule_revision: number;
  timesheet_revision: number;
  extra_timesheet_revision: number;
  changes: ScheduleTransferChange[];
  approved_dates: string[];
  approved_dates_by_grid?: { main: string[]; extra: string[] };
  excluded_saved_cells: SavedExcludedCell[];
  roster_conflicts?: Array<{ employee_id: number; employee_name: string; date: string;
    hours: number | null; absence_code: string | null }>;
};
export type ScheduleTransferResult = {
  revision: number;
  extra_timesheet_revision: number;
  written_cells: number;
  written_main: number;
  written_extra: number;
  kept_cells: number;
  unchanged_cells: number;
};

async function request<T>(path: string, method: string, body?: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method,
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as T;
}

export const getMonthGrid = (kind: GridKind, month: string) =>
  request<MonthGrid>(`/directory/cabinet-grids/${kind}?month=${encodeURIComponent(month)}`, "GET");

export const putMonthGridCell = (kind: GridKind, body: {
  month: string; employee_id: number; work_date: string; expected_revision: number;
  shift_code?: string | null; hours?: number | null; absence_code?: string | null;
  night_hours?: number | null; shift_start_at?: string | null; shift_end_at?: string | null;
}) => request<{ revision: number }>(`/directory/cabinet-grids/${kind}/cell`, "PUT", body);

export const putTimesheetAssignmentCell = (body: {
  month: string; assignment_id: number; employee_id: number; work_date: string;
  expected_revision: number; shift_code?: string | null; hours?: number | null;
  night_hours?: number | null; absence_code?: string | null;
}) => request<{ revision: number; approved_reset: boolean }>(
  "/directory/cabinet-timesheet/assignment-cell", "PUT", body);

export const putExtraTimesheetCell = (body: {
  month: string; assignment_id: number; employee_id: number; work_date: string;
  expected_revision: number; shift_code?: string | null; hours?: number | null;
  night_hours?: number | null; absence_code?: string | null;
}) => request<{ revision: number; approved_reset: boolean }>(
  "/directory/cabinet-timesheet-extra/assignment-cell", "PUT", body);

export const putExtraTimesheetLineCell = (body: {
  month: string; row_key: string; work_date: string; expected_revision: number;
  shift_code?: string | null; hours?: number | null; night_hours?: number | null;
  absence_code?: string | null;
}) => request<{ revision: number; approved_reset: boolean }>(
  "/directory/cabinet-timesheet-extra/line-cell", "PUT", body);

export const previewTimesheetEvents = (month: string, eventIds: number[]) =>
  request<TimesheetPreview>("/directory/cabinet-timesheet/preview", "POST", { month, event_ids: eventIds });

export const applyTimesheetEvents = (month: string, eventIds: number[], expectedRevision: number,
  choices: Record<string, "keep" | "replace">) =>
  request<TimesheetApplyResult>("/directory/cabinet-timesheet/apply", "POST", {
    month, event_ids: eventIds, expected_revision: expectedRevision, choices,
  });

export const previewScheduleTransfer = (month: string) =>
  request<ScheduleTransferPreview>("/directory/cabinet-timesheet/schedule-preview", "POST", { month });

export const applyScheduleTransfer = (preview: ScheduleTransferPreview, selectedKeys: string[],
  choices: Record<string, "keep" | "replace">) =>
  request<ScheduleTransferResult>("/directory/cabinet-timesheet/schedule-apply", "POST", {
    month: preview.month, selected_keys: selectedKeys,
    schedule_revision: preview.schedule_revision,
    extra_schedule_revision: preview.extra_schedule_revision,
    previous_schedule_revision: preview.previous_schedule_revision,
    timesheet_revision: preview.timesheet_revision, choices,
    extra_timesheet_revision: preview.extra_timesheet_revision,
  });

export type TimesheetReviewer = { role: "head" | "hr" | "economist"; user_id: number; name: string };
export type TimesheetReview = { task_id: number; reviewer_role: string; reviewer_name: string;
  status: string; opened_at: string | null; decided_at: string | null; reason: string | null };
export type TimesheetVersion = { version_id: number; version_number: number; status: string;
  grid_revision: number; sent_at: string; sender_name: string; reviews: TimesheetReview[] };
export type TimesheetSigners = { head: string | null; executor: string | null;
  economic_planning: string | null; hr: string | null };
export type TimesheetApprovalState = { status: string; versions: TimesheetVersion[];
  signers: TimesheetSigners };
export type TimesheetSendPreview = { month: string; unit_name: string; version_number: number;
  grid_revision: number; calendar_year: number; totals: { days: number; hours: number; night_hours: number };
  route: TimesheetReviewer[] };

export const getTimesheetApproval = (month: string) =>
  request<TimesheetApprovalState>(`/directory/cabinet-timesheet/approval?month=${encodeURIComponent(month)}`, "GET");
export const previewTimesheetSubmission = (month: string) =>
  request<TimesheetSendPreview>(`/directory/cabinet-timesheet/approval/preview?month=${encodeURIComponent(month)}`, "GET");
export const sendTimesheet = (month: string, expectedRevision: number) =>
  request<{ version_id: number; version_number: number; status: string }>(
    "/directory/cabinet-timesheet/approval/send", "POST", { month, expected_revision: expectedRevision });

export async function downloadTimesheetExcel(month: string, language: "ru" | "kk",
                                             kind: "timesheet" | "timesheet_extra" = "timesheet"): Promise<string> {
  const resource = kind === "timesheet_extra" ? "cabinet-timesheet-extra" : "cabinet-timesheet";
  const path = `/directory/${resource}/export?month=${encodeURIComponent(month)}&language=${language}`;
  const response = await fetch(resolveApiUrl(path), {
    headers: buildHeaders({ Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }),
    cache: "no-store",
  });
  if (!response.ok) {
    const error = await readJsonSafe(response);
    throw toApiError(response.status, error, { method: "GET", url: path });
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  let filename = disposition.match(/filename="([^"]+)"/)?.[1] ?? `timesheet-${month}.xlsx`;
  if (encoded) {
    try { filename = decodeURIComponent(encoded.replace(/^"|"$/g, "")); }
    catch { /* Use the ASCII filename if the server header is malformed. */ }
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return filename;
}
