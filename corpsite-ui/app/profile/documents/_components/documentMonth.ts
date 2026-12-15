"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

const MONTH_PATTERN = /^\d{4}-(0[1-9]|1[0-2])$/;
export const DOCUMENT_MONTH_EVENT = "corpsite:document-month";

export const validDocumentMonth = (month: string | null): month is string =>
  !!month && MONTH_PATTERN.test(month);

export function readDocumentMonth(): string | null {
  const direct = new URLSearchParams(window.location.search).get("month");
  return validDocumentMonth(direct) ? direct : null;
}

type DocumentMonthPreference = { unit_id: number; month: string | null };

async function preferenceRequest(method: "GET" | "PUT", month?: string): Promise<DocumentMonthPreference> {
  const path = "/directory/cabinet-document-month";
  const response = await fetch(resolveApiUrl(path), {
    method,
    cache: "no-store",
    headers: buildHeaders({ Accept: "application/json", ...(month ? { "Content-Type": "application/json" } : {}) }),
    body: month ? JSON.stringify({ month }) : undefined,
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path });
  return result as DocumentMonthPreference;
}

export const getSavedDocumentMonth = () => preferenceRequest("GET");

let pendingSave: Promise<unknown> = Promise.resolve();

export function saveDocumentMonth(month: string): Promise<DocumentMonthPreference> {
  if (!validDocumentMonth(month)) return Promise.reject(new Error("Некорректный месяц."));
  const saving = pendingSave.catch(() => undefined).then(() => preferenceRequest("PUT", month));
  pendingSave = saving;
  return saving;
}

export function writeDocumentMonth(month: string): void {
  if (!validDocumentMonth(month)) return;
  const url = new URL(window.location.href);
  url.searchParams.set("month", month);
  if (url.href !== window.location.href) window.history.replaceState(window.history.state, "", url);
  window.dispatchEvent(new CustomEvent(DOCUMENT_MONTH_EVENT, { detail: month }));
}
