import { buildHeaders } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

import { mapOperationalOrdersApiError } from "./errors";
import type {
  ArchiveInitialReviewState,
  ArchiveReviewDetail,
  ArchiveReviewCardUpdate,
  ArchiveControllerCandidate,
  ArchiveReviewOutcomeFilter,
  ArchiveReviewResponse,
  ArchiveReviewUpdate,
  ContentConfirmation,
  DocumentDetail,
  DocumentListResponse,
  DocumentLocalization,
  OperationalOrderJournalResponse,
  EditorialPackageValidation,
  PartyReference,
  PromotionResult,
  ReadyForSignatureResult,
  ReturnToCreatedResult,
  SignatureReadiness,
  SigningAuthorityResult,
  TranslationAssignment,
  WorkspaceDetail,
  WorkspaceListResponse,
} from "./types";

export { mapOperationalOrdersApiError } from "./errors";

export const OO_BASE_PATH = "/directory/operational-orders";
export const OO_API_PREFIX = "/api/operational-orders";

type RequestOptions = {
  method?: string;
  body?: unknown;
};

async function requestJson<T>(path: string, opts?: RequestOptions): Promise<T> {
  const headers = buildHeaders(
    opts?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
  ) as Record<string, string>;
  const res = await fetch(resolveApiUrl(path), {
    method: opts?.method ?? (opts?.body !== undefined ? "POST" : "GET"),
    headers,
    body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
    cache: "no-store",
  });

  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!res.ok) {
    const err = new Error("Request failed") as Error & {
      status: number;
      details: unknown;
    };
    err.status = res.status;
    err.details = parsed;
    throw err;
  }

  return parsed as T;
}

export type WorkspaceListParams = {
  stage?: string;
  submitting_org_unit_id?: number;
  record_creator_user_id?: number;
  drafting_path?: string;
  promoted?: boolean;
  limit?: number;
  offset?: number;
};

export type DocumentListParams = {
  status?: string;
  workspace_id?: number;
  submitting_org_unit_id?: number;
  limit?: number;
  offset?: number;
};

export type JournalListParams = {
  q?: string;
  date_from?: string;
  date_to?: string;
  source?: "SYSTEM" | "ARCHIVE";
  status?: string;
  org_group_id?: number;
  submitting_org_unit_id?: number;
  position_id?: number;
  limit?: number;
  offset?: number;
};

export type ArchiveReviewParams = {
  search?: string;
  initial_review_state?: ArchiveInitialReviewState;
  review_outcome?: ArchiveReviewOutcomeFilter;
  archive_section?: string;
  org_group_id?: number;
  org_unit_id?: number;
  position_id?: number;
  only_missing_requisites?: boolean;
  only_duplicate_sha?: boolean;
  only_order_298?: boolean;
  limit?: number;
  offset?: number;
};

export type ArchiveReviewFilterOptions = {
  unit_ids: number[];
  positions: Array<{ id: number; label: string }>;
  linked_rows: number;
  total_rows: number;
};

function buildQuery(params: Record<string, string | number | boolean | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "") continue;
    qs.set(key, String(value));
  }
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export async function listWorkspaces(params: WorkspaceListParams = {}): Promise<WorkspaceListResponse> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces${buildQuery(params)}`);
}

export async function getWorkspace(workspaceId: number): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}`);
}

export async function listDocuments(params: DocumentListParams = {}): Promise<DocumentListResponse> {
  return requestJson(`${OO_API_PREFIX}/documents${buildQuery(params)}`);
}

export async function listOperationalOrderJournal(params: JournalListParams = {}): Promise<OperationalOrderJournalResponse> {
  return requestJson(`${OO_API_PREFIX}/journal${buildQuery(params)}`);
}

export async function downloadOperationalOrderJournal(params: Omit<JournalListParams, "limit" | "offset"> = {}): Promise<Blob> {
  const res = await fetch(resolveApiUrl(`${OO_API_PREFIX}/journal/export.xlsx${buildQuery(params)}`), {
    headers: buildHeaders(), cache: "no-store",
  });
  if (!res.ok) throw new Error(mapOperationalOrdersApiError({ status: res.status, details: await res.json().catch(() => null) }, "Не удалось скачать Excel"));
  return res.blob();
}

export async function listArchiveReview(params: ArchiveReviewParams = {}): Promise<ArchiveReviewResponse> {
  return requestJson(`${OO_API_PREFIX}/archive-review${buildQuery(params)}`);
}

export async function getArchiveReviewFilterOptions(params: { org_group_id?: number; org_unit_id?: number } = {}): Promise<ArchiveReviewFilterOptions> {
  return requestJson(`${OO_API_PREFIX}/archive-review/filter-options${buildQuery(params)}`);
}

