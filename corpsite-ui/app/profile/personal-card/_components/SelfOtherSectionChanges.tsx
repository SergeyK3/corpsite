"use client";

import * as React from "react";
import { formatThrownError } from "@/lib/i18n";
import PersonnelDayDateField, { focusPersonnelDayDateField } from "@/lib/PersonnelDayDateField";
import { validatePersonnelDayDateInput } from "@/lib/personnelDayDate";
import { submitMyCardChangeRequest, resubmitMyCardChangeRequest, submitMyCardChangeRequestWithDocument,
  type CardChangeRequest, type CardRecordDocument, type CardSection } from "../_lib/selfPersonalCardApi.client";
import CardDocumentOpenButton from "./CardDocumentOpenButton";
import RecordDocumentAction from "./RecordDocumentAction";
import RecordDocumentStatus from "./RecordDocumentStatus";
import SelfMedicalSpecialtyPicker from "./SelfMedicalSpecialtyPicker";
import SelfCardProposalRow, { SelfCardFileCell } from "./SelfCardProposalRow";
import { cardCompareColumns, compareCellValue } from "@/app/directory/personnel/self-change-review/CardRequestCompare";

type Section = Extract<CardSection, "training" | "category" | "awards">;
type Field = { key: string; label: string; required?: boolean; type?: "date" | "number"; options?: { value: string; label: string }[] };
const fields: Record<Section, Field[]> = {
  training: [
    { key: "training_kind", label: "Вид обучения", required: true, options: [
      { value: "continuing_education", label: "Повышение квалификации" }, { value: "course", label: "Курс" },
      { value: "seminar", label: "Семинар" }, { value: "master_class", label: "Мастер-класс" },
      { value: "certificate", label: "Сертификация" }, { value: "other", label: "Другое" }] },
    { key: "title", label: "Наименование" },
    { key: "organization_name", label: "Организация" }, { key: "hours", label: "Часы", type: "number" },
    { key: "started_at", label: "Начало", type: "date" }, { key: "completed_at", label: "Окончание", type: "date" },
    { key: "certificate_number", label: "Номер сертификата" }, { key: "document_date", label: "Дата документа", type: "date" },
  ],
  category: [
    { key: "specialty", label: "Медицинская специальность", required: true },
    { key: "category", label: "Категория", required: true, options: [
      { value: "highest", label: "Высшая" }, { value: "first", label: "Первая" }, { value: "second", label: "Вторая" }] },
    { key: "assigned_at", label: "Дата присвоения", type: "date" },
    { key: "document_number", label: "Номер сертификата" },
    { key: "document_date", label: "Дата документа", type: "date" },
  ],
  awards: [
    { key: "category", label: "Вид награды", options: [
      "Государственная", "Ведомственная", "Почётная грамота", "Благодарность", "Нагрудный знак", "Медаль", "Другая"
    ].map((value) => ({ value, label: value })) },
    { key: "name", label: "Наименование", required: true }, { key: "issued_by", label: "Кем выдана" },
    { key: "awarded_at", label: "Дата награждения", type: "date" }, { key: "document_number", label: "Номер документа" },
  ],
};
const label: Record<Section, string> = { training: "Обучение и повышение квалификации", category: "Категория", awards: "Награды" };
const fieldClass = "mt-1 w-full rounded border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950";
export default function SelfOtherSectionChanges({ section, records, documents = [], version, requests, onSaved, onChanged }: {
  section: Section; records: Record<string, unknown>[]; version?: string | null;
  documents?: CardRecordDocument[]; requests: CardChangeRequest[]; onSaved: (accepted?: CardChangeRequest) => Promise<void>;
  onChanged: () => Promise<void>;
}) {
  const [selected, setSelected] = React.useState<{ record: Record<string, unknown>; id: number } | null | undefined>();
  const [retry, setRetry] = React.useState<CardChangeRequest | null>(null);
  const [values, setValues] = React.useState<Record<string, string>>({});
  const [medicalSpecialtyId, setMedicalSpecialtyId] = React.useState<number | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [file, setFile] = React.useState<File | null>(null);
  const [categoryFileIntent, setCategoryFileIntent] = React.useState<"keep" | "replace" | "remove">("keep");
  const [documentType, setDocumentType] = React.useState("");
  const [fileInputKey, setFileInputKey] = React.useState(0);
  const hasDocument = section === "training" || section === "category";
  const pendingAddition = requests.some((item) => item.request_kind === "addition" && item.status === "pending");
  async function remove(record: Record<string, unknown>, id: number) {
    const name = String(record.name ?? record.title ?? record.specialty ?? `Запись ${id}`);
    if (!window.confirm(`Удалить запись «${name}»? Она останется доступной до одобрения кадровиком.`)) return;
    setError("");
    try {
      const accepted = await submitMyCardChangeRequest({ section, request_kind: "deletion", record_id: id,
        expected_updated_at: section === "training" ? String(record.updated_at) : version || null, proposed: {} });
      await onSaved(accepted);
    } catch (caught) { setError(formatThrownError(caught, { fallback: "Не удалось отправить заявку на удаление." })); }
  }
  async function retryRequest(request: CardChangeRequest) {
    if (request.request_kind === "deletion") {
      const record = records.find((item, index) => (section === "training" ? Number(item.record_id) : index + 1) === request.record_id);
      if (!record) { setError("Действующая запись не найдена. Обновите карточку."); return; }
      open(record, request.record_id ?? undefined, request);
      return;
    }
    open(request.record_id ? records.find((record, index) => (section === "training" ? Number(record.record_id) : index + 1) === request.record_id) : undefined,
      request.record_id ?? undefined, request);
  }
  function open(record?: Record<string, unknown>, id?: number, request?: CardChangeRequest) {
    setSelected(record && id ? { record, id } : null);
    setRetry(request ?? null);
    const source = request?.proposed ?? record ?? {};
    setValues(Object.fromEntries(fields[section].map(({ key }) => [key, String(source[key] ?? "")])));
    setMedicalSpecialtyId(typeof source.medical_specialty_id === "number" ? source.medical_specialty_id : null);
    setFile(null); setFileInputKey((value) => value + 1);
    setCategoryFileIntent("keep");
    setDocumentType(request?.proposed_document?.document_type ??
      documents.find((item) => item.record_id === id)?.document_type ?? "");
    setError("");
  }
  function cancelEditor() {
    setSelected(undefined); setRetry(null); setFile(null);
    setCategoryFileIntent("keep"); setFileInputKey((value) => value + 1); setError("");
  }
  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (selected === undefined || busy) return;
    for (const field of retry?.request_kind === "deletion" ? [] : fields[section]) {
      if (field.type !== "date") continue;
      const message = validatePersonnelDayDateInput(values[field.key] ?? "");
      if (message) { setError(`${field.label}: ${message}`); focusPersonnelDayDateField(event.currentTarget, field.key); return; }
    }
    if (section === "category" && retry?.request_kind !== "deletion" && !medicalSpecialtyId && (!selected || values.specialty.trim() !== String(selected.record.specialty ?? "").trim())) {
      setError("Выберите медицинскую специальность из справочника."); return;
    }
    setBusy(true); setError("");
    try {
      const proposed = retry?.request_kind === "deletion" ? {} : { ...(section === "category" && selected ? selected.record : {}), ...Object.fromEntries(fields[section].map((field) => {
        const value = (values[field.key] ?? "").trim();
        return [field.key, field.type === "number" ? value ? Number(value) : null : value || (field.required ? "" : null)];
      })), ...(section === "category" ? { medical_specialty_id: medicalSpecialtyId } : {}) };
      const body = { section, request_kind: retry?.request_kind === "deletion" ? "deletion" as const : selected ? "correction" as const : "addition" as const,
        record_id: selected?.id ?? null,
        expected_updated_at: section === "training" ? selected?.record.updated_at as string | undefined : version || null,
        proposed };
      if (section === "training" && file && !documentType) { setError("Выберите тип подтверждающего документа."); return; }
      const removeCategoryFile = section === "category" && retry?.status === "returned" && categoryFileIntent === "remove";
      const accepted = (section === "training" || section === "category") && file && !removeCategoryFile
        ? await submitMyCardChangeRequestWithDocument(body, section === "category" ? "category_certificate" : documentType, file, retry)
        : retry ? await resubmitMyCardChangeRequest(retry, body, { removeDocument: removeCategoryFile }) : await submitMyCardChangeRequest(body);
      setSelected(undefined); setRetry(null); setFile(null); setCategoryFileIntent("keep");
      void onSaved(accepted).catch(() => setError("Заявка отправлена, но карточку пока не удалось обновить. Обновите страницу."));
    } catch (caught) { setError(formatThrownError(caught, { fallback: "Не удалось отправить заявку." })); }
    finally { setBusy(false); }
  }
  return <section className="space-y-3 rounded-xl border p-4" data-testid={`self-${section}-changes`}>
    <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-semibold">{label[section]}</h2>
      <button type="button" disabled={pendingAddition} className="rounded border border-blue-600 px-3 py-1.5 text-sm text-blue-700 disabled:opacity-50 dark:border-blue-400 dark:text-blue-300" onClick={() => open()}>Добавить запись</button></div>
    <p className="text-sm text-zinc-600 dark:text-zinc-400">Заявка поступит кадровику. Действующие сведения изменятся после одобрения.</p>
    {records.length === 0 && <p className="text-sm text-zinc-500">Сведений пока нет.</p>}
    <div className="overflow-x-auto"><table className="w-full min-w-[1050px] table-fixed text-left text-sm" aria-label={`Записи: ${label[section]}`}>
      <thead className="bg-zinc-50 text-xs text-zinc-600 dark:bg-zinc-800 dark:text-zinc-200"><tr>
        <th className="w-24 px-2 py-2 font-medium">Версия</th>
        {cardCompareColumns[section].map((column) => <th key={column.key} className="px-2 py-2 font-medium">{column.label}</th>)}
        {hasDocument && <th className="w-48 px-2 py-2 font-medium">Файл</th>}
        <th className="w-44 px-2 py-2 font-medium">{hasDocument ? "Статус документа" : "Статус"}</th>
        <th className="w-60 px-2 py-2 font-medium">Действия</th>
      </tr></thead><tbody>{records.flatMap((record, index) => {
        const id = section === "training" ? Number(record.record_id) : index + 1;
        const document = documents.find((item) => item.record_id === id);
        const pending = requests.some((item) => item.record_id === id && item.status === "pending");
        const latest = requests.find((item) => item.record_id === id && item.request_kind !== "addition");
        const proposal = latest && (latest.status === "pending" || latest.status === "returned") ? latest : null;
        const active = <tr key={id} data-testid={`self-${section}-record-${id}`} className="h-12 border-t border-zinc-200 align-middle dark:border-zinc-700">
          <th scope="row" className="px-2 py-2 text-left text-xs font-semibold">Сейчас</th>
          {cardCompareColumns[section].map((column) => { const value = compareCellValue(section, column, record);
            return <td key={column.key} className="break-words px-2 py-2" title={value}>{value}</td>; })}
          {hasDocument && <td className="px-2 py-2"><SelfCardFileCell document={document} />
            <RecordDocumentAction section={section === "category" ? "category" : "training"} recordId={id} record={record} document={document} requests={requests} onSaved={onSaved}
              onEditRecord={() => open(record, id)} hideOpenButton /></td>}
          <td className={`px-2 py-2 ${hasDocument && document ? "bg-lime-100/70 dark:bg-lime-950/35" : ""}`}>
            {hasDocument ? <RecordDocumentStatus status={{ label: document ? "Одобрен кадровиком" : "Нет документа" }} /> : "Действует"}</td>
          <td className="px-2 py-2"><div className="flex flex-wrap items-start gap-1">
            <button type="button" disabled={pending} className="whitespace-nowrap rounded border border-blue-600 px-1.5 py-1 text-[11px] text-blue-700 disabled:opacity-50" onClick={() => open(record, id)}>Изменить</button>
            <button type="button" disabled={pending} className="whitespace-nowrap rounded border border-rose-500 px-1.5 py-1 text-[11px] text-rose-700 disabled:opacity-50" onClick={() => void remove(record, id)}>Удалить</button>
          </div></td>
        </tr>;
        return proposal ? [active, <SelfCardProposalRow key={proposal.request_id} section={section} request={proposal} onRetry={(item) => void retryRequest(item)} onChanged={onChanged} />] : [active];
      })}
      {requests.filter((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")).map((item) =>
        <SelfCardProposalRow key={item.request_id} section={section} request={item} onRetry={(entry) => void retryRequest(entry)} onChanged={onChanged} />)}
      {records.length === 0 && !requests.some((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")) &&
        <tr><td colSpan={cardCompareColumns[section].length + (hasDocument ? 4 : 3)} className="px-2 py-3 text-zinc-500">Записей пока нет.</td></tr>}
      </tbody></table></div>
    {selected !== undefined && <form onSubmit={(event) => void send(event)} className="rounded border border-blue-300 p-4" data-testid={`${section}-record-editor`}>
      <h3 className="font-semibold">{retry?.status === "returned" ? "Редактирование заявки" : selected ? "Изменить запись" : "Добавить запись"}</h3>
      {retry?.status === "returned" && retry.reason && <p className="mt-2 rounded border border-rose-300 bg-rose-50 p-2 text-sm text-rose-900">Комментарий кадровика: {retry.reason}</p>}
      {retry?.request_kind === "deletion" && <p className="mt-3">Удаление записи «{String(selected?.record.name ?? selected?.record.title ?? selected?.record.specialty ?? selected?.id ?? "")}» будет повторно отправлено кадровику после нажатия кнопки ниже.</p>}
      {retry?.request_kind !== "deletion" && <div className="mt-3 grid gap-3 sm:grid-cols-2">{fields[section].map((field) => <label key={field.key} className="text-sm">{field.label}
        {section === "category" && field.key === "specialty"
          ? <SelfMedicalSpecialtyPicker value={values.specialty ?? ""} selectedId={medicalSpecialtyId}
              legacy={Boolean(selected && !selected.record.medical_specialty_id)}
              onChange={(value, id) => { setValues((old) => ({ ...old, specialty: value })); setMedicalSpecialtyId(id); }} />
          : field.options ? <select required={field.required} className={fieldClass} value={values[field.key] ?? ""} onChange={(event) => setValues((old) => ({ ...old, [field.key]: event.target.value }))}>
          <option value="">Выберите значение</option>{field.options.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select>
          : field.type === "date" ? <PersonnelDayDateField label="" fieldName={field.key} value={values[field.key] ?? ""} onChange={(value) => setValues((old) => ({ ...old, [field.key]: value }))} inputClassName={fieldClass} />
          : <input required={field.required} type={field.type ?? "text"} className={fieldClass} value={values[field.key] ?? ""} onChange={(event) => setValues((old) => ({ ...old, [field.key]: event.target.value }))} />}
      </label>)}</div>}
      {section === "training" && retry?.request_kind !== "deletion" && <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-sm">Тип подтверждающего документа
          <select data-testid="training-document-type" className={fieldClass} value={documentType} onChange={(event) => setDocumentType(event.target.value)}>
            <option value="">Выберите тип</option><option value="certificate">Сертификат</option>
            <option value="completion_document">Документ об окончании</option>
            <option value="qualification_document">Документ о квалификации</option><option value="other">Другое</option>
          </select>
        </label>
        <label className="text-sm">Загрузить подтверждающий документ (PDF, JPEG или PNG)
          <input key={fileInputKey} data-testid="training-document-file" type="file"
            accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" className={fieldClass}
            onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
        </label>
        {retry?.proposed_document && <p className="text-sm text-zinc-600">Файл заявки: {retry.proposed_document.original_name}. Выберите новый файл, чтобы заменить его.</p>}
      </div>}
      {section === "category" && retry?.status === "returned" && retry.request_kind !== "deletion" ? <fieldset data-testid="returned-category-file" className="mt-3 rounded border border-zinc-300 p-3">
        <legend className="px-1 font-medium">Прикреплённый файл</legend>
        {retry.request_document ? <div className="flex flex-wrap items-center gap-3 text-sm">
          <span data-testid="category-attached-file-name" className={categoryFileIntent === "remove" ? "line-through" : ""}>{retry.request_document.original_name}</span>
          <CardDocumentOpenButton document={retry.request_document} label="Просмотреть" compact />
        </div> : <p className="text-sm text-zinc-600">Нет прикреплённого файла.</p>}
        {categoryFileIntent === "remove" && <p className="mt-2 text-sm text-rose-700">Файл будет удалён из заявки после отправки. Действующий документ записи сохранится.</p>}
        {file && <p className="mt-2 text-sm">Новый файл: {file.name}</p>}
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" className="rounded border border-blue-600 px-3 py-1 text-sm text-blue-700" onClick={() => setCategoryFileIntent("replace")}>{retry.request_document ? "Заменить файл" : "Прикрепить файл"}</button>
          {(retry.request_document || file) && <button type="button" className="rounded border border-rose-500 px-3 py-1 text-sm text-rose-700" onClick={() => { setCategoryFileIntent("remove"); setFile(null); setFileInputKey((value) => value + 1); }}>Удалить файл</button>}
          {categoryFileIntent === "remove" && <button type="button" className="rounded border px-3 py-1 text-sm" onClick={() => setCategoryFileIntent("keep")}>Отменить удаление файла</button>}
        </div>
        {categoryFileIntent !== "remove" && <label className="mt-2 block text-sm">Новый файл (необязательно)
          <input key={fileInputKey} data-testid="category-document-file" type="file"
            accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" className={fieldClass}
            onChange={(event) => { const chosen = event.target.files?.[0] ?? null; setFile(chosen); setCategoryFileIntent(chosen ? "replace" : "keep"); }} />
        </label>}
        <p className="mt-2 text-xs text-zinc-600">Если новый файл не выбран, при отправке сохранится прежнее вложение. Для этой заявки документ не обязателен.</p>
      </fieldset> : section === "category" && retry?.request_kind !== "deletion" && <label className="mt-3 block text-sm">Загрузить сертификат (PDF, JPEG или PNG)
        <input key={fileInputKey} data-testid="category-document-file" type="file"
          accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" className={fieldClass}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
      </label>}
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <div className="mt-4 flex gap-2"><button type="submit" disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">{busy ? "Отправляем…" : "Сохранить и отправить кадровику"}</button>
        <button type="button" className="rounded border px-4 py-2 text-sm" onClick={cancelEditor}>Отмена</button></div>
    </form>}
  </section>;
}
