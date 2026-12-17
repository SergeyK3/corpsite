"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { applyScheduleTransfer, gridErrorMessage, previewScheduleTransfer, type ScheduleTransferPreview } from "./cabinetGridApi.client";
import type { ScheduleLanguage } from "./scheduleLayout";

const labels = {
  ru: { title: "Перенести смены из графика", close: "Закрыть", unit: "Отделение", hint: "Предлагаются только утверждённые даты. Для каждой отличающейся ручной отметки явно выберите, что сохранить.", dates: "Утверждённые даты", none: "нет", cells: "Предлагаемых клеток", empty: "Нет утверждённых дат с заполненными сменами для переноса.", select: "Выбрать", employee: "Сотрудник", date: "Дата", shift: "Время смены", schedule: "График", current: "В табеле сейчас", after: "После переноса", decision: "Решение", same: "Уже совпадает", keep: "Сохранить своё", replace: "Заменить графиком", fill: "Заполнить", apply: "Перенести в табель", written: "Заполнено ячеек", kept: "сохранено занятых", unchanged: "уже совпадали", loading: "Сравниваем график и табель…" },
  kk: { title: "Ауысымдарды кестеден табельге көшіру", close: "Жабу", unit: "Бөлімше", hint: "Тек «Күн бекітілді = 1 немесе 2» күндері ұсынылады. Бос ұяшықтар кестеден толтырылады. Бар сағаттар мен келмеу кодтары әдепкіде сақталады.", dates: "Бекітілген күндер", none: "жоқ", cells: "Ұсынылған ұяшықтар", empty: "Көшіруге арналған бекітілген, толтырылған күндер жоқ.", select: "Таңдау", employee: "Қызметкер", date: "Күні", shift: "Ауысым уақыты", schedule: "Кесте", current: "Табельдегі мән", after: "Көшіргеннен кейін", decision: "Шешім", same: "Сәйкес келеді", keep: "Қолдағыны сақтау", replace: "Кестемен ауыстыру", fill: "Толтыру", apply: "Табельге көшіру", written: "Жазылған ұяшықтар", kept: "сақталған ұяшықтар", unchanged: "бұрыннан сәйкес", loading: "Кесте мен табель салыстырылуда…" },
} as const;

const dateText = (value: string) => value.split("-").reverse().join(".");
const valueText = (cell: { shift_code?: string | null; hours?: number | null;
  night_hours?: number | null; absence_code?: string | null } | null, language: ScheduleLanguage) => {
  if (!cell) return "—";
  if (cell.absence_code) return cell.absence_code;
  if (cell.hours != null) return language === "ru" ? `${cell.hours} ч / ${cell.night_hours || 0} ноч.` :
    `${cell.hours} сағ / ${cell.night_hours || 0} түнгі`;
  return cell.shift_code || "—";
};