export async function getArchiveReviewRow(rowId: number): Promise<ArchiveReviewDetail> {
  return requestJson(`${OO_API_PREFIX}/archive-review/rows/${rowId}`);
}

export async function saveArchiveReviewRow(
  rowId: number,
  payload: ArchiveReviewUpdate,
): Promise<ArchiveReviewDetail> {
  return requestJson(`${OO_API_PREFIX}/archive-review/rows/${rowId}`, {
    method: "PATCH",
    body: payload,
  });
}

export function listArchiveControlPeriodicities(): Promise<Array<{ code: string; label_ru: string }>> {
  return requestJson(`${OO_API_PREFIX}/archive-review/control-periodicities`);
}

export function getArchiveReviewCommentAuthor(): Promise<{ author_name: string; author_position: string | null }> {
  return requestJson(`${OO_API_PREFIX}/archive-review/comment-author`);
}

export function listArchiveControllerCandidates(): Promise<ArchiveControllerCandidate[]> {
  return requestJson(`${OO_API_PREFIX}/archive-review/controller-candidates`);
}

export function listArchiveUnitCandidates(): Promise<Array<{ unit_id: number; name: string }>> {
  return requestJson(`${OO_API_PREFIX}/archive-review/unit-candidates`);
}

export async function saveArchiveReviewCard(rowId: number, payload: ArchiveReviewCardUpdate, files: File[]): Promise<ArchiveReviewDetail> {
  const form = new FormData();
  form.set("payload", JSON.stringify(payload));
  for (const file of files) form.append("files", file, file.name);
  const response = await fetch(resolveApiUrl(`${OO_API_PREFIX}/archive-review/rows/${rowId}/save`), {
    method: "POST", headers: buildHeaders() as Record<string, string>, body: form, cache: "no-store",
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error("Request failed") as Error & { status: number; details: unknown };
    error.status = response.status;
    error.details = data;
    throw error;
  }
  return data as ArchiveReviewDetail;
}

export async function downloadArchiveReviewAttachment(rowId: number, attachmentId: number): Promise<Blob> {
  const response = await fetch(resolveApiUrl(`${OO_API_PREFIX}/archive-review/rows/${rowId}/attachments/${attachmentId}/download`), {
    headers: buildHeaders() as Record<string, string>, cache: "no-store",
  });
  if (!response.ok) {
    const error = new Error("Request failed") as Error & { status: number };
    error.status = response.status;
    throw error;
  }
  return response.blob();
}

export async function returnArchiveReviewRow(
  rowId: number,
  payload: { expected_version: number; reason: string },
): Promise<ArchiveReviewDetail> {
  return requestJson(`${OO_API_PREFIX}/archive-review/rows/${rowId}/return`, {
    method: "POST",
    body: payload,
  });
}

export async function getDocument(documentId: number): Promise<DocumentDetail> {
  return requestJson(`${OO_API_PREFIX}/documents/${documentId}`);
}

export async function getDocumentLocalizations(
  documentId: number,
  versionNumber?: number,
): Promise<{ document_id: number; version_number: number; items: DocumentLocalization[] }> {
  return requestJson(
    `${OO_API_PREFIX}/documents/${documentId}/localizations${buildQuery({ version_number: versionNumber })}`,
  );
}

export async function patchBlockEffectiveText(
  workspaceId: number,
  blockId: number,
  workspaceEffectiveText: string,
  expectedVersion: number,
): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/blocks/${blockId}`, {
    method: "PATCH",
    body: { workspace_effective_text: workspaceEffectiveText, expected_version: expectedVersion },
  });
}

export async function validateWorkspace(
  workspaceId: number,
  expectedVersion?: number,
): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/validate`, {
    body: { expected_version: expectedVersion },
  });
}

export async function resolveClarification(
  workspaceId: number,
  clarificationId: number,
  resolutionNote: string | undefined,
  expectedVersion: number,
): Promise<WorkspaceDetail> {
  return requestJson(
    `${OO_API_PREFIX}/draft-workspaces/${workspaceId}/clarifications/${clarificationId}/resolve`,
    { body: { resolution_note: resolutionNote, expected_version: expectedVersion } },
  );
}

export async function validateEditorialPackage(
  workspaceId: number,
  expectedVersion?: number,
): Promise<EditorialPackageValidation> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/validate-editorial-package`, {
    body: { expected_version: expectedVersion },
  });
}

export async function markEditorialPackageReady(
  workspaceId: number,
  expectedVersion: number,
): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/editorial-package-ready`, {
    body: { expected_version: expectedVersion },
  });
}

