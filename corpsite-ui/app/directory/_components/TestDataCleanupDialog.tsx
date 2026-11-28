"use client";

import * as React from "react";
import { apiFetchJson } from "@/lib/api";
import { groupedCleanupCounts, TestCleanupConfirmationCheckbox, useTestCleanupConfirmation } from "./TestCleanupConfirmation";

export type CleanupKind = "task" | "org_unit" | "department_group" | "medical_specialty" | "user";
type Item = {
  kind: CleanupKind; id: number; name: string; is_test_marked: boolean;
  counts: Record<string, number>; retained_counts: Record<string, number>;
  blockers: string[]; can_delete: boolean; snapshot_hash: string;
  related_units?: { unit_id: number; name: string; is_test_marked: boolean;
    can_delete: boolean; counts?: Record<string, number>; blockers: string[] }[];
  details?: { users?: { user_id: number; full_name: string; login: string | null;
    employee_id: number | null; application_ids: number[] }[];
    classifier_entries?: { entry_id: number; specialty_code: string; specialty_name: string;
      edition_code: string; edition_source: string; is_test_marked: boolean; evidence?: string | null }[];
    applications?: { application_id: number; person_id: number }[];
    origin_evidence?: string | null; reports_with_files?: number; origin_warning?: string };
};
type Preview = { kind: CleanupKind; items: Item[]; can_delete: boolean; snapshot_hash: string };
type Result = { deleted_ids: number[]; deleted_counts: Record<string, number>;
  retained_counts: Record<string, number> };

const titles: Record<CleanupKind, string> = {
  task: "задач", org_unit: "подразделений",
  department_group: "групп отделений", medical_specialty: "медицинских специальностей",
  user: "учётных записей",
};
const labels: Record<string, string> = {
  tasks: "Задачи", task_reports: "Отчёты", task_events: "События задач",
  task_audit_log: "Журнал действий", task_event_recipients: "Получатели уведомлений",
  task_event_deliveries: "Доставки уведомлений", notifications: "Уведомления",
  org_units: "Подразделения", users: "Учётные записи", employees: "Сотрудники",
  deps_group: "Группы отделений", medical_specialties: "Медицинские специальности",
  certificate_classifier_entries: "Записи классификатора сертификатов",
  certificate_specialty_mappings: "Сопоставления классификатора",
  personnel_applications: "Заявления других лиц (с сохранением истории)",
  "certificate_classifier_entries.medical_specialty_id": "Классификатор сертификатов",
  "employee_documents.medical_specialty_id": "Документы сотрудников",
  "hr_import_normalized_records.medical_specialty_id": "История кадрового импорта",
  "users.unit_id": "Учётные записи подразделения",
  "org_units.parent_unit_id": "Дочерние подразделения",
  "org_units.group_id": "Подразделения группы",
  "person_assignments.org_unit_id": "Назначения сотрудников",
};

function blockerText(value: string): string {
  const match = /^(?:fk:|logical:)?([a-z_]+\.[a-z_]+): (\d+)$/.exec(value);
  if (!match) {
    const simple = /^([a-z_]+): (\d+)$/.exec(value);
    return simple ? `${labels[simple[1]] || "Связанные данные"}: ${simple[2]}` : value;
  }
  return `${labels[match[1]] || "Связанные данные (см. подробности)"}: ${match[2]}`;
}

function message(error: unknown): string {
  const value = error as { details?: { detail?: unknown }; message?: string };
  return typeof value?.details?.detail === "string" ? value.details.detail
    : value?.message || "Операция не выполнена";
}

function Counts({ title, values }: { title: string; values: Record<string, number> }) {
  const displayLabels = Object.fromEntries(Object.keys(values).map(key =>
    [key, labels[key] || labels[key.replace(/^(fk|logical):/, "")]]));
  const entries = groupedCleanupCounts(values, displayLabels, "Другие связанные данные");
  if (!entries.length) return null;
  return <div className="mt-2"><p className="font-medium">{title}</p>
    <ul className="mt-1 space-y-1">{entries.map(([key, count]) =>
      <li key={key} className="flex justify-between gap-3"><span>{key}</span><b>{count}</b></li>)}</ul>
  </div>;
}

