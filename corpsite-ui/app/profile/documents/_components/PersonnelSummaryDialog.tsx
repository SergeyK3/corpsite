"use client";

import { useEffect, useState } from "react";
import { getPersonnelSummary, type PersonnelSummary } from "../_lib/personnelSummaryApi.client";
import { applyTimesheetEvents, gridErrorMessage, previewTimesheetEvents, type TimesheetPreview } from "./cabinetGridApi.client";
import { PersonnelSummaryTable } from "../personnel-summary/PersonnelSummaryPageClient";

const dateText = (value: string) => value.split("-").reverse().join(".");
const cellText = (cell: { hours?: number | null; absence_code?: string | null } | null) =>
  cell ? [cell.hours == null ? null : `${cell.hours} ч`, cell.absence_code].filter(Boolean).join(" / ") || "—" : "—";

export default function PersonnelSummaryDialog({ month, unitId, onClose, onApplied }: {
  month: string; unitId: number; onClose: () => void; onApplied: () => void;
}) {
  const [summary, setSummary] = useState<PersonnelSummary | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [preview, setPreview] = useState<TimesheetPreview | null>(null);
  const [choices, setChoices] = useState<Record<string, "keep" | "replace">>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");

  useEffect(() => {
    let active = true;
    getPersonnelSummary(month).then((data) => {
      if (!active) return;
      if (data.unit_id !== unitId) throw new Error("Отделение сводки не совпадает с табелем.");
      setSummary(data);
    }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [month, unitId]);

  const toggle = (eventId: number) => {
    setPreview(null); setResult("");
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(eventId)) next.delete(eventId); else next.add(eventId);
      return next;
    });
  };
  const showPreview = async () => {
    setBusy(true); setError(""); setResult("");
    try {
      const data = await previewTimesheetEvents(month, [...selected]);
      if (data.unit_id !== unitId) throw new Error("Отделение предварительного просмотра не совпадает с табелем.");
      setPreview(data);
      setChoices(Object.fromEntries(data.events.flatMap((event) => event.changes)
        .filter((change) => change.conflict).map((change) => [change.key, "keep" as const])));
    } catch (reason) { setError(gridErrorMessage(reason)); } finally { setBusy(false); }
  };
  const apply = async () => {
    if (!preview) return;
    setBusy(true); setError("");
    try {
      const response = await applyTimesheetEvents(month, [...selected], preview.revision, choices);
      setResult(`Применено событий: ${response.applied_event_ids.length}; уже применено: ${response.already_applied_event_ids.length}; изменено ячеек: ${response.written_cells}; сохранено ручных значений: ${response.kept_cells}.`);
      setPreview(null); onApplied();
    } catch (reason) { setError(gridErrorMessage(reason)); } finally { setBusy(false); }
  };
  const actions = summary?.employees.flatMap((employee) => employee.actions) || [];
  return <div role="dialog" aria-modal="true" aria-label="Подробная кадровая сводка"
    className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-2 sm:p-5">
    <div className="flex max-h-[95vh] w-full max-w-[1500px] flex-col rounded-xl bg-white shadow-2xl dark:bg-zinc-900">
      <header className="flex items-start justify-between gap-4 border-b p-4">
        <div><h2 className="text-xl font-bold">Подробная кадровая сводка</h2>
          <p className="text-sm text-zinc-600 dark:text-zinc-300">{summary?.unit_name || "Отделение"} · {month}</p></div>
        <button type="button" onClick={onClose} className="rounded border px-3 py-1" aria-label="Закрыть сводку">Закрыть</button>
      </header>
      <div className="space-y-4 overflow-y-auto p-4">
        {error && <p role="alert" className="text-red-700">{error}</p>}
        {result && <p role="status" className="rounded bg-green-50 p-3 text-green-900">{result}</p>}
        {!summary && !error && <p>Загрузка сводки…</p>}
        {summary && actions.length === 0 && <p>За этот месяц проведённых кадровых событий по отделению нет.</p>}
        {summary && actions.length > 0 && <><PersonnelSummaryTable summary={summary} selectedIds={selected} onToggle={toggle} newTab />
          <button type="button" disabled={busy || selected.size === 0} onClick={showPreview}
            className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">Применить выбранное к табелю</button></>}
        {preview && <section aria-label="Предварительный просмотр изменений" className="space-y-3 rounded border-2 border-blue-400 p-4">
          <h3 className="text-lg font-bold">Предварительный просмотр изменений</h3>
          {preview.excluded_saved_cells.length > 0 && <section aria-label="Сохранённые строки исключённых сотрудников" className="rounded border border-amber-400 bg-amber-50 p-3 text-amber-950"><p className="font-semibold">Старые ячейки сохранятся, новые события к ним не применяются:</p><ul className="list-disc pl-5">{preview.excluded_saved_cells.map((cell) => <li key={`${cell.grid_id}:${cell.employee_id}:${cell.date}`}>ID {cell.employee_id} · {cell.kind === "schedule" ? "график" : "табель"} · {dateText(cell.date)} · {cell.reason}</li>)}</ul></section>}
          <p>Табель будет изменён только за {month}. Для заполненных вручную ячеек выберите действие.</p>
          {preview.events.map((event) => <div key={event.event_id} className="rounded border p-3">
            <p className="font-semibold">{event.employee_name} · {event.event_label} · {dateText(event.effective_date)}</p>
            {event.excluded ? <p>{event.note}</p> : event.already_applied ? <p>Это событие уже применено; повторных записей не будет.</p> :
              event.changes.length === 0 ? <p>{event.note || "Это событие не меняет фактические часы и отсутствия."}</p> :
              <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr>
                <th className="p-2">Сотрудник</th><th className="p-2">Дата</th><th className="p-2">До</th>
                <th className="p-2">После</th><th className="p-2">Решение</th>
              </tr></thead><tbody>{event.changes.map((change) => <tr key={change.key} className="border-t">
                <td className="p-2">{event.employee_name}</td><td className="p-2">{dateText(change.date)}</td>
                <td className="p-2">{cellText(change.before)}</td><td className="p-2">{cellText(change.after)}</td>
                <td className="p-2">{change.unchanged ? "Уже совпадает" : change.conflict ?
                  <label>Заполнено вручную: <select aria-label={`Решение для ${event.employee_name} ${dateText(change.date)}`}
                    value={choices[change.key] || "keep"} onChange={(e) => setChoices((old) => ({ ...old, [change.key]: e.target.value as "keep" | "replace" }))}
                    className="rounded border px-2 py-1"><option value="keep">Сохранить своё</option><option value="replace">Заменить приказом</option></select></label>
                  : "Применить"}</td>
              </tr>)}</tbody></table></div>}
          </div>)}
          <div className="flex gap-2"><button type="button" disabled={busy} onClick={apply}
            className="rounded bg-green-700 px-4 py-2 font-semibold text-white disabled:opacity-50">Сохранить изменения</button>
            <button type="button" onClick={() => setPreview(null)} className="rounded border px-4 py-2">Назад</button></div>
        </section>}
      </div>
    </div>
  </div>;
}
