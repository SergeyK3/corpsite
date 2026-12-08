"use client";

import * as React from "react";
import { getActiveManualBatchDeleteJob, getManualBatchDeleteJobByKey, type ManualBatchDeleteJob } from "@/lib/manualBatchDeleteApi.client";
import ExportExcelButton from "@/components/ExportExcelButton";
import { allExportPages, downloadExcelBlob, EXCEL_BUTTON_CLASS, type ExcelTable } from "@/lib/tableExport";
import { formatDateTime, languageCoverageLabel } from "../_lib/mappers";
import { draftingPathLabel, workspaceStageLabel } from "../_lib/status";
import { useRouter, useSearchParams } from "next/navigation";

import { apiAuthMe } from "@/lib/api";
import type { MeInfo } from "@/lib/types";
import TaskOrgFiltersBar from "@/components/TaskOrgFiltersBar";
import { readTaskOrgFiltersFromSearchParams } from "@/lib/taskOrgFilters";

import {
  listOperationalOrderJournal,
  downloadOperationalOrderJournal,
  listWorkspaces,
  mapOoApiError,
  OO_BASE_PATH,
  previewOperationalOrdersPage,
  previewWorkspacesPage,
  type OperationalOrderDeletePreview,
  type WorkspaceDeletePreview,
} from "../_lib/api";
import type { OperationalOrderJournalRow, WorkspaceSummary } from "../_lib/types";
import { WORKSPACE_STAGE_FILTER_OPTIONS, DOCUMENT_STATUS_FILTER_OPTIONS } from "../_lib/status";
import { canReviewOperationalOrderArchive, canSeeOperationalOrdersNav } from "../_lib/permissions";
import WorkspacesTable from "./WorkspacesTable";
import DocumentsTable from "./DocumentsTable";
import AccessDeniedPanel from "./AccessDeniedPanel";
import ArchiveReviewPanel from "./ArchiveReviewPanel";
import ArchiveReviewLinkedFilters from "./ArchiveReviewLinkedFilters";
import WorkspaceBatchDeleteDialog, { type SelectedWorkspace } from "./WorkspaceBatchDeleteDialog";
import OperationalOrderBatchDeleteDialog, { decodedOrderKey, orderKey, type SelectedOrder } from "./OperationalOrderBatchDeleteDialog";

const WORKSPACE_JOB_KEY = "oo-workspace-batch-delete-key";
const ORDER_JOB_KEY = "oo-order-batch-delete-key";

type TabKey = "workspaces" | "documents" | "archive-review";

function parseTab(value: string | null): TabKey {
  if (value === "archive-review") return "archive-review";
  return value === "documents" ? "documents" : "workspaces";
}

