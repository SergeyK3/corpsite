"use client";

import * as React from "react";
import {
  confirmTestEmployeeKitOrigin, deleteTestEmployeeKit,
  mapPersonnelLkApiError, previewTestEmployeeKit,
  type TestEmployeeCleanupResult, type TestEmployeeKitPreview,
} from "../_lib/personnelLkApi.client";

type Props = {
  employeeId: number;
  fullName: string;
  onClose: () => void;
  onDeleted: (result: TestEmployeeCleanupResult) => void;
  onMarkEmployee?: () => void;
  registryUserId?: number;
};

const names: Record<string, string> = {
  cabinet_grid_cells: "Ячейки табеля", cabinet_schedule_assignment_cells: "Ячейки графика",
  cabinet_timesheet_assignment_cells: "Ячейки дополнительного табеля",
  cabinet_schedule_day_approvals: "Подтверждения дней", cabinet_schedule_roster_rows: "Строки графика",
  cabinet_grid_applied_events: "События применения сетки",
  cabinet_weekend_absence_audit: "История отсутствий",
  timesheet_versions: "Отправленные версии табеля", timesheet_review_tasks: "Задачи рассмотрения табеля",
  cabinet_month_grids: "Сетки", cabinet_document_month_preferences: "Личные настройки месяца",
  person_assignments: "Назначения", employee_assignment_links: "Связи назначений",
  users: "Учётные записи", employees: "Карточки сотрудников", persons: "Записи физических лиц",
  personnel_orders: "Кадровые приказы", personnel_order_items: "Пункты кадровых приказов",
  personnel_order_editorial_blocks: "Текстовые блоки приказов",
  personnel_order_evidence_scopes: "Области оснований приказов",
  personnel_order_item_editorial_blocks: "Текстовые блоки пунктов приказов",
  personnel_applications: "Заявки", employee_events: "Кадровые события",
  electronic_hire_paper_confirmations: "Подтверждения бумажной заявки",
  electronic_hire_position_request_audit: "История согласования должности",
  personnel_employee_application_drafts: "Личные заявки сотрудников",
  personnel_employee_application_events: "События личных заявок",
  pilot_timesheet_exclusions: "Индивидуальные исключения из табеля",
  audit_log: "Сохранённый журнал действий",
  test_system_identity_provenance: "Сохранённая история происхождения аккаунта",
  security_audit_log: "Журнал безопасности", access_grants: "Права доступа",
};

const kinds: Record<string, string> = {
  schedule: "График", schedule_extra: "Дополнительный график",
  timesheet: "Табель", timesheet_extra: "Дополнительный табель",
};
const ORIGIN_WARNING = "Подтверждаю тестовое происхождение перечисленных объектов и принимаю ответственность за их окончательное удаление.";

function label(table: string): string { return names[table] ?? `Записи ${table}`; }

