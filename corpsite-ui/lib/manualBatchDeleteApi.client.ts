import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type ManualBatchDeleteItem = {
  record_id: number;
  full_name: string;
  status: "DELETED" | "FAILED";
  code: string | null;
  message: string | null;
};

export type ManualBatchDeleteJob = {
  job_id: string;
  record_type?: string;
  status: "QUEUED" | "RUNNING" | "COMPLETED";
  total: number;
  deleted?: number;
  failed?: number;
  items?: ManualBatchDeleteItem[];
};

const BASE = "/admin/manual-batch-delete/jobs";

async function command<T>(path: string, method: "GET" | "POST", body?: object): Promise<T> {
  const url = resolveApiUrl(`${BASE}${path}`);
  const response = await fetch(url, {
    method,
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method, url });
  return await response.json() as T;
}

export function startManualBatchDelete(
  recordType: string, idempotencyKey: string,
  items: Array<{ record_id: number; expected_snapshot_hash: string | null }>,
  options?: { workspace_test_confirmed?: boolean; order_test_confirmed?: boolean },
): Promise<ManualBatchDeleteJob> {
  return command("", "POST", {
    record_type: recordType, idempotency_key: idempotencyKey,
    confirmation: "УДАЛИТЬ", items, ...options,
  });
}

export function getManualBatchDeleteJob(jobId: string): Promise<ManualBatchDeleteJob> {
  return command(`/${encodeURIComponent(jobId)}`, "GET");
}

export function getManualBatchDeleteJobByKey(idempotencyKey: string): Promise<ManualBatchDeleteJob> {
  return command(`/by-key/${encodeURIComponent(idempotencyKey)}`, "GET");
}

export function getActiveManualBatchDeleteJob(recordType: string): Promise<ManualBatchDeleteJob | null> {
  return command(`/active?record_type=${encodeURIComponent(recordType)}`, "GET");
}
