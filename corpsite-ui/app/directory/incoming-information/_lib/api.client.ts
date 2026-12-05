import { apiFetchJson } from "@/lib/api";

import type {
  IncomingDocumentDetail,
  IncomingDocumentListQuery,
  IncomingDocumentListResponse,
} from "./types";

export const INCOMING_INFORMATION_API_PREFIX = "/api/incoming-information";

export type RegistrationOption = { id: number; code?: string; label: string };
export type RegistrationOptions = {
  document_types: RegistrationOption[];
  receipt_channels: RegistrationOption[];
  org_units: RegistrationOption[];
};

export function getRegistrationOptions(): Promise<RegistrationOptions> {
  return apiFetchJson(`${INCOMING_INFORMATION_API_PREFIX}/reference-options`);
}

export function registerIncomingLetter(body: {
  received_at: string; document_type_id: number; receipt_channel_id: number;
  summary: string; sender_kind: "EXTERNAL_TEXT"; sender_text: string;
  addressee_kind: "TEXT"; addressee_text: string; registration_org_unit_id: number;
}): Promise<IncomingDocumentDetail> {
  return apiFetchJson(`${INCOMING_INFORMATION_API_PREFIX}/incoming-documents`, { method: "POST", body });
}

export function listLinkedMemos(documentId: number): Promise<{ items: Array<{
  id: number; subject: string; status: string; author_name: string; recipient_name: string;
}> }> {
  return apiFetchJson(`/api/internal-memos/by-incoming/${documentId}`);
}

export async function listIncomingDocuments(
  query: IncomingDocumentListQuery,
): Promise<IncomingDocumentListResponse> {
  return apiFetchJson<IncomingDocumentListResponse>(
    `${INCOMING_INFORMATION_API_PREFIX}/incoming-documents`,
    {
      query: {
        limit: query.limit,
        offset: query.offset,
      },
    },
  );
}

export async function getIncomingDocument(documentId: number): Promise<IncomingDocumentDetail> {
  return apiFetchJson<IncomingDocumentDetail>(
    `${INCOMING_INFORMATION_API_PREFIX}/incoming-documents/${documentId}`,
  );
}

export function incomingInformationErrorStatus(error: unknown): number {
  if (!error || typeof error !== "object" || !("status" in error)) return 0;
  const status = Number((error as { status?: unknown }).status);
  return Number.isFinite(status) ? status : 0;
}

export function incomingInformationErrorMessage(error: unknown, fallback: string): string {
  if (!error || typeof error !== "object" || !("message" in error)) return fallback;
  const message = String((error as { message?: unknown }).message ?? "").trim();
  return message || fallback;
}
