"use client";

import { useCallback, useEffect, useState } from "react";

import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import PersonalCardSectionTabs from "@/components/PersonalCardSectionTabs";
import { PERSONAL_CARD_SECTIONS, type PprCardSectionId } from "@/lib/pprCardSections";
import { getMyOperationalAssignment, getMyPersonalCard, getMyCardChangeRequests, getMyCardDocuments, submitMyCardChangeRequest, resubmitMyCardChangeRequest, type CardChangeRequest, type CardRecordDocument, type CardSection, type SelfCurrentAssignment, type SelfOperationalAssignment, type SelfPersonalCard } from "../_lib/selfPersonalCardApi.client";
import CurrentAssignmentsTable from "@/app/components/CurrentAssignmentsTable";
import { downloadMyPersonalCardPdf } from "../_lib/selfPersonCardPdfOpen.client";
import { displayForeignLanguageLevel } from "../_lib/foreignLanguageDisplay";
import { ContactsEditor, EducationEditor, EmploymentEditor, LanguagesEditor, type EmploymentRecordForEdit } from "./SelfEditors";
import { SelfPhotoChanges } from "./SelfChangeControls";
import SelfRelativeChanges from "./SelfRelativeChanges";
import SelfGeneralChanges from "./SelfGeneralChanges";
import SelfMilitaryChanges from "./SelfMilitaryChanges";
import type { PprMilitaryRecordResponse } from "@/app/directory/personnel/_lib/pprQueryTypes";
import SelfOtherSectionChanges from "./SelfOtherSectionChanges";
import CardDocumentOpenButton from "./CardDocumentOpenButton";
import RecordDocumentAction from "./RecordDocumentAction";
import RecordDocumentStatus from "./RecordDocumentStatus";
import SelfCardProposalRow, { SelfCardFileCell } from "./SelfCardProposalRow";
import { cardCompareColumns, compareCellValue } from "@/app/directory/personnel/self-change-review/CardRequestCompare";

type LoadState = { kind: "loading" } | { kind: "ready"; card: SelfPersonalCard; operationalAssignment: SelfOperationalAssignment | null; assignments: SelfCurrentAssignment[]; assignmentError: boolean } | { kind: "person-not-linked" } | { kind: "unavailable" };

const TABS = PERSONAL_CARD_SECTIONS;
const emptyText = "Сведения пока не заполнены.";

function recordText(record: Record<string, unknown>): string {
  const values = [record.institution_name, record.title, record.full_name, record.employer_name, record.record_kind]
    .filter((value): value is string => typeof value === "string" && value.trim().length > 0);
  return values[0] ?? "Запись добавлена";
}

function textValue(value: unknown): string {
  return typeof value === "string" && value.trim() ? value : "—";
}

function RecordFields({ fields }: { fields: Array<[string, string]> }) {
  return <div className="overflow-x-auto"><table className="w-full table-fixed text-left text-sm"><thead><tr className="bg-zinc-50 dark:bg-zinc-900"><th className="w-52 px-3 py-2">Поле</th><th className="px-3 py-2">Значение</th></tr></thead><tbody>
    {fields.map(([label, value]) => <tr key={label} className="border-t"><th scope="row" className="px-3 py-2 font-medium">{label}</th><td className="break-words px-3 py-2">{value}</td></tr>)}
  </tbody></table></div>;
}

