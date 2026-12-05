"use client";

import * as React from "react";
import { startManualBatchDelete, type ManualBatchDeleteJob } from "@/lib/manualBatchDeleteApi.client";
import { previewWorkspaceDeletion, mapOoApiError, type WorkspaceDeletePreview } from "../_lib/api";
import { workspaceStageLabel } from "../_lib/status";

export type SelectedWorkspace = { workspace_id: number; title: string; stage: string };
type Checked = SelectedWorkspace & { preview?: WorkspaceDeletePreview; error?: string };

function sourceLabel(row: Record<string, unknown>): string {
  const parts = [
    row.memo_id ? `записка ID ${row.memo_id}` : null,
    row.task_id ? `поручение ID ${row.task_id}` : null,
    row.order_result_id ? `результат приказа ID ${row.order_result_id}` : null,
    row.regulation_result_id ? `положение ID ${row.regulation_result_id}` : null,
  ].filter(Boolean);
  return parts.join(", ") || "Связанный исходный документ";
}

export default function WorkspaceBatchDeleteDialog({ selected, onClose, onStarted }: {
  selected: SelectedWorkspace[];
  onClose: () => void;
  onStarted: (key: string, job: ManualBatchDeleteJob) => void;
}) {
  const [checks, setChecks] = React.useState<Checked[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [confirmed, setConfirmed] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const key = React.useRef<string | null>(null);
  const readyCount = checks.filter((row) => row.preview?.batch_ready).length;
  const blockedRows = checks.filter((row) => !row.preview?.batch_ready);

  React.useEffect(() => {
    let active = true;
    void (async () => {
      const rows: Checked[] = [];
      for (let offset = 0; offset < selected.length; offset += 4) {
        const chunk = await Promise.all(selected.slice(offset, offset + 4).map(async (entry) => {
          try { return { ...entry, preview: await previewWorkspaceDeletion(entry.workspace_id) }; }
          catch (cause) { return { ...entry, error: mapOoApiError(cause, "Проверка зависимостей не завершена.") }; }
        }));
        rows.push(...chunk);
      }
      if (active) { setChecks(rows); setLoading(false); }
    })();
    return () => { active = false; };
  }, [selected]);

  async function submit() {
    if (!confirmed || loading || submitting || readyCount === 0 || checks.some((row) => !row.preview?.snapshot_hash)) return;
    setSubmitting(true);
    setError(null);
    key.current ||= crypto.randomUUID();
    try {
      const job = await startManualBatchDelete("operational_workspace", key.current, checks.map((row) => ({
        record_id: row.workspace_id, expected_snapshot_hash: row.preview!.snapshot_hash!,
      })), { workspace_test_confirmed: true });
      onStarted(key.current, job);
      onClose();
    } catch (cause) {
      setError(mapOoApiError(cause, "Не удалось запустить удаление."));
    } finally { setSubmitting(false); }
  }

  return <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4">
    <section role="dialog" aria-modal="true" aria-label="Пакетное удаление рабочих проектов"
      className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-900">
      <h2 className="text-lg font-semibold">Удалить выбранные ({selected.length})</h2>
      {loading ? <p role="status" className="mt-3">Проверка зависимостей…</p> : <>
        <p className="mt-2 text-sm" data-testid="oo-batch-readiness">Готово к удалению: {readyCount}. Заблокировано: {blockedRows.length}.</p>
        <p className="mt-1 text-sm" data-testid="oo-batch-effect">Будет удалено: {readyCount}. Останутся: {blockedRows.length ? blockedRows.map((row) => `ID ${row.workspace_id}`).join(", ") : "нет"}.</p>
        <ul className="mt-3 space-y-3">{checks.map((row) => <li key={row.workspace_id} className="rounded border p-3 text-sm" data-testid={`oo-batch-preview-${row.workspace_id}`}>
          <strong>{row.preview?.title || row.title}</strong> · проект ID {row.workspace_id} · {workspaceStageLabel(row.preview?.stage || row.stage)}
          {row.preview ? <>
            <p>{row.preview.batch_ready ? "Готов к удалению после подтверждения пакета" : "Удаление заблокировано"}</p>
            {row.preview.documents?.map((doc) => <p key={doc.id}>Официальный приказ ID {doc.id}, статус {doc.status}</p>)}
            {row.preview.linked_sources?.map((source, index) => <p key={index}>Связь: {sourceLabel(source)}</p>)}
            <p>Строк аудита: {row.preview.audit_rows ?? 0}. {row.preview.preservation}</p>
            {(row.preview.batch_blockers?.length ?? 0) > 0 ? <ul className="list-disc pl-5 text-amber-800 dark:text-amber-300">
              {row.preview.batch_blockers?.map((blocker) => <li key={blocker.code}>{blocker.message}</li>)}
            </ul> : null}
          </> : <p className="text-red-700">{row.error}</p>}
        </li>)}</ul>
        <label className="mt-4 flex items-start gap-2 text-sm">
          <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          Подтверждаю, что выбранные проекты тестовые и их можно удалить
        </label>
      </>}
      {error ? <p role="alert" className="mt-3 text-sm text-red-700">{error}</p> : null}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className="rounded border px-3 py-2" disabled={submitting} onClick={onClose}>Отмена</button>
        <button type="button" className="rounded bg-red-700 px-3 py-2 text-white disabled:opacity-50"
          disabled={!confirmed || loading || submitting || readyCount === 0 || checks.some((row) => !row.preview?.snapshot_hash)} onClick={() => void submit()}>
          {submitting ? "Запуск удаления…" : "Подтвердить пакет"}
        </button>
      </div>
    </section>
  </div>;
}
