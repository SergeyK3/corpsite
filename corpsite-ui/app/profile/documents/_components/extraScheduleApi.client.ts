"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import { downloadExcelBlob } from "@/lib/tableExport";
import type { MonthGrid } from "./cabinetGridApi.client";
import type { DraftPreview } from "./scheduleDraftApi.client";
import type { ScheduleLanguage } from "./scheduleLayout";

export type ExtraCandidate = {
  assignment_id: number; employee_id: number; employee_name: string;
  org_unit_id: number; unit_name: string; position_id: number; position_name: string;
  rate: number | null; start_date: string; end_date: string | null; already_added: boolean;
};
export type ExtraCandidates = { month: string; unit_id: number; unit_name: string;
  own: ExtraCandidate[]; other: ExtraCandidate[] };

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
  downloadExcelBlob(await response.blob(), `Дополнительный_график_${month}_Corpsite_${language}.xlsx`);
}
export const createExtraSchedule = (month: string) =>
  request<{ grid_id: number; revision: number }>(`${base}/create`, "POST", { month });
export const searchExtraCandidates = (month: string, query: string) =>
  request<ExtraCandidates>(`${base}/candidates?month=${encodeURIComponent(month)}&query=${encodeURIComponent(query)}`);
export const addExtraRow = (month: string, assignmentId: number, revision: number) =>
  request<{ revision: number; row_key: string; changed: boolean }>(`${base}/rows`, "POST",
    { month, assignment_id: assignmentId, expected_revision: revision });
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
