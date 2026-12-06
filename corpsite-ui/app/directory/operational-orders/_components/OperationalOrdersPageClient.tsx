"use client";

import * as React from "react";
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
} from "../_lib/api";
import type { OperationalOrderJournalRow, WorkspaceSummary } from "../_lib/types";
import { WORKSPACE_STAGE_FILTER_OPTIONS, DOCUMENT_STATUS_FILTER_OPTIONS } from "../_lib/status";
import { canReviewOperationalOrderArchive, canSeeOperationalOrdersNav } from "../_lib/permissions";
import WorkspacesTable from "./WorkspacesTable";
import DocumentsTable from "./DocumentsTable";
import AccessDeniedPanel from "./AccessDeniedPanel";
import ArchiveReviewPanel from "./ArchiveReviewPanel";
import ArchiveReviewLinkedFilters from "./ArchiveReviewLinkedFilters";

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
  const [total, setTotal] = React.useState(0);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [journalExporting, setJournalExporting] = React.useState(false);
  const [journalExportError, setJournalExportError] = React.useState<string | null>(null);
  const requestSequence = React.useRef(0);
  const canReadOfficialContours = Boolean(me?.is_privileged || me?.has_operational_orders_read);
  const canReviewArchive = canReviewOperationalOrderArchive(me);
  const canReadJournal = canReadOfficialContours || canReviewArchive;

  const stage = searchParams.get("stage") || "";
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
          stage: stage || undefined,
          submitting_org_unit_id: orgFilters.org_unit_id ?? undefined,
          record_creator_user_id: scope === "mine" && me?.user_id ? me.user_id : undefined,
          promoted: promoted === "yes" ? true : promoted === "no" ? false : undefined,
          limit: 100,
          offset: 0,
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
  }, [authLoaded, canReadOfficialContours, canReadJournal, canReviewArchive, tab, stage, docStatus, journalQuery, journalDateFrom, journalDateTo, journalSource, journalOffset, scope, promoted, lang, orgFilters.org_group_id, orgFilters.org_unit_id, orgFilters.position_id, me?.user_id]);

  React.useEffect(() => {
    void load();
  }, [load]);

  function updateParams(patch: Record<string, string | null>) {
    const params = new URLSearchParams(searchParams.toString());
    if (tab === "documents" && !Object.hasOwn(patch, "offset")) params.delete("offset");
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

      {tab === "archive-review" ? <ArchiveReviewLinkedFilters /> : <TaskOrgFiltersBar basePath={OO_BASE_PATH} compactRow={tab === "documents"} />}

      {tab === "workspaces" ? (
        <div className="flex flex-wrap gap-3 text-sm">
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
          <WorkspacesTable items={workspaces} loading={loading} />
        </>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-500">
            <p>Всего: {total}. Архивные записи не имеют привязки к группе отделений, отделению и должности и при их выборе не показываются.</p>
            <button type="button" className={EXCEL_BUTTON_CLASS} disabled={loading || !!error || journalExporting}
              onClick={() => void exportJournal()}>{journalExporting ? "Выгрузка…" : "Скачать Excel"}</button>
            {journalExportError ? <span role="status">{journalExportError}</span> : null}
          </div>
          <DocumentsTable items={documents} loading={loading} />
          <nav aria-label="Страницы журнала приказов" className="flex items-center gap-3 text-sm">
            <button type="button" disabled={loading || journalOffset === 0} onClick={() => updateParams({ offset: String(Math.max(0, journalOffset - 50)) })} className="rounded-md border px-3 py-1 disabled:opacity-50">Назад</button>
            <span>Страница {Math.floor(journalOffset / 50) + 1} из {Math.max(1, Math.ceil(total / 50))}</span>
            <button type="button" disabled={loading || journalOffset + documents.length >= total} onClick={() => updateParams({ offset: String(journalOffset + 50) })} className="rounded-md border px-3 py-1 disabled:opacity-50">Далее</button>
          </nav>
        </>
      )}
    </div>
  );
}
