"use client";

import * as React from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { acceptWorkspace, downloadMemoOrderSource, getMemoOrderSources, mapOperationalOrdersApiError } from "../_lib/api";
import type { MemoOrderSources } from "../_lib/api";
import {
  addMemoOrderControl, assignMemoOrderPreparer, confirmMemoOrderControlClause, decideMemoOrderApproval,
  decideMemoOrderControlResult, downloadMemoOrderFile, getMemoOrderWorkflow,
  getDirectProjectOptions, updateMemoOrderBasis,
  removeMemoOrderControl, reviseMemoOrderMaterials, searchMemoOrderEmployees, startMemoOrderApproval,
  submitMemoOrderControlResult,
} from "../_lib/memoOrderApi";
import type { MemoOrderClause, MemoOrderWorkflow } from "../_lib/memoOrderApi";
import { SERVICE_DOCUMENT_BASES } from "@/lib/serviceDocumentBases";

type Person = { user_id: number; name: string; position_name: string | null; org_unit_id: number };
type Props = {
  workspaceId: number;
  workspaceStage?: string;
  workspaceVersion?: number;
  canAcceptWorkspace?: boolean;
  needsKazakhText?: boolean;
  canEnterKazakh?: boolean;
  canAssignTranslation?: boolean;
  canStartEditorial?: boolean;
  editorialPending?: boolean;
  onStartEditorial?: () => void;
  onOpenTranslation?: () => void;
  sources?: MemoOrderSources | null;
  onChanged?: () => void;
};

const visaLabel: Record<string, string> = {
  PENDING: "Ожидается виза", APPROVED: "Согласовано", RETURNED: "Возвращено с замечаниями", STALE: "Материалы изменены",
};
const controlLabel: Record<string, string> = {
  OPEN: "Ожидается результат", SUBMITTED: "На проверке", RETURNED: "Возвращено", ACCEPTED: "Принято",
};
const bindingLabel: Record<string, string> = {
  CHANGED: "Формулировка пункта изменена", RENUMBERED: "Пункт перенумерован",
  REMOVED: "Пункт отсутствует в текущей версии", UNBOUND: "Связь с пунктом приказа не подтверждена",
};
const clauseOption = (item: MemoOrderClause) => `${item.number}. ${item.text.replace(/\s+/g, " ")}`;
const eventLabel: Record<string, string> = {
  SIGNED: "подписания", REGISTERED: "регистрации", PUBLISHED: "публикации",
  EFFECTIVE: "вступления в силу", MANUAL: "указанной даты",
};

function EmployeeSelect({ workspaceId, label, selected, onSelect }: {
  workspaceId: number; label: string; selected?: Person | null; onSelect: (person: Person) => void;
}) {
  const [query, setQuery] = React.useState("");
  const [people, setPeople] = React.useState<Person[]>([]);
  React.useEffect(() => {
    if (query.trim().length < 2) { setPeople([]); return; }
    let active = true;
    const timer = window.setTimeout(() => {
      searchMemoOrderEmployees(workspaceId, query).then(data => { if (active) setPeople(data.items); })
        .catch(() => { if (active) setPeople([]); });
    }, 200);
    return () => { active = false; window.clearTimeout(timer); };
  }, [workspaceId, query]);
  return <div className="space-y-1">
    <label className="block text-sm font-medium">{label}</label>
    {selected && <p className="text-sm">Выбран: {selected.name}{selected.position_name ? ` · ${selected.position_name}` : ""}</p>}
    <input value={query} onChange={event => setQuery(event.target.value)}
      placeholder="Введите ФИО, например Тургазина" aria-label={`Поиск: ${label}`}
      className="w-full rounded border px-3 py-2 text-sm dark:bg-zinc-900" />
    {people.length > 0 && <div className="max-h-40 overflow-auto rounded border bg-white dark:bg-zinc-900">
      {people.map(person => <button key={person.user_id} type="button"
        onClick={() => { onSelect(person); setQuery(""); setPeople([]); }}
        className="block w-full border-b px-2 py-1.5 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800">
        {person.name}{person.position_name ? ` · ${person.position_name}` : ""}
      </button>)}
    </div>}
  </div>;
}