export default function TestEmployeeKitDialog({ employeeId, fullName, onClose, onDeleted, onMarkEmployee, registryUserId }: Props) {
  const [selected, setSelected] = React.useState<number[]>([]);
  const [selectedCells, setSelectedCells] = React.useState<number[]>([]);
  const [preview, setPreview] = React.useState<TestEmployeeKitPreview | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [submitting, setSubmitting] = React.useState(false);
  const [confirmed, setConfirmed] = React.useState(false);
  const [originConfirmationId, setOriginConfirmationId] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [deletionReason, setDeletionReason] = React.useState("");
  const [reasonEdited, setReasonEdited] = React.useState(false);
  const selectionKey = `${selected.join(",")}|${selectedCells.join(",")}`;

  React.useEffect(() => {
    let active = true;
    setLoading(true);
    setPreview(null);
    const [gridKey, cellKey] = selectionKey.split("|");
    const ids = gridKey ? gridKey.split(",").map(Number) : [];
    const cellIds = cellKey ? cellKey.split(",").map(Number) : [];
    void previewTestEmployeeKit(employeeId, ids, cellIds)
      .then((value) => { if (active) { setPreview(value); if (!reasonEdited) setDeletionReason(value.deletion_reason); } })
      .catch((cause) => { if (active) setError(mapPersonnelLkApiError(cause, "Не удалось загрузить комплект.")); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [employeeId, selectionKey, reasonEdited]);

  function chooseGrid(gridId: number, checked: boolean) {
    if (checked) setSelectedCells((current) => current.filter((id) => id !== gridId));
    setSelected((current) => [...new Set(checked ? [...current, gridId]
      : current.filter((id) => id !== gridId))].sort((a, b) => a - b));
    setConfirmed(false);
    setOriginConfirmationId(null);
    setError(null);
  }

  function chooseCells(gridId: number, checked: boolean) {
    if (checked) setSelected((current) => current.filter((id) => id !== gridId));
    setSelectedCells((current) => [...new Set(checked ? [...current, gridId]
      : current.filter((id) => id !== gridId))].sort((a, b) => a - b));
    setConfirmed(false);
    setOriginConfirmationId(null);
    setError(null);
  }

  async function confirmOrigin() {
    if (!preview || loading || submitting || !confirmed || preview.non_origin_blockers.length) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await confirmTestEmployeeKitOrigin(employeeId, selected, selectedCells, preview.snapshot_hash, deletionReason.trim());
      const refreshed = await previewTestEmployeeKit(employeeId, selected, selectedCells);
      if (refreshed.snapshot_hash !== result.snapshot_hash || !refreshed.can_delete) {
        setPreview(refreshed);
        throw new Error("Состав комплекта изменился после подтверждения. Обновите предпросмотр.");
      }
      setPreview(refreshed);
      setOriginConfirmationId(result.confirmation_id);
    } catch (cause) {
      setOriginConfirmationId(null);
      setError(mapPersonnelLkApiError(cause, "Не удалось подтвердить происхождение комплекта."));
    } finally { setSubmitting(false); }
  }

  async function removeKit() {
    if (!preview || !preview.can_delete || loading || submitting || !originConfirmationId) return;
    setSubmitting(true);
    setError(null);
    try {
      const result = await deleteTestEmployeeKit(employeeId, selected, selectedCells,
        preview.snapshot_hash, originConfirmationId);
      onDeleted(result);
    } catch (cause) {
      setError(mapPersonnelLkApiError(cause, "Удаление остановлено. Предпросмотр обновлён."));
      setConfirmed(false);
      setOriginConfirmationId(null);
      try { setPreview(await previewTestEmployeeKit(employeeId, selected, selectedCells)); }
      catch { setPreview(null); }
    } finally {
      setSubmitting(false);
    }
  }

  const blockers = preview?.blocker_groups ?? [];
  return <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 p-4">
    <section role="dialog" aria-modal="true" aria-label="Удалить тестовый комплект"
      className="max-h-[92vh] w-full max-w-3xl overflow-y-auto rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-900">
      <h2 className="text-lg font-semibold">Удалить тестовый комплект</h2>
      <p className="mt-1 text-sm">{preview?.full_name ?? fullName} · карточка № {employeeId}</p>
      {registryUserId ? <p className="text-sm text-zinc-600 dark:text-zinc-400">Запись рабочих контактов № {registryUserId} — учётная запись связанного сотрудника</p> : null}
      {loading ? <p role="status" className="mt-3">Проверка зависимостей…</p> : null}
      {preview ? <>
        <p className="mt-4 font-medium">Связанные сетки</p>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">Для общей сетки можно выбрать только ячейки этого сотрудника. Сама сетка и записи других сотрудников сохранятся. Сетку целиком можно выбрать лишь тогда, когда в ней нет других сотрудников.</p>
        <ul className="mt-2 space-y-3">{preview.grids.map((grid) => <li key={grid.grid_id} className="rounded border p-3 text-sm">
          <p className="font-medium">Сетка № {grid.grid_id} · {grid.org_unit_name} · {grid.month_start} · {kinds[grid.kind] ?? grid.kind}</p>
          <p className="mt-1">{grid.author_only ? "Найдена по историческому авторству. Для удаления аккаунта выбирать сетку не требуется." : "Связана с карточкой, кадровым событием, назначением или историей табеля."}</p>
          <p>Записи других сотрудников в сетке: {grid.other_employee_count}</p>
          <p>Защищённые исторические связи: {grid.protected_history_count}</p>
          <p>Ячейки этого сотрудника: {Object.values(grid.own_cell_counts).reduce((sum, count) => sum + count, 0)}</p>
          <div className="mt-2 flex flex-wrap gap-4">
            <label className="flex items-center gap-2"><input type="checkbox" checked={selected.includes(grid.grid_id)}
              onChange={(event) => chooseGrid(grid.grid_id, event.target.checked)}
              disabled={submitting || !grid.can_select_grid} /> Удалить сетку целиком
              {!grid.can_select_grid ? <span className="text-zinc-600 dark:text-zinc-400">Сетка сохраняется. Выбор не требуется</span> : null}</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={selectedCells.includes(grid.grid_id)}
              onChange={(event) => chooseCells(grid.grid_id, event.target.checked)}
              disabled={submitting || !grid.can_select_cells} /> Удалить только ячейки сотрудника
              {!grid.can_select_cells ? <span className="text-zinc-600 dark:text-zinc-400">Сетка сохраняется. Выбор не требуется</span> : null}</label>
          </div>
          <ul className="mt-1 list-disc pl-5">{Object.entries(grid.counts).map(([table, count]) =>
            <li key={table}>{label(table)}: {count}</li>)}</ul>
        </li>)}</ul>
        <div className="mt-4 rounded border p-3 text-sm">
          <p className="font-medium">Выявленные зависимости и основания</p>
          <p>Система сформировала описания по связям и снимкам данных. Пока сисадмин не подтвердил весь перечень, они не считаются подтверждением тестового происхождения.</p>
          {preview.kit_dependencies.map((item) => {
            const title = item.kind === "CELL_SET" ? "Ячейки сетки" : item.kind === "GRID" ? "Сетка целиком" : item.kind === "ASSIGNMENT" ? "Назначение" : "Заявка";
            return <div key={`${item.kind}:${item.target_id}`} className="mt-2 rounded border p-2">
              <p className="font-medium">{title} № {item.target_id} · {item.is_test_marked ? "подтверждено" : "ожидает решения"}</p>
              <p>{item.generated_evidence}</p>
            </div>;
          })}
          {preview.personnel_orders?.map((order) => <div key={`ORDER:${order.order_id}`} className="mt-2 rounded border p-2">
            <p className="font-medium">Кадровый приказ № {order.order_id} · {order.order_number} · {order.is_test_marked ? "подтверждено" : "ожидает решения"}</p>
            <p>{order.generated_evidence}</p>
          </div>)}
        </div>
        <div className="mt-4 rounded border p-3 text-sm">
          <p className="font-medium">Полный список объектов и порядок удаления</p>
          <p>Сетки целиком: {selected.length ? selected.join(", ") : "ни одна"}. Только ячейки: {selectedCells.length ? selectedCells.join(", ") : "ни одной"}. Зависимые записи удаляются раньше сеток, затем назначения, аккаунт и карточка.</p>
          <p>Всего записей: {preview.deletion_steps.reduce((sum, step) => sum + step.count, 0)}.</p>
          <ol className="mt-2 list-decimal space-y-2 pl-5">{preview.deletion_steps.map((step) => <li key={step.table}>
            <details open={step.count <= 20}>
              <summary className="cursor-pointer font-medium">{label(step.table)}: {step.count}</summary>
              <ul className="mt-1 list-disc pl-5">{step.items.map((item, index) => <li key={`${step.table}:${index}`}>
                № {Object.values(item.key).join("/")} · {item.name}
              </li>)}</ul>
            </details>
          </li>)}</ol>
          <p className="mt-2">Файловые объекты: {preview.file_count}</p>
          {Object.entries(preview.retained_counts).filter(([, count]) => count > 0).map(([table, count]) =>
            <p key={table}>Сохранится в истории: {label(table)} — {count}</p>)}
          {preview.retired_users?.map((account) => <p key={account.user_id} className="mt-2">
            Аккаунт №{account.user_id} будет отключён, а исходное авторство сохранится.
            {account.orders.length ? ` Общие приказы: №${account.orders.map((order) => order.order_id).join(", ")}.` : ""}
            {account.events.length ? ` Кадровые события других сотрудников: №${account.events.map((event) => event.event_id).join(", ")}.` : ""}
          </p>)}
        </div>
        {preview.blockers.length ? <div className="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">Удаление пока заблокировано</p>
          <ul className="mt-1 list-disc pl-5">{blockers.map((group) => <li key={group.table}>
            {label(group.table)}: {group.count}. {group.reason ?? "Связь требует отдельной проверки перед удалением."}
            {group.related_ids?.grid_ids?.length ? ` Сетки №${group.related_ids.grid_ids.join(", ")}.` : ""}
            {group.related_ids?.event_ids?.length ? ` События №${group.related_ids.event_ids.join(", ")}.` : ""}
            {group.related_ids?.application_ids?.length ? ` Заявки №${group.related_ids.application_ids.join(", ")}.` : ""}
          </li>)}
          {preview.blockers.filter((reason) => !reason.startsWith("Внешняя зависимость "))
            .filter((reason) => !preview.origin_blockers.includes(reason))
            .map((reason) => <li key={reason}>{reason}</li>)}</ul>
          {preview.origin_blockers.length ? <p className="mt-2">Перечисленные выше тестовые объекты ожидают общего решения сисадмина.</p> : null}
        </div> : null}
      </> : null}
      {preview ? <div className="mt-4 space-y-3 rounded border border-red-300 p-3 text-sm">
        <label className="block font-medium">Основание удаления
          <textarea value={deletionReason} maxLength={2000}
            onChange={(event) => { setDeletionReason(event.target.value); setReasonEdited(true); setOriginConfirmationId(null); }}
            className="mt-1 min-h-20 w-full rounded border p-2 font-normal" />
        </label>
        <p className="font-medium">Решение сисадмина</p>
        {originConfirmationId ? <p>Происхождение перечня подтверждено. Окончательное удаление доступно отдельным действием.</p> :
          <label className="flex items-start gap-2"><input type="checkbox" checked={confirmed}
            onChange={(event) => setConfirmed(event.target.checked)} /> {ORIGIN_WARNING}</label>}
      </div> : null}
      {error ? <p role="alert" className="mt-3 text-sm text-red-700">{error}</p> : null}
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" onClick={onClose} disabled={submitting} className="rounded border px-3 py-2">Отмена</button>
        {onMarkEmployee && preview && !preview.test_mark_current ? <button type="button"
          className="rounded border px-3 py-2" onClick={onMarkEmployee} disabled={submitting}>
          Подтвердить тестовое происхождение сотрудника
        </button> : null}
        {!originConfirmationId ? <button type="button" className="rounded border border-red-700 px-3 py-2 text-red-700 disabled:opacity-50"
          disabled={!preview || !confirmed || loading || submitting || Boolean(preview.non_origin_blockers.length) || deletionReason.trim().length < 20}
          onClick={() => void confirmOrigin()}>
          {submitting ? "Проверка…" : "Подтвердить происхождение комплекта"}
        </button> : <button type="button" className="rounded bg-red-700 px-3 py-2 text-white disabled:opacity-50"
          disabled={!preview?.can_delete || loading || submitting}
          onClick={() => void removeKit()}>
          {submitting ? "Удаление…" : "Удалить окончательно"}
        </button>}
      </div>
    </section>
  </div>;
}
