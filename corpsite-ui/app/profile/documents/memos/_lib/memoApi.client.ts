"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type MemoSummary = {
  id: number;
  subject: string;
  status: "DRAFT" | "SUBMITTED";
  author_name: string;
  recipient_name: string;
  parent_memo_id: number | null;
  created_at: string;
  submitted_at: string | null;
};

export type MemoDetail = MemoSummary & {
  incoming_document_id?: number | null;
  incoming_registration_number?: string;
  body: string;
  author_user_id: number;
  author_position: string;
  author_unit: string;
  recipient_user_id: number;
  recipient_position: string;
  version: number;
  can_submit: boolean;
  can_link: boolean;
  can_forward_to_director?: boolean;
  director_continuations?: Array<{ id: number; subject: string; status: "DRAFT" | "SUBMITTED" }>;
  attachment: { file_name: string; content_type: string; byte_size: number; sha256: string } | null;
  parent?: { id: number; subject: string };
};

export type MemoRecipient = {
  user_id: number;
  full_name: string;
  position_name: string;
  unit_name: string;
};

export type MemoTask = {
  id: number;
  resolution_id: number;
  memo_id: number;
  memo_subject: string;
  ordinal: number;
  instruction: string;
  responsible_user_id: number;
  responsible_name: string;
  collaborator_user_id: number | null;
  collaborator_name: string | null;
  collaborator_role: string | null;
  due_date: string | null;
  status: "OPEN" | "DONE";
  created_at?: string;
  can_complete?: boolean;
  can_add_result?: boolean;
  completed_at?: string | null;
  results?: MemoTaskResult[];
};

export type MemoTaskResult = {
  id: number;
  task_id: number;
  kind: "LETTER_DRAFT" | "REGULATION_DRAFT" | "ORDER_DRAFT";
  status: "DRAFT";
  related_result_id: number | null;
  file_name: string;
  byte_size: number;
  sha256?: string;
  created_at?: string;
  order_workspace_id?: number | null;
  order_document_id?: number | null;
  order_status?: string | null;
  registration_number?: string | null;
  registration_date?: string | null;
  order_link?: {
    workspace_id: number;
    regulation_result_id: number;
    document_id: number | null;
    order_status: string | null;
    registration_number: string | null;
    registration_date: string | null;
  } | null;
};

export type MemoResolution = {
  id?: number;
  memo_id?: number;
  resolution_text?: string;
  created_at?: string;
  attachment?: { file_name: string; content_type: string; byte_size: number; sha256: string } | null;
  resolution?: null;
  tasks: MemoTask[];
  can_resolve: boolean;
};

export type MemoReviewChain = {
  opened_memo_id: number;
  source: MemoDetail;
  linked_memo: MemoDetail | null;
  linked_stage_kind: "director_handoff" | "related" | null;
  linked_restricted: boolean;
  resolution: MemoResolution | null;
  can_resolve: boolean;
  tasks: MemoTask[];
};

export type SourceMemoDecision = {
  tasks: Array<Pick<MemoTask, "id" | "ordinal" | "status" | "instruction" | "due_date" | "results">>;
};

export function memoOrderStatusLabel(status: string | null | undefined): string {
  if (status === "PUBLISHED") return "Опубликован";
  if (status === "REGISTERED") return "Зарегистрирован";
  return "—";
}

export type MemoResolutionInput = {
  resolution_text: string;
  task1_responsible_user_id: number;
  task1_collaborator_role_text: string;
  task1_instruction: string;
  task2_responsible_user_id: number;
  task2_collaborator_user_id: number;
  task2_instruction: string;
  task2_due_date: string | null;
};

const base = "/api/internal-memos";

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method,
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as T;
}

export function listMemos(box: "all" | "incoming" | "outgoing" | "linked") {
  return request<{ items: MemoSummary[] }>(`${base}?box=${box}`);
}

export function listMemoRecipients(q = "") {
  return request<{ items: MemoRecipient[] }>(`${base}/recipients?q=${encodeURIComponent(q)}`);
}

export function getMemo(id: number) {
  return request<MemoDetail>(`${base}/${id}`);
}

export function getMemoReviewChain(id: number) {
  return request<MemoReviewChain>(`${base}/${id}/review-chain`);
}

