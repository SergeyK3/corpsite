"use client";

import * as React from "react";
import { formatThrownError } from "@/lib/i18n";
import PersonnelDayDateField, { focusPersonnelDayDateField } from "@/lib/PersonnelDayDateField";
import { validatePersonnelDayDateInput } from "@/lib/personnelDayDate";
import { submitMyRecordDocument, type CardChangeRequest, type CardRecordDocument } from "../_lib/selfPersonalCardApi.client";
import { latestDocumentRequest } from "../_lib/cardDocumentStatus";
import CardDocumentOpenButton from "./CardDocumentOpenButton";

type Section = "education" | "training" | "category";
const inputClass = "mt-1 w-full rounded border border-zinc-300 bg-white px-3 py-2 text-sm";
const categoryLabels: Record<string, string> = { highest: "Высшая", first: "Первая", second: "Вторая" };

export default function RecordDocumentAction({ section, recordId, record, document, requests, onSaved, onEditRecord, hideOpenButton = false }: {
  section: Section; recordId: number; record: Record<string, unknown>; document?: CardRecordDocument;
  requests: CardChangeRequest[]; onSaved: (accepted?: CardChangeRequest) => Promise<void>; onEditRecord?: () => void;
  hideOpenButton?: boolean;
}) {
  const [expanded, setExpanded] = React.useState(false);
  const [file, setFile] = React.useState<File | null>(null);
  const [documentType, setDocumentType] = React.useState(document?.document_type ?? "certificate");
  const [documentNumber, setDocumentNumber] = React.useState(String(record.document_number ?? ""));
  const [documentDate, setDocumentDate] = React.useState(String(record.document_date ?? ""));
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const pending = requests.some((item) => item.record_id === recordId && item.status === "pending");
  const latest = latestDocumentRequest(requests, recordId);
  const retry = latest?.status === "returned" && latest.proposed_document?.document_id !== latest.current_document?.document_id ? latest : null;

  function show() {
    setDocumentType(document?.document_type ?? "certificate");
    setDocumentNumber(String(record.document_number ?? ""));
    setDocumentDate(String(record.document_date ?? ""));
    setFile(null); setError(""); setExpanded(true);
  }
  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    if (section === "category") {
      const message = validatePersonnelDayDateInput(documentDate);
      if (message) { setError(`Дата документа: ${message}`); focusPersonnelDayDateField(event.currentTarget, "document_date"); return; }
    }
    setBusy(true); setError("");
    try {
      const accepted = await submitMyRecordDocument(section, recordId,
        section === "education" ? "diploma" : section === "category" ? "category_certificate" : documentType,
        file, section === "category" ? { documentNumber, documentDate } : undefined, retry);
      setExpanded(false); setFile(null);
      void onSaved(accepted).catch(() => setError("Документ отправлен, но карточку пока не удалось обновить. Обновите страницу."));
    } catch (caught) {
      setError(formatThrownError(caught, { fallback: "Не удалось отправить документ." }));
    } finally { setBusy(false); }
  }
  return <div className={expanded ? "flex w-[320px] shrink-0 flex-wrap items-start gap-1" : "inline-flex shrink-0 flex-nowrap items-start gap-0.5"}
    data-testid={`record-document-${section}-${recordId}`}>
    {document && !hideOpenButton && <CardDocumentOpenButton document={document} label="Просмотреть документ" compact />}
    <button type="button" disabled={pending || busy} onClick={show}
      className="whitespace-nowrap rounded border border-blue-600 px-1.5 py-1 text-[11px] text-blue-700 disabled:opacity-50 dark:border-blue-400 dark:text-blue-300">
      {document ? "Заменить документ" : "Загрузить документ"}
    </button>
    {expanded && <form onSubmit={(event) => void send(event)} className="w-full rounded border border-blue-300 p-3">
      {section === "category" && <div className="mt-2 text-sm">
        <p><strong>Медицинская специальность:</strong> {String(record.specialty ?? "—")}</p>
        <p><strong>Категория:</strong> {categoryLabels[String(record.category)] ?? String(record.category ?? "—")}</p>
        {onEditRecord && <button type="button" className="mt-1 text-blue-700 underline" onClick={() => { setExpanded(false); onEditRecord(); }}>Изменить эту запись</button>}
      </div>}
      <p className="text-sm">Реквизиты записи возьмём из действующей карточки.</p>
      {section === "training" && <label className="mt-2 block text-sm">Тип документа
        <select data-testid="record-document-type" className={inputClass} value={documentType}
          onChange={(event) => setDocumentType(event.target.value)}>
          <option value="certificate">Сертификат</option>
          <option value="completion_document">Документ об окончании</option>
          <option value="qualification_document">Документ о квалификации</option>
          <option value="other">Другой документ</option>
        </select>
      </label>}
      {section === "category" && <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <label className="text-sm">Номер сертификата<input className={inputClass} value={documentNumber}
          onChange={(event) => setDocumentNumber(event.target.value)} /></label>
        <PersonnelDayDateField label="Дата документа" fieldName="document_date" value={documentDate}
          onChange={setDocumentDate} className="text-sm" inputClassName={inputClass} />
      </div>}
      <label className="mt-2 block text-sm">Файл (PDF, JPEG или PNG)
        <input data-testid={`record-document-file-${section}-${recordId}`} required type="file"
          accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" className={inputClass}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
      </label>
      {retry?.reason && <p className="mt-2 text-sm">Комментарий кадровика: {retry.reason}</p>}
      {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
      <div className="mt-3 flex gap-2">
        <button type="submit" disabled={busy || !file} className="rounded bg-blue-700 px-3 py-1.5 text-sm text-white disabled:opacity-50">{busy ? "Отправляем…" : "Сохранить и отправить кадровику"}</button>
        <button type="button" className="rounded border px-3 py-1.5 text-sm" onClick={() => setExpanded(false)}>Отмена</button>
      </div>
    </form>}
  </div>;
}