function EducationRecords({ card, documents, requests, onAdd, addDisabled, onEdit, onRetry, onChanged, pending, onSaved }: {
  card: SelfPersonalCard; documents: CardRecordDocument[]; requests: CardChangeRequest[];
  onAdd: () => void; addDisabled: boolean; onEdit: (record: Record<string, unknown>) => void;
  onRetry: (request: CardChangeRequest) => void; onChanged: () => Promise<void>;
  pending: (id: number) => boolean; onSaved: (accepted?: CardChangeRequest) => Promise<void>;
}) {
  const records = card.sections["PPR-EDUCATION"]?.active ?? [];
  const [error, setError] = useState("");
  async function remove(record: Record<string, unknown>) {
    if (!window.confirm("Удалить запись об образовании? Запись и файл останутся доступными до одобрения кадровиком.")) return;
    setError("");
    try {
      const accepted = await submitMyCardChangeRequest({ section: "education", request_kind: "deletion",
        record_id: Number(record.record_id), expected_updated_at: String(record.updated_at), proposed: {} });
      await onSaved(accepted);
    } catch (caught) { setError(String((caught as Error)?.message ?? "Не удалось отправить заявку на удаление.")); }
  }
  return <div data-testid="self-education-records">
    <div className="mb-3 flex items-center justify-between gap-3"><h2 className="text-lg font-semibold">Образование</h2>
      <button type="button" disabled={addDisabled} onClick={onAdd} className="rounded border border-blue-600 px-3 py-1.5 text-sm text-blue-700 disabled:opacity-50 dark:border-blue-400 dark:text-blue-300">Добавить запись</button></div>
    {error && <p role="alert" className="mb-2 text-sm text-rose-700">{error}</p>}
    <div className="overflow-x-auto"><table className="w-full min-w-[1350px] table-fixed text-left text-sm" aria-label="Записи об образовании">
      <thead className="bg-zinc-50 text-xs text-zinc-600 dark:bg-zinc-800 dark:text-zinc-200"><tr>
        <th className="w-24 px-2 py-2 font-medium">Версия</th>
        {cardCompareColumns.education.map((column) => <th key={column.key} className="px-2 py-2 font-medium">{column.label}</th>)}
        <th className="w-48 px-2 py-2 font-medium">Файл</th>
        <th className="w-44 px-2 py-2 font-medium">Статус документа</th>
        <th className="w-56 px-2 py-2 font-medium">Действия</th>
      </tr></thead><tbody>{records.flatMap((raw, index) => {
        const record = raw as Record<string, unknown>;
        const recordId = Number(record.record_id);
        const document = documents.find((item) => item.section === "education" && item.record_id === recordId);
        const latest = requests.find((item) => item.record_id === recordId && item.request_kind !== "addition");
        const proposal = latest && (latest.status === "pending" || latest.status === "returned") ? latest : null;
        const active = <tr key={`education-${recordId || index}`} data-testid={`self-education-record-${recordId}`} className="h-12 border-t border-zinc-200 align-middle dark:border-zinc-700">
          <th scope="row" className="px-2 py-2 text-left text-xs font-semibold">Сейчас</th>
          {cardCompareColumns.education.map((column) => { const value = compareCellValue("education", column, record);
            return <td key={column.key} className="truncate px-2 py-2" title={value}>{value}</td>; })}
          <td className="px-2 py-2"><SelfCardFileCell document={document} /></td>
          <td className={`px-2 py-2 ${document ? "bg-lime-100/70 dark:bg-lime-950/35" : ""}`}><RecordDocumentStatus status={{ label: document ? "Одобрен кадровиком" : "Нет документа" }} /></td>
          <td className="px-2 py-2"><div className="flex flex-wrap items-start gap-1">
            <RecordDocumentAction section="education" recordId={recordId} record={record} document={document} requests={requests} onSaved={onSaved} hideOpenButton />
            <button type="button" disabled={pending(recordId)} className="whitespace-nowrap rounded border border-blue-600 px-1.5 py-1 text-[11px] text-blue-700 disabled:opacity-50" onClick={() => onEdit(record)}>Изменить</button>
            <button type="button" disabled={pending(recordId)} className="whitespace-nowrap rounded border border-rose-500 px-1.5 py-1 text-[11px] text-rose-700 disabled:opacity-50" onClick={() => void remove(record)}>Удалить</button>
          </div></td>
        </tr>;
        return proposal ? [active, <SelfCardProposalRow key={proposal.request_id} section="education" request={proposal} onRetry={onRetry} onChanged={onChanged} />] : [active];
      })}
      {requests.filter((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")).map((item) =>
        <SelfCardProposalRow key={item.request_id} section="education" request={item} onRetry={onRetry} onChanged={onChanged} />)}
      </tbody></table></div>
    {!records.length && <p className="mt-3 text-sm text-zinc-600">{emptyText}</p>}
  </div>;
}

function EmploymentRecords({ card, requests, onEdit, onRetry, onChanged, onSaved }: { card: SelfPersonalCard;
  requests: CardChangeRequest[]; onEdit: (record: EmploymentRecordForEdit) => void;
  onRetry: (request: CardChangeRequest) => void; onChanged: () => Promise<void>;
  onSaved: (accepted?: CardChangeRequest) => Promise<void> }) {
  const records = card.sections["PPR-EMPLOYMENT-BIOGRAPHY"]?.active ?? [];
  const [error, setError] = useState("");
  async function remove(record: Record<string, unknown>) {
    const name = textValue(record.employer_name);
    if (!window.confirm(`Удалить запись «${name}»? Она останется в карточке до одобрения кадровиком.`)) return;
    setError("");
    try { const accepted = await submitMyCardChangeRequest({ section: "employment_biography", request_kind: "deletion",
      record_id: Number(record.record_id), expected_updated_at: String(record.updated_at), proposed: {} });
      await onSaved(accepted);
    } catch (caught) { setError(String((caught as Error)?.message ?? "Не удалось отправить заявку на удаление.")); }
  }
  return <div className="mt-3" data-testid="self-employment-records">
    {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
    <div className="overflow-x-auto"><table className="w-full min-w-[1150px] table-fixed text-left text-sm" aria-label="Трудовая биография">
      <thead className="bg-zinc-50 dark:bg-zinc-900"><tr><th className="w-24 px-2 py-2">Версия</th>
        {cardCompareColumns.employment_biography.map((column) => <th key={column.key} className="px-2 py-2">{column.label}</th>)}
        <th className="w-44 px-2 py-2">Статус</th><th className="w-56 px-2 py-2">Действия</th></tr></thead><tbody>
    {records.flatMap((raw, index) => {
    const record = raw as Record<string, unknown>;
    const editable = record.record_id != null && record.updated_at != null ? {
      record_id: Number(record.record_id), updated_at: String(record.updated_at), record_kind: textValue(record.record_kind),
      employer_name: typeof record.employer_name === "string" ? record.employer_name : null,
      department_name: typeof record.department_name === "string" ? record.department_name : null,
      position_title: typeof record.position_title === "string" ? record.position_title : null,
      started_at: typeof record.started_at === "string" ? record.started_at : null,
      ended_at: typeof record.ended_at === "string" ? record.ended_at : null,
      notes: typeof record.notes === "string" ? record.notes : null,
      termination_reason: typeof record.termination_reason === "string" ? record.termination_reason : null,
    } : null;
    const id = Number(record.record_id);
    const pending = requests.some((item) => item.record_id === id && item.status === "pending");
    const proposal = requests.find((item) => item.record_id === id && item.request_kind !== "addition" && (item.status === "pending" || item.status === "returned"));
    const active = <tr key={`employment-${index}`} className="border-t align-top" data-testid={`self-employment-record-${id}`}>
      <th scope="row" className="px-2 py-2 text-left">Сейчас</th>
      {cardCompareColumns.employment_biography.map((column) => { const value = compareCellValue("employment_biography", column, record);
        return <td key={column.key} className="break-words px-2 py-2">{value}</td>; })}
      <td className="px-2 py-2">Действует</td><td className="px-2 py-2"><div className="flex flex-wrap gap-2">
        {editable && <button type="button" disabled={pending} className="whitespace-nowrap text-blue-700 underline disabled:opacity-50" onClick={() => onEdit(editable)}>Изменить</button>}
        {editable && <button type="button" disabled={pending} className="whitespace-nowrap text-rose-700 underline disabled:opacity-50" onClick={() => void remove(record)}>Удалить</button>}
      </div></td></tr>;
    return proposal ? [active, <SelfCardProposalRow key={proposal.request_id} section="employment_biography" request={proposal} onRetry={onRetry} onChanged={onChanged} />] : [active];
  })}
  {requests.filter((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")).map((item) =>
    <SelfCardProposalRow key={item.request_id} section="employment_biography" request={item} onRetry={onRetry} onChanged={onChanged} />)}
  {records.length === 0 && !requests.some((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned")) &&
    <tr><td colSpan={8} className="px-2 py-3 text-zinc-500">{emptyText}</td></tr>}
  </tbody></table></div>
  </div>;
}

function Card({ title, children, testId }: { title?: string; children: React.ReactNode; testId?: string }) {
  return <section data-testid={testId} className="rounded-xl border border-zinc-200 bg-white p-4 text-base shadow-sm dark:border-zinc-800 dark:bg-zinc-950 sm:p-5">{title && <h2 className="text-lg font-semibold">{title}</h2>}{children}</section>;
}

function Overview({ card, operationalAssignment, assignments, requests, onSaved }: {
  card: SelfPersonalCard;
  operationalAssignment: SelfOperationalAssignment | null;
  assignments: SelfCurrentAssignment[];
  requests: CardChangeRequest[];
  onSaved: (request: CardChangeRequest) => Promise<void>;
}) {
  return <div className="space-y-4">
    <Card title="Фото"><SelfPhotoChanges /></Card>
    <Card testId="self-overview"><SelfGeneralChanges general={card.general}
      iin={operationalAssignment?.iin ?? null} requests={requests} onSaved={onSaved} /></Card>
    <Card title="Текущее место работы" testId="self-operational-assignment">
      <CurrentAssignmentsTable role="employee" rows={assignments} />
    </Card>
  </div>;
}

function PersonalCardTabs({ card, operationalAssignment, assignments, assignmentError, onSaved }: { card: SelfPersonalCard; operationalAssignment: SelfOperationalAssignment | null; assignments: SelfCurrentAssignment[]; assignmentError: boolean; onSaved: () => Promise<void> }) {
  const [activeTab, setActiveTab] = useState<PprCardSectionId>("general");
  const [employmentToEdit, setEmploymentToEdit] = useState<EmploymentRecordForEdit | null>(null);
  const [employmentDeletionRetry, setEmploymentDeletionRetry] = useState<CardChangeRequest | null>(null);
  const [educationToEdit, setEducationToEdit] = useState<Record<string, unknown> | null>(null);
  const [educationEditSignal, setEducationEditSignal] = useState(0);
  const [educationAddSignal, setEducationAddSignal] = useState(0);
  const [retry, setRetry] = useState<CardChangeRequest | null>(null);
  const [requests, setRequests] = useState<CardChangeRequest[]>([]);
  const [documents, setDocuments] = useState<CardRecordDocument[]>([]);
  const [requestsLoaded, setRequestsLoaded] = useState(false);
  const [documentsLoaded, setDocumentsLoaded] = useState(false);
  const [success, setSuccess] = useState("");
  const loadRequests = useCallback(async () => { setRequests((await getMyCardChangeRequests()).items); setRequestsLoaded(true); }, []);
  const loadDocuments = useCallback(async () => { setDocuments((await getMyCardDocuments()).items); setDocumentsLoaded(true); }, []);
  useEffect(() => { void loadRequests(); void loadDocuments(); const refresh = () => { void loadRequests(); void loadDocuments(); }; window.addEventListener("focus", refresh);
    const timer = window.setInterval(refresh, 15000); return () => { window.removeEventListener("focus", refresh); window.clearInterval(timer); }; }, [loadRequests, loadDocuments]);
  const saved = async (accepted?: CardChangeRequest) => {
    if (accepted) setRequests((current) => [accepted, ...current.filter((item) => item.request_id !== accepted.request_id)]);
    setSuccess("Заявка сохранена и отправлена кадровику");
    await Promise.all([loadRequests(), loadDocuments(), onSaved()]);
    setRetry(null); setEducationToEdit(null); setEmploymentToEdit(null); setEmploymentDeletionRetry(null);
  };
  const changed = async (message?: string) => {
    setSuccess(message ?? "Заявка отозвана");
    await Promise.all([loadRequests(), loadDocuments(), onSaved()]);
  };
  const retryEducation = async (item: CardChangeRequest) => {
    const record = (card.sections["PPR-EDUCATION"]?.active ?? []).find((entry) => Number(entry.record_id) === item.record_id) as Record<string, unknown> | undefined;
    if (item.request_kind === "deletion") {
      if (!record || !window.confirm("Повторно отправить заявку на удаление?")) return;
      try {
        const accepted = await resubmitMyCardChangeRequest(item, { section: "education", request_kind: "deletion",
          record_id: item.record_id, expected_updated_at: String(record.updated_at), proposed: {} });
        await saved(accepted);
      } catch (caught) { setSuccess(String((caught as Error)?.message ?? "Не удалось повторно отправить заявку.")); }
      return;
    }
    setRetry(item);
    setEducationToEdit(record ?? null);
    setEducationEditSignal((value) => value + 1);
  };
  const retryEmployment = (item: CardChangeRequest) => {
    if (item.request_kind === "deletion") { setEmploymentDeletionRetry(item); return; }
    setRetry(item);
    const record = (card.sections["PPR-EMPLOYMENT-BIOGRAPHY"]?.active ?? []).find((entry) => Number(entry.record_id) === item.record_id) as Record<string, unknown> | undefined;
    setEmploymentToEdit(record ? { record_id: Number(record.record_id), updated_at: String(record.updated_at),
      record_kind: String(record.record_kind), employer_name: String(record.employer_name ?? ""),
      department_name: String(record.department_name ?? ""), position_title: String(record.position_title ?? ""), started_at: record.started_at as string | null,
      ended_at: record.ended_at as string | null, notes: record.notes as string | null, termination_reason: record.termination_reason as string | null } : null);
  };
  const resendEmploymentDeletion = async () => {
    if (!employmentDeletionRetry) return;
    const record = (card.sections["PPR-EMPLOYMENT-BIOGRAPHY"]?.active ?? []).find((entry) => Number(entry.record_id) === employmentDeletionRetry.record_id);
    if (!record) return;
    try { const accepted = await resubmitMyCardChangeRequest(employmentDeletionRetry, { section: "employment_biography", request_kind: "deletion",
      record_id: employmentDeletionRetry.record_id, expected_updated_at: String(record.updated_at), proposed: {} });
      await saved(accepted);
    } catch (caught) { setSuccess(String((caught as Error)?.message ?? "Не удалось отправить заявку повторно.")); }
  };
  const bySection = (section: CardSection) => requests.filter((item) => item.section === section);
  const pending = (section: CardSection, id?: number) => bySection(section).some((item) => item.status === "pending" && (id === undefined || item.record_id === id));
  const status = (section: CardSection) => <div className="space-y-2">{bySection(section).filter((item) => section !== "education" || item.status !== "approved").map((item) => <div key={item.request_id} className="rounded border p-3 text-sm">
    <strong>{item.request_kind === "addition" ? "Новая запись" : "Исправление"}: {item.status === "pending" ? "На проверке у кадровика" : item.status === "approved" ? "одобрено" : "возвращено"}</strong>
    {item.reason && <p className="mt-1">Комментарий кадровика: {item.reason}</p>}
    {item.proposed_document && <div className="mt-2 flex items-center gap-3"><span>{item.proposed_document.original_name}</span><CardDocumentOpenButton document={item.proposed_document} /></div>}
    {item.status === "returned" && <button type="button" className="mt-2 text-blue-700 underline" onClick={() => {
      setRetry(item);
      if (section === "education" && item.record_id) setEducationToEdit((card.sections["PPR-EDUCATION"]?.active ?? []).find((record) => Number(record.record_id) === item.record_id) as Record<string, unknown> ?? null);
      if (section === "employment_biography" && item.record_id) { const record = (card.sections["PPR-EMPLOYMENT-BIOGRAPHY"]?.active ?? []).find((entry) => Number(entry.record_id) === item.record_id) as Record<string, unknown> | undefined;
        if (record) setEmploymentToEdit({ record_id: Number(record.record_id), updated_at: String(record.updated_at), record_kind: String(record.record_kind), employer_name: String(record.employer_name ?? ""), department_name: String(record.department_name ?? ""), position_title: String(record.position_title ?? ""), started_at: record.started_at as string | null, ended_at: record.ended_at as string | null, notes: record.notes as string | null, termination_reason: record.termination_reason as string | null }); }
    }}>Исправить и отправить повторно</button>}
  </div>)}</div>;
  const categories = card.additional.qualification_categories ?? [];
  const recordsReady = requestsLoaded && documentsLoaded;
  return <div className="space-y-4" data-testid="self-personal-card-ready">
    <h2 className="text-xl font-semibold">{card.general.full_name}</h2>
    {success && <p role="status" className="rounded-md border border-green-300 bg-green-50 px-3 py-2 text-sm text-green-900">{success}</p>}
    <PersonalCardSectionTabs sections={TABS} active={activeTab} onSelect={setActiveTab} />
    <div role="tabpanel" id={`personal-card-panel-${activeTab}`} className="min-w-0">
      {!recordsReady && (activeTab === "education" || activeTab === "training" || activeTab === "category") &&
        <Card><p className="text-sm text-zinc-600">Загрузка документов и заявок…</p></Card>}
      {activeTab === "general" && <Overview card={card} operationalAssignment={operationalAssignment} assignments={assignments}
        requests={bySection("general")} onSaved={saved} />}
      {activeTab === "contacts" && <div className="space-y-4"><Card title="Контакты"><p className="mt-2 text-base text-zinc-600 dark:text-zinc-400">Укажите актуальные способы связи и адреса. Изменения появятся после одобрения кадровиком.</p></Card><ContactsEditor onSaved={saved} retry={retry?.section === "contacts" ? retry : null} disabled={pending("contacts")} />{status("contacts")}</div>}
      {activeTab === "education" && recordsReady && <div className="space-y-4"><Card><EducationRecords card={card} documents={documents} requests={bySection("education")} onAdd={() => { setEducationToEdit(null); setRetry(null); setEducationAddSignal((value) => value + 1); }} addDisabled={bySection("education").some((item) => item.status === "pending" && item.request_kind === "addition")} onEdit={(record) => { setRetry(null); setEducationToEdit(record); setEducationEditSignal((value) => value + 1); }} onRetry={(item) => void retryEducation(item)} onChanged={changed} pending={(id) => pending("education", id)} onSaved={saved} /></Card><EducationEditor onSaved={saved} editRecord={educationToEdit} editSignal={educationEditSignal} addSignal={educationAddSignal} onAddHandled={() => setEducationAddSignal(0)} retry={retry?.section === "education" ? retry : null} disabled={educationToEdit ? pending("education", Number(educationToEdit.record_id)) : bySection("education").some((item) => item.status === "pending" && item.request_kind === "addition")} /></div>}
      {activeTab === "training" && recordsReady && <SelfOtherSectionChanges section="training" records={(card.sections["PPR-TRAINING"]?.active ?? []) as Record<string, unknown>[]} documents={documents.filter((item) => item.section === "training")} requests={bySection("training")} onSaved={saved} onChanged={changed} />}
      {activeTab === "category" && recordsReady && <SelfOtherSectionChanges section="category" records={categories as Record<string, unknown>[]} documents={documents.filter((item) => item.section === "category")} version={card.additional.qualification_categories_version} requests={bySection("category")} onSaved={saved} onChanged={changed} />}
      {activeTab === "awards" && <SelfOtherSectionChanges section="awards" records={card.additional.awards as Record<string, unknown>[]} version={card.additional.qualification_categories_version} requests={bySection("awards")} onSaved={saved} onChanged={changed} />}
      {activeTab === "employment_biography" && <div className="space-y-4"><EmploymentEditor editRecord={employmentToEdit} retry={retry?.section === "employment_biography" ? retry : null} disabled={bySection("employment_biography").some((item) => item.status === "pending" && item.request_kind === "addition")} onEditClosed={() => setEmploymentToEdit(null)} onSaved={saved} />
        <Card title="Трудовая биография"><EmploymentRecords card={card} requests={bySection("employment_biography")} onEdit={(record) => { setRetry(null); setEmploymentToEdit(record); }} onRetry={retryEmployment} onChanged={changed} onSaved={saved} /></Card>
        {employmentDeletionRetry && <Card title="Редактирование заявки"><p>Комментарий кадровика: {employmentDeletionRetry.reason}</p><p className="mt-2">Удаление будет повторно отправлено после подтверждения.</p>
          <div className="mt-3 flex flex-wrap gap-2"><button type="button" className="rounded bg-blue-700 px-3 py-2 text-sm text-white" onClick={() => void resendEmploymentDeletion()}>Сохранить и отправить кадровику</button>
            <button type="button" className="rounded border px-3 py-2 text-sm" onClick={() => setEmploymentDeletionRetry(null)}>Отмена</button></div></Card>}</div>}
      {activeTab === "assignment" && <Card title="Работа в текущей организации">{assignmentError ? <p role="alert">Не удалось загрузить назначения.</p> : <CurrentAssignmentsTable role="employee" rows={assignments} testId="self-current-assignments" />}</Card>}
      {activeTab === "access" && <Card title="Доступ"><div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead className="bg-zinc-50"><tr><th className="w-52 px-3 py-2">Поле</th><th className="px-3 py-2">Значение</th></tr></thead><tbody><tr className="border-t"><th scope="row" className="px-3 py-2">Учётная запись</th><td className="px-3 py-2">Сведения и смена пароля доступны в <a className="text-blue-700 underline" href="/profile">профиле</a>.</td></tr></tbody></table></div></Card>}
      {activeTab === "military" && <Card title="Воинский учёт"><SelfMilitaryChanges
        records={(card.sections["PPR-MILITARY"]?.active ?? []) as unknown as PprMilitaryRecordResponse[]}
        requests={bySection("military")} onSaved={saved} /></Card>}
      {activeTab === "family" && <Card><SelfRelativeChanges records={(card.sections["PPR-FAMILY"]?.active ?? []) as React.ComponentProps<typeof SelfRelativeChanges>["records"]} onSaved={onSaved} /></Card>}
      {activeTab === "languages" && <LanguagesEditor onSaved={saved} initialItems={card.additional.foreign_languages} retry={retry?.section === "languages" ? retry : null}
        requests={bySection("languages")} onRetry={setRetry} onChanged={changed}
        disabled={bySection("languages").some((item) => item.status === "pending" && item.request_kind === "addition")} />}
    </div>
  </div>;
}

/** The upper tab uses the complete PPR card view with an ID-free self source. */
export default function PersonalCardPageClient() {
  const [state, setState] = useState<LoadState>({ kind: "loading" });
  const [pdfError, setPdfError] = useState<string | null>(null);

  const reload = useCallback(async (signal?: AbortSignal) => {
    const response = await getMyPersonalCard({ signal });
    if (response.status !== "READY") {
      setState(response.status === "PERSON_NOT_LINKED" ? { kind: "person-not-linked" } : { kind: "unavailable" });
      return;
    }
    try {
      const assignment = await getMyOperationalAssignment({ signal });
      if (signal?.aborted) return;
      if (assignment.status === "READY") {
        setState({ kind: "ready", card: response.card, operationalAssignment: assignment.operational_assignment,
          assignments: assignment.assignments ?? [], assignmentError: false });
        return;
      }
    } catch (error) {
      if (signal?.aborted) return;
    }
    setState({ kind: "ready", card: response.card, operationalAssignment: null,
      assignments: [], assignmentError: true });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void reload(controller.signal).catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setState({ kind: "unavailable" });
      });
    }, 0);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [reload]);

  async function downloadPdf() {
    setPdfError(null);
    const result = await downloadMyPersonalCardPdf();
    if (!result.ok) setPdfError(result.error);
  }

  return <PositionCabinetSectionShell title="Личная карточка" action={state.kind === "ready" ?
    <button type="button" onClick={() => void downloadPdf()}
      className="rounded border border-zinc-300 px-4 py-2 text-sm dark:border-zinc-700"
      data-testid="self-personal-card-download-pdf">PDF</button> : undefined}>
    <p className="mb-4 rounded-lg border border-zinc-200 bg-zinc-50 px-4 py-3 text-sm text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200" data-testid="self-personal-card-preparation-hint">Перед заполнением подготовьте фото и PDF-копии документов, которые хотите добавить или обновить. Прикрепите каждый документ в соответствующем разделе личной карточки.</p>
    {pdfError && <p role="alert" className="mb-4 text-sm text-red-700">{pdfError}</p>}
    {state.kind === "loading" && <p data-testid="self-personal-card-loading" className="text-base">Загрузка личной карточки…</p>}
    {state.kind === "ready" && <PersonalCardTabs card={state.card}
      operationalAssignment={state.operationalAssignment} assignments={state.assignments}
      assignmentError={state.assignmentError} onSaved={() => reload()} />}
    {state.kind === "person-not-linked" && <div className="rounded-xl border border-zinc-200 p-4 text-base dark:border-zinc-800" data-testid="self-personal-card-person-not-linked"><p className="font-medium">Личная карточка ещё не создана.</p><p className="mt-2 text-zinc-600 dark:text-zinc-400">Обратитесь в отдел кадров, чтобы создать и связать вашу личную карточку.</p></div>}
    {state.kind === "unavailable" && <div className="rounded-xl border border-zinc-200 p-4 text-base dark:border-zinc-800" data-testid="self-personal-card-unavailable">Карточка пока недоступна. Обратитесь в отдел кадров.</div>}
  </PositionCabinetSectionShell>;
}
