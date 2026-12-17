"use client";

import * as React from "react";
import { apiFetchJson } from "@/lib/api";
import { buildEmployeeCardHref } from "@/lib/employeeCardNav";
import { formatThrownError } from "@/lib/i18n";
import { getEmployee, getPositions } from "../_lib/api.client";
import { retryTransientRead } from "../_lib/retryTransientRead";
import { getOrgUnitsTree, type TreeNode } from "../../org-units/_lib/api.client";
import { runActiveEmployeePersonCardPreflight, type ActiveEmployeePersonCardPreflight } from "../../personnel/_lib/personnelMigrationApi.client";
import ActiveEmployeePersonCardDialog from "../../personnel/_components/ActiveEmployeePersonCardDialog";

type Item = {
  employee_id?: string | number; id?: string | number | null; person_id?: number | null;
  current_assignment_id?: number | null; active_assignment_id?: number | null;
  fio?: string | null; full_name?: string | null;
  org_unit?: { unit_id?: number | null } | null; position?: { id?: number | null } | null;
  rate?: string | number | null; employment_rate?: string | number | null; date_from?: string | null;
};
type Option = { id: number; label: string; jobCode?: string | null };

function flattenUnits(nodes: TreeNode[], depth = 0): Option[] {
  return nodes.flatMap((node) => {
    const id = Number(node.unit_id ?? node.id);
    const own = id > 0 ? [{ id, label: `${"— ".repeat(depth)}${node.name ?? node.name_ru ?? `#${id}`}` }] : [];
    return [...own, ...flattenUnits(node.children ?? [], depth + 1)];
  });
}

export default function FirstPrimaryAssignmentAction({ item, onChanged }: { item: Item; onChanged: () => void }) {
  const employeeId = Number(item.employee_id ?? item.id);
  const [open, setOpen] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [personId, setPersonId] = React.useState<number | null>(null);
  const [preflight, setPreflight] = React.useState<ActiveEmployeePersonCardPreflight | null>(null);
  const [units, setUnits] = React.useState<Option[]>([]);
  const [positions, setPositions] = React.useState<Option[]>([]);
  const [unitId, setUnitId] = React.useState("");
  const [positionId, setPositionId] = React.useState("");
  const [rate, setRate] = React.useState("1");
  const [startDate, setStartDate] = React.useState("");
  const [reason, setReason] = React.useState("");

  if (!employeeId || item.current_assignment_id || item.active_assignment_id) return null;

  async function begin() {
    setOpen(true); setBusy(true); setError(null); setPreflight(null);
    try {
      const current = await retryTransientRead(() => getEmployee(String(employeeId), true));
      if (current.current_assignment_id || current.active_assignment_id || current.assignments?.length) {
        setError("Основное назначение уже оформлено. Обновите список сотрудников.");
        return;
      }
      const linkedPerson = Number(current.person_id ?? 0);
      setPersonId(linkedPerson > 0 ? linkedPerson : null);
      if (!linkedPerson) {
        setPreflight(await runActiveEmployeePersonCardPreflight(employeeId));
        return;
      }
      const [tree, catalog] = await Promise.all([
        retryTransientRead(() => getOrgUnitsTree()),
        retryTransientRead(() => getPositions({ limit: 1000 })),
      ]);
      setUnits(flattenUnits(tree.items));
      const positionOptions = (catalog.items ?? []).map((row: { position_id?: number; id?: number; name?: string; job_code?: string | null }) => ({
        id: Number(row.position_id ?? row.id), label: `${row.name ?? `#${row.position_id ?? row.id}`}${row.job_code ? ` (${row.job_code})` : " · нет кода"}`,
        jobCode: row.job_code,
      })).filter((row: Option) => row.id > 0);
      setPositions(positionOptions);
      setUnitId(String(current.org_unit?.unit_id ?? item.org_unit?.unit_id ?? ""));
      const currentPositionId = Number(current.position?.id ?? item.position?.id ?? 0);
      setPositionId(positionOptions.find((position: Option) => position.id === currentPositionId && position.jobCode)?.id.toString() ?? "");
      setRate(String(current.rate ?? item.employment_rate ?? item.rate ?? 1));
      setStartDate(String(current.date_from ?? item.date_from ?? new Date().toISOString().slice(0, 10)).slice(0, 10));
    } catch (cause) {
      setError(formatThrownError(cause, { fallback: "Не удалось проверить сотрудника." }));
    } finally { setBusy(false); }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!personId || busy) return;
    setBusy(true); setError(null);
    try {
      await apiFetchJson(`/directory/employees/${employeeId}/first-primary-assignment`, {
        method: "POST", body: { expected_person_id: personId, org_unit_id: Number(unitId),
          position_id: Number(positionId), rate: Number(rate), start_date: startDate, reason: reason.trim() },
      });
      setOpen(false); onChanged();
    } catch (cause) {
      setError(formatThrownError(cause, { fallback: "Не удалось оформить назначение." }));
    } finally { setBusy(false); }
  }

  return <>
    <button type="button" onClick={() => void begin()} className="rounded border border-blue-600 px-2.5 py-1 text-xs text-blue-700" data-testid={`first-primary-open-${employeeId}`}>
      Оформить первое основное назначение
    </button>
    {open ? <div role="dialog" aria-modal="true" aria-label="Первое основное назначение" className="fixed inset-0 z-[80] flex items-center justify-center bg-black/40 p-4">
      <div className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-xl bg-white p-6 text-sm shadow-xl dark:bg-zinc-950">
        <h2 className="text-lg font-semibold">Оформить первое основное назначение</h2>
        <p className="mt-1">{item.fio ?? item.full_name} · сотрудник №{employeeId}</p>
        <a href={buildEmployeeCardHref(employeeId)} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block text-blue-700 underline">
          Кадровое досье
        </a>
        {busy && !personId ? <p className="mt-4">Проверка данных…</p> : null}
        {error ? <p role="alert" className="mt-3 text-red-700">{error}</p> : null}
        {!personId && preflight ? <section className="mt-4 rounded border p-3">
          <p>Сначала свяжите существующего сотрудника с Person через штатную идентификацию.</p>
          <a href={buildEmployeeCardHref(employeeId)} target="_blank" rel="noopener noreferrer" className="mt-3 inline-block rounded border border-blue-600 px-3 py-2 text-blue-700">
            Открыть кадровое досье
          </a>
          <p className="mt-2 text-xs text-zinc-600">Карточка откроется в новой вкладке. После сохранения данных вернитесь сюда и нажмите «Повторить проверку».</p>
          {preflight.blockers.map((blocker) => <p key={blocker.code} className="mt-2 text-red-700">{blocker.code}: {blocker.code === "EMPLOYEE_IIN_CONFLICT" && !preflight.iin.present
            ? "У сотрудника нет действующей записи ИИН. Для идентификации нужен подтверждённый ИИН из кадровых документов (12 цифр)."
            : blocker.detail}</p>)}
          {!preflight.ready ? <><p className="mt-2">После внесения подтверждённых данных в кадровый учёт повторите штатную проверку. Назначение и новый Employee до идентификации не создаются.</p>
            <button type="button" className="mt-3 rounded border px-3 py-2" onClick={() => void begin()}>Повторить проверку</button></> : null}
        </section> : null}
        {personId ? <form onSubmit={(event) => void submit(event)} className="mt-4 space-y-3">
          <p>Будут использованы существующие Employee №{employeeId} и Person №{personId}.</p>
          <label className="block">Подразделение<select required value={unitId} onChange={(event) => setUnitId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Выберите</option>{units.map((unit) => <option key={unit.id} value={unit.id}>{unit.label}</option>)}</select></label>
          <label className="block">Должность<select required value={positionId} onChange={(event) => setPositionId(event.target.value)} className="mt-1 w-full rounded border p-2"><option value="">Выберите должность с кодом</option>{positions.map((position) => <option key={position.id} value={position.id} disabled={!position.jobCode}>{position.label}</option>)}</select></label>
          <label className="block">Ставка<input required type="number" min="0.01" max="1.5" step="0.01" value={rate} onChange={(event) => setRate(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>
          <label className="block">Дата начала<input required type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>
          <label className="block">Основание<input required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} className="mt-1 w-full rounded border p-2" /></label>
          <button disabled={busy} className="rounded bg-blue-600 px-4 py-2 text-white disabled:opacity-50">{busy ? "Сохранение…" : "Оформить назначение"}</button>
        </form> : null}
        <button type="button" onClick={() => setOpen(false)} className="mt-4 rounded border px-4 py-2">Закрыть</button>
      </div>
    </div> : null}
    {open && !personId && preflight?.ready ? <ActiveEmployeePersonCardDialog
      employeeId={employeeId} employeeName={item.fio ?? item.full_name ?? ""} preflight={preflight}
      onClose={() => setPreflight(null)} onCreated={() => { setOpen(false); onChanged(); }} /> : null}
  </>;
}
