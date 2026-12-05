import { buildHeaders } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

const prefix = "/api/memo-order-workspaces";

export type MemoOrderVisa = {
  id: number; reviewer_user_id: number; reviewer_name: string; status: string;
  comment: string | null; decided_at: string | null;
};
export type MemoOrderControlResult = {
  id: number; file_name: string; submitted_at: string; decision: string | null;
  controller_comment: string | null;
};
export type MemoOrderControl = {
  id: number; clause: string; executor_user_id: number; executor_name: string;
  controller_user_id: number; controller_name: string; expected_result: string;
  due_kind: string; due_date: string | null; trigger_event: string | null;
  offset_calendar_days: number | null; actual_due_date: string | null;
  check_date: string | null; status: string; results: MemoOrderControlResult[];
  clause_binding: {
    status: "CURRENT" | "CHANGED" | "RENUMBERED" | "REMOVED" | "UNBOUND";
    latest: { version_kind: string; version_id: number; clause_number: string; clause_text: string } | null;
    suggested: MemoOrderClause | null;
  };
  signed_clause: MemoOrderClause | null;
};
export type MemoOrderClause = { number: string; text: string };
export type MemoOrderWorkflow = {
  workspace_id: number; current_user_id: number; document_id: number | null; document_status: string | null;
  basis_type_code?: string | null;
  basis_incoming_document_id?: number | null;
  basis_manual_requisites?: string | null;
  basis_editable?: boolean;
  source_incoming_document?: { incoming_document_id: number; registration_number: string; document_type_label: string; summary: string } | null;
  preparer_user_id: number; preparer_name: string; can_prepare: boolean; can_assign_preparer: boolean;
  can_review: boolean;
  material: { id: number; version_no: number; order_file_name: string | null; regulation_file_name: string | null;
    kk_order_file_name: string | null; kk_order_sha256: string | null;
    kk_regulation_file_name: string | null; kk_regulation_sha256: string | null };
  approval: { id: number; status: string; is_current: boolean; started_at: string } | null;
  text_version: { kind: "WORKSPACE" | "DOCUMENT"; id: number };
  clauses: MemoOrderClause[];
  visas: MemoOrderVisa[]; controls: MemoOrderControl[];
};
export type PendingMemoOrderApproval = {
  workspace_id: number;
  title: string;
  preparer_name: string;
  started_at: string;
  round_id: number;
  material_version_no: number;
};
export type MyPreparedMemoOrderProject = {
  workspace_id: number;
  title: string;
  stage: string;
};
export type DirectProjectOptions = {
  initiator_user_id: number; initiator_name: string;
  units: Array<{ unit_id: number; name: string }>;
  default_unit_id: number | null;
  memos: Array<{ id: number; subject: string; status: string }>;
  tasks: Array<{ id: number; instruction: string; memo_id: number }>;
  incoming_documents: Array<{ incoming_document_id: number; registration_number: string; document_type_label: string; summary: string }>;
};

async function api<T>(path: string, method = "GET", body?: object | FormData): Promise<T> {
  const multipart = body instanceof FormData;
  const response = await fetch(resolveApiUrl(`${prefix}${path}`), {
    method, cache: "no-store",
    headers: buildHeaders(multipart ? undefined : body ? { "Content-Type": "application/json" } : undefined),
    body: multipart ? body : body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail : detail?.message || `Ошибка ${response.status}`);
  }
  return data as T;
}

export const getMemoOrderWorkflow = (workspaceId: number) =>
  api<MemoOrderWorkflow>(`/${workspaceId}`);
export const updateMemoOrderBasis = (workspaceId: number, body: {
  basis_type_code: string | null;
  basis_incoming_document_id: number | null;
  basis_manual_requisites: string | null;
}) => api(`/${workspaceId}/basis`, "PUT", body);
export const getPendingMemoOrderApprovals = () =>
  api<{ items: PendingMemoOrderApproval[] }>("/my/pending-approvals");
export const getMyPreparedMemoOrderProjects = () =>
  api<{ items: MyPreparedMemoOrderProject[]; can_create: boolean }>("/my/preparing-projects");
export const getDirectProjectOptions = () => api<DirectProjectOptions>("/my/create-options");
export const searchDirectProjectPreparers = (unitId: number, query: string) =>
  api<{ items: Array<{ user_id: number; name: string; position_name: string }> }>(
    `/my/preparer-options?unit_id=${unitId}&q=${encodeURIComponent(query)}`);
export const createDirectProject = (form: FormData) =>
  api<{ workspace_id: number; stage: string; material_version_no: number }>("/my/projects", "POST", form);
export const searchMemoOrderEmployees = (workspaceId: number, query: string) =>
  api<{ items: Array<{ user_id: number; name: string; position_name: string | null; org_unit_id: number }> }>(
    `/${workspaceId}/employees?q=${encodeURIComponent(query)}`);
export const assignMemoOrderPreparer = (workspaceId: number, userId: number) =>
  api(`/${workspaceId}/preparer`, "POST", { user_id: userId });
export const startMemoOrderApproval = (workspaceId: number, reviewerIds: number[]) =>
  api(`/${workspaceId}/approvals`, "POST", { reviewer_user_ids: reviewerIds });
export const decideMemoOrderApproval = (workspaceId: number, roundId: number, decision: string, comment: string) =>
  api(`/${workspaceId}/approvals/${roundId}/decision`, "POST", { decision, comment });
export const reviseMemoOrderMaterials = (workspaceId: number, orderFile?: File, regulationFile?: File, kkOrderFile?: File, kkRegulationFile?: File) => {
  const form = new FormData();
  if (orderFile) form.append("order_file", orderFile);
  if (regulationFile) form.append("regulation_file", regulationFile);
  if (kkOrderFile) form.append("kk_order_file", kkOrderFile);
  if (kkRegulationFile) form.append("kk_regulation_file", kkRegulationFile);
  return api<{ material_version_id: number; version_no: number; approval?: { round_id: number; status: string } }>(
    `/${workspaceId}/materials`, "POST", form);
};
export const addMemoOrderControl = (workspaceId: number, body: object) =>
  api(`/${workspaceId}/controls`, "POST", body);
export const confirmMemoOrderControlClause = (itemId: number, body: object) =>
  api(`/controls/${itemId}/clause`, "POST", body);
export const removeMemoOrderControl = (itemId: number) =>
  api(`/controls/${itemId}`, "DELETE");
export const submitMemoOrderControlResult = (itemId: number, file: File) => {
  const form = new FormData(); form.append("file", file);
  return api(`/controls/${itemId}/results`, "POST", form);
};
export const decideMemoOrderControlResult = (itemId: number, decision: string, comment: string) =>
  api(`/controls/${itemId}/decision`, "POST", { decision, comment });

export async function downloadMemoOrderFile(path: string, name: string): Promise<void> {
  const response = await fetch(resolveApiUrl(`${prefix}${path}`), {
    headers: buildHeaders(), cache: "no-store",
  });
  if (!response.ok) throw new Error(`Файл недоступен (${response.status})`);
  const objectUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = objectUrl; anchor.download = name; anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 30_000);
}
