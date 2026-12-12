"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type GridKind = "schedule" | "timesheet";
export type GridCell = {
  employee_id: number;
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
export type MonthGrid = {
  kind: GridKind;
  month: string;
  unit_id: number;
  unit_name: string;
  revision: number;
  calendar_year: number | null;
  available_calendar_year: number | null;
  included_holidays: string[];
  calendar_message: string | null;
  days: string[];
  employees: Array<{ employee_id: number; employee_name: string }>;
  cells: GridCell[];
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
  note: string;
  changes: PreviewChange[];
};
export type TimesheetPreview = {
  month: string;
  unit_id: number;
  unit_name: string;
  revision: number;
  events: PreviewEvent[];
};
export type TimesheetApplyResult = {
  revision: number;
  applied_event_ids: number[];
  already_applied_event_ids: number[];
  written_cells: number;
  kept_cells: number;
};

export type ScheduleTransferChange = {
  key: string;
  employee_id: number;
  employee_name: string;
  date: string;
  before: GridCell | null;
  after: { shift_code: string | null; hours: number | null; night_hours: number | null; absence_code: string | null };
  source_times: string | null;
  conflict: boolean;
  unchanged: boolean;
};
export type ScheduleTransferPreview = {
  month: string;
  unit_id: number;
  unit_name: string;
  schedule_revision: number;
  previous_schedule_revision: number;
  timesheet_revision: number;
  changes: ScheduleTransferChange[];
};
export type ScheduleTransferResult = {
  revision: number;
  written_cells: number;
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
    previous_schedule_revision: preview.previous_schedule_revision,
    timesheet_revision: preview.timesheet_revision, choices,
  });

export type TimesheetReviewer = { role: "head" | "hr" | "economist"; user_id: number; name: string };
export type TimesheetReview = { task_id: number; reviewer_role: string; reviewer_name: string;
  status: string; opened_at: string | null; decided_at: string | null; reason: string | null };
export type TimesheetVersion = { version_id: number; version_number: number; status: string;
  grid_revision: number; sent_at: string; sender_name: string; reviews: TimesheetReview[] };
export type TimesheetApprovalState = { status: string; versions: TimesheetVersion[] };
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

export async function downloadTimesheetExcel(month: string, language: "ru" | "kk"): Promise<string> {
  const path = `/directory/cabinet-timesheet/export?month=${encodeURIComponent(month)}&language=${language}`;
  const response = await fetch(resolveApiUrl(path), {
    headers: buildHeaders({ Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }),
    cache: "no-store",
  });
  if (!response.ok) {
    const error = await readJsonSafe(response);
    throw toApiError(response.status, error, { method: "GET", url: path });
  }
  const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1]
    ?? `timesheet-${month}.xlsx`;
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
