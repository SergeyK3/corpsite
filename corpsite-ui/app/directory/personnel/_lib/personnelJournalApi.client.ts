// FILE: corpsite-ui/app/directory/personnel/_lib/personnelJournalApi.client.ts
import { getSessionAccessToken } from "@/lib/auth";
import { formatThrownError } from "@/lib/i18n";
import { resolveApiUrl } from "@/lib/apiBase";

function getDevUserId(): string | null {
  const appEnv = (process.env.NEXT_PUBLIC_APP_ENV || "dev").trim().toLowerCase();
  if (appEnv === "prod" || appEnv === "production") return null;
  const v = (process.env.NEXT_PUBLIC_DEV_X_USER_ID || "").trim();
  return v ? v : null;
}

function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v === undefined || v === null) return;
    const s = String(v).trim();
    if (!s) return;
    q.set(k, s);
  });
  return q.toString();
}

export function mapPersonnelJournalApiError(e: unknown, fallback = "Ошибка запроса."): string {
  return formatThrownError(e, { fallback });
}

async function apiGetJson<T>(path: string, qs?: string): Promise<T> {
  const devUserId = getDevUserId();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (devUserId) headers["X-User-Id"] = devUserId;
  const token = String(getSessionAccessToken?.() ?? "").trim();
  if (token) headers.Authorization = `Bearer ${token}`;

  const url = qs ? `${resolveApiUrl(path)}?${qs}` : resolveApiUrl(path);
  const res = await fetch(url, { method: "GET", headers, cache: "no-store" });
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status}: ${body || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export type PersonnelEventRow = {
  event_id: number | string;
  /** Read-only projection of an active order item that has not been applied yet. */
  is_temporary?: boolean;
  order_item_id?: number | null;
  order_status?: string | null;
  application_status?: "APPLIED" | "NOT_APPLIED" | null;
  last_working_day?: string | null;
  order_item_type_code?: string | null;
  order_item_payload?: Record<string, unknown> | null;
  period_start?: string | null;
  period_end?: string | null;
  employee_id: number;
  employee_name: string;
  event_type: string;
  event_label?: string | null;
  event_class?: string | null;
  lifecycle_status?: string | null;
  metadata?: Record<string, unknown> | null;
  effective_date: string;
  from_org_unit_id: number | null;
  from_org_unit_name: string | null;
  to_org_unit_id: number | null;
  to_org_unit_name: string | null;
  from_position_id: number | null;
  from_position_name: string | null;
  to_position_id: number | null;
  to_position_name: string | null;
  from_rate: number | null;
  to_rate: number | null;
  order_ref: string | null;
  /** Canonical personnel-order relation; absent for legacy/unlinked events. */
  order_id?: number | null;
  order_number?: string | null;
  /**
   * Read-only preparation state for an unlinked HR-import event.  Candidate
   * values are not a canonical relation and must not populate order_id.
   */
  import_order_preparation?: {
    state: "NOT_PREPARED" | "AMBIGUOUS" | "DRAFT" | "PENDING_APPLY" | "APPLIED";
    candidate_order_id?: number | null;
    candidate_order_number?: string | null;
  } | null;
  comment: string | null;
};

export type PersonnelEventsResponse = {
  items: PersonnelEventRow[];
  total: number;
};

export type HREventRegistryItem = {
  code: string;
  label_ru: string;
  label_kk: string | null;
  category: string;
  category_label_ru: string;
  category_label_kk: string;
  event_class: string;
  leave_kind: string | null;
  operation: string | null;
  leave_kind_label_ru: string | null;
  leave_kind_label_kk: string | null;
  operation_label_ru: string | null;
  operation_label_kk: string | null;
  automatic_effect: string;
  journal_filterable: boolean;
};

export type HREventRegistryResponse = {
  version: string;
  items: HREventRegistryItem[];
};

export async function listPersonnelEvents(args?: {
  event_category?: string;
  event_type?: string;
  leave_kind?: string;
  leave_operation?: string;
  date_from?: string;
  date_to?: string;
  org_group_id?: number;
  org_unit_id?: number;
  position_id?: number;
  limit?: number;
  offset?: number;
}): Promise<PersonnelEventsResponse> {
  const qs = buildQuery({
    event_category: args?.event_category,
    event_type: args?.event_type,
    leave_kind: args?.leave_kind,
    leave_operation: args?.leave_operation,
    date_from: args?.date_from,
    date_to: args?.date_to,
    org_group_id: args?.org_group_id,
    org_unit_id: args?.org_unit_id,
    position_id: args?.position_id,
    limit: args?.limit ?? 100,
    offset: args?.offset ?? 0,
  });
  return apiGetJson<PersonnelEventsResponse>("/directory/personnel-events", qs);
}

export async function listHREventRegistry(): Promise<HREventRegistryResponse> {
  return apiGetJson<HREventRegistryResponse>("/directory/hr-event-registry");
}
