"use client";

import * as React from "react";
import { apiFetchJson } from "@/lib/api";
import { groupedCleanupCounts, TestCleanupConfirmationCheckbox, useTestCleanupConfirmation } from "./TestCleanupConfirmation";

export type CleanupKind = "task" | "org_unit" | "department_group" | "medical_specialty" | "user";
type Need = { kind: string; id: number; name: string };
type Item = { kind: CleanupKind; id: number; name: string; origin_evidence?: string | null;
  counts: Record<string, number>; retained_counts: Record<string, number>;
  blocked_counts?: Record<string, number>; pending_counts?: Record<string, number>; blockers: string[];
  needs_evidence?: Need[]; can_delete: boolean;
  related_units?: { unit_id: number; name: string; can_delete: boolean }[];
  details?: Record<string, unknown> };
type Preview = { items: Item[]; can_delete: boolean; snapshot_hash: string };
type Result = { deleted_ids: number[]; deleted_counts: Record<string, number>;
  retained_counts: Record<string, number> };

const titles: Record<CleanupKind, string> = {
  task: "задач", org_unit: "подразделений", department_group: "групп отделений",
  medical_specialty: "медицинских специальностей", user: "учётных записей",
};
const labels: Record<string, string> = {
  tasks: "Задачи", task_reports: "Отчёты", task_events: "События задач",
  task_audit_log: "Журнал действий", task_event_recipients: "Получатели уведомлений",
  task_event_deliveries: "Доставки уведомлений", notifications: "Уведомления",
  org_units: "Подразделения", users: "Учётные записи", employees: "Сотрудники",
  deps_group: "Группы отделений", medical_specialties: "Медицинские специальности",
  certificate_classifier_entries: "Записи классификатора",
  certificate_specialty_mappings: "Сопоставления классификатора",
  personnel_applications: "Заявления других лиц с сохранением истории",
  personnel_intake_links: "Отозванные ссылки на заявления с сохранением истории",
  "employee_documents.medical_specialty_id": "Документы сотрудников",
  "hr_import_normalized_records.medical_specialty_id": "История кадрового импорта",
  "org_units.parent_unit_id": "Дочерние подразделения",
  "person_assignments.org_unit_id": "Назначения сотрудников",
};
function message(error: unknown): string {
  const value = error as { details?: { detail?: unknown }; message?: string };
  return typeof value?.details?.detail === "string" ? value.details.detail
    : value?.message || "Операция не выполнена";
}
function Counts({ title, values }: { title: string; values?: Record<string, number> }) {
  const display = Object.fromEntries(Object.keys(values || {}).map(key =>
    [key, labels[key] || labels[key.replace(/^(fk|logical):/, "")]]));
  const entries = groupedCleanupCounts(values, display, "Другие связанные данные");
  return entries.length ? <div className="mt-2"><p className="font-medium">{title}</p>
    <ul className="mt-1 space-y-1">{entries.map(([key, count]) =>
      <li key={key} className="flex justify-between gap-3"><span>{key}</span><b>{count}</b></li>)}</ul>
  </div> : null;
}
function blockerText(value: string): string {
  const match = /^(?:fk:|logical:)?([a-z_]+(?:\.[a-z_]+)?): (\d+)$/.exec(value);
  return match ? `${labels[match[1]] || "Связанные данные (см. подробности)"}: ${match[2]}` : value;
}

