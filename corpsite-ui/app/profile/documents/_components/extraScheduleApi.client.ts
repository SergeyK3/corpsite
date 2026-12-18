"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import { downloadExcelBlob } from "@/lib/tableExport";
import { cabinetExcelFilename } from "./cabinetExcelFilename";
import type { MonthGrid } from "./cabinetGridApi.client";
import type { DraftPreview } from "./scheduleDraftApi.client";
import type { ScheduleLanguage } from "./scheduleLayout";

export type ExtraCandidate = {
  assignment_id: number; employee_id: number; employee_name: string;
  org_unit_id: number; unit_name: string; position_id: number; position_name: string;
  rate: number | null; employment_type: string | null; is_primary: boolean;
  start_date: string; end_date: string | null; already_added: boolean;
};
export type ExtraManualCandidate = {
  source_row_key: string; source_row: number | null; employee_name: string;
  position_name: string; rate_display: string; unit_name: string; already_added?: boolean;
};
export type ExtraManualEmployee = {
  employee_id: number; employee_name: string; unit_name: string;
  position_name: string; source_rows: ExtraManualCandidate[];
};
export type ExtraCandidates = { month: string; unit_id: number; unit_name: string;
  own: ExtraCandidate[]; other: ExtraCandidate[]; matches: ExtraCandidate[];
  manual_matches: ExtraManualCandidate[]; manual_employees: ExtraManualEmployee[];
  source_revision: number | null };
export type ExtraPosition = { position_id: number; name: string; name_kk: string | null };

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method, cache: "no-store",
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, data, { method, url: path });
  return data as T;
}

const base = "/directory/cabinet-schedule-extra";
export const getExtraSchedule = (month: string) =>
  request<MonthGrid>(`${base}?month=${encodeURIComponent(month)}`);
export async function downloadExtraScheduleExcel(month: string, language: ScheduleLanguage): Promise<void> {
  const path = `${base}/export.xlsx?month=${encodeURIComponent(month)}&language=${language}`;
  const response = await fetch(resolveApiUrl(path), {
    cache: "no-store", headers: buildHeaders({ Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }),
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method: "GET", url: path });
  downloadExcelBlob(await response.blob(), cabinetExcelFilename(response, `schedule-extra-${month}-${language}.xlsx`));
}
export const createExtraSchedule = (month: string) =>
  request<{ grid_id: number; revision: number }>(`${base}/create`, "POST", { month });
export const searchExtraCandidates = (month: string, query: string) =>
  request<ExtraCandidates>(`${base}/candidates?month=${encodeURIComponent(month)}&query=${encodeURIComponent(query)}`);
export const searchExtraPositions = (month: string, query: string) =>
  request<{ unit_id: number; items: ExtraPosition[] }>(
    `${base}/positions?month=${encodeURIComponent(month)}&query=${encodeURIComponent(query)}`);
export const addExtraRow = (month: string, assignmentId: number, revision: number) =>
  request<{ revision: number; row_key: string; changed: boolean }>(`${base}/rows`, "POST",
    { month, assignment_id: assignmentId, expected_revision: revision });
export type ExtraLineDraft = { assignment_id: number; position_name: string;
  rate_display: string; replacement_employee_id: number | null;
  replacement_row_key?: string | null };
export const addExtraLines = (month: string, employeeId: number, lines: ExtraLineDraft[], revision: number,
                             requestId: string) =>
  request<{ revision: number; row_keys: string[]; replayed?: boolean }>(`${base}/lines`, "POST",
    { month, employee_id: employeeId, lines, expected_revision: revision, request_id: requestId });
export const addExtraTimesheetLines = (month: string, employeeId: number, lines: ExtraLineDraft[], revision: number,
                                      requestId: string) =>
  request<{ revision: number; row_keys: string[]; replayed?: boolean }>("/directory/cabinet-timesheet-extra/lines", "POST",
    { month, employee_id: employeeId, lines, expected_revision: revision, request_id: requestId });
export const updateExtraLine = (month: string, rowKey: string, line: ExtraLineDraft, revision: number) =>
  request<{ revision: number; row_key: string }>(`${base}/line`, "PUT",
    { month, row_key: rowKey, line, expected_revision: revision });
export const addManualExtraLine = (body: { month: string; source_row_key: string;
  source_revision: number; position_name: string; rate_display: string;
  replacement_employee_id: number | null; replacement_row_key: string | null;
  expected_revision: number; request_id: string }) =>
  request<{ revision: number; row_key: string; replayed?: boolean }>(`${base}/manual-line`, "POST", body);
export const updateManualExtraLine = (body: { month: string; row_key: string;
  position_name: string; rate_display: string; replacement_employee_id: number | null;
  replacement_row_key: string | null; expected_revision: number }) =>
  request<{ revision: number; row_key: string }>(`${base}/manual-line`, "PUT", body);
export const reorderExtraRows = (month: string, employeeId: number, rowKeys: string[], revision: number) =>
  request<{ revision: number; row_keys: string[]; changed: boolean }>(`${base}/order`, "PUT",
    { month, employee_id: employeeId, row_keys: rowKeys, expected_revision: revision });
export const removeExtraRow = (month: string, rowKey: string, revision: number) =>
  request<{ revision: number; removed: boolean }>(`${base}/rows/remove`, "POST",
    { month, row_key: rowKey, expected_revision: revision });
export const refreshExtraRows = (month: string, revision: number) =>
  request<{ revision: number; changed_rows: number; stale: Array<{ row_key: string; employee_name: string }> }>(
    `${base}/rows/refresh`, "POST", { month, expected_revision: revision });
export const previewExtraDraft = (month: string) =>
  request<DraftPreview>(`${base}/draft-preview`, "POST", { month });
export const applyExtraDraft = (preview: DraftPreview) =>
  request<{ revision: number; written_cells: number }>(`${base}/draft-apply`, "POST", {
    month: preview.month, expected_revision: preview.revision,
    previous_revision: preview.previous_revision,
  });
export const approveAllExtraDays = (month: string, revision: number, pending: number, approved: boolean) =>
  request<{ revision: number; changed_days: number }>(`${base}/approve-all-days`, "POST", {
    month, expected_revision: revision, expected_pending_count: pending, approved,
  });
export const putExtraCell = (body: {
  month: string; assignment_id: number; work_date: string; expected_revision: number;
  shift_code: string | null; hours: number | null; night_hours: number | null;
  absence_code: string | null; shift_start_at: string | null; shift_end_at: string | null;
}) => request<{ revision: number; approved_reset: boolean }>(`${base}/assignment-cell`, "PUT", body);
export const putExtraLineCell = (body: {
  month: string; row_key: string; work_date: string; expected_revision: number;
  shift_code: string | null; hours: number | null; night_hours: number | null;
  absence_code: string | null; shift_start_at: string | null; shift_end_at: string | null;
}) => request<{ revision: number; approved_reset: boolean }>(`${base}/line-cell`, "PUT", body);