export default function TestDataCleanupDialog({ kind, objectIds, onClose, onDeleted }: {
  kind: CleanupKind; objectIds: number[]; onClose: () => void; onDeleted: () => void;
}) {
  const ids = React.useMemo(() => [...new Set(objectIds)].sort((a, b) => a - b), [objectIds]);
  const idsKey = ids.join(",");
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [result, setResult] = React.useState<Result | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [evidence, setEvidence] = React.useState<Record<number, string>>({});
  const [originConfirmed, setOriginConfirmed] = React.useState<Record<number, boolean>>({});
  const [entryEvidence, setEntryEvidence] = React.useState<Record<number, string>>({});
  const [entryConfirmed, setEntryConfirmed] = React.useState<Record<number, boolean>>({});
  const [relatedUserId, setRelatedUserId] = React.useState<number | null>(null);
  const confirmation = useTestCleanupConfirmation(preview ? {
    snapshot_hash: preview.snapshot_hash, counts: {}, blockers: [],
  } : null);

  const reload = React.useCallback(async () => {
    const next = await apiFetchJson<Preview>(`/admin/test-data-cleanup/${kind}/preview`, {
      method: "POST", body: { object_ids: ids },
    });
    setPreview(next);
  }, [kind, idsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  React.useEffect(() => {
    let live = true;
    setLoading(true);
    void apiFetchJson<Preview>(`/admin/test-data-cleanup/${kind}/preview`, {
      method: "POST", body: { object_ids: ids },
    }).then(data => { if (live) setPreview(data); })
      .catch(cause => { if (live) setError(message(cause)); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [kind, idsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  async function mark(item: Item) {
    if (busy || !originConfirmed[item.id] ||
        (!item.details?.origin_evidence && (evidence[item.id] || "").trim().length < 20)) return;
    setBusy(true); setError("");
    try {
      await apiFetchJson(`/admin/test-data-cleanup/${kind}/${item.id}/mark`, {
        method: "POST", body: { evidence: (evidence[item.id] || "").trim(), confirmed_test_origin: true },
      });
      await reload();
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function markEntry(entryId: number) {
    if (busy || !entryConfirmed[entryId] || (entryEvidence[entryId] || "").trim().length < 20) return;
    setBusy(true); setError("");
    try {
      await apiFetchJson(`/admin/test-data-cleanup/classifier_entry/${entryId}/mark`, {
        method: "POST", body: { evidence: entryEvidence[entryId].trim(), confirmed_test_origin: true },
      });
      await reload();
    } catch (cause) { setError(message(cause)); }
    finally { setBusy(false); }
  }

  async function remove() {
    if (!preview?.can_delete || !confirmation.confirmed || busy) return;
    setBusy(true); setError("");
    try {
      const value = await apiFetchJson<Result>(`/admin/test-data-cleanup/${kind}/delete`, {
        method: "POST", body: { object_ids: ids, snapshot_hash: preview.snapshot_hash, confirmed: true },
      });
      setResult(value);
      onDeleted();
    } catch (cause) {
      setError(message(cause));
      try { await reload(); } catch { /* Keep the original error. */ }
    } finally { setBusy(false); }
  }

  if (relatedUserId !== null) return <TestDataCleanupDialog kind="user" objectIds={[relatedUserId]}
    onClose={() => { setRelatedUserId(null); void reload(); }}
    onDeleted={() => { onDeleted(); }} />;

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
          <p className="mt-1">{item.is_test_marked ? "Тестовое происхождение подтверждено" : "Требуется подтверждение тестового происхождения"}</p>
          <Counts title="Будут удалены" values={item.counts} />
          <Counts title="Будут сохранены в истории" values={item.retained_counts} />
          {item.related_units?.length ? <div className="mt-2"><p className="font-medium">Подразделения в плане</p>
            <ul>{item.related_units.map(unit => <li key={unit.unit_id}>ID {unit.unit_id}: {unit.name}
              {unit.can_delete ? " — готово" : ` — блокировано: ${unit.blockers.map(blockerText).join("; ")}`}</li>)}</ul></div> : null}
          {item.details?.classifier_entries?.length ? <div className="mt-3 space-y-2">
            <p className="font-medium">Записи классификатора</p>
            {item.details.classifier_entries.map(entry => <div key={entry.entry_id} className="rounded border p-2">
              <p>ID {entry.entry_id} · {entry.specialty_code} · {entry.specialty_name} · {entry.edition_code}</p>
              <p className="text-xs">Источник редакции: {entry.edition_source}</p>
              {entry.is_test_marked ? <p className="text-xs">Тестовое происхождение подтверждено: {entry.evidence}</p> : <>
                <label className="mt-1 block">Документированное основание тестового происхождения
                  <textarea value={entryEvidence[entry.entry_id] || ""}
                    onChange={event => setEntryEvidence(current => ({ ...current, [entry.entry_id]: event.target.value }))}
                    className="mt-1 w-full rounded border p-2 dark:bg-zinc-950" rows={2} /></label>
                <label className="flex items-center gap-2"><input type="checkbox" checked={!!entryConfirmed[entry.entry_id]}
                  onChange={event => setEntryConfirmed(current => ({ ...current, [entry.entry_id]: event.target.checked }))} />
                  Подтверждаю тестовое происхождение записи классификатора</label>
                <button type="button" onClick={() => void markEntry(entry.entry_id)}
                  disabled={busy || !entryConfirmed[entry.entry_id] || (entryEvidence[entry.entry_id] || "").trim().length < 20}
                  className="rounded border px-3 py-2 disabled:opacity-50">Подтвердить</button>
              </>}
            </div>)}</div> : null}
          {item.blockers.length ? <div className="mt-2 rounded border border-amber-300 bg-amber-50 p-2 text-amber-900">
            <p className="font-medium">Препятствуют удалению</p>
            <ul className="list-disc pl-5">{item.blockers.map(blocker => <li key={blocker}>{blockerText(blocker)}</li>)}</ul>
          </div> : null}
          {item.details?.users?.length ? <details className="mt-2"><summary>Связанные учётные записи</summary>
            <ul className="pl-4">{item.details.users.map(user => <li key={user.user_id}>ID {user.user_id} · {user.full_name}
              {user.employee_id ? ` · сотрудник ID ${user.employee_id}` : " · без сотрудника"}
              {user.application_ids.length ? ` · заявления ${user.application_ids.join(", ")}` : ""}
              {!user.employee_id ? <button type="button" className="ml-2 underline" onClick={() => setRelatedUserId(user.user_id)}>
                Открыть план учётной записи</button> : null}</li>)}</ul>
            <p>Для пользователя с сотрудником откройте <a className="underline" href="/directory/staff">раздел «Персонал»</a> и используйте действующий инструмент.</p>
          </details> : null}
          {!item.is_test_marked ? <div className="mt-3 space-y-2">
            {item.details?.origin_evidence ? <p className="rounded border p-2">Независимое подтверждение: {item.details.origin_evidence}</p> :
            <label className="block">Независимое основание тестового происхождения (от 20 символов)
              <textarea value={evidence[item.id] || ""} onChange={event =>
                setEvidence(current => ({ ...current, [item.id]: event.target.value }))}
                className="mt-1 w-full rounded border p-2 dark:bg-zinc-950" rows={2} /></label>}
            <label className="flex items-center gap-2"><input type="checkbox" checked={!!originConfirmed[item.id]}
              onChange={event => setOriginConfirmed(current => ({ ...current, [item.id]: event.target.checked }))} />
              Подтверждаю тестовое происхождение</label>
            <button type="button" onClick={() => void mark(item)} disabled={busy || !originConfirmed[item.id] ||
              (!item.details?.origin_evidence && (evidence[item.id] || "").trim().length < 20)}
              className="rounded border px-3 py-2 disabled:opacity-50">Подтвердить тестовую запись</button>
          </div> : null}
          <details className="mt-2"><summary>Подробности</summary>
            <pre className="overflow-x-auto whitespace-pre-wrap text-xs">{JSON.stringify({ counts: item.counts,
              retained: item.retained_counts, related_units: item.related_units, details: item.details }, null, 2)}</pre>
          </details>
        </div>)}
        {preview ? <div className="mt-4 space-y-3 text-sm">
          <p className="text-red-700">Записи и принадлежащие им тестовые данные будут удалены без восстановления через интерфейс.</p>
          <TestCleanupConfirmationCheckbox checked={confirmation.confirmed} onChange={confirmation.setConfirmed} />
        </div> : null}
        {error ? <p role="alert" className="mt-3 text-sm text-red-700">{error}</p> : null}
        <div className="mt-5 flex justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className="rounded-md border px-3 py-2">Отмена</button>
          <button type="button" onClick={() => void remove()} disabled={busy || !preview?.can_delete || !confirmation.confirmed}
            className="rounded-md bg-red-700 px-3 py-2 text-white disabled:opacity-50">Удалить окончательно</button>
        </div>
      </>}
    </section>
  </div>;
}