export default function TestDataCleanupDialog({ kind, objectIds, onClose, onDeleted }: {
  kind: CleanupKind; objectIds: number[]; onClose: () => void; onDeleted: () => void;
}) {
  const idsKey = [...new Set(objectIds)].sort((a, b) => a - b).join(",");
  const ids = React.useMemo(() => idsKey.split(",").map(Number), [idsKey]);
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [result, setResult] = React.useState<Result | null>(null);
  const [evidence, setEvidence] = React.useState<Record<string, string>>({});
  const [previewEvidenceKey, setPreviewEvidenceKey] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const evidenceKey = JSON.stringify(evidence);
  const confirmation = useTestCleanupConfirmation(preview ? {
    snapshot_hash: preview.snapshot_hash + evidenceKey, counts: {}, blockers: [],
  } : null);

  const reload = React.useCallback(async () => {
    const next = await apiFetchJson<Preview>(`/admin/test-data-cleanup/${kind}/preview`, {
      method: "POST", body: { object_ids: ids, evidence },
    });
    setPreview(next);
    setPreviewEvidenceKey(evidenceKey);
  }, [kind, ids, evidenceKey]); // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => {
    let live = true;
    setLoading(true);
    const timer = setTimeout(() => {
      void apiFetchJson<Preview>(`/admin/test-data-cleanup/${kind}/preview`, {
        method: "POST", body: { object_ids: ids, evidence },
      }).then(data => { if (live) { setPreview(data); setPreviewEvidenceKey(evidenceKey); setError(""); } })
        .catch(cause => { if (live) setError(message(cause)); })
        .finally(() => { if (live) setLoading(false); });
    }, Object.keys(evidence).length ? 350 : 0);
    return () => { live = false; clearTimeout(timer); };
  }, [kind, idsKey, evidenceKey]); // eslint-disable-line react-hooks/exhaustive-deps

  async function remove() {
    if (!preview?.can_delete || previewEvidenceKey !== evidenceKey ||
        !confirmation.confirmed || busy || loading) return;
    setBusy(true); setError("");
    try {
      const value = await apiFetchJson<Result>(`/admin/test-data-cleanup/${kind}/delete`, {
        method: "POST", body: { object_ids: ids, evidence, snapshot_hash: preview.snapshot_hash, confirmed: true },
      });
      setResult(value); onDeleted();
    } catch (cause) {
      setError(message(cause));
      try { await reload(); } catch { /* Preserve the original error. */ }
    } finally { setBusy(false); }
  }

  const needs = [...new Map(preview?.items.flatMap(item => item.needs_evidence || [])
    .map(need => [`${need.kind}:${need.id}`, need] as const) || []).values()];
  return <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 p-4">
    <section role="dialog" aria-modal="true" aria-label={`Полное удаление тестовых ${titles[kind]}`}
      className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl bg-white p-5 text-zinc-900 shadow-xl dark:bg-zinc-900 dark:text-white">
      <h2 className="text-lg font-semibold">Полное удаление тестовых {titles[kind]}</h2>
      {result ? <div className="mt-4 space-y-3 text-sm">
        <p>Удалены записи ID: {result.deleted_ids.join(", ")}</p>
        <Counts title="Удалено" values={result.deleted_counts} />
        <Counts title="Сохранено в истории" values={result.retained_counts} />
        <div className="flex justify-end"><button onClick={onClose} className="rounded-md border px-3 py-2">Закрыть</button></div>
      </div> : <>
        {loading ? <p className="mt-3">Загрузка состава данных…</p> : null}
        {preview?.items.map(item => <div key={item.id} className="mt-4 rounded-lg border p-3 text-sm">
          <p className="font-semibold">{item.name} · ID {item.id}</p>
          {item.origin_evidence ? <p className="mt-1 rounded border p-2">Основание тестового происхождения: {item.origin_evidence}</p> : null}
          <Counts title="Будут удалены" values={item.counts} />
          <Counts title="Будут сохранены в истории" values={item.retained_counts} />
          <Counts title="Требуют подтверждения или устранения блокеров" values={item.pending_counts} />
          <Counts title="Препятствуют удалению" values={item.blocked_counts} />
          {item.related_units?.length ? <div className="mt-2"><p className="font-medium">Связанные подразделения</p>
            <ul>{item.related_units.map(unit => <li key={unit.unit_id}>ID {unit.unit_id}: {unit.name}
              {unit.can_delete ? " — включено в общий план" : " — требуется дополнительное решение"}</li>)}</ul></div> : null}
          {item.blockers.length ? <div className="mt-2 rounded border border-amber-300 bg-amber-50 p-2 text-amber-900">
            <p className="font-medium">Реальные блокеры</p>
            <ul className="list-disc pl-5">{item.blockers.map(blocker => <li key={blocker}>{blockerText(blocker)}</li>)}</ul>
          </div> : null}
          <details className="mt-2"><summary>Подробности</summary>
            <pre className="overflow-x-auto whitespace-pre-wrap text-xs">{JSON.stringify({ counts: item.counts,
              retained: item.retained_counts, pending: item.pending_counts,
              blocked: item.blocked_counts, related_units: item.related_units,
              details: item.details }, null, 2)}</pre>
          </details>
        </div>)}
        {needs.length ? <div className="mt-4 space-y-3 rounded border border-amber-300 p-3 text-sm">
          <p className="font-medium">Требуется документированное основание тестового происхождения</p>
          <p>Укажите ссылку на тестовый сценарий, документ или запись журнала с номером. Одного названия записи недостаточно.</p>
          {needs.map(need => <label key={`${need.kind}:${need.id}`} className="block">{need.name} · ID {need.id}
            <textarea value={evidence[`${need.kind}:${need.id}`] || ""} rows={2}
              onChange={event => { setEvidence(current => ({ ...current,
                [`${need.kind}:${need.id}`]: event.target.value })); }}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-950" /></label>)}
        </div> : null}
        {preview ? <div className="mt-4 space-y-3 text-sm">
          <p className="text-red-700">Перечисленные тестовые данные будут удалены без восстановления через интерфейс.</p>
          <TestCleanupConfirmationCheckbox checked={confirmation.confirmed} onChange={confirmation.setConfirmed}
            label="Подтверждаю тестовое происхождение всех перечисленных объектов и их окончательное удаление" />
        </div> : null}
        {error ? <p role="alert" className="mt-3 text-sm text-red-700">{error}</p> : null}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className="rounded-md border px-3 py-2">Отмена</button>
          <button type="button" onClick={() => void remove()}
            disabled={busy || loading || previewEvidenceKey !== evidenceKey ||
              !preview?.can_delete || !confirmation.confirmed}
            className="rounded-md bg-red-700 px-3 py-2 text-white disabled:opacity-50">Удалить окончательно</button>
        </div>
      </>}
    </section>
  </div>;
}
