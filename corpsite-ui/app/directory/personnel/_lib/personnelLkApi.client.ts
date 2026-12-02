import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { formatThrownError } from "@/lib/i18n";
import { resolveApiUrl } from "@/lib/apiBase";

export const PERSONNEL_LK_API_PATH = "/directory/personnel/lk";

export type PersonnelLkRecordKind = "employee" | "applicant";

export type PersonnelLkRegistryItem = {
  person_id: number;
  record_kind: PersonnelLkRecordKind;
  id: number | null;
  employee_id: number | null;
  active_application_id: number | null;
  fio: string | null;
  iin: string | null;
  rate: number | string | null;
  status: string;
  application_status: string | null;
  is_test_marked?: boolean;
};

export type TestEmployeeCleanupPreview = {
  employee_id: number;
  person_id: number | null;
  full_name: string;
  login: string | null;
  is_test_marked: boolean;
  counts: Record<string, number>;
  retained_counts: Record<string, number>;
  blockers: string[];
  blocker_groups?: Array<{ table: string; count: number; columns: string[];
    related_ids?: { workspace_ids?: number[]; document_ids?: number[];
      promotion_ids?: number[]; grant_ids?: number[] } }>;
  can_delete: boolean;
  snapshot_hash: string;
  file_count: number;
  personnel_orders?: Array<{
    order_id: number;
    order_number: string | null;
    order_date: string | null;
    order_type_code: string;
    status: string;
    item_count: number;
    employees: Array<{ employee_id: number | null; full_name: string | null }>;
    signed_copy_count: number;
    attachment_count: number;
    acknowledgement_count: number;
    snapshot_hash: string;
    is_test_marked: boolean;
    marker_id?: number | null;
  }>;
  history_actions?: Array<{ code: string; count: number }>;
};

export type TestEmployeeCleanupResult = {
  deletion_id: string;
  employee_id: number;
  full_name: string;
  deleted_counts: Record<string, number>;
  retained_counts: Record<string, number>;
  file_cleanup: { completed: number; pending: number; deleted_files: number };
};

async function testEmployeeCommand<T>(employeeId: number, suffix: string, method: "GET" | "POST", body?: object): Promise<T> {
  const url = resolveApiUrl(`${PERSONNEL_LK_API_PATH}/test-employees/${employeeId}/${suffix}`);
  const response = await fetch(url, {
    method,
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method, url });
  return await response.json() as T;
}

export function previewTestEmployeeCleanup(employeeId: number): Promise<TestEmployeeCleanupPreview> {
  return testEmployeeCommand(employeeId, "preview", "GET");
}

export function markTestEmployee(employeeId: number, evidence: string, confirmedName: string): Promise<{ marker_id: number }> {
  return testEmployeeCommand(employeeId, "mark", "POST", { evidence, confirmed_name: confirmedName });
}

export function markTestPersonnelOrder(employeeId: number, orderId: number, evidence: string | null,
  confirmedNumber: string, snapshotHash: string): Promise<{ marker_id: number }> {
  const url = resolveApiUrl(`${PERSONNEL_LK_API_PATH}/test-employees/${employeeId}/orders/${orderId}/mark`);
  return fetch(url, {
    method: "POST",
    headers: buildHeaders({ Accept: "application/json", "Content-Type": "application/json" }),
    body: JSON.stringify({ evidence, confirmed_number: confirmedNumber,
      expected_snapshot_hash: snapshotHash, confirmed_test_origin: true }),
    cache: "no-store",
  }).then(async (response) => {
    if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method: "POST", url });
    return await response.json() as { marker_id: number };
  });
}

export function deleteTestEmployee(employeeId: number, snapshotHash: string): Promise<TestEmployeeCleanupResult> {
  return testEmployeeCommand(employeeId, "delete", "POST", {
    confirmation: "УДАЛИТЬ", expected_snapshot_hash: snapshotHash,
  });
}

export type PersonnelLkRegistryResponse = {
  items: PersonnelLkRegistryItem[];
  total: number;
  limit: number;
  offset: number;
};

export type ListPersonnelLkRegistryArgs = {
  q?: string;
  record_kind?: PersonnelLkRecordKind;
  status?: "active" | "inactive" | "all";
  application_status?: string;
  org_group_id?: number;
  org_unit_id?: number;
  position_id?: number;
  limit?: number;
  offset?: number;
};

function buildQuery(params: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined) return;
    const raw = String(value).trim();
    if (!raw) return;
    q.set(key, raw);
  });
  return q.toString();
}

export function mapPersonnelLkApiError(e: unknown, fallback = "Ошибка запроса."): string {
  return formatThrownError(e, { fallback });
}

export async function listPersonnelLkRegistry(
  args: ListPersonnelLkRegistryArgs,
): Promise<PersonnelLkRegistryResponse> {
  const qs = buildQuery({
    q: args.q,
    record_kind: args.record_kind,
    status: args.status,
    application_status: args.application_status,
    org_group_id: args.org_group_id,
    org_unit_id: args.org_unit_id,
    position_id: args.position_id,
    limit: args.limit,
    offset: args.offset,
  });
  const url = qs ? `${resolveApiUrl(PERSONNEL_LK_API_PATH)}?${qs}` : resolveApiUrl(PERSONNEL_LK_API_PATH);
  const res = await fetch(url, {
    method: "GET",
    headers: buildHeaders({ Accept: "application/json" }),
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await readJsonSafe(res);
    throw toApiError(res.status, body, { method: "GET", url: PERSONNEL_LK_API_PATH });
  }
  return (await res.json()) as PersonnelLkRegistryResponse;
}
