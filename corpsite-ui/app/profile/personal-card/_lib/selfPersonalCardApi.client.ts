"use client";

import { buildHeaders, handleAuthFailureIfNeeded, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import type {
  PprAdditionalProfileResponse,
  PprGeneralResponse,
  PprMaterializationResponse,
  PprSectionResponse,
} from "@/app/directory/personnel/_lib/pprQueryTypes";

export type SelfPersonalCard = {
  materialization: PprMaterializationResponse;
  general: PprGeneralResponse;
  sections: Record<string, PprSectionResponse>;
  additional: PprAdditionalProfileResponse;
};

export type SelfPersonalCardResponse =
  | { status: "READY"; card: SelfPersonalCard }
  | { status: "NO_EMPLOYEE_LINK" | "PERSON_NOT_LINKED" | "IDENTITY_AMBIGUOUS"; card: null };

export type SelfOperationalAssignment = {
  department_group_name: string | null;
  org_unit_name: string | null;
  position_name: string | null;
  operational_status: string | null;
  employment_rate: number | null;
  /** Full IIN is allowed only in this employee's self-service projection. */
  iin: string | null;
};

export type SelfCurrentAssignment = {
  assignment_id: number | null;
  department_group_name: string | null;
  org_unit_name: string;
  position_name: string;
  employment_type: string | null;
  operational_status: string | null;
  employment_rate: number | null;
  start_date: string | null;
  order_id: number | null;
};

export type SelfOperationalAssignmentResponse =
  | { status: "READY"; operational_assignment: SelfOperationalAssignment; assignments: SelfCurrentAssignment[] }
  | { status: "NO_EMPLOYEE_LINK" | "PERSON_NOT_LINKED" | "IDENTITY_AMBIGUOUS"; operational_assignment: null; assignments?: [] };

/**
 * The self-service API deliberately accepts no Employee or Person identifier.
 * Subject resolution happens exclusively on the server from the session user.
 */
export async function getMyPersonalCard(
  opts?: { signal?: AbortSignal },
): Promise<SelfPersonalCardResponse> {
  const path = "/api/ppr/me";
  const response = await fetch(resolveApiUrl(path), {
    method: "GET",
    headers: buildHeaders({ Accept: "application/json" }),
    cache: "no-store",
    signal: opts?.signal,
  });
  const body = await readJsonSafe(response);
  if (!response.ok) {
    const clearedLockedSession = handleAuthFailureIfNeeded(response.status, body);
    if (clearedLockedSession && typeof window !== "undefined") {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      window.location.assign(`/login?return_to=${encodeURIComponent(returnTo)}`);
    }
    throw toApiError(response.status, body, { method: "GET", url: path });
  }
  return body as SelfPersonalCardResponse;
}

/** ID-free photo read for the authenticated employee's resolved Person. */
export async function getMyPersonalCardPhoto(opts?: { signal?: AbortSignal }): Promise<Blob> {
  const path = "/api/ppr/me/photo";
  const response = await fetch(resolveApiUrl(path), {
    method: "GET", headers: buildHeaders({ Accept: "image/jpeg" }), cache: "no-store", signal: opts?.signal,
  });
  if (!response.ok) {
    const body = await readJsonSafe(response);
    throw toApiError(response.status, body, { method: "GET", url: path });
  }
  return response.blob();
}

/** ID-free operational Employee projection for the authenticated caller only. */
export async function getMyOperationalAssignment(
  opts?: { signal?: AbortSignal },
): Promise<SelfOperationalAssignmentResponse> {
  const path = "/api/ppr/me/operational-assignment";
  const response = await fetch(resolveApiUrl(path), {
    method: "GET",
    headers: buildHeaders({ Accept: "application/json" }),
    cache: "no-store",
    signal: opts?.signal,
  });
  const body = await readJsonSafe(response);
  if (!response.ok) {
    const clearedLockedSession = handleAuthFailureIfNeeded(response.status, body);
    if (clearedLockedSession && typeof window !== "undefined") {
      const returnTo = `${window.location.pathname}${window.location.search}${window.location.hash}`;
      window.location.assign(`/login?return_to=${encodeURIComponent(returnTo)}`);
    }
    throw toApiError(response.status, body, { method: "GET", url: path });
  }
  return body as SelfOperationalAssignmentResponse;
}

async function selfCommand<T>(path: string, method: "POST" | "PUT", body: object): Promise<T> {
  const response = await fetch(resolveApiUrl(path), { method, headers: buildHeaders({ Accept: "application/json", "Content-Type": "application/json" }), body: JSON.stringify(body), cache: "no-store" });
  const payload = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, payload, { method, url: path });
  return payload as T;
}