export default function ScheduleTransferDialog({ month, unitId, onClose, onApplied, language = "ru", startConfirm = false }: {
  month: string; unitId: number; onClose: () => void; onApplied: () => void; language?: ScheduleLanguage; startConfirm?: boolean;
}) {
  const t = labels[language];
  const [preview, setPreview] = useState<ScheduleTransferPreview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [choices, setChoices] = useState<Record<string, "keep" | "replace">>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const [confirming, setConfirming] = useState(startConfirm);
  const transferable = preview?.changes.filter((change) => !change.unchanged) ?? [];
  const unresolvedConflicts = transferable.filter((change) => selected.has(change.key) && change.conflict && !choices[change.key]).length;
  const selectedChanges = transferable.filter((change) => selected.has(change.key) &&
    (!change.conflict || choices[change.key] === "replace"));
  const sourceConflictGroups = new Set(transferable.filter((change) => change.source_conflict)
    .map((change) => change.source_group ?? `${change.employee_id}:${change.date}`));
  const selectedSourceGroups = selectedChanges.filter((change) => change.source_conflict)
    .map((change) => change.source_group ?? `${change.employee_id}:${change.date}`);
  const duplicateSourceSelection = selectedSourceGroups.length !== new Set(selectedSourceGroups).size;
  useEffect(() => {
    let active = true;
    previewScheduleTransfer(month).then((data) => {
      if (!active) return;
      if (data.unit_id !== unitId) throw new Error("Отделение графика не совпадает с табелем.");
      setPreview(data);
      setSelected(new Set());
      setChoices({});
    }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [month, unitId]);
  const toggle = (key: string) => setSelected((current) => {
    const next = new Set(current); if (next.has(key)) next.delete(key); else next.add(key); return next;
  });
  const apply = async () => {
    if (!preview || selectedChanges.length === 0 || unresolvedConflicts > 0 || duplicateSourceSelection || !confirming) return;
    setBusy(true); setError("");
    try {
      const response = await applyScheduleTransfer(preview, selectedChanges.map((change) => change.key), choices);
      setResult(`${t.written}: ${response.written_cells} (основной табель: ${response.written_main}, дополнительный табель: ${response.written_extra}); ${t.kept}: ${response.kept_cells}; ${t.unchanged}: ${response.unchanged_cells}.`);
      window.sessionStorage.setItem("corpsite-timesheet-month", month);
      onApplied();
      const fresh = await previewScheduleTransfer(month);
      setPreview(fresh);
      setSelected(new Set());
      setChoices({});
      setConfirming(false);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  return <div role="dialog" aria-modal="true" aria-label={language === "ru" ? "Перенос дат" : "Күндерді көшіру"}
    className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-2 sm:p-5">
    <div className="flex min-h-0 max-h-[calc(100dvh-1rem)] w-full max-w-[1300px] flex-col overflow-hidden rounded-xl bg-white shadow-2xl dark:bg-zinc-900 sm:max-h-[95dvh]">
      <header className="shrink-0 border-b p-4">
        <div><h2 className="text-xl font-bold">{language === "ru" ? "Перенос дат" : "Күндерді көшіру"}</h2>
          <p className="text-sm text-zinc-600 dark:text-zinc-300">{preview?.unit_name || t.unit} · {month}</p></div>
      </header>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto overscroll-contain p-4" data-testid="schedule-transfer-scroll">
        <p>{t.hint}</p>
        {preview && <p role="status">{t.dates}: {preview.approved_dates.length > 0 ? preview.approved_dates.map(dateText).join(", ") : t.none}. {t.cells}: {preview.changes.length}.</p>}
        {preview?.approved_dates_by_grid && <p className="text-sm">Основной график: {preview.approved_dates_by_grid.main.length} утверждённых дат; Дополнительный график: {preview.approved_dates_by_grid.extra.length} утверждённых дат.</p>}
        {sourceConflictGroups.size > 0 && <p role="alert" className="rounded bg-amber-50 p-3 text-amber-900">
          Пересечения основного и дополнительного графиков: {sourceConflictGroups.size}. Для каждой строки и даты выберите один источник до записи.
        </p>}
        {error && <p role="alert" className="text-red-700">{error}</p>}
        {result && <p role="status" className="rounded bg-green-50 p-3 text-green-900">{result}</p>}
        {result && <Link href={`/profile/documents/timesheet?month=${month}#additional-timesheet`}
          className="inline-block rounded border px-3 py-2 text-sm font-semibold">
          {language === "ru" ? `Открыть табель за ${month}` : `${month} табелін ашу`}</Link>}
        {!preview && !error && <p>{t.loading}</p>}
        {preview && preview.excluded_saved_cells.length > 0 && <section aria-label="Сохранённые строки исключённых сотрудников" className="rounded border border-amber-400 bg-amber-50 p-3 text-amber-950"><p className="font-semibold">Сохранённые ячейки исключённых сотрудников останутся в прежних сетках и не будут перенесены заново:</p><ul className="list-disc pl-5">{preview.excluded_saved_cells.map((cell) => <li key={`${cell.grid_id}:${cell.employee_id}:${cell.date}`}>ID {cell.employee_id} · {cell.kind === "schedule" ? "график" : "табель"} · {dateText(cell.date)} · {cell.reason}</li>)}</ul></section>}
        {preview && !!preview.roster_conflicts?.length && <section aria-label="Расхождения после изменения состава" className="rounded border border-amber-400 p-3">
          <p className="font-semibold">В сохранённом табеле остались клетки строк, убранных из графика:</p>
          <ul className="list-disc pl-5">{preview.roster_conflicts.map((item) => <li key={`${item.employee_id}:${item.date}`}>
            {item.employee_name} · {dateText(item.date)} · {item.hours != null ? `${item.hours} ч` : item.absence_code || "отметка"}
          </li>)}</ul>
        </section>}
        {preview && preview.approved_dates.length === 0 && <p role="alert" className="rounded bg-amber-50 p-3 text-amber-900">
          {language === "ru" ? "Перенос заблокирован: нет утверждённых дней. Поставьте 1 или 2 под нужными датами графика и откройте предпросмотр снова." :
            "Көшіру бұғатталған: бекітілген күндер жоқ. Қажетті күндердің астына 1 немесе 2 қойып, алдын ала қарауды қайта ашыңыз."}</p>}
        {preview && preview.approved_dates.length > 0 && preview.changes.length === 0 &&
          <p role="alert" className="rounded bg-amber-50 p-3 text-amber-900">
            {language === "ru" ? "Перенос заблокирован: на утверждённых датах нет клеток графика, доступных для переноса." :
              "Көшіру бұғатталған: бекітілген күндерде көшіруге болатын кесте ұяшықтары жоқ."}</p>}
        {preview && preview.changes.length > 0 && transferable.length === 0 &&
          <p role="alert" className="rounded bg-amber-50 p-3 text-amber-900">
            {language === "ru" ? "Перенос не требуется: все предложенные клетки уже совпадают с табелем." :
              "Көшіру қажет емес: ұсынылған ұяшықтардың бәрі табельмен сәйкес келеді."}</p>}
        {preview && preview.changes.length > 0 && <div className="overflow-x-auto rounded border">
          <table className="w-full min-w-[850px] text-left text-sm"><thead><tr className="bg-zinc-100 dark:bg-zinc-800">
            <th className="p-2">{t.select}</th><th className="p-2">{t.employee}</th><th className="p-2">{t.date}</th>
            <th className="p-2">{t.shift}</th><th className="p-2">{t.schedule}</th><th className="p-2">{t.current}</th>
            <th className="p-2">{t.after}</th><th className="p-2">{t.decision}</th>
          </tr></thead><tbody>{preview.changes.map((change) => {
            const decision = choices[change.key] || "";
            const after = change.conflict && decision === "keep" ? change.before : change.after;
            return <tr key={change.key} className="border-t">
              <td className="p-2">{change.unchanged ? <span aria-hidden="true">—</span> :
                <input type="checkbox" checked={selected.has(change.key)} onChange={() => toggle(change.key)}
                  disabled={busy || (change.conflict && decision !== "replace")}
                  aria-label={`Перенести ${change.employee_name} ${dateText(change.date)}`} />}</td>
              <td className="p-2">{change.employee_name}<span className="block font-semibold text-indigo-700">
                {change.source_grid === "extra" ? "Дополнительный график" : "Основной график"}
                {" → "}{change.recipient_grid === "extra" ? "Дополнительный табель" : "Основной табель"}
                {change.source_conflict ? " · пересечение" : ""}</span>{change.assignment_id ?
                <span className="block text-xs text-zinc-600">{change.position_name} · {change.rate_display ?? change.rate}
                  {change.replacement_employee_name ? ` · ${change.replacement_employee_name}` : ""}</span> : null}</td>
              <td className="p-2 whitespace-nowrap">{dateText(change.date)}</td>
              <td className="p-2 whitespace-nowrap">{change.source_times ? change.source_times.replaceAll("T", " ") : "—"}</td>
              <td className="p-2">{valueText(change.after, language)}</td><td className="p-2">{valueText(change.before, language)}</td>
              <td className="p-2">{selected.has(change.key) ? valueText(after, language) : valueText(change.before, language)}</td>
              <td className="p-2">{change.unchanged ? t.same : change.conflict ?
                <select aria-label={`Решение для ${change.employee_name} ${dateText(change.date)}`}
                  value={decision} onChange={(event) => {
                    const value = event.target.value as "keep" | "replace";
                    setChoices((old) => ({ ...old, [change.key]: value }));
                    if (value === "keep") setSelected((old) => { const next = new Set(old); next.delete(change.key); return next; });
                    if (value === "replace") setSelected((old) => new Set(old).add(change.key));
                  }} className="rounded border px-2 py-1">
                  <option value="" disabled>{language === "ru" ? "Выберите значение" : "Мәнді таңдаңыз"}</option>
                  <option value="keep">{t.keep}</option><option value="replace">{t.replace}</option>
                </select> : t.fill}</td>
            </tr>;
          })}</tbody></table>
        </div>}
      </div>
      <footer className="z-10 flex shrink-0 flex-wrap items-center gap-3 border-t bg-white p-4 dark:bg-zinc-900"
        data-testid="schedule-transfer-footer">
        <span className="text-sm font-medium" role="status" data-testid="schedule-transfer-change-count">
          {language === "ru" ? "Изменений для переноса" : "Көшіруге арналған өзгерістер"}: {selectedChanges.length}</span>
        {unresolvedConflicts > 0 && <span className="text-sm text-amber-700" role="status">
          {language === "ru" ? `Выберите значение для занятых ячеек: ${unresolvedConflicts}` : `Толтырылған ұяшықтар үшін мәнді таңдаңыз: ${unresolvedConflicts}`}</span>}
        {duplicateSourceSelection && <span className="text-sm text-amber-700" role="alert">Выбраны оба источника для одной строки и даты.</span>}
        {confirming && transferable.length > 0 && <span className="text-sm font-semibold" data-testid="schedule-transfer-confirmation">
          {language === "ru" ? `Подтвердите перенос за ${month}: изменятся ${selectedChanges.length} ячеек.` :
            `${month} үшін көшіруді растаңыз: ${selectedChanges.length} ұяшық өзгереді.`}</span>}
        {selectedChanges.length > 0 ? <>
          <button type="button" disabled={busy || unresolvedConflicts > 0 || duplicateSourceSelection} onClick={() => confirming ? void apply() : setConfirming(true)}
            className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">{t.apply}</button>
          <button type="button" disabled={busy} onClick={onClose}
            className="rounded border px-4 py-2 disabled:opacity-50">{language === "ru" ? "Отмена" : "Бас тарту"}</button>
        </> : <button type="button" disabled={busy} onClick={onClose}
          className="rounded border px-4 py-2 disabled:opacity-50">
          {transferable.length === 0 ? t.close : language === "ru" ? "Отмена" : "Бас тарту"}</button>}
      </footer>
    </div>
  </div>;
}
