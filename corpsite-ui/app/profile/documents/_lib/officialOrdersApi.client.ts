"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type OfficialOrder = {
  document_id: number;
  number: string;
  date: string;
  title: string;
  issuer_org_unit_id: number;
  status: "PUBLISHED";
  pdf_url: string;
  signed_at: string | null;
  registered_at: string | null;
  published_at: string | null;
  effective_date: string | null;
  attachments: Array<{ id: number; name: string; content_type: string; byte_size: number; sha256: string }>;
};

export type OfficialOrderList = {
  items: OfficialOrder[];
  total: number;
  limit: number;
  offset: number;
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

const base = "/api/operational-orders/official-documents";

export function listOfficialOrders(q = "", offset = 0): Promise<OfficialOrderList> {
  const params = new URLSearchParams({ limit: "50", offset: String(offset) });
  if (q.trim()) params.set("q", q.trim());
  return get<OfficialOrderList>(`${base}?${params}`);
}

export function getOfficialOrder(id: number): Promise<OfficialOrder> {
  return get<OfficialOrder>(`${base}/${id}`);
}

export async function openOfficialOrderPdf(id: number): Promise<void> {
  const path = `${base}/${id}/pdf`;
  const response = await fetch(resolveApiUrl(path), {
    headers: buildHeaders({ Accept: "application/pdf" }),
    cache: "no-store",
  });
  if (!response.ok) {
    throw toApiError(response.status, await readJsonSafe(response), { method: "GET", url: path });
  }
  const blobUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = blobUrl;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}

export async function downloadOfficialOrderAttachment(documentId: number, attachmentId: number,
                                                      filename: string): Promise<void> {
  const path = `${base}/${documentId}/attachments/${attachmentId}/file`;
  const response = await fetch(resolveApiUrl(path), {
    headers: buildHeaders(), cache: "no-store",
  });
  if (!response.ok) {
    throw toApiError(response.status, await readJsonSafe(response), { method: "GET", url: path });
  }
  const blobUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = blobUrl;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
}
