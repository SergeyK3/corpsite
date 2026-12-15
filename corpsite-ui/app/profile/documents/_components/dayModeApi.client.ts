"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import type { GridKind } from "./cabinetGridApi.client";

export type DayCopyValues = {
  shift_code: string | null; hours: number | null; night_hours: number | null;
  absence_code: string | null; shift_start_at: string | null; shift_end_at: string | null;
};
export type DayCopyRow = {
  assignment_id: number; employee_id: number; employee_name: string;
  position_name: string; before: DayCopyValues | null; after: DayCopyValues | null;
  status: "unchanged" | "fill" | "replace" | "clear";
};
export type DayCopyPreview = {
  kind: GridKind; month: string; work_date: string; source_date: string | null;
  unit_id: number; unit_name: string; can_apply: boolean; reason: string | null;
  target_revision: number; source_revision: number;
  changes: DayCopyRow[];
  unmatched: Array<{ employee_id: number; employee_name: string; assignment_id: number | null;
    position_name: string | null; reason: string }>;
};

async function request<T>(path: string, method: string, body: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method, cache: "no-store", headers: buildHeaders({ Accept: "application/json", "Content-Type": "application/json" }),
    body: JSON.stringify(body),
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as T;
}

export const setDayMode = (kind: GridKind, month: string, workDate: string, mode: 0 | 1,
  expectedRevision: number) => request<{ revision: number; mode: number }>(
    `/directory/cabinet-grids/${kind}/day-mode`, "PUT",
    { month, work_date: workDate, mode, expected_revision: expectedRevision });

export const previewDayCopy = (kind: GridKind, month: string, workDate: string) =>
  request<DayCopyPreview>(`/directory/cabinet-grids/${kind}/day-copy-preview`, "POST",
    { month, work_date: workDate });

export const applyDayCopy = (preview: DayCopyPreview) =>
  request<{ revision: number; mode: 2; written_cells: number; source_date: string }>(
    `/directory/cabinet-grids/${preview.kind}/day-copy-apply`, "POST", {
      month: preview.month, work_date: preview.work_date, source_date: preview.source_date,
      target_revision: preview.target_revision, source_revision: preview.source_revision,
    });
