"use client";

import * as React from "react";
import { educationKindLabel } from "../_lib/pprCardPresentation";
import { formatPersonnelDayDateForDisplay } from "@/lib/personnelDayDate";
import CardDocumentOpenButton from "@/app/profile/personal-card/_components/CardDocumentOpenButton";
import type { CardDocument } from "@/app/profile/personal-card/_lib/selfPersonalCardApi.client";

export type CompareSection = "education" | "training" | "category" | "employment_biography" | "languages" | "awards";
export type CompareColumn = { key: string; label: string; date?: boolean };
export const cardCompareColumns: Record<CompareSection, CompareColumn[]> = {
  education: [
    { key: "education_kind", label: "Вид" }, { key: "institution_name", label: "Учебное заведение" },
    { key: "specialty", label: "Специальность" }, { key: "diploma_number", label: "Диплом №" },
    { key: "document_date", label: "Дата документа", date: true },
  ],
  training: [
    { key: "training_kind", label: "Вид обучения" }, { key: "title", label: "Наименование" },
    { key: "organization_name", label: "Организация" }, { key: "certificate_number", label: "Номер" },
    { key: "document_date", label: "Дата документа", date: true },
  ],
  category: [
    { key: "specialty", label: "Медицинская специальность" }, { key: "category", label: "Категория" },
    { key: "assigned_at", label: "Дата присвоения", date: true },
    { key: "document_number", label: "Номер сертификата" },
    { key: "document_date", label: "Дата документа", date: true },
  ],
  employment_biography: [
    { key: "record_kind", label: "Вид записи" }, { key: "employer_name", label: "Организация" },
    { key: "department_name", label: "Подразделение" }, { key: "position_title", label: "Должность" },
    { key: "started_at", label: "Дата начала", date: true }, { key: "ended_at", label: "Дата окончания", date: true },
    { key: "termination_reason", label: "Причина увольнения" }, { key: "notes", label: "Примечание" },
  ],
  languages: [{ key: "language", label: "Язык" }, { key: "proficiency", label: "Уровень владения" }],
  awards: [
    { key: "category", label: "Вид награды" }, { key: "name", label: "Наименование" },
    { key: "issued_by", label: "Кем выдана" }, { key: "awarded_at", label: "Дата награждения", date: true },
    { key: "document_number", label: "Номер документа" },
  ],
};
const extraColumns: Record<CompareSection, CompareColumn[]> = {
  education: [
    { key: "institution_type", label: "Тип учреждения" }, { key: "qualification", label: "Квалификация" },
    { key: "started_at", label: "Дата начала", date: true }, { key: "completed_at", label: "Дата окончания", date: true },
  ],
  training: [
    { key: "hours", label: "Часы" }, { key: "started_at", label: "Начало", date: true },
    { key: "completed_at", label: "Окончание", date: true },
  ],
  category: [],
  employment_biography: [],
  languages: [],
  awards: [],
};
const trainingLabels: Record<string, string> = {
  continuing_education: "Повышение квалификации", course: "Курс", seminar: "Семинар",
  master_class: "Мастер-класс", certificate: "Сертификация", other: "Другое",
};
const categoryLabels: Record<string, string> = { highest: "Высшая", first: "Первая", second: "Вторая" };
const institutionLabels: Record<string, string> = { university: "ВУЗ", college: "Колледж", other: "Другое", unknown: "Не указано" };
const documentLabels: Record<string, string> = {
  diploma: "Диплом", certificate: "Сертификат", completion_document: "Документ об окончании",
  qualification_document: "Документ о квалификации", other: "Другой документ",
  category_certificate: "Сертификат категории",
};

export function compareCellValue(section: CompareSection, column: CompareColumn, record: Record<string, unknown>): string {
  const raw = record[column.key];
  const value = String(raw ?? "").trim();
  if (!value) return "—";
  if (column.date) return formatPersonnelDayDateForDisplay(value, "document");
  if (column.key === "education_kind") return String(record.education_kind_name_ru || educationKindLabel(value));
  if (column.key === "training_kind") return trainingLabels[value] ?? value;
  if (column.key === "category" && section === "category") return categoryLabels[value] ?? value;
  if (column.key === "institution_type") return institutionLabels[value] ?? value;
  if (column.key === "record_kind" && section === "employment_biography") return {
    episode: "Эпизод трудовой деятельности", narrative_summary: "Сводная запись", attestation_none: "Нет стажа",
  }[value] ?? value;
  return value;
}

