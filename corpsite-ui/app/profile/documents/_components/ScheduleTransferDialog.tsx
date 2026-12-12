"use client";

import { useEffect, useState } from "react";
import { applyScheduleTransfer, gridErrorMessage, previewScheduleTransfer, type ScheduleTransferPreview } from "./cabinetGridApi.client";

const dateText = (value: string) => value.split("-").reverse().join(".");
const valueText = (cell: { shift_code?: string | null; hours?: number | null;
  night_hours?: number | null; absence_code?: string | null } | null) => {
  if (!cell) return "—";
  if (cell.absence_code) return cell.absence_code;
  if (cell.hours != null) return `${cell.hours} ч / ${cell.night_hours || 0} ноч.`;
  return cell.shift_code || "—";
};

export default function ScheduleTransferDialog({ month, unitId, onClose, onApplied }: {
  month: string; unitId: number; onClose: () => void; onApplied: () => void;
}) {
  const [preview, setPreview] = useState<ScheduleTransferPreview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [choices, setChoices] = useState<Record<string, "keep" | "replace">>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  useEffect(() => {
    let active = true;
    previewScheduleTransfer(month).then((data) => {
      if (!active) return;
      if (data.unit_id !== unitId) throw new Error("Отделение графика не совпадает с табелем.");
      setPreview(data);
      setSelected(new Set(data.changes.map((change) => change.key)));
      setChoices({});
    }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [month, unitId]);
  const toggle = (key: string) => setSelected((current) => {
    const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next;
  });
  const apply = async () => {
    if (!preview) return;
    if (preview.changes.some((change) => selected.has(change.key) && change.conflict && !choices[change.key])) {
      setError("Для каждой занятой ячейки выберите, какое значение сохранить.");
      return;
    }
    setBusy(true); setError("");
    try {
      const response = await applyScheduleTransfer(preview, [...selected], choices);
      setResult(`Заполнено ячеек: ${response.written_cells}; сохранено занятых: ${response.kept_cells}; уже совпадали: ${response.unchanged_cells}.`);
      onApplied();
      const fresh = await previewScheduleTransfer(month);
      setPreview(fresh);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  return <div role="dialog" aria-modal="true" aria-label="Перенос смен из графика"
    className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-2 sm:p-5">
    <div className="flex max-h-[95vh] w-full max-w-[1300px] flex-col rounded-xl bg-white shadow-2xl dark:bg-zinc-900">
      <header className="flex items-start justify-between gap-4 border-b p-4">
        <div><h2 className="text-xl font-bold">Перенести смены из графика</h2>
          <p className="text-sm text-zinc-600 dark:text-zinc-300">{preview?.unit_name || "Отделение"} · {month}</p></div>
        <button type="button" onClick={onClose} className="rounded border px-3 py-1" aria-label="Закрыть перенос">Закрыть</button>
      </header>
      <div className="space-y-4 overflow-y-auto p-4">
        <p>Пустые ячейки получат значения из графика. Занятые часы и коды отсутствия сохраняются по умолчанию.</p>
        {error && <p role="alert" className="text-red-700">{error}</p>}
        {result && <p role="status" className="rounded bg-green-50 p-3 text-green-900">{result}</p>}
        {!preview && !error && <p>Сравниваем график и табель…</p>}
        {preview?.changes.length === 0 && <p>В графике за этот месяц нет заполненных смен для переноса.</p>}
        {preview && preview.changes.length > 0 && <div className="overflow-x-auto rounded border">
          <table className="w-full min-w-[850px] text-left text-sm"><thead><tr className="bg-zinc-100 dark:bg-zinc-800">
            <th className="p-2">Выбрать</th><th className="p-2">Сотрудник</th><th className="p-2">Дата</th>
            <th className="p-2">Время смены</th><th className="p-2">График</th><th className="p-2">В табеле сейчас</th>
            <th className="p-2">После переноса</th><th className="p-2">Решение</th>
          </tr></thead><tbody>{preview.changes.map((change) => {
            const decision = choices[change.key];
            const after = change.conflict && decision === "keep" ? change.before : change.after;
            return <tr key={change.key} className="border-t">
              <td className="p-2"><input type="checkbox" checked={selected.has(change.key)} onChange={() => toggle(change.key)}
                aria-label={`Перенести ${change.employee_name} ${dateText(change.date)}`} /></td>
              <td className="p-2">{change.employee_name}</td><td className="p-2 whitespace-nowrap">{dateText(change.date)}</td>
              <td className="p-2 whitespace-nowrap">{change.source_times ? change.source_times.replaceAll("T", " ") : "—"}</td>
              <td className="p-2">{valueText(change.after)}</td><td className="p-2">{valueText(change.before)}</td>
              <td className="p-2">{selected.has(change.key) ? valueText(after) : valueText(change.before)}</td>
              <td className="p-2">{change.unchanged ? "Уже совпадает" : change.conflict ?
                <select aria-label={`Решение для ${change.employee_name} ${dateText(change.date)}`}
                  value={decision} onChange={(event) => setChoices((old) => ({ ...old,
                    [change.key]: event.target.value as "keep" | "replace" }))} className="rounded border px-2 py-1">
                  <option value="">Выберите решение</option><option value="keep">Сохранить своё</option><option value="replace">Заменить графиком</option>
                </select> : "Заполнить"}</td>
            </tr>;
          })}</tbody></table>
        </div>}
        {preview && preview.changes.length > 0 && <button type="button" disabled={busy || selected.size === 0}
          onClick={apply} className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">
          Сохранить выбранное в табеле</button>}
      </div>
    </div>
  </div>;
}