export function createMemo(body: {
  recipient_user_id: number;
  subject: string;
  body: string;
  parent_memo_id?: number;
  incoming_document_id?: number;
}) {
  return request<MemoDetail>(base, "POST", body);
}

async function multipart<T>(path: string, method: string, body: FormData): Promise<T> {
  const response = await fetch(resolveApiUrl(path), {
    method, headers: buildHeaders({ Accept: "application/json" }), body, cache: "no-store",
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as T;
}

export function createMemoWithAttachment(body: {
  recipient_user_id: number; subject: string; body: string; parent_memo_id?: number; incoming_document_id?: number;
}, file: File) {
  const form = new FormData();
  form.append("recipient_user_id", String(body.recipient_user_id));
  form.append("subject", body.subject);
  form.append("body", body.body);
  if (body.parent_memo_id) form.append("parent_memo_id", String(body.parent_memo_id));
  if (body.incoming_document_id) form.append("incoming_document_id", String(body.incoming_document_id));
  form.append("file", file);
  return multipart<MemoDetail>(`${base}/with-attachment`, "POST", form);
}

export function replaceMemoAttachment(id: number, file: File) {
  const form = new FormData();
  form.append("file", file);
  return multipart<MemoDetail>(`${base}/${id}/attachment`, "PUT", form);
}

export function removeMemoAttachment(id: number) {
  return request<MemoDetail>(`${base}/${id}/attachment`, "DELETE");
}

export async function downloadMemoAttachment(id: number, fileName: string) {
  const response = await fetch(resolveApiUrl(`${base}/${id}/attachment/file`), {
    headers: buildHeaders(), cache: "no-store",
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response));
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function submitMemo(id: number) {
  return request<MemoDetail>(`${base}/${id}/submit`, "POST");
}

export function getMemoResolution(id: number) {
  return request<MemoResolution>(`${base}/${id}/resolution`);
}

export function getSourceMemoDecision(id: number) {
  return request<SourceMemoDecision>(`${base}/${id}/decision`);
}

export function createMemoResolution(id: number, body: MemoResolutionInput) {
  return request<MemoResolution>(`${base}/${id}/resolution`, "POST", body);
}

export function createMemoResolutionWithAttachment(id: number, body: MemoResolutionInput, file: File) {
  const form = new FormData();
  form.append("payload", JSON.stringify(body));
  form.append("file", file);
  return multipart<MemoResolution>(`${base}/${id}/resolution/with-attachment`, "POST", form);
}

export async function downloadMemoResolutionAttachment(id: number, fileName: string) {
  const response = await fetch(resolveApiUrl(`${base}/${id}/resolution/attachment/file`), {
    headers: buildHeaders(), cache: "no-store",
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response));
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function listMemoTasks() {
  return request<{ items: MemoTask[] }>("/api/internal-memo-tasks");
}

export function getMemoTask(id: number) {
  return request<MemoTask>(`/api/internal-memo-tasks/${id}`);
}

export function createOrderWorkspaceFromResult(resultId: number) {
  return request<{ workspace_id: number; document_id: number | null;
    document_status: string | null; created: boolean }>(
      `/api/internal-memo-task-results/${resultId}/create-order-workspace`, "POST");
}

export function completeMemoTask(id: number) {
  return request<MemoTask>(`/api/internal-memo-tasks/${id}/complete`, "POST");
}

export function listMemoTaskResults(taskId: number) {
  return request<{ items: MemoTaskResult[] }>(`/api/internal-memo-tasks/${taskId}/results`);
}

export function getMemoTaskResult(resultId: number) {
  return request<MemoTaskResult>(`/api/internal-memo-task-results/${resultId}`);
}

export async function uploadMemoTaskResult(taskId: number, kind: MemoTaskResult["kind"], file: File,
  relatedResultId?: number) {
  const body = new FormData();
  body.append("file", file);
  if (relatedResultId) body.append("related_result_id", String(relatedResultId));
  const response = await fetch(resolveApiUrl(`/api/internal-memo-tasks/${taskId}/results/${kind}`), {
    method: "POST", headers: buildHeaders({ Accept: "application/json" }), body, cache: "no-store",
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result);
  return result as MemoTaskResult;
}

export async function downloadMemoTaskResult(resultId: number, fileName: string) {
  const response = await fetch(resolveApiUrl(`/api/internal-memo-task-results/${resultId}/file`), {
    headers: buildHeaders(), cache: "no-store",
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response));
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