function currentInstruction(workflow: MemoOrderWorkflow): string {
  if (workflow.can_review) return "Проверьте приказ и приложение ниже, затем согласуйте или верните с замечаниями.";
  if (workflow.controls.some(item => item.controller_user_id === workflow.current_user_id && item.status === "SUBMITTED"))
    return "Проверьте поданный результат контрольного пункта.";
  if (workflow.controls.some(item => item.executor_user_id === workflow.current_user_id && ["OPEN", "RETURNED"].includes(item.status))
      && ["SIGNED", "REGISTERED", "PUBLISHED"].includes(workflow.document_status || ""))
    return "Приложите результат к своему контрольному пункту.";
  if (workflow.can_prepare && !workflow.document_id) {
    if (workflow.approval?.status === "RETURNED") return "Исправьте замечания, сохраните новую версию и повторно запустите согласование.";
    if (workflow.approval?.status === "PENDING" && workflow.approval.is_current) return "Ожидайте визы назначенных согласующих.";
    if (workflow.approval?.status === "APPROVED" && workflow.approval.is_current) return "Согласование завершено. Подготовьте официальный проект и проверьте контрольные пункты.";
    return "Выберите согласующего, запустите согласование и добавьте контрольный пункт до подписания.";
  }
  if (workflow.document_status === "PUBLISHED") return "Приказ опубликован. Контролируемые пункты и результаты показаны ниже.";
  if (workflow.document_status === "SIGNED") return "Приказ подписан. Следующий этап — регистрация и публикация.";
  if (workflow.document_id) return "Официальный проект подготовлен. Ожидается подписание.";
  return "Материалы проекта доступны для просмотра.";
}

