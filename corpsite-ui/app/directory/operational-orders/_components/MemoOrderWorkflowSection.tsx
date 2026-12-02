"use client";

import * as React from "react";
import Link from "next/link";
import { acceptWorkspace, downloadMemoOrderSource, mapOperationalOrdersApiError } from "../_lib/api";
import type { MemoOrderSources } from "../_lib/api";
import {
  addMemoOrderControl, assignMemoOrderPreparer, confirmMemoOrderControlClause, decideMemoOrderApproval,
  decideMemoOrderControlResult, downloadMemoOrderFile, getMemoOrderWorkflow,
  removeMemoOrderControl, reviseMemoOrderMaterials, searchMemoOrderEmployees, startMemoOrderApproval,
  submitMemoOrderControlResult,
} from "../_lib/memoOrderApi";
import type { MemoOrderClause, MemoOrderWorkflow } from "../_lib/memoOrderApi";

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
  const [workflow, setWorkflow] = React.useState<MemoOrderWorkflow | null>(null);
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
  const materialsDetailsRef = React.useRef<HTMLDetailsElement>(null);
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
    try { setWorkflow(await getMemoOrderWorkflow(workspaceId)); setUnavailable(false); }
    catch { setWorkflow(null); setUnavailable(true); }
  }, [workspaceId]);
  React.useEffect(() => { void reload(); }, [reload]);

  async function run(action: () => Promise<unknown>, notifyParent = true) {
    setBusy(true); setError("");
    try { await action(); await reload(); if (notifyParent) onChanged?.(); }
    catch (cause) { setError(mapOperationalOrdersApiError(cause, "Не удалось выполнить действие")); }
    finally { setBusy(false); }
  }
  async function saveKazakhFile(kind: "annex" | "order") {
    const file = kind === "annex" ? kkRegulationFile : kkOrderFile;
    if (!file) return;
    const label = kind === "annex" ? "казахское приложение" : "казахскую версию приказа";
    const otherFileSelected = kind === "annex" ? Boolean(kkOrderFile) : Boolean(kkRegulationFile);
    setBusy(true); setError("");
    try {
      await reviseMemoOrderMaterials(workspaceId, undefined, undefined,
        kind === "order" ? file : undefined, kind === "annex" ? file : undefined);
    } catch (cause) {
      setError(`Не удалось сохранить ${label} «${file.name}»: ${mapOperationalOrdersApiError(cause, "Ошибка сохранения")}`);
      setBusy(false);
      return;
    }
    if (kind === "annex") {
      setKkRegulationFile(undefined);
      if (kkRegulationInputRef.current) kkRegulationInputRef.current.value = "";
    } else {
      setKkOrderFile(undefined);
      if (kkOrderInputRef.current) kkOrderInputRef.current.value = "";
    }
    try { await reload(); if (!otherFileSelected) onChanged?.(); }
    finally { setBusy(false); }
  }
  function fileError(cause: unknown) { setError(cause instanceof Error ? cause.message : "Файл недоступен"); }
  if (unavailable || !workflow) return null;

  const canApproveSetup = workflow.can_prepare && !workflow.document_id
    && (workflow.approval?.status !== "PENDING" || !workflow.approval.is_current);
  const needsKazakhAnnex = workflow.can_prepare && !workflow.document_id
    && !workflow.material.kk_regulation_file_name;
  const selectedKazakhFile = Boolean(kkRegulationFile || kkOrderFile);
  const pendingVisa = workflow.approval?.status === "PENDING" && workflow.approval.is_current;
  const pendingReviewers = workflow.visas.filter(visa => visa.status === "PENDING")
    .map(visa => visa.reviewer_name).join(", ");
  const pendingVisaText = pendingVisa
    ? `Ожидается виза: ${pendingReviewers || "назначенный согласующий"}. Версия материалов № ${workflow.material.version_no}.`
    : null;
  function openKazakhAnnexUpload() {
    if (materialsDetailsRef.current) materialsDetailsRef.current.open = true;
    window.requestAnimationFrame(() => {
      kkRegulationInputRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      kkRegulationInputRef.current?.focus();
    });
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
      <p className="mt-1">{selectedKazakhFile
        ? kkRegulationFile && kkOrderFile
          ? "Сохраните выбранные казахские DOCX по очереди. После каждого сохранения материалы получат новую версию."
          : kkRegulationFile
            ? "Сохраните выбранное казахское приложение. После сохранения карточка покажет текущий этап."
            : "Сохраните выбранную казахскую версию приказа. После сохранения карточка покажет текущий этап."
        : needsKazakhAnnex
        ? "Загрузите приложение на казахском в разделе «Материалы и основание». Новая версия материалов пройдёт повторное согласование."
        : pendingVisaText
        ? pendingVisaText
        : awaitingAcceptance
        ? canAcceptWorkspace
          ? "Согласование завершено. Следующий шаг — принять переданный проект."
          : "Согласование завершено. Проект принимает его создатель или сотрудник с правом обработки в разделе «Производственные приказы → Рабочие проекты»."
        : workspaceStage === "ACCEPTED"
          ? canStartEditorial
            ? "Проект принят. Следующий шаг — передать его на редакционную подготовку. Переводчика затем назначает сотрудник с правом назначения перевода в разделе «Производственные приказы → Рабочие проекты → Перевод». Готовый казахский текст можно внести в блоке «Перевод»."
            : "Проект принят. Редакционную подготовку запускает создатель проекта или сотрудник с правом обработки в разделе «Производственные приказы → Рабочие проекты»."
        : workspaceStage && ["READY_FOR_EDITORIAL", "TRANSLATION_REQUIRED", "TRANSLATION_IN_PROGRESS", "CONTENT_CONFIRMATION_REQUIRED", "BILINGUAL_RECONCILIATION"].includes(workspaceStage) && needsKazakhText
          ? canEnterKazakh
            ? "Нет казахского текста. Внесите готовую версию ниже. Переводчика назначает сотрудник с правом назначения перевода в разделе «Производственные приказы → Рабочие проекты → Редакционная подготовка и проверки → Перевод»."
            : canAssignTranslation
              ? "Нет казахского текста. Назначьте переводчика в разделе «Редакционная подготовка и проверки → Перевод»."
              : "Нет казахского текста. Его вносит создатель проекта или сотрудник с правом обработки; переводчика назначает сотрудник с правом назначения перевода в разделе «Производственные приказы → Рабочие проекты → Перевод»."
        : workspaceStage === "ACCEPTED" && workflow.approval?.status === "APPROVED"
          ? "Проект принят. Проверьте рабочий текст в разделе «Редакционная подготовка и проверки»."
          : currentInstruction(workflow)}</p>
      {selectedKazakhFile && <div className="mt-3 space-y-2">
        {kkRegulationFile && <div className="rounded-lg border border-blue-300 bg-white/80 p-3 dark:bg-blue-950/40">
          <p className="break-all"><strong>Приложение на казахском:</strong> {kkRegulationFile.name}</p>
          <p>Выбран, но не сохранён</p>
          <button type="button" disabled={busy} className="mt-2 rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
            onClick={() => void saveKazakhFile("annex")}>Сохранить казахское приложение</button>
        </div>}
        {kkOrderFile && <div className="rounded-lg border border-blue-300 bg-white/80 p-3 dark:bg-blue-950/40">
          <p className="break-all"><strong>Казахская версия приказа:</strong> {kkOrderFile.name}</p>
          <p>Выбран, но не сохранён</p>
          <button type="button" disabled={busy} className="mt-2 rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
            onClick={() => void saveKazakhFile("order")}>Сохранить казахскую версию приказа</button>
        </div>}
      </div>}
      {(selectedKazakhFile || needsKazakhAnnex) && pendingVisaText && <p className="mt-2 text-blue-900 dark:text-blue-200">{pendingVisaText}</p>}
      {error && <p role="alert" className="mt-3 rounded border border-red-200 bg-red-50 p-2 text-sm text-red-800">{error}</p>}
      {awaitingAcceptance && canAcceptWorkspace && workspaceVersion != null &&
        <button type="button" disabled={busy} className="mt-3 rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
          onClick={() => void run(() => acceptWorkspace(workspaceId, workspaceVersion))}>Принять проект</button>}
      {workspaceStage === "ACCEPTED" && canStartEditorial &&
        <button type="button" disabled={editorialPending} className="mt-3 rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
          onClick={onStartEditorial}>Передать на редакционную подготовку</button>}
      {workspaceStage && ["ACCEPTED", "READY_FOR_EDITORIAL", "TRANSLATION_REQUIRED", "TRANSLATION_IN_PROGRESS", "CONTENT_CONFIRMATION_REQUIRED", "BILINGUAL_RECONCILIATION"].includes(workspaceStage) && needsKazakhText && (canEnterKazakh || (workspaceStage !== "ACCEPTED" && canAssignTranslation)) &&
        <div className="mt-3 flex flex-wrap gap-2">
          {canEnterKazakh && <button type="button" className="rounded-lg bg-blue-700 px-3 py-2 font-medium text-white"
            onClick={onOpenTranslation}>Внести готовую казахскую версию</button>}
          {canAssignTranslation && workspaceStage !== "ACCEPTED" && <button type="button" className="rounded-lg border border-blue-700 px-3 py-2 font-medium text-blue-800"
            onClick={onOpenTranslation}>Назначить переводчика</button>}
        </div>}
      {needsKazakhAnnex && <div className="mt-3">
        <button type="button" className="rounded-lg border border-blue-700 px-3 py-2 font-medium text-blue-800 dark:text-blue-200"
          onClick={openKazakhAnnexUpload}>Перейти к загрузке приложения на казахском</button>
      </div>}
    </section>

    <section id="order-materials" className="rounded-xl border p-4 text-sm dark:border-zinc-800" aria-label="Материалы и основание">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Материалы и основание</h3>
        <span className="text-xs text-zinc-500">Версия материалов {workflow.material.version_no}</span>
      </div>
      <p className="mt-2">Приказ (RU): {workflow.material.order_file_name}{" "}<button type="button" className="text-blue-700 underline"
        onClick={() => void downloadMemoOrderFile(`/${workspaceId}/materials/order/file`, workflow.material.order_file_name).catch(fileError)}>Скачать DOCX</button></p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2" aria-label="Приложения RU и KK">
        <div className="rounded-lg border p-3 dark:border-zinc-700">
          <div className="font-semibold">RU · Русское приложение</div>
          <div className="break-all">{workflow.material.regulation_file_name}</div>
          <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoOrderFile(`/${workspaceId}/materials/regulation/file`, workflow.material.regulation_file_name).catch(fileError)}>Скачать RU DOCX</button>
        </div>
        <div className="rounded-lg border p-3 dark:border-zinc-700">
          <div className="font-semibold">KK · Приложение на казахском (DOCX)</div>
          <div className="break-all">{workflow.material.kk_regulation_file_name || "Файл не загружен"}</div>
          {workflow.material.kk_regulation_file_name && <button type="button" className="text-blue-700 underline"
            onClick={() => void downloadMemoOrderFile(`/${workspaceId}/materials/kk-regulation/file`, workflow.material.kk_regulation_file_name!).catch(fileError)}>Скачать KK DOCX</button>}
        </div>
      </div>
      {sources && <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {sources.source_memo_id && <Link href={`/profile/documents/memos/${sources.source_memo_id}`} className="text-blue-700 underline">Исходная записка № {sources.source_memo_id}</Link>}
        {sources.memo_id && <Link href={`/profile/documents/memos/${sources.memo_id}`} className="text-blue-700 underline">Записка директору № {sources.memo_id}</Link>}
        {sources.task_id && <Link href={`/profile/documents/memos/tasks/${sources.task_id}`} className="text-blue-700 underline">Поручение № 2</Link>}
      </div>}
      {sources && <details className="mt-2 text-xs"><summary className="cursor-pointer text-blue-700">Исходные файлы из поручения</summary>
        <div className="mt-1 flex flex-wrap gap-4">
          <button type="button" className="underline" onClick={() => void downloadMemoOrderSource(workspaceId, "order", sources.order_file_name).catch(fileError)}>Скачать исходный приказ</button>
          <button type="button" className="underline" onClick={() => void downloadMemoOrderSource(workspaceId, "regulation", sources.regulation_file_name).catch(fileError)}>Скачать исходное приложение</button>
        </div>
      </details>}
      {workflow.can_prepare && !workflow.document_id && <details ref={materialsDetailsRef} className="mt-2 text-xs">
        <summary className="cursor-pointer text-blue-700">Заменить материалы новой версией</summary>
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <label>Новая редакция приказа, DOCX <input type="file" accept=".docx" onChange={event => setOrderFile(event.target.files?.[0])} /></label>
          <label>Русское приложение (DOCX) <input type="file" accept=".docx" onChange={event => setRegulationFile(event.target.files?.[0])} /></label>
          <label>Приложение на казахском (DOCX) <input ref={kkRegulationInputRef} id="kk-regulation-upload" type="file" accept=".docx" onChange={event => setKkRegulationFile(event.target.files?.[0])} /></label>
        </div>
        {(orderFile || regulationFile || kkRegulationFile) && <button type="button" disabled={busy} className="mt-2 rounded border px-3 py-1.5"
          onClick={() => {
            if (!orderFile && !regulationFile) { void saveKazakhFile("annex"); return; }
            void run(async () => {
              try { await reviseMemoOrderMaterials(workspaceId, orderFile, regulationFile, undefined, kkRegulationFile); }
              catch (cause) {
                const names = [orderFile?.name, regulationFile?.name, kkRegulationFile?.name].filter(Boolean).join(", ");
                throw new Error(`Не удалось сохранить файлы «${names}»: ${mapOperationalOrdersApiError(cause, "Ошибка сохранения")}`);
              }
              setOrderFile(undefined); setRegulationFile(undefined); setKkRegulationFile(undefined);
              if (kkRegulationInputRef.current) kkRegulationInputRef.current.value = "";
            }, !kkOrderFile);
          }}>Сохранить новую версию</button>}
      </details>}
    </section>

    <section id="order-translation" className="rounded-xl border p-4 text-sm dark:border-zinc-800" aria-label="Перевод">
      <h3 className="font-semibold">Перевод</h3>
      <p className="mt-1">Казахская версия приказа: {workflow.material.kk_order_file_name || "Файл не загружен"}{" "}
        {workflow.material.kk_order_file_name && <button type="button" className="text-blue-700 underline"
          onClick={() => void downloadMemoOrderFile(`/${workspaceId}/materials/kk-order/file`, workflow.material.kk_order_file_name!).catch(fileError)}>Скачать DOCX</button>}
      </p>
      {workflow.can_prepare && !workflow.document_id && <div className="mt-2">
        <label>Казахская версия приказа (DOCX) <input ref={kkOrderInputRef} type="file" accept=".docx" onChange={event => setKkOrderFile(event.target.files?.[0])} /></label>
        {kkOrderFile && <button type="button" disabled={busy} className="ml-2 rounded border px-3 py-1.5"
          onClick={() => void saveKazakhFile("order")}>Сохранить перевод</button>}
      </div>}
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
        {workflow.visas.map(visa => <p key={visa.id} className="mt-1">{visa.reviewer_name}: {visaLabel[visa.status] || visa.status}{visa.comment ? ` · ${visa.comment}` : ""}</p>)}
        {canApproveSetup && <div className="mt-3 space-y-2">
          <EmployeeSelect workspaceId={workspaceId} label="Согласующий · обязательно" onSelect={person =>
            setReviewers(old => old.some(item => item.user_id === person.user_id) ? old : [...old, person])} />
          {reviewers.map(person => <p key={person.user_id}>{person.name}{" "}<button type="button" className="text-blue-700 underline"
            onClick={() => setReviewers(old => old.filter(item => item.user_id !== person.user_id))}>Убрать</button></p>)}
          <div className="flex flex-wrap items-center gap-2"><button type="button" disabled={busy || reviewers.length === 0}
            className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50"
            onClick={() => void run(async () => { await startMemoOrderApproval(workspaceId, reviewers.map(item => item.user_id)); setReviewers([]); })}>Запустить согласование</button>
            {!reviewers.length && <span className="text-xs text-amber-800 dark:text-amber-300">Выберите согласующего</span>}</div>
        </div>}
        {workflow.can_review && workflow.approval && <div className="mt-3 space-y-2">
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
