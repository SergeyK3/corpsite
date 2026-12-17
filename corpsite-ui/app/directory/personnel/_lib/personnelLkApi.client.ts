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
  test_mark_current: boolean;
  marker_id?: number | null;
  counts: Record<string, number>;
  retained_counts: Record<string, number>;
  retired_users?: Array<{user_id: number; orders: Array<{order_id: number; order_number: string | null}>;
    events: Array<{event_id: number; employee_id: number | null; order_id: number | null}>}>;
  blockers: string[];
  blocker_groups?: Array<{ table: string; count: number; columns: string[]; reason?: string;
    related_ids?: { workspace_ids?: number[]; document_ids?: number[];
      promotion_ids?: number[]; grant_ids?: number[]; grid_ids?: number[];
      event_ids?: number[]; application_ids?: number[]; order_ids?: number[];
      employee_ids?: number[] } }>;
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
    generated_evidence?: string;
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

export type TestEmployeeKitGrid = {
  grid_id: number;
  org_unit_id: number;
  org_unit_name: string;
  month_start: string;
  kind: string;
  sources: string[];
  author_only: boolean;
  affected_employee_count: number;
  other_employee_count: number;
  protected_history_count: number;
  can_select_grid: boolean;
  can_select_cells: boolean;
  own_cell_counts: Record<string, number>;
  counts: Record<string, number>;
};

export type TestEmployeeKitPreview = TestEmployeeCleanupPreview & {
  deletion_reason: string;
  grids: TestEmployeeKitGrid[];
  selected_grid_ids: number[];
  selected_cell_grid_ids: number[];
  kit_dependencies: Array<{ kind: "CELL_SET" | "GRID" | "ASSIGNMENT" | "APPLICATION";
    target_id: number; snapshot_hash: string; is_test_marked: boolean;
    marker_id: number | null; counts: Record<string, number>; generated_evidence: string }>;
  origin_blockers: string[];
  non_origin_blockers: string[];
  deletion_steps: Array<{ table: string; count: number; keys?: Record<string, unknown>[];
    items: Array<{ key: Record<string, unknown>; name: string }> }>;
};

export type TestEmployeeKitResult = TestEmployeeCleanupResult & {
  selected_grid_ids: number[];
  selected_cell_grid_ids: number[];
  deletion_steps: TestEmployeeKitPreview["deletion_steps"];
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

export function previewTestEmployeeKit(employeeId: number, gridIds: number[], cellGridIds: number[] = []): Promise<TestEmployeeKitPreview> {
  const query = new URLSearchParams();
  gridIds.forEach((id) => query.append("grid_ids", String(id)));
  cellGridIds.forEach((id) => query.append("cell_grid_ids", String(id)));
  const suffix = query.size ? `kit-preview?${query}` : "kit-preview";
  return testEmployeeCommand(employeeId, suffix, "GET");
}

export function deleteTestEmployeeKit(employeeId: number, gridIds: number[], cellGridIds: number[], snapshotHash: string,
  originConfirmationId: string): Promise<TestEmployeeKitResult> {
  return testEmployeeCommand(employeeId, "kit-delete", "POST", {
    confirmation: "УДАЛИТЬ ТЕСТОВЫЙ КОМПЛЕКТ",
    selected_grid_ids: gridIds,
    selected_cell_grid_ids: cellGridIds,
    expected_snapshot_hash: snapshotHash,
    origin_confirmation_id: originConfirmationId,
  });
}

export function confirmTestEmployeeKitOrigin(employeeId: number, gridIds: number[], cellGridIds: number[],
  snapshotHash: string, deletionReason?: string): Promise<{ confirmation_id: string; snapshot_hash: string; confirmed_objects: number }> {
  return testEmployeeCommand(employeeId, "kit-confirm-origin", "POST", {
    acknowledgment: "Подтверждаю тестовое происхождение перечисленных объектов и принимаю ответственность за их окончательное удаление.",
    selected_grid_ids: gridIds, selected_cell_grid_ids: cellGridIds,
    expected_snapshot_hash: snapshotHash,
    deletion_reason: deletionReason,
  });
}

export function markTestEmployeeKitDependency(employeeId: number, kind: string, targetId: number,
  evidence: string, snapshotHash: string): Promise<{ marker_id: number }> {
  return testEmployeeCommand(employeeId, `kit-dependencies/${kind}/${targetId}/mark`, "POST", {
    evidence, expected_snapshot_hash: snapshotHash, confirmed_test_origin: true,
  });
}

export function markTestEmployee(employeeId: number, evidence: string, confirmedName: string): Promise<{ marker_id: number }> {
  return testEmployeeCommand(employeeId, "mark", "POST", { evidence, confirmed_name: confirmedName });
}

export function unmarkTestEmployee(employeeId: number, markerId: number, reason: string,
  confirmedName: string): Promise<{ revocation_id: number }> {
  return testEmployeeCommand(employeeId, "unmark", "POST", {
    expected_marker_id: markerId, reason, confirmed_name: confirmedName,
  });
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