export default function MemoOrderWorkflowSection({ workspaceId, workspaceStage, workspaceVersion, canAcceptWorkspace, needsKazakhText, canEnterKazakh, canAssignTranslation, canStartEditorial, editorialPending, onStartEditorial, onOpenTranslation, sources, onChanged }: Props) {
  const searchParams = useSearchParams();
  const requestedRoundId = searchParams.get("round");
  const [workflow, setWorkflow] = React.useState<MemoOrderWorkflow | null>(null);
  const [loadedSources, setLoadedSources] = React.useState<MemoOrderSources | null>(null);
  const [incomingOptions, setIncomingOptions] = React.useState<Array<{ incoming_document_id: number; registration_number: string; summary: string }>>([]);
  const [basisType, setBasisType] = React.useState("");
  const [basisMode, setBasisMode] = React.useState<"none" | "incoming" | "manual">("none");
  const [basisIncoming, setBasisIncoming] = React.useState("");
  const [basisManual, setBasisManual] = React.useState("");
  const [unavailable, setUnavailable] = React.useState(false);
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [changePreparer, setChangePreparer] = React.useState(false);
  const [preparer, setPreparer] = React.useState<Person | null>(null);
  const [reviewers, setReviewers] = React.useState<Person[]>([]);
  const [comment, setComment] = React.useState("");
  const [orderFile, setOrderFile] = React.useState<File>();
  const [regulationFile, setRegulationFile] = React.useState<File>();
  const [kkRegulationFile, setKkRegulationFile] = React.useState<File>();
  const orderInputRef = React.useRef<HTMLInputElement>(null);
  const regulationInputRef = React.useRef<HTMLInputElement>(null);
  const kkRegulationInputRef = React.useRef<HTMLInputElement>(null);
  const [kkOrderFile, setKkOrderFile] = React.useState<File>();
  const kkOrderInputRef = React.useRef<HTMLInputElement>(null);
  const [showControlForm, setShowControlForm] = React.useState(false);
  const [clauseIndex, setClauseIndex] = React.useState("");
  const [expected, setExpected] = React.useState("");
  const [executor, setExecutor] = React.useState<Person | null>(null);
  const [controller, setController] = React.useState<Person | null>(null);
  const [dueKind, setDueKind] = React.useState<"ABSOLUTE" | "RELATIVE">("ABSOLUTE");
  const [dueDate, setDueDate] = React.useState("");
  const [trigger, setTrigger] = React.useState("SIGNED");
  const [days, setDays] = React.useState("0");
  const [manualDate, setManualDate] = React.useState("");
  const [checkDate, setCheckDate] = React.useState("");

  const reload = React.useCallback(async () => {
    try {
      const next = await getMemoOrderWorkflow(workspaceId);
      setWorkflow(next);
      setBasisType(next.basis_type_code || "");
      setBasisMode(next.basis_incoming_document_id ? "incoming" : next.basis_manual_requisites ? "manual" : "none");
      setBasisIncoming(next.basis_incoming_document_id ? String(next.basis_incoming_document_id) : "");
      setBasisManual(next.basis_manual_requisites || "");
      setUnavailable(false);
    }
    catch { setWorkflow(null); setUnavailable(true); }
  }, [workspaceId]);
  React.useEffect(() => { void reload(); }, [reload]);
  React.useEffect(() => {
    if (!workflow?.basis_editable) return;
    let active = true;
    getDirectProjectOptions().then(value => {
      if (active) setIncomingOptions(value.incoming_documents || []);
    }).catch(() => { if (active) setIncomingOptions([]); });
    return () => { active = false; };
  }, [workflow?.basis_editable]);
  React.useEffect(() => {
    if (sources !== undefined) return;
    let active = true;
    getMemoOrderSources(workspaceId).then(value => { if (active) setLoadedSources(value); })
      .catch(() => { if (active) setLoadedSources(null); });
    return () => { active = false; };
  }, [workspaceId, sources]);

  async function run(action: () => Promise<unknown>, notifyParent = true) {
    setBusy(true); setError("");
    try { await action(); await reload(); if (notifyParent) onChanged?.(); }
    catch (cause) { setError(mapOperationalOrdersApiError(cause, "Не удалось выполнить действие")); }
    finally { setBusy(false); }
  }
  async function saveKit() {
    const selected = [orderFile, kkOrderFile, regulationFile, kkRegulationFile].filter((file): file is File => Boolean(file));
    if (!selected.length) return;
    setBusy(true); setError("");
    try {
      await reviseMemoOrderMaterials(workspaceId, orderFile, regulationFile, kkOrderFile, kkRegulationFile);
      setOrderFile(undefined); setKkOrderFile(undefined);
      setRegulationFile(undefined); setKkRegulationFile(undefined);
      for (const input of [orderInputRef, kkOrderInputRef, regulationInputRef, kkRegulationInputRef]) {
        if (input.current) input.current.value = "";
      }
      await reload();
      onChanged?.();
    } catch (cause) {
      setError(`Не сохранились файлы ${selected.map(file => `«${file.name}»`).join(", ")}: ${mapOperationalOrdersApiError(cause, "Ошибка сохранения")}`);
    } finally { setBusy(false); }
  }
  function fileError(cause: unknown) { setError(cause instanceof Error ? cause.message : "Файл недоступен"); }
  if (unavailable || !workflow) return null;

  const canApproveSetup = workflow.can_prepare && !workflow.document_id
    && (workflow.approval?.status !== "PENDING" || !workflow.approval.is_current);
  const selectedFiles = Boolean(orderFile || kkOrderFile || regulationFile || kkRegulationFile);
  const effectiveSources = sources === undefined ? loadedSources : sources;
  const incomingSource = workflow.source_incoming_document ?? effectiveSources?.source_incoming_document;
  const basisTypeLabel = SERVICE_DOCUMENT_BASES.find(item => item.code === workflow.basis_type_code)?.title || workflow.basis_type_code;
  const kitRows = [
    { key: "order", label: "Приказ RU", name: workflow.material.order_file_name, file: orderFile, ref: orderInputRef, set: setOrderFile },
    { key: "kk-order", label: "Приказ KK", name: workflow.material.kk_order_file_name, file: kkOrderFile, ref: kkOrderInputRef, set: setKkOrderFile },
    { key: "regulation", label: "Приложение RU", name: workflow.material.regulation_file_name, file: regulationFile, ref: regulationInputRef, set: setRegulationFile },
    { key: "kk-regulation", label: "Приложение KK", name: workflow.material.kk_regulation_file_name, file: kkRegulationFile, ref: kkRegulationInputRef, set: setKkRegulationFile },
  ];
  const missingKit = kitRows.filter(row => !row.name).map(row => row.label);
  const kitComplete = missingKit.length === 0;
  const pendingVisa = workflow.approval?.status === "PENDING" && workflow.approval.is_current;
  const pendingReviewers = workflow.visas.filter(visa => visa.status === "PENDING")
    .map(visa => visa.reviewer_name).join(", ");
  const pendingVisaText = pendingVisa
    ? `Ожидается виза: ${pendingReviewers || "назначенный согласующий"}. Версия материалов № ${workflow.material.version_no}.`
    : null;
  const requestedRoundStale = requestedRoundId != null &&
    (Number(requestedRoundId) !== workflow.approval?.id || !workflow.approval?.is_current);
  function openKit() {
    document.getElementById("order-materials")?.scrollIntoView({ behavior: "smooth", block: "start" });
    kkRegulationInputRef.current?.focus();
  }
  const awaitingAcceptance = workspaceStage === "SUBMITTED" && !workflow.document_id
    && workflow.approval?.status === "APPROVED" && workflow.approval.is_current;
  const canEditControls = workflow.can_prepare && !["SIGNED", "REGISTERED", "PUBLISHED"].includes(workflow.document_status || "");
  const selectedClause = clauseIndex === "" ? null : workflow.clauses[Number(clauseIndex)] || null;
  const controlMissing = !selectedClause ? "Выберите пункт из текущей версии приказа" : !expected.trim() ? "Укажите ожидаемый результат"
    : !executor ? "Выберите исполнителя" : !controller ? "Выберите контролирующего"
    : dueKind === "ABSOLUTE" && !dueDate ? "Укажите срок исполнения"
    : dueKind === "RELATIVE" && trigger === "MANUAL" && !manualDate ? "Укажите дату события"
    : dueKind === "RELATIVE" && (!Number.isInteger(Number(days)) || Number(days) < 0) ? "Укажите число календарных дней" : "";

  return <div className="space-y-4" aria-label="Подготовка и контроль приказа">
    <section className="rounded-xl border border-blue-300 bg-blue-50 p-4 text-sm dark:border-blue-700 dark:bg-blue-950/30" aria-label="Что нужно сделать сейчас">
      <h3 className="font-semibold text-blue-950 dark:text-blue-100">Что нужно сделать сейчас</h3>
      <p className="mt-1">{requestedRoundStale
        ? "Ссылка ведёт на устаревший раунд. Перейдите к актуальной версии в разделе согласования ниже."
        : selectedFiles ? "Сохраните выбранные файлы комплекта RU/KK."
        : missingKit.length && workflow.can_prepare && !workflow.document_id
          ? `Добавьте недостающие файлы: ${missingKit.join(", ")}. Затем отправьте комплект на согласование.`
        : pendingVisaText
          ? pendingVisaText
        : awaitingAcceptance
          ? canAcceptWorkspace ? "Согласование завершено. Следующий шаг — принять переданный проект." : "Согласование завершено. Проект принимает его создатель или сотрудник с правом обработки."
        : workspaceStage === "ACCEPTED" && canStartEditorial
          ? "Проект принят. Следующий шаг — передать его на редакционную подготовку."
        : needsKazakhText && workspaceStage && ["ACCEPTED", "READY_FOR_EDITORIAL", "TRANSLATION_REQUIRED", "TRANSLATION_IN_PROGRESS", "CONTENT_CONFIRMATION_REQUIRED", "BILINGUAL_RECONCILIATION"].includes(workspaceStage)
          ? canEnterKazakh ? "Внесите готовую казахскую версию текста в блоке перевода." : canAssignTranslation ? "Назначьте переводчика в разделе редакционной подготовки." : "Ожидается подготовка казахского текста сотрудником с доступом."
        : currentInstruction(workflow)}</p>
      {pendingVisaText && selectedFiles && <p className="mt-2">{pendingVisaText}</p>}
      {missingKit.length > 0 && workflow.can_prepare && !workflow.document_id &&
        <button type="button" className="mt-2 text-blue-800 underline" onClick={openKit}>Перейти к комплекту RU/KK</button>}
      {awaitingAcceptance && canAcceptWorkspace && workspaceVersion != null &&
        <button type="button" disabled={busy} className="mt-3 rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
          onClick={() => void run(() => acceptWorkspace(workspaceId, workspaceVersion))}>Принять проект</button>}
      {workspaceStage === "ACCEPTED" && canStartEditorial &&
        <button type="button" disabled={editorialPending} className="mt-3 rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
          onClick={onStartEditorial}>Передать на редакционную подготовку</button>}
      {workspaceStage && ["ACCEPTED", "READY_FOR_EDITORIAL", "TRANSLATION_REQUIRED", "TRANSLATION_IN_PROGRESS", "CONTENT_CONFIRMATION_REQUIRED", "BILINGUAL_RECONCILIATION"].includes(workspaceStage) && needsKazakhText && (canEnterKazakh || canAssignTranslation) &&
        <div className="mt-3 flex flex-wrap gap-2">
          {canEnterKazakh && <button type="button" className="rounded-lg bg-blue-700 px-3 py-2 font-medium text-white" onClick={onOpenTranslation}>Внести готовую казахскую версию</button>}
          {canAssignTranslation && <button type="button" className="rounded-lg border border-blue-700 px-3 py-2 font-medium text-blue-800" onClick={onOpenTranslation}>Назначить переводчика</button>}
        </div>}
      {error && <p role="alert" className="mt-3 rounded border border-red-200 bg-red-50 p-2 text-sm text-red-800">{error}</p>}
    </section>

    <section id="order-materials" className="rounded-xl border p-4 text-sm dark:border-zinc-800" aria-label="Комплект RU/KK">
      <div className="mb-4 space-y-1 rounded-lg border p-3 dark:border-zinc-700">
        <h3 className="font-semibold">Материалы и основание</h3>
        {workflow.basis_editable ? <div className="space-y-2">
          <label className="block">Вид основания
            <select aria-label="Вид основания" value={basisType} onChange={event => setBasisType(event.target.value)}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
              <option value="">Не выбран</option>
              {SERVICE_DOCUMENT_BASES.map(item => <option key={item.code} value={item.code}>{item.title}</option>)}
            </select>
          </label>
          <label className="block">Конкретное основание
            <select value={basisMode} onChange={event => setBasisMode(event.target.value as "none" | "incoming" | "manual")}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
              <option value="none">Не указано</option>
              <option value="incoming">Документ из «Входящей информации»</option>
              <option value="manual">Указать реквизиты вручную</option>
            </select>
          </label>
          {basisMode === "incoming" && <label className="block">Входящий документ
            <select value={basisIncoming} onChange={event => setBasisIncoming(event.target.value)}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
              <option value="">Выберите документ</option>
              {incomingOptions.map(item => <option key={item.incoming_document_id} value={item.incoming_document_id}>
                {item.registration_number} · {item.summary}
              </option>)}
            </select>
          </label>}
          {basisMode === "manual" && <label className="block">Реквизиты основания
            <textarea value={basisManual} onChange={event => setBasisManual(event.target.value)} maxLength={2000}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" />
          </label>}
          <button type="button" disabled={busy || (basisType ? (basisMode === "none" || (basisMode === "incoming" && !basisIncoming) || (basisMode === "manual" && !basisManual.trim())) : basisMode !== "none")}
            className="rounded border px-3 py-1.5 disabled:opacity-50" onClick={() => void run(async () => {
              await updateMemoOrderBasis(workspaceId, {
                basis_type_code: basisType || null,
                basis_incoming_document_id: basisMode === "incoming" ? Number(basisIncoming) : null,
                basis_manual_requisites: basisMode === "manual" ? basisManual.trim() : null,
              });
              if (sources === undefined) setLoadedSources(await getMemoOrderSources(workspaceId).catch(() => null));
            })}>Сохранить основание</button>
        </div> : <p>Вид основания: {basisTypeLabel || "Не указан"}</p>}
        {workflow.basis_manual_requisites && <p className="whitespace-pre-wrap">Реквизиты: {workflow.basis_manual_requisites}</p>}
        {incomingSource && <Link href={`/directory/incoming-information/documents/${incomingSource.incoming_document_id}`}
          className="text-blue-700 underline">Входящий документ {incomingSource.registration_number}</Link>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Комплект RU/KK</h3>
        <span className="text-xs text-zinc-500">Версия материалов {workflow.material.version_no}</span>
      </div>
      <p className="mt-1 text-zinc-600 dark:text-zinc-300">{kitComplete ? "Все четыре DOCX сохранены." : `Не хватает: ${missingKit.join(", ")}.`}</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {kitRows.map(row => <div key={row.key} id={row.key === "kk-order" ? "order-translation" : undefined}
          className="rounded-lg border p-3 dark:border-zinc-700">
          <div className="font-semibold">{row.label}</div>
          <div className="break-all">{row.name ? `Сохранён: ${row.name}` : "Не загружен"}</div>
          {row.name && <button type="button" className="text-blue-700 underline"
            onClick={() => void downloadMemoOrderFile(`/${workspaceId}/materials/${row.key}/file`, row.name!).catch(fileError)}>Скачать DOCX</button>}
          {workflow.can_prepare && !workflow.document_id && <label className="mt-2 block">
            <span className="sr-only">Выбрать файл: {row.label}</span>
            <input ref={row.ref} id={row.key === "kk-regulation" ? "kk-regulation-upload" : undefined}
              type="file" accept=".docx" aria-label={`Выбрать файл: ${row.label}`}
              onChange={event => row.set(event.target.files?.[0])} />
          </label>}
          {row.file && <div className="mt-1 break-all text-blue-800 dark:text-blue-200">{row.file.name} · Выбран, но не сохранён</div>}
        </div>)}
      </div>
      {workflow.can_prepare && !workflow.document_id && <button type="button" disabled={busy || !selectedFiles}
        className="mt-3 rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50"
        onClick={() => void saveKit()}>Сохранить комплект RU/KK</button>}
      {effectiveSources && <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {effectiveSources.source_memo_id && <Link href={`/profile/documents/memos/${effectiveSources.source_memo_id}`} className="text-blue-700 underline">Исходная записка № {effectiveSources.source_memo_id}</Link>}
        {effectiveSources.memo_id && <Link href={`/profile/documents/memos/${effectiveSources.memo_id}`} className="text-blue-700 underline">Записка директору № {effectiveSources.memo_id}</Link>}
        {effectiveSources.task_id && <Link href={`/profile/documents/memos/tasks/${effectiveSources.task_id}`} className="text-blue-700 underline">Поручение № {effectiveSources.task_id}</Link>}
      </div>}
      {effectiveSources && (effectiveSources.order_file_name || effectiveSources.regulation_file_name) && <details className="mt-2 text-xs"><summary className="cursor-pointer text-blue-700">Исходные файлы из поручения</summary>
        <div className="mt-1 flex flex-wrap gap-4">
          <button type="button" className="underline" onClick={() => void downloadMemoOrderSource(workspaceId, "order", effectiveSources.order_file_name).catch(fileError)}>Скачать исходный приказ</button>
          <button type="button" className="underline" onClick={() => void downloadMemoOrderSource(workspaceId, "regulation", effectiveSources.regulation_file_name).catch(fileError)}>Скачать исходное приложение</button>
        </div>
      </details>}
    </section>

    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span>Ответственный за подготовку: <strong>{workflow.preparer_name}</strong></span>
      {workflow.can_assign_preparer && <button type="button" className="text-blue-700 underline" onClick={() => setChangePreparer(value => !value)}>Изменить</button>}
    </div>
    {changePreparer && workflow.can_assign_preparer && <div className="max-w-md rounded-lg border p-3 text-sm">
      <EmployeeSelect workspaceId={workspaceId} label="Новый ответственный" selected={preparer} onSelect={setPreparer} />
      <button type="button" disabled={busy || !preparer} className="mt-2 rounded border px-3 py-1.5 disabled:opacity-50"
        onClick={() => void run(async () => { await assignMemoOrderPreparer(workspaceId, preparer!.user_id); setChangePreparer(false); setPreparer(null); })}>Сохранить ответственного</button>
    </div>}

    <div className="grid items-start gap-4 lg:grid-cols-2">
      <section className={`rounded-xl border p-4 text-sm ${canApproveSetup || workflow.can_review ? "border-blue-400 bg-blue-50/50 dark:border-blue-700 dark:bg-blue-950/30" : "dark:border-zinc-800"}`} aria-label="Согласование">
        <h3 className="font-semibold">Согласование</h3>
        <p className="mt-1 text-zinc-600 dark:text-zinc-300">{workflow.approval ? `${visaLabel[workflow.approval.status] || workflow.approval.status}${workflow.approval.is_current ? "" : " · версия изменена"}` : "Не запускалось"}</p>
        {requestedRoundStale && <p role="alert" className="mt-2 rounded border border-amber-400 bg-amber-50 p-2 text-amber-900">
          Открытая ссылка ведёт на устаревший раунд. Текущая версия материалов: {workflow.material.version_no}.{" "}
          <Link className="underline" href={`/directory/operational-orders/workspaces/${workspaceId}${workflow.approval?.is_current ? `?round=${workflow.approval.id}` : ""}`}>
            Перейти к актуальной версии
          </Link>
        </p>}
        {workflow.visas.map(visa => <p key={visa.id} className="mt-1">{visa.reviewer_name}: {visaLabel[visa.status] || visa.status}{visa.comment ? ` · ${visa.comment}` : ""}</p>)}
        {canApproveSetup && <div className="mt-3 space-y-2">
          <EmployeeSelect workspaceId={workspaceId} label="Согласующий · обязательно" onSelect={person =>
            setReviewers(old => old.some(item => item.user_id === person.user_id) ? old : [...old, person])} />
          {reviewers.map(person => <p key={person.user_id}>{person.name}{" "}<button type="button" className="text-blue-700 underline"
            onClick={() => setReviewers(old => old.filter(item => item.user_id !== person.user_id))}>Убрать</button></p>)}
          <div className="flex flex-wrap items-center gap-2"><button type="button" disabled={busy || reviewers.length === 0 || !kitComplete || selectedFiles}
            className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50"
            onClick={() => void run(async () => { await startMemoOrderApproval(workspaceId, reviewers.map(item => item.user_id)); setReviewers([]); })}>Отправить на согласование</button>
            {!reviewers.length && <span className="text-xs text-amber-800 dark:text-amber-300">Выберите согласующего</span>}
            {!kitComplete && <span className="text-xs text-amber-800">Сначала сохраните все четыре файла комплекта.</span>}
            {selectedFiles && <span className="text-xs text-amber-800">Сначала сохраните выбранные файлы.</span>}</div>
        </div>}
        {workflow.can_review && !requestedRoundStale && workflow.approval && <div className="mt-3 space-y-2">
          <label className="block">Замечание при возврате · обязательно <textarea value={comment} onChange={event => setComment(event.target.value)}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" /></label>
          <div className="flex flex-wrap gap-2"><button type="button" disabled={busy} className="rounded bg-green-700 px-3 py-2 text-white"
            onClick={() => void run(() => decideMemoOrderApproval(workspaceId, workflow.approval!.id, "APPROVED", comment))}>Согласовать</button>
            <button type="button" disabled={busy || !comment.trim()} className="rounded border px-3 py-2 disabled:opacity-50"
              onClick={() => void run(() => decideMemoOrderApproval(workspaceId, workflow.approval!.id, "RETURNED", comment))}>Вернуть с замечаниями</button></div>
          {!comment.trim() && <p className="text-xs text-zinc-500">Для возврата укажите замечание.</p>}
        </div>}
      </section>

      <section className={`rounded-xl border p-4 text-sm ${canEditControls ? "border-blue-400 bg-blue-50/50 dark:border-blue-700 dark:bg-blue-950/30" : "dark:border-zinc-800"}`} aria-label="Контролируемые пункты">
        <h3 className="font-semibold">Контролируемые пункты</h3>
        {!workflow.controls.length && <p className="mt-1 text-zinc-600 dark:text-zinc-300">Пункты пока не добавлены.</p>}
        {workflow.controls.map(item => <ControlRow key={item.id} item={item} actor={workflow.current_user_id}
          signed={["SIGNED", "REGISTERED", "PUBLISHED"].includes(workflow.document_status || "")}
          canEdit={canEditControls} clauses={workflow.clauses} textVersion={workflow.text_version}
          busy={busy} run={run} setError={setError} />)}
        {canEditControls && <button type="button" className="mt-3 rounded border border-blue-700 px-3 py-2 text-blue-700"
          onClick={() => setShowControlForm(value => !value)}>{showControlForm ? "Свернуть форму" : "Добавить контрольный пункт"}</button>}
        {canEditControls && showControlForm && <div className="mt-3 space-y-3 rounded-lg border bg-white p-3 dark:bg-zinc-950">
          <label className="block font-medium">Пункт текущей версии приказа · обязательно
            <select value={clauseIndex} onChange={event => setClauseIndex(event.target.value)}
              className="mt-1 w-full rounded border px-3 py-2 dark:bg-zinc-900">
              <option value="">Выберите пункт</option>
              {workflow.clauses.map((item, index) => <option key={`${item.number}-${index}`} value={index}>{clauseOption(item)}</option>)}
            </select></label>
          {!workflow.clauses.length && <p className="text-amber-800">В текущем тексте нет нумерованных пунктов приказа.</p>}
          <label className="block font-medium">Ожидаемый результат · обязательно <input value={expected} onChange={event => setExpected(event.target.value)}
            className="mt-1 w-full rounded border px-3 py-2 dark:bg-zinc-900" /></label>
          <EmployeeSelect workspaceId={workspaceId} label="Исполнитель · обязательно" selected={executor} onSelect={setExecutor} />
          <EmployeeSelect workspaceId={workspaceId} label="Контролирующий · обязательно" selected={controller} onSelect={setController} />
          <label className="block font-medium">Тип срока · обязательно <select value={dueKind}
            onChange={event => setDueKind(event.target.value as "ABSOLUTE" | "RELATIVE")}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
            <option value="ABSOLUTE">Календарная дата</option><option value="RELATIVE">После события</option>
          </select></label>
          {dueKind === "ABSOLUTE" ? <label className="block font-medium">Срок исполнения · обязательно <input type="date" value={dueDate}
            onChange={event => setDueDate(event.target.value)} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" /></label>
            : <div className="grid gap-2 sm:grid-cols-2">
              <label className="block font-medium">Событие отсчёта · обязательно <select value={trigger} onChange={event => setTrigger(event.target.value)}
                className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">{Object.entries(eventLabel).map(([value, label]) => <option key={value} value={value}>После {label}</option>)}</select></label>
              <label className="block font-medium">Календарных дней · обязательно <input type="number" min="0" value={days} onChange={event => setDays(event.target.value)}
                className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" /></label>
              {trigger === "MANUAL" && <label className="block font-medium">Дата события · обязательно <input type="date" value={manualDate}
                onChange={event => setManualDate(event.target.value)} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" /></label>}
            </div>}
          <label className="block">Отдельная дата проверки · необязательно <input type="date" value={checkDate}
            onChange={event => setCheckDate(event.target.value)} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" /></label>
          <div className="flex flex-wrap items-center gap-2"><button type="button" disabled={busy || !!controlMissing}
            className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50" onClick={() => void run(async () => {
              await addMemoOrderControl(workspaceId, { version_kind: workflow.text_version.kind,
                version_id: workflow.text_version.id, clause_number: selectedClause!.number, clause_text: selectedClause!.text,
                expected_result: expected, executor_user_id: executor!.user_id,
                controller_user_id: controller!.user_id, due_kind: dueKind, due_date: dueKind === "ABSOLUTE" ? dueDate : null,
                trigger_event: dueKind === "RELATIVE" ? trigger : null,
                offset_calendar_days: dueKind === "RELATIVE" ? Number(days) : null,
                manual_trigger_date: dueKind === "RELATIVE" && trigger === "MANUAL" ? manualDate : null,
                check_date: checkDate || null });
              setClauseIndex(""); setExpected(""); setShowControlForm(false);
            })}>Сохранить контрольный пункт</button>{controlMissing && <span className="text-xs text-amber-800 dark:text-amber-300">{controlMissing}</span>}</div>
        </div>}
      </section>
    </div>
  </div>;
}

