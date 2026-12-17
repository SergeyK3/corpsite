"use client";

import type { DayCopyPreview, DayCopyValues } from "./dayModeApi.client";

const valueText = (value: DayCopyValues | null) => {
  if (!value) return "пусто";
  if (value.shift_start_at && value.shift_end_at)
    return `${value.shift_start_at.slice(11, 16)}–${value.shift_end_at.slice(11, 16)}`;
  if (value.hours != null) return value.night_hours ? `${value.hours}/${value.night_hours}` : String(value.hours);
  return value.absence_code || value.shift_code || "пусто";
};

export default function DayCopyDialog({ preview, busy, error, onClose, onConfirm }: {
  preview: DayCopyPreview; busy: boolean; error: string; onClose: () => void; onConfirm: () => void;
}) {
  const changed = preview.changes.filter((row) => row.status !== "unchanged");
  const overwritten = changed.filter((row) => row.status === "replace" || row.status === "clear");
  return <div role="dialog" aria-modal="true" aria-label="Предпросмотр копирования дня"
    className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
    <div className="flex max-h-[90vh] w-full max-w-4xl flex-col gap-3 rounded-xl bg-white p-5 shadow-2xl dark:bg-zinc-900">
      <h2 className="text-xl font-bold">Копировать предыдущий рабочий день и утвердить</h2>
      <p>{preview.unit_name} · {preview.source_date ?? "источник не найден"} → {preview.work_date}</p>
      {preview.reason && <p role="alert" className="text-red-700">{preview.reason}</p>}
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {preview.can_apply && changed.length > 0 && <p>Изменится ячеек: {changed.length}. Заполненных ячеек будет заменено или очищено: {overwritten.length}.</p>}
      <div className="overflow-auto">
        {preview.can_apply && changed.length === 0 && <p>Все значения совпадают. День можно утвердить</p>}
        {changed.length > 0 && <table className="w-full border-collapse text-sm">
          <thead><tr><th className="border p-2 text-left">Сотрудник и назначение</th>
            <th className="border p-2 text-left">Было</th><th className="border p-2 text-left">Будет</th>
            <th className="border p-2 text-left">Действие</th></tr></thead>
          <tbody>{changed.map((row) => <tr key={row.assignment_id}
            className={row.status === "replace" || row.status === "clear" ? "bg-amber-50 dark:bg-amber-950" : ""}>
            <th scope="row" className="border p-2 text-left font-normal">{row.employee_name} · {row.position_name}</th>
            <td className="border p-2">{valueText(row.before)}</td>
            <td className="border p-2">{valueText(row.after)}</td>
            <td className="border p-2">{{ unchanged: "без изменений", fill: "заполнить",
              replace: "заменить", clear: "очистить" }[row.status]}</td></tr>)}</tbody>
        </table>}
        {preview.unmatched.length > 0 && <section className="mt-4">
          <h3 className="font-semibold">Строки без подходящего назначения на обе даты</h3>
          <ul className="list-disc pl-5">{preview.unmatched.map((row, index) =>
            <li key={`${row.employee_id}:${row.assignment_id}:${index}`}>
              {row.employee_name} · {row.position_name || "без должности"}: {row.reason}</li>)}</ul>
        </section>}
      </div>
      <div className="flex gap-2"><button type="button" onClick={onConfirm}
        disabled={busy || !preview.can_apply}
        className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">Подтвердить 2</button>
        <button type="button" onClick={onClose} disabled={busy} className="rounded border px-4 py-2">Отмена</button></div>
    </div>
  </div>;
}
