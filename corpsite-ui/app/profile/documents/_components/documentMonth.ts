"use client";

const MONTH_PATTERN = /^\d{4}-(0[1-9]|1[0-2])$/;
const KEY = "corpsite-timesheet-month";
export const DOCUMENT_MONTH_EVENT = "corpsite:document-month";

export function readDocumentMonth(): string | null {
  const direct = new URLSearchParams(window.location.search).get("month");
  if (direct && MONTH_PATTERN.test(direct)) return direct;
  const recent = window.sessionStorage.getItem(KEY);
  return recent && MONTH_PATTERN.test(recent) ? recent : null;
}

export function writeDocumentMonth(month: string): void {
  if (!MONTH_PATTERN.test(month)) return;
  const url = new URL(window.location.href);
  url.searchParams.set("month", month);
  if (url.href !== window.location.href) window.history.replaceState(window.history.state, "", url);
  window.sessionStorage.setItem(KEY, month);
  window.dispatchEvent(new CustomEvent(DOCUMENT_MONTH_EVENT, { detail: month }));
}