function ControlRow({ item, actor, signed, canEdit, clauses, textVersion, busy, run, setError }: {
  item: MemoOrderWorkflow["controls"][number]; actor: number; signed: boolean; canEdit: boolean; busy: boolean;
  clauses: MemoOrderClause[]; textVersion: MemoOrderWorkflow["text_version"];
  run: (action: () => Promise<unknown>) => Promise<void>; setError: (error: string) => void;
}) {
  const [file, setFile] = React.useState<File>();
  const [comment, setComment] = React.useState("");
  const [replacementIndex, setReplacementIndex] = React.useState("");
  const replacement = replacementIndex === "" ? null : clauses[Number(replacementIndex)] || null;
  const binding = item.clause_binding;
  return <article className="mt-2 space-y-1 rounded-lg border bg-white p-3 text-sm dark:bg-zinc-950">
    <h4 className="font-medium">{item.signed_clause ? clauseOption(item.signed_clause) : item.clause} · {signed && item.status === "OPEN"
      ? controlLabel.OPEN : !signed && item.status === "OPEN" ? "Срок начнётся после подписания" : controlLabel[item.status] || item.status}</h4>
    {signed && item.signed_clause && <p className="text-xs text-zinc-500">Формулировка из подписанной версии приказа</p>}
    {signed && !item.signed_clause && <p className="text-xs text-amber-800">Связь с нумерованным пунктом подписанной версии не установлена.</p>}
    {!signed && binding.status !== "CURRENT" && <div className="mt-2 space-y-2 rounded border border-amber-300 bg-amber-50 p-2 text-amber-950">
      <p>{bindingLabel[binding.status]}. Подтвердите связь с пунктом текущей версии перед подписанием.</p>
      {binding.latest && <p>Ранее: {clauseOption({ number: binding.latest.clause_number, text: binding.latest.clause_text })}</p>}
      {binding.suggested && <p>Возможно, сейчас: {clauseOption(binding.suggested)}</p>}
      {canEdit && <><label className="block">Пункт текущей версии
        <select value={replacementIndex} onChange={event => setReplacementIndex(event.target.value)}
          className="mt-1 w-full rounded border bg-white p-2 dark:bg-zinc-900">
          <option value="">Выберите пункт для подтверждения</option>
          {clauses.map((clause, index) => <option key={`${clause.number}-${index}`} value={index}>{clauseOption(clause)}</option>)}
        </select></label>
        <div className="flex flex-wrap gap-2"><button type="button" disabled={busy || !replacement} className="rounded border px-2 py-1 disabled:opacity-50"
          onClick={() => void run(async () => { await confirmMemoOrderControlClause(item.id, {
            version_kind: textVersion.kind, version_id: textVersion.id,
            clause_number: replacement!.number, clause_text: replacement!.text,
          }); setReplacementIndex(""); })}>Подтвердить связь</button>
          <button type="button" disabled={busy} className="rounded border px-2 py-1"
            onClick={() => void run(() => removeMemoOrderControl(item.id))}>Убрать контрольный пункт</button></div></>}
    </div>}
    <p>Исполнитель: {item.executor_name} · Контролирующий: {item.controller_name}</p>
    <p>Ожидаемый результат: {item.expected_result}</p>
    <p>Срок: {item.actual_due_date || (item.due_kind === "RELATIVE" ? `через ${item.offset_calendar_days} дн. после ${eventLabel[item.trigger_event || ""] || item.trigger_event}` : "Не указан")}</p>
    {item.check_date && <p>Дата проверки: {item.check_date}</p>}
    {item.results.map(result => <p key={result.id}>{result.file_name} · {result.decision ? controlLabel[result.decision] : "На проверке"}
      {result.controller_comment ? ` · ${result.controller_comment}` : ""}{" "}
      <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoOrderFile(`/controls/${item.id}/results/${result.id}/file`, result.file_name)
        .catch(cause => setError(cause instanceof Error ? cause.message : "Файл недоступен"))}>Скачать</button></p>)}
    {signed && actor === item.executor_user_id && ["OPEN", "RETURNED"].includes(item.status) && <div className="flex flex-wrap gap-2">
      <input type="file" accept=".docx,.pdf" onChange={event => setFile(event.target.files?.[0])} />
      <button type="button" disabled={busy || !file} className="rounded border px-2 py-1 disabled:opacity-50"
        onClick={() => void run(async () => { await submitMemoOrderControlResult(item.id, file!); setFile(undefined); })}>Сдать результат</button></div>}
    {actor === item.controller_user_id && item.status === "SUBMITTED" && <div className="space-y-1">
      <label className="block">Замечание при возврате <textarea value={comment} onChange={event => setComment(event.target.value)} className="w-full rounded border p-2 dark:bg-zinc-900" /></label>
      <button type="button" disabled={busy} className="mr-2 rounded border px-2 py-1" onClick={() => void run(() => decideMemoOrderControlResult(item.id, "ACCEPTED", comment))}>Принять</button>
      <button type="button" disabled={busy || !comment.trim()} className="rounded border px-2 py-1 disabled:opacity-50"
        onClick={() => void run(() => decideMemoOrderControlResult(item.id, "RETURNED", comment))}>Вернуть</button>
    </div>}
  </article>;
}