function DocumentCell({ document, section, record, testId }: {
  document: CardDocument | null; section: CompareSection; record: Record<string, unknown>; testId: string;
}) {
  if (!document) return <span data-testid={testId}>—</span>;
  const numberKey = section === "education" ? "diploma_number" : section === "training" ? "certificate_number" : "document_number";
  const number = String(record[numberKey] ?? "").trim();
  const date = compareCellValue(section, { key: "document_date", label: "Дата документа", date: true }, record);
  return <div data-testid={testId} className="space-y-1">
    <div className="break-all text-xs font-medium">{document.original_name}</div>
    <div className="text-xs text-zinc-600 dark:text-zinc-300">{documentLabels[document.document_type] ?? document.document_type}{number ? ` · № ${number}` : ""}{date !== "—" ? ` · ${date}` : ""}</div>
    <CardDocumentOpenButton document={document} label="Открыть документ" compact />
  </div>;
}

export default function CardRequestCompare({ requestId, section, requestKind, current, proposed, currentDocument, proposedDocument, actions }: {
  requestId: string; section: CompareSection; requestKind: "addition" | "correction" | "deletion";
  current: Record<string, unknown>; proposed: Record<string, unknown>;
  currentDocument: CardDocument | null; proposedDocument: CardDocument | null;
  actions?: React.ReactNode;
}) {
  const correction = requestKind !== "addition";
  const hasDocument = section === "education" || section === "training" || section === "category";
  const newDocument = requestKind === "deletion" ? null : proposedDocument ?? currentDocument;
  const cellClass = (column: CompareColumn, changed: boolean) => `px-2 py-2 align-top ${changed ? "bg-amber-100 font-semibold text-amber-950 dark:bg-amber-950/50 dark:text-amber-100" : ""}`;
  const changed = (column: CompareColumn) => compareCellValue(section, column, current) !== compareCellValue(section, column, proposed);
  const row = (kind: "current" | "proposed" | "new", record: Record<string, unknown>, document: CardDocument | null) =>
    <tr data-testid={`review-compare-${kind}-${requestId}`} className={kind === "current" ? "border-t bg-zinc-50 dark:bg-zinc-900/60" : "border-t border-zinc-200 dark:border-zinc-700"}>
      <th scope="row" className="whitespace-nowrap px-2 py-2 text-left text-xs font-semibold">{kind === "current" ? "Сейчас" : kind === "new" ? "Новая запись" : requestKind === "deletion" ? "Удалить запись" : "Предложено"}</th>
      {cardCompareColumns[section].map((column) => <td key={column.key} className={cellClass(column, kind === "proposed" && changed(column))}>
        {compareCellValue(section, column, record)}</td>)}
      {hasDocument && <td className={cellClass({ key: "document", label: "Документ" }, kind === "proposed" && currentDocument?.document_id !== newDocument?.document_id)}>
        <DocumentCell document={document} section={section} record={record} testId={kind === "current" ? `review-current-document-${requestId}` : `review-document-${requestId}`} />
      </td>}
      <td className="px-2 py-2">{kind === "current" ? "—" : actions ?? "—"}</td>
    </tr>;
  return <div className="mt-3 space-y-2">
    <div className="overflow-x-auto rounded border border-zinc-200 dark:border-zinc-700">
      <table className="w-full min-w-[1250px] table-fixed text-left text-xs" aria-label={`Сравнение записи: ${section}`}>
        <thead className="bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"><tr>
          <th className="w-24 px-2 py-2">Версия</th>
          {cardCompareColumns[section].map((column) => <th key={column.key} className="px-2 py-2">{column.label}</th>)}
          {hasDocument && <th className="w-44 px-2 py-2">Файл</th>}
          <th className="w-64 px-2 py-2">Действия</th>
        </tr></thead>
        <tbody>
          {correction && row("current", current, currentDocument)}
          {row(correction ? "proposed" : "new", proposed, newDocument)}
        </tbody>
      </table>
    </div>
    {extraColumns[section].length > 0 && <details className="text-xs">
      <summary className="cursor-pointer text-blue-700 dark:text-blue-300">Остальные реквизиты</summary>
      <dl className="mt-2 grid gap-2 sm:grid-cols-2">{extraColumns[section].map((column) => <div key={column.key} className="rounded border p-2">
        <dt className="font-semibold">{column.label}</dt>
        {correction && <dd>Сейчас: {compareCellValue(section, column, current)}</dd>}
        <dd className={correction && changed(column) ? "bg-amber-100 font-semibold dark:bg-amber-950/50" : ""}>
          {correction ? "Предложено" : "Новая запись"}: {compareCellValue(section, column, proposed)}</dd>
      </div>)}</dl>
    </details>}
  </div>;
}