const commandId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
export const saveMyContacts = (body: object) => selfCommand("/api/ppr/me/contacts", "PUT", { command_id: commandId(), ...body });
export const saveMyForeignLanguages = (body: object) => selfCommand("/api/ppr/me/foreign-languages", "PUT", { command_id: commandId(), ...body });
export const addMyEducation = (record: object) => selfCommand("/api/ppr/me/education/records", "POST", { command_id: commandId(), record });
export const addMyExternalEmployment = (record: object, idempotencyCommandId = commandId()) => selfCommand("/api/ppr/me/employment-biography/records", "POST", { command_id: idempotencyCommandId, record });
export const supersedeMyExternalEmployment = (recordId: number, body: { expected_updated_at: string; replacement: object }, idempotencyCommandId = commandId()) => selfCommand(`/api/ppr/me/employment-biography/records/${recordId}/supersede`, "POST", { command_id: idempotencyCommandId, ...body });

export const getMyContacts = (opts?: { signal?: AbortSignal }) => selfGet<{ canonical: (Record<string, unknown> & { version?: number }) | null; fallback: Record<string, unknown> | null }>("/api/ppr/me/contacts", opts);
export const getMyForeignLanguages = (opts?: { signal?: AbortSignal }) => selfGet<{ foreign_languages: { language: string; proficiency: string }[]; updated_at: string | null }>("/api/ppr/me/foreign-languages", opts);

export type CardSection = "general" | "contacts" | "education" | "training" | "category" | "employment_biography" | "military" | "languages" | "awards";
export type CardDocument = { document_id: string; document_type: string; original_name: string;
  mime_type: "application/pdf" | "image/jpeg" | "image/png"; page_count: number };
export type CardRecordDocument = CardDocument & { section: "education" | "training" | "category"; record_id: number };
export const CARD_DOCUMENT_MAX_BYTES = 10 * 1024 * 1024;
export const CARD_DOCUMENT_SIZE_ERROR = "Максимальный размер документа — 10 МиБ.";
function checkCardDocumentSize(file: File): void {
  if (file.size > CARD_DOCUMENT_MAX_BYTES) throw new Error(CARD_DOCUMENT_SIZE_ERROR);
}
export type CardChangeRequest = {
  request_id: string; section: CardSection; request_kind: "addition" | "correction" | "deletion";
  record_id: number | null; current: Record<string, unknown>; proposed: Record<string, unknown>;
  approved_record_id?: number | null;
  status: "pending" | "approved" | "returned" | "withdrawn"; revision: number; reason: string;
  submitted_at: string; decided_at: string | null;
  current_document: CardDocument | null; proposed_document: CardDocument | null;
  request_document?: CardDocument | null;
};
export type CardProposal = {
  section: CardSection; request_kind: "addition" | "correction" | "deletion"; record_id?: number | null;
  expected_updated_at?: string | null; expected_version?: number | null; proposed: Record<string, unknown>;
};
export const getMyCardChangeRequests = () => selfGet<{ items: CardChangeRequest[] }>("/api/ppr/me/card-change-requests");
export type SelfMedicalSpecialty = { medical_specialty_id: number; name: string; name_kk: string | null };
export const getMyMedicalSpecialties = (query: string) =>
  selfGet<{ items: SelfMedicalSpecialty[]; total: number }>(`/api/ppr/me/medical-specialties?q=${encodeURIComponent(query)}`);
export const submitMyCardChangeRequest = (body: CardProposal) => selfCommand<CardChangeRequest>("/api/ppr/me/card-change-requests", "POST", body);
export const withdrawMyCardChangeRequest = (request: CardChangeRequest) =>
  selfCommand<CardChangeRequest>(`/api/ppr/me/card-change-requests/${request.request_id}/withdraw`, "POST", { expected_revision: request.revision });