export async function promoteWorkspace(
  workspaceId: number,
  expectedWorkspaceVersion: number,
): Promise<PromotionResult> {
  return requestJson(`${OO_API_PREFIX}/workspaces/${workspaceId}/promote`, {
    body: { expected_workspace_version: expectedWorkspaceVersion },
  });
}

export async function createTranslationAssignment(
  workspaceId: number,
  payload: {
    target_locale: "ru" | "kk";
    assigned_to: PartyReference;
    due_at?: string;
    notes?: string;
    expected_version: number;
  },
): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/translation-assignments`, {
    body: payload,
  });
}

export async function translationAssignmentAction(
  workspaceId: number,
  assignmentId: number,
  action: "accept" | "start" | "cancel" | "complete",
  payload: Record<string, unknown>,
): Promise<WorkspaceDetail> {
  const suffix = action === "complete" ? "complete" : action;
  return requestJson(
    `${OO_API_PREFIX}/draft-workspaces/${workspaceId}/translation-assignments/${assignmentId}/${suffix}`,
    { body: payload },
  );
}

export async function createConfirmation(
  workspaceId: number,
  payload: {
    block_id: number;
    confirmation_role: string;
    confirmer: PartyReference;
    block_expected_version?: number;
    expected_version?: number;
    operator_recorded?: boolean;
  },
): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/confirmations`, {
    body: payload,
  });
}

export async function revokeConfirmation(
  workspaceId: number,
  confirmationId: number,
  payload: { revocation_reason?: string; expected_version?: number; confirmation_expected_version?: number },
): Promise<WorkspaceDetail> {
  return requestJson(
    `${OO_API_PREFIX}/draft-workspaces/${workspaceId}/confirmations/${confirmationId}/revoke`,
    { body: payload },
  );
}

export async function createReconciliation(
  workspaceId: number,
  payload: {
    ru_block_id: number;
    kk_block_id: number;
    notes?: string;
    ru_block_expected_version?: number;
    kk_block_expected_version?: number;
    expected_version?: number;
  },
): Promise<WorkspaceDetail> {
  return requestJson(`${OO_API_PREFIX}/draft-workspaces/${workspaceId}/reconciliations`, {
    body: payload,
  });
}

export async function invalidateReconciliation(
  workspaceId: number,
  reconciliationId: number,
  payload: {
    invalidation_reason?: string;
    expected_version?: number;
    reconciliation_expected_version?: number;
  },
): Promise<WorkspaceDetail> {
  return requestJson(
    `${OO_API_PREFIX}/draft-workspaces/${workspaceId}/reconciliations/${reconciliationId}/invalidate`,
    { body: payload },
  );
}

export async function assignSigningAuthority(
  documentId: number,
  payload: {
    authority: PartyReference;
    authority_position_id?: number | null;
    authority_org_unit_id?: number | null;
    authority_basis?: string | null;
    expected_document_version: number;
  },
): Promise<SigningAuthorityResult> {
  return requestJson(`${OO_API_PREFIX}/documents/${documentId}/signing-authority`, { body: payload });
}

export async function validateReadyForSignature(
  documentId: number,
  expectedDocumentVersion?: number,
): Promise<SignatureReadiness> {
  return requestJson(`${OO_API_PREFIX}/documents/${documentId}/validate-ready-for-signature`, {
    body: { expected_document_version: expectedDocumentVersion },
  });
}

export async function markReadyForSignature(
  documentId: number,
  expectedDocumentVersion: number,
): Promise<ReadyForSignatureResult> {
  return requestJson(`${OO_API_PREFIX}/documents/${documentId}/ready-for-signature`, {
    body: { expected_document_version: expectedDocumentVersion },
  });
}

export async function returnToCreated(
  documentId: number,
  reason: string,
  expectedDocumentVersion: number,
): Promise<ReturnToCreatedResult> {
  return requestJson(`${OO_API_PREFIX}/documents/${documentId}/return-to-created`, {
    body: { reason, expected_document_version: expectedDocumentVersion },
  });
}

export function mapOoApiError(err: unknown, fallback: string): string {
  return mapOperationalOrdersApiError(err, fallback);
}

export function parseTranslationAssignments(detail: WorkspaceDetail): TranslationAssignment[] {
  return (detail.translation_assignments ?? []) as TranslationAssignment[];
}

export function parseContentConfirmations(detail: WorkspaceDetail): ContentConfirmation[] {
  return (detail.content_confirmations ?? []) as ContentConfirmation[];
}
