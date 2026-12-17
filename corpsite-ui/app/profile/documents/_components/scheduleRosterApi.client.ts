"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type RosterAssignment = {
  assignment_id: number; employee_id: number; employee_name: string;
  position_id: number; position_name: string; rate: number;
  start_date: string; end_date: string | null; is_primary: boolean; already_added: boolean;
};
export type RosterPreview = {
  month: string; unit_id: number; unit_name: string; revision: number;
  arriving: Array<RosterAssignment & { row_key: string; manually_removed: boolean }>;
  departing: Array<RosterAssignment & { row_key: string; filled_after_end: string[]; last_working_day?: string }>;
  assignments: RosterAssignment[];
  people: Array<{ employee_id: number; employee_name: string }>;
  positions: Array<{ position_id: number; name: string }>;
  overrides: Array<{ row_key: string; employee_id: number; assignment_id: number | null;
    is_draft: boolean; removed: boolean }>;
};
export type RemovePreview = {
  month: string; unit_id: number; revision: number; row_key: string;
  employee_name: string; position_name: string;
  filled_dates: string[]; affected_dates: string[]; transferred_dates: string[];
};
export type AddPreview = {
  month: string; unit_id: number; revision: number; already_added: boolean;
  group: string;
  before: { employee_name: string; position_name: string | null; rate: string | null; row_key: string | null } | null;
  after: { employee_name: string; position_name: string | null; rate: string | null; row_key: string | null } | null;
  candidate: { employee_name: string; position_name: string; rate: number;
    start_date: string; end_date: string | null; is_draft: boolean };
};
export type AddRosterBody = {
  month: string; expected_revision: number; employee_id?: number | null;
  assignment_id?: number | null; position_id?: number | null;
  rate?: number | null; start_date?: string | null; draft_name?: string | null;
};

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method, cache: "no-store",
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as T;
}
const monthQuery = (month: string) => `month=${encodeURIComponent(month)}`;
export const getRosterPreview = (month: string) =>
  request<RosterPreview>(`/directory/cabinet-schedule/roster-preview?${monthQuery(month)}`);
export const refreshRoster = (month: string, expected_revision: number) =>
  request<{ revision: number; changed_rows: number; reset_days: string[] }>(
    "/directory/cabinet-schedule/roster-refresh", "POST", { month, expected_revision });
export const previewAddRosterRow = (body: AddRosterBody) => request<AddPreview>(
  "/directory/cabinet-schedule/roster-add-preview", "POST", body);
export const addRosterRow = (body: AddRosterBody) => request<{ revision: number; row_key: string; changed: boolean; reset_days: string[] }>(
  "/directory/cabinet-schedule/roster-add", "POST", body);
export const getRemovePreview = (month: string, row_key: string) =>
  request<RemovePreview>(`/directory/cabinet-schedule/roster-remove-preview?${monthQuery(month)}&row_key=${encodeURIComponent(row_key)}`);
export const removeRosterRow = (month: string, row_key: string, expected_revision: number) =>
  request<{ revision: number; removed: boolean; reset_days: string[] }>(
    "/directory/cabinet-schedule/roster-remove", "POST", { month, row_key, expected_revision });