export const resubmitMyCardChangeRequest = (request: CardChangeRequest, body: CardProposal,
  options?: { removeDocument?: boolean }) =>
  selfCommand<CardChangeRequest>(`/api/ppr/me/card-change-requests/${request.request_id}/resubmit`, "POST",
    { ...body, expected_revision: request.revision, ...(options?.removeDocument ? { remove_document: true } : {}) });
export const getMyCardDocuments = () => selfGet<{ items: CardRecordDocument[] }>("/api/ppr/me/card-documents");

export async function submitMyCardChangeRequestWithDocument(body: CardProposal, documentType: string, file: File,
                                                             retry?: CardChangeRequest | null): Promise<CardChangeRequest> {
  checkCardDocumentSize(file);
  const path = retry
    ? `/api/ppr/me/card-change-requests/${retry.request_id}/resubmit-with-document`
    : "/api/ppr/me/card-change-requests/with-document";
  const data = new FormData();
  data.set("payload", JSON.stringify(retry ? { ...body, expected_revision: retry.revision } : body));
  data.set("document_type", documentType);
  data.set("file", file);
  const response = await fetch(resolveApiUrl(path), {
    method: "POST", headers: buildHeaders({ Accept: "application/json" }), body: data, cache: "no-store",
  });
  if (response.status === 413) throw new Error(CARD_DOCUMENT_SIZE_ERROR);
  const payload = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, payload, { method: "POST", url: path });
  return payload as CardChangeRequest;
}

export async function submitMyRecordDocument(section: "education" | "training" | "category", recordId: number,
  documentType: string, file: File, details?: { documentNumber?: string; documentDate?: string },
  retry?: CardChangeRequest | null): Promise<CardChangeRequest> {
  checkCardDocumentSize(file);
  const path = "/api/ppr/me/card-change-requests/record-document";
  const data = new FormData();
  data.set("section", section); data.set("record_id", String(recordId));
  data.set("document_type", documentType); data.set("file", file);
  if (details?.documentNumber !== undefined) data.set("document_number", details.documentNumber);
  if (details?.documentDate !== undefined) data.set("document_date", details.documentDate);
  if (retry) { data.set("request_id", retry.request_id); data.set("expected_revision", String(retry.revision)); }
  const response = await fetch(resolveApiUrl(path), {
    method: "POST", headers: buildHeaders({ Accept: "application/json" }), body: data, cache: "no-store",
  });
  if (response.status === 413) throw new Error(CARD_DOCUMENT_SIZE_ERROR);
  const payload = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, payload, { method: "POST", url: path });
  return payload as CardChangeRequest;
}

/** Fetches with the session token; the source card stays open while the PDF or image opens in a new tab. */
export async function openCardDocumentInNewTab(documentId: string): Promise<void> {
  const tab = window.open("about:blank", "_blank");
  if (!tab) throw new Error("Разрешите открытие новой вкладки для просмотра документа.");
  const path = `/api/ppr/card-documents/${documentId}/open`;
  try {
    const response = await fetch(resolveApiUrl(path), {
      headers: buildHeaders({ Accept: "application/pdf,image/jpeg,image/png" }), cache: "no-store",
    });
    if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method: "GET", url: path });
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const viewer = tab.document.createElement(blob.type === "application/pdf" ? "iframe" : "img");
    viewer.setAttribute("src", url);
    if (blob.type === "application/pdf") viewer.setAttribute("title", "Документ PDF");
    viewer.style.cssText = "display:block;width:100%;height:100vh;border:0;object-fit:contain";
    tab.document.title = "Документ";
    tab.document.body.style.cssText = "margin:0;background:#f4f4f5";
    tab.document.body.replaceChildren(viewer);
    tab.opener = null;
  } catch (error) {
    tab.close();
    throw error;
  }
}

async function selfGet<T>(path: string, opts?: { signal?: AbortSignal }): Promise<T> {
  const response = await fetch(resolveApiUrl(path), { method: "GET", headers: buildHeaders({ Accept: "application/json" }), cache: "no-store", signal: opts?.signal });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "GET", url: path });
  return body as T;
}
