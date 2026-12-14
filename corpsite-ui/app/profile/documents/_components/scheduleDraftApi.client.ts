"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type DraftChange = {
  key: string; assignment_id: number; employee_id: number; employee_name: string;
  position_name: string; date: string; hours: number | null; absence_code?: string | null;
  source_date: string; period_end?: string; source_event_id?: number;
};
export type DraftMark = { hours: number | null; absence_code: string | null; shift_code: string | null };
export type DraftFirstDay = { date: string; status: "saved" | "proposed" | "manual";
  hours: number | null; absence_code: string | null; shift_code: string | null };
export type DraftSourceRow = { assignment_id: number; employee_id: number; employee_name: string;
  position_name: string; source_date: string; source: DraftMark | null; first_days: DraftFirstDay[] };
export type DraftSkip = { assignment_id: number; employee_id: number; employee_name: string;
  source_date: string; source: DraftMark | null;
  reason_code: "ambiguous" | "empty" | "absence_or_empty" | "invalid_hours"; reason: string };
export type DraftPreview = {
  month: string; unit_id: number; unit_name: string; revision: number; previous_revision: number;
  working_days: string[]; changes: DraftChange[]; skipped: DraftSkip[]; source_rows: DraftSourceRow[];
};

async function request<T>(path: string, method: string, body?: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method, cache: "no-store",
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as T;
}

export const previewScheduleDraft = (month: string, unitId?: number) =>
  request<DraftPreview>("/directory/cabinet-schedule/draft-preview", "POST", { month, unit_id: unitId });

export const applyScheduleDraft = (preview: DraftPreview, unitId?: number) =>
  request<{ revision: number; written_cells: number }>("/directory/cabinet-schedule/draft-apply", "POST", {
    month: preview.month, unit_id: unitId, expected_revision: preview.revision,
    previous_revision: preview.previous_revision,
  });

export const setScheduleDayApproval = (month: string, workDate: string, approved: boolean,
  expectedRevision: number, unitId?: number) =>
  request<{ revision: number; approved: boolean }>("/directory/cabinet-schedule/day-approval", "PUT", {
    month, unit_id: unitId, work_date: workDate, approved, expected_revision: expectedRevision,
  });

export const approveAllScheduleDays = (month: string, expectedRevision: number,
  expectedPendingCount: number, unitId?: number, approved = true) =>
  request<{ month: string; unit_id: number; unit_name: string; revision: number; changed_days: number }>(
    "/directory/cabinet-schedule/approve-all-days", "POST", {
      month, unit_id: unitId, expected_revision: expectedRevision,
      expected_pending_count: expectedPendingCount, approved,
    });

export const putScheduleAssignmentCell = (body: {
  month: string; unit_id?: number; assignment_id: number; work_date: string;
  expected_revision: number; shift_code?: string | null; hours?: number | null;
  night_hours?: number | null; absence_code?: string | null;
  shift_start_at?: string | null; shift_end_at?: string | null;
}) => request<{ revision: number; approved_reset: boolean }>(
  "/directory/cabinet-schedule/assignment-cell", "PUT", body);
