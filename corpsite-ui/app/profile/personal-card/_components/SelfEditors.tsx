"use client";

import {useEducationProgramKinds,programKindOptions} from "@/app/directory/personnel/_lib/educationProgramKinds";
import { FormEvent, useEffect, useRef, useState } from "react";

import { formatThrownError } from "@/lib/i18n";
import PersonnelDayDateField, { focusPersonnelDayDateField } from "@/lib/PersonnelDayDateField";
import { validatePersonnelDayDateInput } from "@/lib/personnelDayDate";
import {
  displayForeignLanguageLevel,
  foreignLanguageLevelForEditor,
  FOREIGN_LANGUAGE_LEVELS,
  type ForeignLanguageLevel,
} from "../_lib/foreignLanguageDisplay";
import {
  getMyContacts,
  getMyForeignLanguages,
  saveMyContacts,
  submitMyCardChangeRequest,
  resubmitMyCardChangeRequest,
  submitMyCardChangeRequestWithDocument,
  type CardChangeRequest,
} from "../_lib/selfPersonalCardApi.client";
import SelfCardProposalRow from "./SelfCardProposalRow";
import { cardCompareColumns, compareCellValue } from "@/app/directory/personnel/self-change-review/CardRequestCompare";

type EditorProps = { onSaved: (accepted?: CardChangeRequest) => Promise<void>; retry?: CardChangeRequest | null; disabled?: boolean };
type StringRecord = Record<string, string>;

const inputClassName =
  "mt-1 h-11 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-base text-slate-900 shadow-sm outline-none transition focus:border-blue-600 focus:ring-2 focus:ring-blue-100";
const selectClassName = inputClassName;

function apiErrorMessage(error: unknown, labels: Record<string, string>) {
  const candidate = error as { status?: number; message?: string; details?: { detail?: Array<{ loc?: unknown[]; msg?: string }> } };
  if (candidate?.status === 409) return "Данные изменились. Обновите карточку и повторите.";
  const issue = candidate?.details?.detail?.[0];
  const location = Array.isArray(issue?.loc) ? issue.loc[issue.loc.length - 1] : undefined;
  if (typeof location === "string" && labels[location] && issue?.msg) {
    return `Поле «${labels[location]}»: ${issue.msg.replace(/^Value error,\s*/i, "")}`;
  }
  return formatThrownError(error, { fallback: "Не удалось сохранить изменения." });
}

function valuesEqual(left: StringRecord, right: StringRecord) {
  const keys = new Set([...Object.keys(left), ...Object.keys(right)]);
  return [...keys].every((key) => (left[key] ?? "") === (right[key] ?? ""));
}

function useDraft<T extends StringRecord>(initial: T) {
  const [saved, setSaved] = useState<T>(initial);
  const [values, setValues] = useState<T>(initial);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dirty = !valuesEqual(values, saved);

  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty]);

  return {
    saved,
    values,
    editing,
    error,
    dirty,
    begin: () => { setError(null); setEditing(true); },
    change: (key: keyof T, value: string) => setValues((current) => ({ ...current, [key]: value })),
    replace: (next: T) => { setSaved(next); setValues(next); },
    cancel: () => {
      if (dirty && !window.confirm("Отменить несохранённые изменения?")) return;
      setValues(saved);
      setError(null);
      setEditing(false);
    },
    fail: (message: string) => setError(message),
    finish: () => { setSaved(values); setError(null); setEditing(false); },
  };
}

function EditorCard({ children, testId }: { children: React.ReactNode; testId: string }) {
  return <section data-testid={testId} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6">{children}</section>;
}

