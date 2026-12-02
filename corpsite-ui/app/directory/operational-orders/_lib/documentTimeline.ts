import type { DocumentDetail } from "./types";
import { documentStatusLabel } from "./status";

export type DocumentTimelineStepState = "completed" | "current" | "future" | "deferred";
export type DocumentTimelineStep = {
  id: string;
  label: string;
  state: DocumentTimelineStepState;
  note?: string;
};

function todayInQyzylorda(): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Qyzylorda",
  }).formatToParts(new Date());
  const part = (key: string) => parts.find(item => item.type === key)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

function date(value: string | null | undefined): string {
  return value ? value.slice(0, 10).split("-").reverse().join(".") : "Не указана";
}

export function buildDocumentLifecycleTimeline(detail: DocumentDetail, today = todayInQyzylorda()): DocumentTimelineStep[] {
  const doc = detail.document;
  const signed = ["SIGNED", "REGISTERED", "PUBLISHED"].includes(doc.status);
  const registered = ["REGISTERED", "PUBLISHED"].includes(doc.status);
  const published = doc.status === "PUBLISHED";
  const effective = doc.effective_date;
  return [
    { id: "created", label: "Рабочий проект", state: signed ? "completed" : "current" },
    { id: "signed", label: "Подписан", state: signed ? "completed" : "future",
      note: signed ? date(doc.signed_at) : undefined },
    { id: "registered", label: "Зарегистрирован", state: registered ? "completed" : "future",
      note: registered ? `${doc.registration_number || "Без номера"} · ${date(doc.registration_date)}` : undefined },
    { id: "published", label: "Опубликован", state: published ? "completed" : "future",
      note: published ? date(doc.published_at) : undefined },
    { id: "effective", label: "Вступление в силу",
      state: !effective ? "deferred" : effective > today ? "future" : "completed",
      note: !effective ? "Не указана" : effective > today
        ? `Вступит в силу с ${date(effective)}` : `Вступил в силу ${date(effective)}` },
  ];
}

export function documentTimelineStatusHint(status: string): string {
  if (status === "CREATED" || status === "READY_FOR_SIGNATURE") return "Рабочий проект";
  return documentStatusLabel(status);
}
