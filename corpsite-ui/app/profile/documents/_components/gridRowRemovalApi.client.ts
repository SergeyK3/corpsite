"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import type { GridKind } from "./cabinetGridApi.client";

export type GridRowRemovalPreview = {
  month: string; kind: GridKind; unit_id: number; unit_name: string;
  revision: number; row_key: string; employee_id: number | null;
  employee_name: string; position_name: string; rate_display: string;
  filled_dates: string[]; filled_count: number; can_remove: boolean; reason: string | null;
};

export async function getGridRowRemovalPreview(month: string, kind: GridKind,
                                                rowKey: string): Promise<GridRowRemovalPreview> {
  const path = `/directory/cabinet-grid-row/remove-preview?month=${encodeURIComponent(month)}` +
    `&kind=${encodeURIComponent(kind)}&row_key=${encodeURIComponent(rowKey)}`;
  const response = await fetch(resolveApiUrl(path), { cache: "no-store",
    headers: buildHeaders({ Accept: "application/json" }) });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "GET", url: path });
  return body as GridRowRemovalPreview;
}

export async function removeGridRow(month: string, kind: GridKind, rowKey: string,
                                    expectedRevision: number): Promise<void> {
  const path = "/directory/cabinet-grid-row/remove";
  const response = await fetch(resolveApiUrl(path), { method: "POST", cache: "no-store",
    headers: buildHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
    body: JSON.stringify({ month, kind, row_key: rowKey, expected_revision: expectedRevision }) });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "POST", url: path });
}
