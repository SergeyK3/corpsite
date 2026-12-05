"use client";

import * as React from "react";
import { startManualBatchDelete, type ManualBatchDeleteJob } from "@/lib/manualBatchDeleteApi.client";
import { mapOoApiError, previewOperationalOrderDeletion, type OperationalOrderDeletePreview } from "../_lib/api";
import { documentStatusLabel } from "../_lib/status";

export type SelectedOrder = {
  source: "SYSTEM" | "ARCHIVE";
  record_id: number;
  order_number: string | null;
  status: string;
  title: string | null;
};
type Checked = SelectedOrder & { preview?: OperationalOrderDeletePreview; error?: string };

export function orderKey(source: "SYSTEM" | "ARCHIVE", recordId: number): string {
  return `${source}:${recordId}`;
}

export function encodedOrderId(source: "SYSTEM" | "ARCHIVE", recordId: number): number {
  return recordId * 2 + (source === "ARCHIVE" ? 1 : 0);
}

export function decodedOrderKey(encodedId: number): string {
  return orderKey(encodedId % 2 ? "ARCHIVE" : "SYSTEM", Math.floor(encodedId / 2));
}

export default function OperationalOrderBatchDeleteDialog({ selected, onClose, onStarted }: {
  selected: SelectedOrder[];
  onClose: () => void;
  onStarted: (key: string, job: ManualBatchDeleteJob) => void;
}) {
  const [checks, setChecks] = React.useState<Checked[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [confirmed, setConfirmed] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const key = React.useRef<string | null>(null);
  const readyCount = checks.filter((row) => row.preview?.ready).length;
  const blockedRows = checks.filter((row) => !row.preview?.ready);

  React.useEffect(() => {
    let active = true;
    void (async () => {
      const rows: Checked[] = [];
      for (let offset = 0; offset < selected.length; offset += 4) {
        const chunk = await Promise.all(selected.slice(offset, offset + 4).map(async (entry) => {
          try { return { ...entry, preview: await previewOperationalOrderDeletion(entry.source, entry.record_id) }; }
          catch (cause) { return { ...entry, error: mapOoApiError(cause, "Проверка приказа не завершена.") }; }
        }));
        rows.push(...chunk);
      }
      if (active) { setChecks(rows); setLoading(false); }
    })();
    return () => { active = false; };
  }, [selected]);

  async function submit() {
    if (!confirmed || loading || submitting || readyCount === 0) return;
    setSubmitting(true);
    setError(null);
    key.current ||= crypto.randomUUID();
    try {
      const job = await startManualBatchDelete("operational_order", key.current, checks.map((row) => ({
        record_id: encodedOrderId(row.source, row.record_id),
        expected_snapshot_hash: row.preview?.snapshot_hash || null,
      })), { order_test_confirmed: true });
      onStarted(key.current, job);
      onClose();
    } catch (cause) {
      setError(mapOoApiError(cause, "Не удалось запустить удаление приказов."));
    } finally { setSubmitting(false); }
  }

  return <div className="fixed inset-0 z-[70] flex items-center justify-center bg-black/60 p-4">
    <section role="dialog" aria-modal="true" aria-label="Пакетное удаление приказов"
      className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-900">
      <h2 className="text-lg font-semibold">Удалить выбранные ({selected.length})</h2>
      {loading ? <p role="status" className="mt-3">Проверка зависимостей…</p> : <>
        <p className="mt-2 text-sm" data-testid="oo-order-batch-readiness">Будет удалено: {readyCount}. Останется: {blockedRows.length}.</p>
        <ul className="mt-3 space-y-3">{checks.map((row) => <li key={orderKey(row.source, row.record_id)}
          className="rounded border p-3 text-sm" data-testid={`oo-order-batch-preview-${row.source.toLowerCase()}-${row.record_id}`}>
          <strong>{row.preview?.order_number || row.order_number || `ID ${row.record_id}`}</strong>
          {" · "}{row.source === "ARCHIVE" ? "Архив" : "В системе"}{" · ID "}{row.record_id}
          {" · "}{row.source === "ARCHIVE" ? "Подтверждён" : documentStatusLabel(row.preview?.status || row.status)}
          <p className="mt-1 font-medium">{row.preview?.ready ? "Будет удалён из журнала" : "Останется в журнале"}</p>
          {row.preview?.effect ? <p>{row.preview.effect}</p> : null}
          {row.preview?.blockers.length ? <ul className="list-disc pl-5 text-amber-800 dark:text-amber-300">
            {row.preview.blockers.map((blocker) => <li key={blocker.code}>{blocker.message}</li>)}
          </ul> : null}
          {row.error ? <p className="text-red-700">{row.error}</p> : null}
        </li>)}</ul>
        <label className="mt-4 flex items-start gap-2 text-sm">
          <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          Подтверждаю, что выбранные приказы тестовые и их можно удалить
        </label>
      </>}
      {error ? <p role="alert" className="mt-3 text-sm text-red-700">{error}</p> : null}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className="rounded border px-3 py-2" disabled={submitting} onClick={onClose}>Отмена</button>
        <button type="button" className="rounded bg-red-700 px-3 py-2 text-white disabled:opacity-50"
          disabled={!confirmed || loading || submitting || readyCount === 0} onClick={() => void submit()}>
          {submitting ? "Запуск удаления…" : "Подтвердить пакет"}
        </button>
      </div>
    </section>
  </div>;
}