function EditorActions({ editing, dirty, busy = false, onEdit, onCancel, editLabel = "Внести изменения" }: {
  editing: boolean;
  dirty: boolean;
  busy?: boolean;
  onEdit: () => void;
  onCancel: () => void;
  editLabel?: string;
}) {
  if (!editing) {
    return <button type="button" className="rounded-md border border-blue-600 px-4 py-2 text-base font-medium text-blue-700 hover:bg-blue-50" onClick={onEdit}>{editLabel}</button>;
  }
  return <>
    {dirty && <p role="alert" className="mb-4 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-base text-amber-950">Есть несохранённые изменения</p>}
    <div className="flex flex-wrap gap-3">
      <button type="submit" disabled={busy} className="rounded-md bg-blue-600 px-4 py-2 text-base font-medium text-white hover:bg-blue-700 disabled:opacity-50">{busy ? "Отправляем…" : "Сохранить и отправить кадровику"}</button>
      <button type="button" disabled={busy} className="rounded-md border border-slate-400 px-4 py-2 text-base font-medium text-slate-800 hover:bg-slate-50" onClick={onCancel}>Отмена</button>
    </div>
  </>;
}

function TextField({ label, value, onChange, type = "text", required = false }: {
  label: string; value: string; onChange: (value: string) => void; type?: string; required?: boolean;
}) {
  return <label className="block text-base font-medium text-slate-800">{label}
    <input type={type} required={required} value={value} onChange={(event) => onChange(event.target.value)} className={inputClassName} />
  </label>;
}

