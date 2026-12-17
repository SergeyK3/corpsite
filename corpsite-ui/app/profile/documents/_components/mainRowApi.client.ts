"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type MainKind = "schedule" | "schedule_extra" | "timesheet" | "timesheet_extra";
export type MainOrder = { order_id: number; order_number: string; order_date: string;
  source_title: string | null };

export async function searchMainRowOrders(month: string, query: string): Promise<MainOrder[]> {
  const path = `/directory/cabinet-main-row/orders?month=${encodeURIComponent(month)}&query=${encodeURIComponent(query)}`;
  const response = await fetch(resolveApiUrl(path), { cache: "no-store",
    headers: buildHeaders({ Accept: "application/json" }) });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "GET", url: path });
  return (body as { items: MainOrder[] }).items;
}

async function put<T = void>(path: string, payload: Record<string, unknown>): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method: "PUT", headers: buildHeaders({ "Content-Type": "application/json", Accept: "application/json" }),
    body: JSON.stringify(payload),
  });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "PUT", url: path });
  return body as T;
}

export function updateMainRow(payload: { month: string; kind: MainKind; row_key: string;
  position_name: string; rate_display: string; replacement_employee_id: number | null;
  replacement_row_key?: string | null;
  basis_order_id?: number | null; basis_external_number?: string | null;
  basis_external_date?: string | null;
  expected_revision: number }): Promise<void> {
  return put("/directory/cabinet-main-row", payload);
}

export function moveMainRow(payload: { month: string; kind: MainKind; scope: "employee" | "line";
  employee_id: number | null; row_key: string; direction: -1 | 1; expected_revision: number }): Promise<{ revision: number; changed: boolean }> {
  return put<{ revision: number; changed: boolean }>("/directory/cabinet-main-row/order", payload);
}