export default function OperationalOrdersPageClient() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const tab = parseTab(searchParams.get("tab"));
  const orgFilters = React.useMemo(() => readTaskOrgFiltersFromSearchParams(searchParams), [searchParams]);

  const [me, setMe] = React.useState<MeInfo | null>(null);
  const [authLoaded, setAuthLoaded] = React.useState(false);
  const [workspaces, setWorkspaces] = React.useState<WorkspaceSummary[]>([]);
  const [documents, setDocuments] = React.useState<OperationalOrderJournalRow[]>([]);
  const [documentDeleteChecks, setDocumentDeleteChecks] = React.useState<Map<string, OperationalOrderDeletePreview>>(() => new Map());
  const [workspaceDeleteChecks, setWorkspaceDeleteChecks] = React.useState<Map<number, WorkspaceDeletePreview>>(() => new Map());
  const [total, setTotal] = React.useState(0);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [journalExporting, setJournalExporting] = React.useState(false);
  const [journalExportError, setJournalExportError] = React.useState<string | null>(null);
  const [selectedWorkspaces, setSelectedWorkspaces] = React.useState<Map<number, SelectedWorkspace>>(() => new Map());
  const [selectedOrders, setSelectedOrders] = React.useState<Map<string, SelectedOrder>>(() => new Map());
  const [showDeletePreview, setShowDeletePreview] = React.useState(false);
  const [deleteJobKey, setDeleteJobKey] = React.useState<string | null>(null);
  const [deleteJob, setDeleteJob] = React.useState<ManualBatchDeleteJob | null>(null);
  const [showOrderDeletePreview, setShowOrderDeletePreview] = React.useState(false);
  const [orderDeleteJobKey, setOrderDeleteJobKey] = React.useState<string | null>(null);
  const [orderDeleteJob, setOrderDeleteJob] = React.useState<ManualBatchDeleteJob | null>(null);
  const requestSequence = React.useRef(0);
  const canReadOfficialContours = Boolean(me?.is_privileged || me?.has_operational_orders_read);
  const canReviewArchive = canReviewOperationalOrderArchive(me);
  const canReadJournal = canReadOfficialContours || canReviewArchive;
  const canBatchDeleteWorkspaces = me?.role_id === 2;
  const canBatchDeleteOrders = me?.role_id === 2;

  const stage = searchParams.get("stage") || "";
  const workspaceQuery = searchParams.get("workspace_q") || "";
  const workspaceOffset = Math.max(0, Number(searchParams.get("workspace_offset") || 0) || 0);
  const [workspaceSearchInput, setWorkspaceSearchInput] = React.useState(workspaceQuery);
  React.useEffect(() => setWorkspaceSearchInput(workspaceQuery), [workspaceQuery]);
  const docStatus = searchParams.get("doc_status") || "";
  const journalQuery = searchParams.get("q") || "";
  const journalDateFrom = searchParams.get("date_from") || "";
  const journalDateTo = searchParams.get("date_to") || "";
  const journalSource = searchParams.get("source") || "";
  const journalOffset = Math.max(0, Number(searchParams.get("offset") || 0) || 0);
  const [searchInput, setSearchInput] = React.useState(journalQuery);
  React.useEffect(() => setSearchInput(journalQuery), [journalQuery]);
  const scope = searchParams.get("scope") || "all";
  const promoted = searchParams.get("promoted") || "";
  const lang = searchParams.get("lang") || "";

  async function loadExcel(): Promise<ExcelTable> {
    const rows = await allExportPages((page) => listWorkspaces({
      stage: stage || undefined, submitting_org_unit_id: orgFilters.org_unit_id,
      record_creator_user_id: scope === "mine" && me?.user_id ? me.user_id : undefined,
      promoted: promoted === "yes" ? true : promoted === "no" ? false : undefined, ...page,
    }));
    const filtered = rows.filter((w) => lang === "ru" ? w.ru_present : lang === "kk" ? w.kk_present : lang === "both" ? w.ru_present && w.kk_present : true);
    return {
      headers: ["ID", "Название", "Подразделение", "Автор", "Создатель", "Путь", "Стадия", "Языки", "Уточнения", "Перевод", "Создан", "Обновлён", "Ver", "Документ"],
      rows: filtered.map((item) => [item.workspace_id, item.proposed_title || "—", `#${item.submitting_org_unit_id}`, item.content_author_reference, `#${item.record_creator_user_id}`, draftingPathLabel(item.drafting_path), workspaceStageLabel(item.stage), languageCoverageLabel(item.ru_present, item.kk_present), item.open_clarification_count ?? 0, item.has_active_translation ? "Да" : "—", formatDateTime(item.created_at), formatDateTime(item.updated_at), item.version, item.document_id ? `#${item.document_id}` : "—"]),
    };
  }

  async function exportJournal() {
    if (journalExporting) return;
    setJournalExporting(true);
    setJournalExportError(null);
    try {
      const blob = await downloadOperationalOrderJournal({
        q: journalQuery || undefined,
        date_from: journalDateFrom || undefined,
        date_to: journalDateTo || undefined,
        source: journalSource === "SYSTEM" || journalSource === "ARCHIVE" ? journalSource : undefined,
        status: docStatus || undefined,
        org_group_id: orgFilters.org_group_id ?? undefined,
        submitting_org_unit_id: orgFilters.org_unit_id ?? undefined,
        position_id: orgFilters.position_id ?? undefined,
      });
      downloadExcelBlob(blob, "Журнал_производственных_приказов.xlsx");
    } catch (e) {
      setJournalExportError(e instanceof Error ? e.message : "Не удалось скачать Excel");
    } finally {
      setJournalExporting(false);
    }
  }

  React.useEffect(() => {
    apiAuthMe()
      .then(setMe)
      .catch(() => setMe(null))
      .finally(() => setAuthLoaded(true));
  }, []);

  React.useEffect(() => {
    if (!canBatchDeleteWorkspaces) return;
    const savedKey = localStorage.getItem(WORKSPACE_JOB_KEY);
    if (savedKey) { setDeleteJobKey(savedKey); return; }
    void getActiveManualBatchDeleteJob("operational_workspace").then((active) => {
      if (active) setDeleteJob(active);
    }).catch(() => undefined);
  }, [canBatchDeleteWorkspaces]);

  React.useEffect(() => {
    if (!canBatchDeleteOrders) return;
    const savedKey = localStorage.getItem(ORDER_JOB_KEY);
    if (savedKey) { setOrderDeleteJobKey(savedKey); return; }
    void getActiveManualBatchDeleteJob("operational_order").then((active) => {
      if (active) setOrderDeleteJob(active);
    }).catch(() => undefined);
  }, [canBatchDeleteOrders]);

  React.useEffect(() => {
    if (!deleteJobKey || !canBatchDeleteWorkspaces) return;
    let active = true;
    const poll = async () => {
      try {
        const next = await getManualBatchDeleteJobByKey(deleteJobKey);
        if (active) setDeleteJob(next);
      } catch { /* A later login cannot read another administrator's job. */ }
    };
    void poll();
    const timer = window.setInterval(() => { void poll(); }, 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, [deleteJobKey, canBatchDeleteWorkspaces]);

  React.useEffect(() => {
    if (!orderDeleteJobKey || !canBatchDeleteOrders) return;
    let active = true;
    const poll = async () => {
      try {
        const next = await getManualBatchDeleteJobByKey(orderDeleteJobKey);
        if (active) setOrderDeleteJob(next);
      } catch { /* A later login cannot read another administrator's job. */ }
    };
    void poll();
    const timer = window.setInterval(() => { void poll(); }, 2000);
    return () => { active = false; window.clearInterval(timer); };
  }, [orderDeleteJobKey, canBatchDeleteOrders]);

  React.useEffect(() => {
    if (authLoaded && me && !canReadOfficialContours && canReviewArchive && tab === "workspaces") {
      router.replace(`${OO_BASE_PATH}?tab=archive-review`);
    }
  }, [authLoaded, canReadOfficialContours, canReviewArchive, me, router, tab]);

  const load = React.useCallback(async () => {
    if (!authLoaded) return;
    if (tab === "workspaces" && !canReadOfficialContours) return;
    if (tab === "documents" && !canReadJournal) return;
    if (tab === "archive-review" && !canReadOfficialContours && !canReviewArchive) return;
    const requestId = ++requestSequence.current;
    const isCurrent = () => requestId === requestSequence.current;
    setLoading(true);
    setError(null);
    try {
      if (tab === "archive-review") {
        if (!isCurrent()) return;
        setWorkspaces([]);
        setDocuments([]);
        setTotal(0);
      } else if (tab === "documents") {
        const res = await listOperationalOrderJournal({
          q: journalQuery || undefined,
          date_from: journalDateFrom || undefined,
          date_to: journalDateTo || undefined,
          source: journalSource === "SYSTEM" || journalSource === "ARCHIVE" ? journalSource : undefined,
          status: docStatus || undefined,
          org_group_id: orgFilters.org_group_id ?? undefined,
          submitting_org_unit_id: orgFilters.org_unit_id ?? undefined,
          position_id: orgFilters.position_id ?? undefined,
          limit: 50,
          offset: journalOffset,
        });
        if (!isCurrent()) return;
        setDocuments(res.items);
        setTotal(res.total);
        setWorkspaces([]);
      } else {
        const res = await listWorkspaces({
          q: workspaceQuery || undefined,
          stage: stage || undefined,
          org_group_id: orgFilters.org_group_id ?? undefined,
          submitting_org_unit_id: orgFilters.org_unit_id ?? undefined,
          position_id: orgFilters.position_id ?? undefined,
          record_creator_user_id: scope === "mine" && me?.user_id ? me.user_id : undefined,
          promoted: promoted === "yes" ? true : promoted === "no" ? false : undefined,
          limit: 50,
          offset: workspaceOffset,
        });
        if (!isCurrent()) return;
        let items = res.items;
        if (lang === "ru") items = items.filter((w) => w.ru_present);
        if (lang === "kk") items = items.filter((w) => w.kk_present);
        if (lang === "both") items = items.filter((w) => w.ru_present && w.kk_present);
        setWorkspaces(items);
        setTotal(res.total);
        setDocuments([]);
      }
    } catch (e) {
      if (!isCurrent()) return;
      setWorkspaces([]);
      setDocuments([]);
      setTotal(0);
      setError(mapOoApiError(e, "Не удалось загрузить данные"));
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [authLoaded, canReadOfficialContours, canReadJournal, canReviewArchive, tab, stage, workspaceQuery, workspaceOffset, docStatus, journalQuery, journalDateFrom, journalDateTo, journalSource, journalOffset, scope, promoted, lang, orgFilters.org_group_id, orgFilters.org_unit_id, orgFilters.position_id, me?.user_id]);

  React.useEffect(() => {
    void load();
  }, [load]);

  React.useEffect(() => {
    if (!canBatchDeleteOrders || tab !== "documents" || loading) return;
    let active = true;
    setDocumentDeleteChecks(new Map());
    if (documents.length) {
      void previewOperationalOrdersPage(documents.map((item) => ({ source: item.source, record_id: item.record_id })))
        .then((results) => {
          if (active) setDocumentDeleteChecks(new Map(results.map((item) => [orderKey(item.source, item.record_id), item])));
        })
        .catch(() => { if (active) setDocumentDeleteChecks(new Map()); });
    }
    return () => { active = false; };
  }, [canBatchDeleteOrders, tab, loading, documents]);

  React.useEffect(() => {
    if (!canBatchDeleteWorkspaces || tab !== "workspaces" || loading) return;
    let active = true;
    setWorkspaceDeleteChecks(new Map());
    if (workspaces.length) {
      void previewWorkspacesPage(workspaces.map((item) => item.workspace_id))
        .then((results) => {
          if (active) setWorkspaceDeleteChecks(new Map(results.map((item) => [item.workspace_id, item])));
        })
        .catch(() => { if (active) setWorkspaceDeleteChecks(new Map()); });
    }
    return () => { active = false; };
  }, [canBatchDeleteWorkspaces, tab, loading, workspaces]);

  React.useEffect(() => {
    if (deleteJob?.status !== "COMPLETED") return;
    setSelectedWorkspaces((previous) => {
      const next = new Map(previous);
      deleteJob.items?.filter((item) => item.status === "DELETED").forEach((item) => next.delete(item.record_id));
      return next;
    });
    void load();
  }, [deleteJob?.job_id, deleteJob?.status, load]);

  React.useEffect(() => {
    if (orderDeleteJob?.status !== "COMPLETED") return;
    setSelectedOrders((previous) => {
      const next = new Map(previous);
      orderDeleteJob.items?.filter((item) => item.status === "DELETED")
        .forEach((item) => next.delete(decodedOrderKey(item.record_id)));
      return next;
    });
    if (tab === "documents") void load();
  }, [orderDeleteJob?.job_id, orderDeleteJob?.status, load, tab]);

  function updateParams(patch: Record<string, string | null>) {
    const params = new URLSearchParams(searchParams.toString());
    if (tab === "documents" && !Object.hasOwn(patch, "offset")) params.delete("offset");
    if (tab === "workspaces" && !Object.hasOwn(patch, "workspace_offset")) params.delete("workspace_offset");
    for (const [key, value] of Object.entries(patch)) {
      if (!value) params.delete(key);
      else params.set(key, value);
    }
    router.replace(`${OO_BASE_PATH}?${params.toString()}`);
  }

  if (!authLoaded) {
    return <p className="text-sm text-zinc-500" data-testid="operational-orders-access-loading">Проверка доступа…</p>;
  }

  if (!me || !canSeeOperationalOrdersNav(me)) {
    return <AccessDeniedPanel me={me} />;
  }

  if (me && !canReadOfficialContours && canReviewArchive && tab === "workspaces") {
    return <p className="text-sm text-zinc-500">Открываем архив на проверке…</p>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Разделы производственных приказов">
        {canReadOfficialContours ? (
          <>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "workspaces"}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === "workspaces" ? "bg-blue-600 text-white" : "bg-zinc-100 dark:bg-zinc-900"}`}
              onClick={() => updateParams({ tab: "workspaces" })}
            >
              Рабочие проекты
            </button>
          </>
        ) : null}
        {canReadJournal ? <button
          type="button"
          role="tab"
          aria-selected={tab === "documents"}
          className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === "documents" ? "bg-blue-600 text-white" : "bg-zinc-100 dark:bg-zinc-900"}`}
          onClick={() => updateParams({ tab: "documents" })}
        >Приказы</button> : null}
        <button
          type="button"
          role="tab"
          aria-selected={tab === "archive-review"}
          className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === "archive-review" ? "bg-blue-600 text-white" : "bg-zinc-100 dark:bg-zinc-900"}`}
          onClick={() => updateParams({ tab: "archive-review" })}
        >
          Архив на проверке
        </button>
      </div>

      {tab === "archive-review" ? <ArchiveReviewLinkedFilters /> : <TaskOrgFiltersBar basePath={OO_BASE_PATH} compactRow={tab === "documents" || tab === "workspaces"} />}

      {tab === "workspaces" ? (
        <div className="flex flex-wrap gap-3 text-sm">
          <form onSubmit={(event) => { event.preventDefault(); updateParams({ workspace_q: workspaceSearchInput.trim() || null }); }} className="flex items-end gap-2">
            <label className="flex flex-col gap-1">Поиск проекта по ID или названию
              <input type="search" value={workspaceSearchInput} onChange={(event) => setWorkspaceSearchInput(event.target.value)} className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900" />
            </label>
            <button type="submit" className="rounded-md border px-3 py-1 dark:border-zinc-700">Найти</button>
          </form>
          <label className="flex items-center gap-2">
            Стадия
            <select
              className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              value={stage}
              onChange={(e) => updateParams({ stage: e.target.value || null })}
            >
              <option value="">Все</option>
              {WORKSPACE_STAGE_FILTER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2">
            Охват
            <select
              className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              value={scope}
              onChange={(e) => updateParams({ scope: e.target.value === "mine" ? "mine" : null })}
            >
              <option value="all">Доступные</option>
              <option value="mine">Созданные мной</option>
            </select>
          </label>
          <label className="flex items-center gap-2">
            Промotion
            <select
              className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              value={promoted}
              onChange={(e) => updateParams({ promoted: e.target.value || null })}
            >
              <option value="">Все</option>
              <option value="yes">Promoted</option>
              <option value="no">Не promoted</option>
            </select>
          </label>
          <label className="flex items-center gap-2">
            Языки
            <select
              className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              value={lang}
              onChange={(e) => updateParams({ lang: e.target.value || null })}
            >
              <option value="">Все</option>
              <option value="ru">RU</option>
              <option value="kk">KK</option>
              <option value="both">RU+KK</option>
            </select>
          </label>
        </div>
      ) : tab === "documents" ? (
        <div className="flex flex-wrap items-end gap-3 text-sm" aria-label="Фильтры журнала приказов">
          <form onSubmit={(event) => { event.preventDefault(); updateParams({ q: searchInput.trim() || null }); }} className="flex items-end gap-2">
            <label className="flex flex-col gap-1">Поиск по номеру и заголовку
              <input type="search" value={searchInput} onChange={(event) => setSearchInput(event.target.value)} className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900" />
            </label>
            <button type="submit" className="rounded-md border px-3 py-1 dark:border-zinc-700">Найти</button>
          </form>
          <label className="flex flex-col gap-1">Дата с
            <input type="date" value={journalDateFrom} onChange={(event) => updateParams({ date_from: event.target.value || null })} className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900" />
          </label>
          <label className="flex flex-col gap-1">Дата по
            <input type="date" value={journalDateTo} onChange={(event) => updateParams({ date_to: event.target.value || null })} className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900" />
          </label>
          <label className="flex flex-col gap-1">Источник
            <select value={journalSource} onChange={(event) => updateParams({ source: event.target.value || null })} className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900">
              <option value="">Все</option>
              <option value="ARCHIVE">Архив</option>
              <option value="SYSTEM">В системе</option>
            </select>
          </label>
          <label className="flex items-center gap-2">
            Статус
            <select
              className="rounded-md border px-2 py-1 dark:border-zinc-700 dark:bg-zinc-900"
              value={docStatus}
              onChange={(e) => updateParams({ doc_status: e.target.value || null })}
            >
              <option value="">Все</option>
              <option value="CONFIRMED">Подтверждён</option>
              {DOCUMENT_STATUS_FILTER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      ) : null}

      {error && tab !== "archive-review" ? (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{error}</div>
      ) : null}

      {tab === "archive-review" ? (
        <ArchiveReviewPanel
          canReview={canReviewArchive}
          reviewerName={me.full_name?.trim() || me.login?.trim() || "Текущий пользователь"}
          openRowId={Number(searchParams.get("row_id")) || null}
          onCloseRow={() => updateParams({ row_id: null })}
        />
      ) : tab === "workspaces" ? (
        <>
          <ExportExcelButton load={loadExcel} filename="Производственные_проекты.xlsx" disabled={loading || !!error} />
          <p className="text-xs text-zinc-500">Всего: {total}</p>
          {canBatchDeleteWorkspaces ? <div className="flex items-center gap-3">
            <button type="button" className="rounded border border-red-400 px-3 py-2 text-sm text-red-700 disabled:opacity-50"
              disabled={!selectedWorkspaces.size || deleteJob?.status === "QUEUED" || deleteJob?.status === "RUNNING"}
              onClick={() => setShowDeletePreview(true)}>Удалить выбранные ({selectedWorkspaces.size})</button>
            {!selectedWorkspaces.size ? <span className="text-xs text-zinc-500">Отметьте проекты в списке.</span> : null}
          </div> : null}
          <WorkspacesTable items={workspaces} loading={loading} selectedIds={new Set(selectedWorkspaces.keys())}
            deleteChecks={workspaceDeleteChecks}
            onSaved={detail => setWorkspaces(current => current.map(item => item.workspace_id === detail.workspace.workspace_id
              ? { ...item, ...detail.workspace } : item))}
            onToggle={canBatchDeleteWorkspaces ? (item) => setSelectedWorkspaces((previous) => {
              const next = new Map(previous);
              if (next.has(item.workspace_id)) next.delete(item.workspace_id);
              else next.set(item.workspace_id, { workspace_id: item.workspace_id, title: item.proposed_title || `Проект ID ${item.workspace_id}`, stage: item.stage });
              return next;
            }) : undefined} />
          <nav aria-label="Страницы рабочих проектов" className="flex items-center gap-3 text-sm">
            <button type="button" disabled={loading || workspaceOffset === 0} onClick={() => updateParams({ workspace_offset: String(Math.max(0, workspaceOffset - 50)) })} className="rounded-md border px-3 py-1 disabled:opacity-50">Назад</button>
            <span>Страница {Math.floor(workspaceOffset / 50) + 1} из {Math.max(1, Math.ceil(total / 50))}</span>
            <button type="button" disabled={loading || workspaceOffset + workspaces.length >= total} onClick={() => updateParams({ workspace_offset: String(workspaceOffset + 50) })} className="rounded-md border px-3 py-1 disabled:opacity-50">Далее</button>
          </nav>
          {deleteJob && (deleteJob.status === "QUEUED" || deleteJob.status === "RUNNING") ? <p role="status">Удаление выполняется…</p> : null}
          {deleteJob?.status === "COMPLETED" ? <section className="rounded border p-3 text-sm" data-testid="oo-batch-result">
            <p>Удалено: {deleteJob.deleted ?? 0}. Не удалено: {deleteJob.failed ?? 0}.</p>
            <ul className="mt-2 space-y-1">{deleteJob.items?.map((item) => <li key={item.record_id}>
              {item.full_name} · ID {item.record_id}: {item.status === "DELETED" ? "Удалено" : item.message || "Не удалено"}
            </li>)}</ul>
          </section> : null}
          {showDeletePreview ? <WorkspaceBatchDeleteDialog selected={[...selectedWorkspaces.values()]}
            onClose={() => setShowDeletePreview(false)} onStarted={(key, job) => {
              localStorage.setItem(WORKSPACE_JOB_KEY, key);
              setDeleteJobKey(key); setDeleteJob(job);
            }} /> : null}
        </>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-500">
            <p>Всего: {total}. Архивные записи не имеют привязки к группе отделений, отделению и должности и при их выборе не показываются.</p>
            <button type="button" className={EXCEL_BUTTON_CLASS} disabled={loading || !!error || journalExporting}
              onClick={() => void exportJournal()}>{journalExporting ? "Выгрузка…" : "Скачать Excel"}</button>
            {journalExportError ? <span role="status">{journalExportError}</span> : null}
          </div>
          <p className="text-xs text-zinc-500">Всего: {total}. Архивные записи не имеют привязки к подразделению и при выборе подразделения не показываются.</p>
          {canBatchDeleteOrders ? <div className="flex items-center gap-3">
            <button type="button" className="rounded border border-red-400 px-3 py-2 text-sm text-red-700 disabled:opacity-50"
              disabled={!selectedOrders.size || orderDeleteJob?.status === "QUEUED" || orderDeleteJob?.status === "RUNNING"}
              onClick={() => setShowOrderDeletePreview(true)}>Удалить выбранные ({selectedOrders.size})</button>
            {!selectedOrders.size ? <span className="text-xs text-zinc-500">Отметьте приказы в списке.</span> : null}
          </div> : null}
          <DocumentsTable items={documents} loading={loading} selectedKeys={new Set(selectedOrders.keys())}
            deleteChecks={documentDeleteChecks}
            onToggle={canBatchDeleteOrders ? (item) => setSelectedOrders((previous) => {
              const next = new Map(previous);
              const key = orderKey(item.source, item.record_id);
              if (next.has(key)) next.delete(key);
              else next.set(key, { source: item.source, record_id: item.record_id,
                order_number: item.order_number, status: item.status, title: item.title });
              return next;
            }) : undefined} />
          <nav aria-label="Страницы журнала приказов" className="flex items-center gap-3 text-sm">
            <button type="button" disabled={loading || journalOffset === 0} onClick={() => updateParams({ offset: String(Math.max(0, journalOffset - 50)) })} className="rounded-md border px-3 py-1 disabled:opacity-50">Назад</button>
            <span>Страница {Math.floor(journalOffset / 50) + 1} из {Math.max(1, Math.ceil(total / 50))}</span>
            <button type="button" disabled={loading || journalOffset + documents.length >= total} onClick={() => updateParams({ offset: String(journalOffset + 50) })} className="rounded-md border px-3 py-1 disabled:opacity-50">Далее</button>
          </nav>
          {orderDeleteJob && (orderDeleteJob.status === "QUEUED" || orderDeleteJob.status === "RUNNING") ? <p role="status">Удаление выполняется…</p> : null}
          {orderDeleteJob?.status === "COMPLETED" ? <section className="rounded border p-3 text-sm" data-testid="oo-order-batch-result">
            <p>Удалено: {orderDeleteJob.deleted ?? 0}. Не удалено: {orderDeleteJob.failed ?? 0}.</p>
            <ul className="mt-2 space-y-1">{orderDeleteJob.items?.map((item) => <li key={item.record_id}>
              {item.full_name}: {item.status === "DELETED" ? "Удалено" : item.message || "Не удалено"}
            </li>)}</ul>
          </section> : null}
          {showOrderDeletePreview ? <OperationalOrderBatchDeleteDialog selected={[...selectedOrders.values()]}
            onClose={() => setShowOrderDeletePreview(false)} onStarted={(key, job) => {
              localStorage.setItem(ORDER_JOB_KEY, key);
              setOrderDeleteJobKey(key); setOrderDeleteJob(job);
            }} /> : null}
        </>
      )}
    </div>
  );
}