export function ContactsEditor({ onSaved, retry, disabled }: EditorProps) {
  const draft = useDraft({ mobile_phone: "", email: "", registration_address: "", residence_address: "" });
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [version, setVersion] = useState<number | null>(null);
  const labels = { mobile_phone: "Мобильный телефон", email: "Email", registration_address: "Адрес регистрации", residence_address: "Адрес проживания" };

  const load = async () => {
    try {
      const response = await getMyContacts();
      const source = (retry?.section === "contacts" ? retry.proposed : response.canonical ?? response.fallback ?? {}) as Record<string, unknown>;
      const text = (key: string) => typeof source[key] === "string" ? source[key] : "";
      draft.replace({
        mobile_phone: text("mobile_phone"), email: text("email"),
        registration_address: text("registration_address"), residence_address: text("residence_address"),
      });
      setVersion(typeof response.canonical?.version === "number" ? response.canonical.version : 0);
      setLoadError(false);
    } catch {
      setLoadError(true);
    }
  };
  useEffect(() => { void load(); }, []); // initial self-only fetch
  useEffect(() => { if (retry?.section === "contacts") {
    draft.replace(Object.fromEntries(Object.keys(draft.values).map((key) => [key, String(retry.proposed[key] ?? "")])) as typeof draft.values);
    draft.begin();
  } }, [retry?.request_id]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    try {
      if (retry) await resubmitMyCardChangeRequest(retry, { section: "contacts", request_kind: "correction", expected_version: version, proposed: draft.values });
      else await saveMyContacts({ ...draft.values, expected_version: version });
      draft.finish();
      void onSaved().catch(() => draft.fail("Заявка отправлена, но карточку пока не удалось обновить. Обновите страницу."));
    } catch (error) { draft.fail(apiErrorMessage(error, labels)); }
    finally { setBusy(false); }
  };
  return <EditorCard testId="self-contacts-editor">
    <h2 className="mb-4 text-xl font-semibold text-slate-900">Контакты</h2>
    {loadError && <p role="alert" className="mb-4 text-sm text-red-700">Контактные сведения не удалось загрузить. Обновите страницу и повторите.</p>}
    <form onSubmit={submit} className="space-y-4">
      {draft.editing && <div className="grid gap-4 md:grid-cols-2">
        <TextField label="Мобильный телефон" value={draft.values.mobile_phone} onChange={(value) => draft.change("mobile_phone", value)} />
        <TextField label="Email" type="email" value={draft.values.email} onChange={(value) => draft.change("email", value)} />
        <TextField label="Адрес регистрации" value={draft.values.registration_address} onChange={(value) => draft.change("registration_address", value)} />
        <TextField label="Адрес проживания" value={draft.values.residence_address} onChange={(value) => draft.change("residence_address", value)} />
      </div>}
      {draft.error && <p role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-red-900">{draft.error}</p>}
      {!disabled && !loadError && <EditorActions editing={draft.editing} dirty={draft.dirty} busy={busy} onEdit={draft.begin} onCancel={draft.cancel} />}
    </form>
  </EditorCard>;
}

const institutionTypes = [["university", "ВУЗ"], ["college", "Колледж"], ["other", "Другое"], ["unknown", "Не указано"]];

export function EducationEditor({ onSaved, retry, disabled, editRecord, editSignal = 0, addSignal = 0, onAddHandled }: EditorProps & { editRecord?: Record<string, unknown> | null; editSignal?: number; addSignal?: number; onAddHandled?: () => void }) {
  const programKinds=useEducationProgramKinds();
  const draft = useDraft({ education_kind: "basic", institution_type: "university", institution_name: "", specialty: "", qualification: "", started_at: "", completed_at: "", diploma_number: "", document_date: "" });
  const [diploma, setDiploma] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const submitting = useRef(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!draft.editing) setDiploma(null); }, [draft.editing]);
  const labels = { institution_name: "Учебное заведение", specialty: "Специальность", completed_at: "Дата окончания" };
  useEffect(() => {
    const source = retry?.section === "education" ? retry.proposed : editRecord;
    if (!source) return;
    draft.replace(Object.fromEntries(Object.keys(draft.values).map((key) => [key, String(source[key] ?? "")])) as typeof draft.values);
    draft.begin();
  }, [retry?.request_id, editRecord?.record_id, editSignal]);
  useEffect(() => {
    if (!addSignal) return;
    draft.replace({ education_kind: "", institution_type: "university", institution_name: "", specialty: "",
      qualification: "", started_at: "", completed_at: "", diploma_number: "", document_date: "" });
    draft.begin();
    onAddHandled?.();
  }, [addSignal]);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    for (const [key, label] of [["started_at", "Дата начала"], ["completed_at", "Дата окончания"], ["document_date", "Дата документа"]] as const) {
      const message = validatePersonnelDayDateInput(draft.values[key]);
      if (message) { draft.fail(`${label}: ${message}`); focusPersonnelDayDateField(event.currentTarget, key); return; }
    }
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    try {
      const proposed = Object.fromEntries(Object.entries(draft.values).map(([key, value]) =>
        [key, value || (key === "education_kind" ? "" : null)]));
      const body = { section: "education" as const, request_kind: editRecord ? "correction" as const : "addition" as const,
        record_id: editRecord ? Number(editRecord.record_id) : null,
        expected_updated_at: editRecord ? String(editRecord.updated_at) : null, proposed };
      const accepted = diploma ? await submitMyCardChangeRequestWithDocument(body, "diploma", diploma, retry)
        : retry ? await resubmitMyCardChangeRequest(retry, body) : await submitMyCardChangeRequest(body);
      setDiploma(null); setFileInputKey((value) => value + 1);
      draft.finish();
      void onSaved(accepted).catch(() => { /* The request was accepted; a later reload will refresh the card. */ });
    } catch (error) { draft.fail(apiErrorMessage(error, labels)); }
    finally { submitting.current = false; setBusy(false); }
  };
  if (!draft.editing) return null;
  return <EditorCard testId="self-education-editor">
    <h2 className="mb-4 text-xl font-semibold text-slate-900">Образование</h2>
    {retry?.status === "returned" && <p data-testid="education-return-reason" className="mb-4 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-sm text-rose-900">
      Комментарий кадровика: {retry.reason}
    </p>}
    <form onSubmit={submit} className="space-y-4">
      {draft.editing && <div className="grid gap-4 md:grid-cols-2">
        <label className="block text-base font-medium text-slate-800">Вид образования<select required className={selectClassName} value={draft.values.education_kind} onChange={(e) => draft.change("education_kind", e.target.value)}><option value="">Выберите вид</option>{programKindOptions(programKinds.items, draft.values.education_kind).map(({value,label}) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label className="block text-base font-medium text-slate-800">Тип учреждения<select className={selectClassName} value={draft.values.institution_type} onChange={(e) => draft.change("institution_type", e.target.value)}>{institutionTypes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <TextField required label="Учебное заведение" value={draft.values.institution_name} onChange={(value) => draft.change("institution_name", value)} />
        <TextField label="Специальность" value={draft.values.specialty} onChange={(value) => draft.change("specialty", value)} />
        <TextField label="Квалификация" value={draft.values.qualification} onChange={(value) => draft.change("qualification", value)} />
        <TextField label="Номер диплома" value={draft.values.diploma_number} onChange={(value) => draft.change("diploma_number", value)} />
        <PersonnelDayDateField label="Дата начала" fieldName="started_at" value={draft.values.started_at} onChange={(value) => draft.change("started_at", value)} inputClassName={inputClassName} />
        <PersonnelDayDateField label="Дата окончания" fieldName="completed_at" value={draft.values.completed_at} onChange={(value) => draft.change("completed_at", value)} inputClassName={inputClassName} />
        <PersonnelDayDateField label="Дата документа" fieldName="document_date" value={draft.values.document_date} onChange={(value) => draft.change("document_date", value)} inputClassName={inputClassName} />
        <label className="block text-base font-medium text-slate-800">Загрузить диплом (PDF, JPEG или PNG)
          <input key={fileInputKey} data-testid="education-diploma-file" type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
            className={inputClassName} onChange={(event) => setDiploma(event.target.files?.[0] ?? null)} />
        </label>
      </div>}
      {draft.editing && retry?.proposed_document && <p className="text-sm text-slate-600">Файл заявки: {retry.proposed_document.original_name}. Выберите новый файл, чтобы заменить его.</p>}
      {draft.error && <p role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-red-900">{draft.error}</p>}
      {!disabled && <EditorActions editing={draft.editing} dirty={draft.dirty} busy={busy} onEdit={draft.begin} onCancel={draft.cancel} editLabel="Добавить запись" />}
    </form>
  </EditorCard>;
}

const languages = ["Казахский", "Русский", "Английский", "Немецкий", "Французский", "Китайский", "Турецкий", "Арабский", "Узбекский", "Кыргызский", "Корейский", "Испанский", "Другой"];
const levels = FOREIGN_LANGUAGE_LEVELS;

export function LanguagesEditor({ onSaved, retry, disabled, initialItems = [], requests = [], onRetry, onChanged }: EditorProps & {
  initialItems?: { language: string; proficiency: string }[]; requests?: CardChangeRequest[];
  onRetry?: (request: CardChangeRequest) => void; onChanged?: () => Promise<void> }) {
  const draft = useDraft<{ language: string; proficiency: ForeignLanguageLevel; other_language: string }>({ language: "", proficiency: levels[0], other_language: "" });
  const [busy, setBusy] = useState(false);
  const [items, setItems] = useState<Array<{ language: string; proficiency: string }>>([]);
  const [loadingItems, setLoadingItems] = useState(true);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [deleteRetry, setDeleteRetry] = useState<CardChangeRequest | null>(null);
  const [actionError, setActionError] = useState("");
  const load = async () => {
    const response = await getMyForeignLanguages();
    const next = response.foreign_languages?.length ? response.foreign_languages : initialItems;
    setItems(next);
    setUpdatedAt(response.updated_at ?? null);
    return next;
  };
  useEffect(() => { void load().catch((caught) => setActionError(formatThrownError(caught, { fallback: "Не удалось загрузить сведения о языках." })))
    .finally(() => setLoadingItems(false)); }, []);
  useEffect(() => { if (retry?.section === "languages") void begin(retry.record_id ? retry.record_id - 1 : null).then(() => {
    const language = String(retry.proposed.language ?? "");
    const known = languages.includes(language) ? language : "Другой";
    draft.replace({ language: known, proficiency: foreignLanguageLevelForEditor(String(retry.proposed.proficiency ?? "")), other_language: known === "Другой" ? language : "" });
    draft.begin();
  }); }, [retry?.request_id]);
  const begin = async (index: number | null) => {
    const current = await load();
    const item = index === null ? undefined : current[index];
    const known = item && languages.includes(item.language) ? item.language : item ? "Другой" : "";
    draft.replace({ language: known, proficiency: foreignLanguageLevelForEditor(item?.proficiency), other_language: known === "Другой" ? item?.language ?? "" : "" });
    setEditingIndex(index);
    draft.begin();
  };
  const remove = async (item: { language: string; proficiency: string }, index: number) => {
    if (!window.confirm(`Удалить запись «${item.language}»? Она останется в карточке до одобрения кадровиком.`)) return;
    setActionError("");
    try { const accepted = await submitMyCardChangeRequest({ section: "languages", request_kind: "deletion",
      record_id: index + 1, expected_updated_at: updatedAt, proposed: {} });
      await onSaved(accepted);
    } catch (caught) { setActionError(formatThrownError(caught, { fallback: "Не удалось отправить заявку на удаление." })); }
  };
  const resendDeletion = async () => {
    if (!deleteRetry) return;
    setActionError("");
    try { const accepted = await resubmitMyCardChangeRequest(deleteRetry, { section: "languages", request_kind: "deletion",
      record_id: deleteRetry.record_id, expected_updated_at: updatedAt, proposed: {} });
      setDeleteRetry(null); await onSaved(accepted);
    } catch (caught) { setActionError(formatThrownError(caught, { fallback: "Не удалось отправить заявку повторно." })); }
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const language = draft.values.language === "Другой" ? draft.values.other_language.trim() : draft.values.language;
    if (!language) { draft.fail("Укажите язык."); return; }
    if (items.some((item, index) => index !== editingIndex && item.language.toLocaleLowerCase() === language.toLocaleLowerCase())) { draft.fail("Этот язык уже добавлен."); return; }
    setBusy(true);
    try {
      const body = { section: "languages" as const, request_kind: editingIndex === null ? "addition" as const : "correction" as const,
        record_id: editingIndex === null ? null : editingIndex + 1, expected_updated_at: updatedAt,
        proposed: { language, proficiency: draft.values.proficiency } };
      const accepted = retry ? await resubmitMyCardChangeRequest(retry, body) : await submitMyCardChangeRequest(body);
      draft.finish();
      void onSaved(accepted).catch(() => draft.fail("Заявка отправлена, но карточку пока не удалось обновить. Обновите страницу."));
    } catch (error) { draft.fail(apiErrorMessage(error, { language: "Язык", proficiency: "Уровень владения" })); }
    finally { setBusy(false); }
  };
  return <EditorCard testId="self-languages-editor">
    <h2 className="mb-4 text-xl font-semibold text-slate-900">Иностранные языки</h2>
    <form onSubmit={submit} className="space-y-4">
      {!draft.editing && <div className="space-y-3">
        <button type="button" disabled={disabled} className="rounded-md border border-blue-600 px-4 py-2 text-base font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50" onClick={() => { void begin(null); }}>Добавить запись</button>
        <div className="overflow-x-auto"><table className="w-full min-w-[750px] table-fixed text-left text-sm" aria-label="Знание иностранных языков"><thead className="bg-zinc-50"><tr><th className="w-24 px-2 py-2">Версия</th>{cardCompareColumns.languages.map((column) => <th key={column.key} className="px-2 py-2">{column.label}</th>)}<th className="w-44 px-2 py-2">Статус</th><th className="w-64 px-2 py-2">Действия</th></tr></thead><tbody>
          {items.flatMap((item, index) => { const id = index + 1; const pending = requests.some((request) => request.record_id === id && request.status === "pending");
            const proposal = requests.find((request) => request.record_id === id && request.request_kind !== "addition" && (request.status === "pending" || request.status === "returned"));
            const active = <tr key={id} data-testid={`self-language-record-${id}`} className="border-t"><th scope="row" className="px-2 py-2 text-left">Сейчас</th>
              {cardCompareColumns.languages.map((column) => <td key={column.key} className="break-words px-2 py-2">{compareCellValue("languages", column, item)}</td>)}
              <td className="px-2 py-2">Действует</td><td className="px-2 py-2"><div className="flex flex-wrap gap-2">
                <button type="button" disabled={pending} className="whitespace-nowrap text-blue-700 underline disabled:opacity-50" onClick={() => { void begin(index); }}>Изменить</button>
                <button type="button" disabled={pending} className="whitespace-nowrap text-rose-700 underline disabled:opacity-50" onClick={() => void remove(item, index)}>Удалить</button></div></td></tr>;
            return proposal ? [active, <SelfCardProposalRow key={proposal.request_id} section="languages" request={proposal} onRetry={(request) => { if (request.request_kind === "deletion") setDeleteRetry(request); else onRetry?.(request); }} onChanged={onChanged ?? (async () => {})} />] : [active];
          })}
          {requests.filter((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")).map((item) =>
            <SelfCardProposalRow key={item.request_id} section="languages" request={item} onRetry={(request) => onRetry?.(request)} onChanged={onChanged ?? (async () => {})} />)}
          {items.length === 0 && !requests.some((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")) &&
            <tr><td colSpan={5} className="px-2 py-3 text-zinc-500">{loadingItems ? "Загружаем записи…" : "Записей пока нет."}</td></tr>}
        </tbody></table></div>
        {deleteRetry && <div className="rounded border p-3"><h3 className="font-semibold">Редактирование заявки</h3><p>Комментарий кадровика: {deleteRetry.reason}</p><p>Повторная отправка удаления выполнится только после подтверждения.</p>
          <div className="mt-2 flex flex-wrap gap-2"><button type="button" className="rounded bg-blue-700 px-3 py-2 text-white" onClick={() => void resendDeletion()}>Сохранить и отправить кадровику</button><button type="button" className="rounded border px-3 py-2" onClick={() => setDeleteRetry(null)}>Отмена</button></div></div>}
        {actionError && <p role="alert" className="text-rose-700">{actionError}</p>}
      </div>}
      {draft.editing && <div className="grid gap-4 md:grid-cols-2">
        <label className="block text-base font-medium text-slate-800">Язык<select required className={selectClassName} value={draft.values.language} onChange={(e) => draft.change("language", e.target.value)}><option value="">Выберите язык</option>{languages.map((language) => <option key={language} value={language}>{language}</option>)}</select></label>
        <label className="block text-base font-medium text-slate-800">Уровень владения<select className={selectClassName} value={draft.values.proficiency} onChange={(e) => draft.change("proficiency", e.target.value)}>{levels.map((level) => <option key={level} value={level}>{level}</option>)}</select></label>
        {draft.values.language === "Другой" && <TextField required label="Укажите язык" value={draft.values.other_language} onChange={(value) => draft.change("other_language", value)} />}
      </div>}
      {draft.editing && retry?.status === "returned" && <p className="rounded border border-rose-300 bg-rose-50 p-2 text-sm text-rose-900">Комментарий кадровика: {retry.reason}</p>}
      {draft.error && <p role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-red-900">{draft.error}</p>}
        {draft.editing && <EditorActions editing={draft.editing} dirty={draft.dirty} busy={busy} onEdit={() => { void begin(null); }} onCancel={draft.cancel} />}
    </form>
  </EditorCard>;
}

type EmploymentDraft = {
  commandId: string; recordId?: number; expectedUpdatedAt?: string; record_kind: string; employer_name: string; department_name: string; position_title: string; started_at: string; ended_at: string; notes: string;
  termination_reason: string; other_termination_reason: string;
};

export type EmploymentRecordForEdit = {
  record_id: number; updated_at: string; record_kind: string; employer_name: string | null; department_name: string | null; position_title: string | null;
  started_at: string | null; ended_at: string | null; notes: string | null; termination_reason: string | null;
};

const terminationReasons = [
  ["По собственному желанию", "По собственному желанию"],
  ["Перевод", "Перевод"],
  ["Переезд в другой регион", "Переезд в другой регион"],
  ["other", "Другое"],
] as const;

function newEmploymentDraft(record?: EmploymentRecordForEdit): EmploymentDraft {
  const key = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`;
  const knownReason = terminationReasons.some(([value]) => value === record?.termination_reason) ? record?.termination_reason ?? "" : record?.termination_reason ? "other" : "";
  return { commandId: `self-employment-${key}`, recordId: record?.record_id, expectedUpdatedAt: record?.updated_at, record_kind: record?.record_kind ?? "episode", employer_name: record?.employer_name ?? "", department_name: record?.department_name ?? "", position_title: record?.position_title ?? "", started_at: record?.started_at ?? "", ended_at: record?.ended_at ?? "", notes: record?.notes ?? "", termination_reason: knownReason, other_termination_reason: knownReason === "other" ? record?.termination_reason ?? "" : "" };
}

function employmentDraftWithProposal(base: EmploymentDraft, proposed: Record<string, unknown>): EmploymentDraft {
  const value = (key: keyof EmploymentDraft, fallback: string) => key in proposed ? String(proposed[key] ?? "") : fallback;
  const reason = value("termination_reason", base.termination_reason);
  const knownReason = terminationReasons.some(([entry]) => entry === reason) ? reason : reason ? "other" : "";
  return { ...base,
    record_kind: value("record_kind", base.record_kind), employer_name: value("employer_name", base.employer_name),
    department_name: value("department_name", base.department_name), position_title: value("position_title", base.position_title),
    started_at: value("started_at", base.started_at), ended_at: value("ended_at", base.ended_at),
    notes: value("notes", base.notes), termination_reason: knownReason,
    other_termination_reason: knownReason === "other" ? reason : "",
  };
}

export function EmploymentEditor({ onSaved, editRecord, onEditClosed, retry, disabled }: EditorProps & { editRecord?: EmploymentRecordForEdit | null; onEditClosed?: () => void }) {
  const [saved, setSaved] = useState<EmploymentDraft | null>(null);
  const [draft, setDraft] = useState<EmploymentDraft | null>(null);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved);

  useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => { if (dirty) { event.preventDefault(); event.returnValue = ""; } };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty]);

  useEffect(() => {
    if (!editRecord) return;
    const next = newEmploymentDraft(editRecord);
    setSaved(next); setDraft(next); setError(null); setEditing(true);
  }, [editRecord?.record_id, editRecord?.updated_at]);
  useEffect(() => { if (retry?.section === "employment_biography" && retry.request_kind === "addition") {
    const next = newEmploymentDraft();
    setDraft(employmentDraftWithProposal(next, retry.proposed)); setSaved(next); setEditing(true);
  } }, [retry?.request_id]);
  useEffect(() => { if (retry?.section === "employment_biography" && retry.request_kind === "correction" && editRecord) {
    const next = newEmploymentDraft(editRecord);
    setDraft(employmentDraftWithProposal(next, retry.proposed)); setSaved(next); setEditing(true);
  } }, [retry?.request_id, editRecord?.record_id]);

  const change = (field: keyof EmploymentDraft, value: string) => setDraft((current) => current ? { ...current, [field]: value } : current);
  const begin = () => { const next = newEmploymentDraft(); setError(null); setSaved(next); setDraft(next); setEditing(true); };
  const cancel = () => {
    if (dirty && !window.confirm("Отменить несохранённые изменения?")) return;
    setDraft(saved); setError(null); setEditing(false); onEditClosed?.();
  };
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft || busy) return;
    for (const [key, label] of (draft.record_kind === "episode" ? [["started_at", "Дата начала"], ["ended_at", "Дата окончания"]] : []) as ["started_at" | "ended_at", string][]) {
      const message = validatePersonnelDayDateInput(draft[key]);
      if (message) { setError(`${label}: ${message}`); focusPersonnelDayDateField(event.currentTarget, key); return; }
    }
    if (draft.record_kind === "episode" && (!draft.employer_name.trim() || !draft.position_title.trim())) { setError("Заполните организацию и должность."); return; }
    if (draft.record_kind === "episode" && !draft.started_at && !draft.notes.trim()) { setError("Укажите дату начала или объясните отсутствие даты в примечании."); focusPersonnelDayDateField(event.currentTarget, "started_at"); return; }
    if (draft.record_kind === "narrative_summary" && !draft.notes.trim()) { setError("Укажите текст сводной записи о стаже."); return; }
    if (draft.record_kind === "episode" && draft.termination_reason === "other" && !draft.other_termination_reason.trim()) { setError("Укажите другую причину увольнения."); return; }
    if (draft.record_kind === "episode" && draft.started_at && draft.ended_at && draft.started_at > draft.ended_at) { setError("Дата окончания не может быть раньше даты начала."); return; }
    setBusy(true);
    try {
      const termination_reason = draft.termination_reason === "other" ? draft.other_termination_reason.trim() : draft.termination_reason || null;
      const replacement = draft.record_kind === "episode"
        ? { record_kind: draft.record_kind, employer_name: draft.employer_name.trim(), department_name: draft.department_name.trim() || null,
            position_title: draft.position_title.trim(), started_at: draft.started_at || null, ended_at: draft.ended_at || null,
            termination_reason, notes: draft.notes.trim() || null }
        : { record_kind: draft.record_kind, notes: draft.notes.trim() || null };
      const body = { section: "employment_biography" as const, request_kind: draft.recordId ? "correction" as const : "addition" as const,
        record_id: draft.recordId ?? null, expected_updated_at: draft.expectedUpdatedAt ?? null, proposed: replacement };
      const accepted = retry ? await resubmitMyCardChangeRequest(retry, body) : await submitMyCardChangeRequest(body);
      setSaved(draft); setError(null); setEditing(false); onEditClosed?.();
      void onSaved(accepted).catch(() => setError("Заявка отправлена, но карточку пока не удалось обновить. Обновите страницу."));
    } catch (reason) { setError(apiErrorMessage(reason, { employer_name: "Организация", position_title: "Должность", started_at: "Дата начала", ended_at: "Дата окончания" })); }
    finally { setBusy(false); }
  };
  return <EditorCard testId="self-employment-editor">
    {!editing ? <button type="button" disabled={disabled} className="rounded-md border border-blue-600 px-4 py-2 text-base font-medium text-blue-700 hover:bg-blue-50 disabled:opacity-50" onClick={begin}>Добавить запись</button> : <form onSubmit={submit} className="space-y-4">
      {retry?.status === "returned" && <p className="rounded border border-rose-300 bg-rose-50 p-2 text-sm text-rose-900">Комментарий кадровика: {retry.reason}</p>}
      <div className="grid gap-4 md:grid-cols-2">
        <label className="block text-base font-medium text-slate-800">Вид записи<select className={selectClassName} value={draft?.record_kind ?? "episode"} onChange={(event) => change("record_kind", event.target.value)}>
          <option value="episode">Эпизод трудовой деятельности</option><option value="narrative_summary">Сводная запись</option><option value="attestation_none">Нет стажа</option>
        </select></label>
        {draft?.record_kind === "episode" && <>
        <TextField required label="Организация" value={draft?.employer_name ?? ""} onChange={(value) => change("employer_name", value)} />
        <TextField label="Подразделение" value={draft?.department_name ?? ""} onChange={(value) => change("department_name", value)} />
        <TextField required label="Должность" value={draft?.position_title ?? ""} onChange={(value) => change("position_title", value)} />
        <label className="block text-base font-medium text-slate-800">Причина увольнения<select className={selectClassName} value={draft?.termination_reason ?? ""} onChange={(event) => change("termination_reason", event.target.value)}><option value="">Не указана</option>{terminationReasons.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        {draft?.termination_reason === "other" && <TextField required label="Другая причина увольнения" value={draft.other_termination_reason} onChange={(value) => change("other_termination_reason", value)} />}
        <PersonnelDayDateField label="Дата начала" fieldName="started_at" value={draft?.started_at ?? ""} onChange={(value) => change("started_at", value)} inputClassName={inputClassName} />
        <PersonnelDayDateField label="Дата окончания" fieldName="ended_at" value={draft?.ended_at ?? ""} onChange={(value) => change("ended_at", value)} inputClassName={inputClassName} />
        </>}
        <TextField label={draft?.record_kind === "narrative_summary" ? "Текст сводной записи" : "Примечание"} value={draft?.notes ?? ""} onChange={(value) => change("notes", value)} />
      </div>
      {error && <p role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-red-900">{error}</p>}
      <EditorActions editing={editing} dirty={dirty} busy={busy} onEdit={begin} onCancel={cancel} />
    </form>}
  </EditorCard>;
}
