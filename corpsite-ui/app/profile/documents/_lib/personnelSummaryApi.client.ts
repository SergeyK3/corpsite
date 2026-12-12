"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type SummaryAction = {
  event_id: number | null;
  requires_manual_accounting?: boolean;
  event_type: string;
  event_label: string;
  effective_date: string;
  last_working_day?: string | null;
  order_status?: string | null;
  application_status?: "APPLIED" | "NOT_APPLIED" | null;
  period_start: string | null;
  period_end: string | null;
  direction: "прибыл" | "выбыл" | null;
  from_unit_name: string | null;
  to_unit_name: string | null;
  from_position_name: string | null;
  to_position_name: string | null;
  from_rate: number | null;
  to_rate: number | null;
  supplement_percent: string | null;
  supplement_amount: string | null;
  correction_details?: string[];
  replacement_employee_name?: string | null;
  allowance_basis?: string | null;
  basis_summary?: string | null;
  order_number: string | null;
  order_date: string | null;
  order_url: string | null;
};

export type PersonnelSummary = {
  month: string;
  unit_id: number;
  unit_name: string;
  employees: Array<{ employee_id: number; employee_name: string; actions: SummaryAction[] }>;
};

async function get<T>(path: string): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    headers: buildHeaders({ Accept: "application/json" }),
    cache: "no-store",
  });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "GET", url: path });
  return body as T;
}

export async function getPersonnelSummaryAvailability(): Promise<boolean> {
  const result = await get<{ available: boolean }>("/directory/cabinet-personnel-summary-availability");
  return result.available;
}

export function getPersonnelSummary(month: string): Promise<PersonnelSummary> {
  return get<PersonnelSummary>(`/directory/cabinet-personnel-summary?month=${encodeURIComponent(month)}`);
}
