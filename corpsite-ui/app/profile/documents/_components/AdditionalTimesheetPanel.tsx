"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { downloadTimesheetExcel, getMonthGrid, gridErrorMessage, putExtraTimesheetCell, putExtraTimesheetLineCell, type GridDisplayRow, type MonthGrid } from "./cabinetGridApi.client";
import GridRowRemovalControl from "./GridRowRemovalControl";
import { displayAbsenceCode, normalizeAbsenceCode, type CodeLanguage } from "./absenceCodes";
import { applyDayCopy, previewDayCopy, setDayMode, type DayCopyPreview } from "./dayModeApi.client";
import CalendarDayHeader, { CalendarDayLegend } from "./CalendarDayHeader";
import DayCopyDialog from "./DayCopyDialog";
import DayModeControl from "./DayModeControl";
import { moveMainRow } from "./mainRowApi.client";
import AdditionalSchedulePanel from "./AdditionalSchedulePanel";
import GridViewport from "./GridViewport";
import ScheduleRowMoveButtons from "./ScheduleRowMoveButtons";
import { employeeBlockKey, isHighlightedDay, timesheetCellColor, TimesheetEmployeeMarker,
  TIMESHEET_COLUMN_LEFT, TIMESHEET_COLUMN_WIDTHS, TIMESHEET_DAY_WIDTH, TIMESHEET_FIXED_WIDTH,
  TIMESHEET_TOTAL_WIDTHS, TIMESHEET_TOTALS_WIDTH } from "./timesheetGridVisuals";
import { SCHEDULE_SHORT } from "./scheduleLayout";

const totals = ["days", "hours", "night", "holiday_weekend", "admin_leave", "leave", "sick", "trip"] as const;
const labels: Record<CodeLanguage, string[]> = {
  ru: ["Отработано дней", "Всего часов", "Ночные часы", "Часы в праздничные и выходные дни", "Административные дни", "Трудовой отпуск", "Больничный", "Командировка"],
  kk: ["Барлық күні", "Барлық сағаттар", "Түнгі сағаттар", "Мереке және демалыс сағаттары", "Әкімшілік рұқсаты", "Кезекті еңбек демалысы", "Еңбекке жарамсыздық парағы", "Іссапар"],
};
const decimal = /^\d+(?:[.,]\d+)?$/;
const keyFor = (rowKey: string, day: string) => `${rowKey}:${day}`;

function parseValue(raw: string) {
  const value = raw.trim();
  let shift_code: string | null = null;
  let hours: number | null = null;
  let night_hours: number | null = null;
  let absence_code: string | null = null;
  if (value) {
    const parts = value.split("/").map((part) => part.trim());
    if (parts.length === 2 && parts.every((part) => decimal.test(part))) {
      hours = Number(parts[0].replace(",", "."));
      night_hours = Number(parts[1].replace(",", "."));
    } else if (decimal.test(value)) hours = Number(value.replace(",", "."));
    else if (normalizeAbsenceCode(value)) absence_code = normalizeAbsenceCode(value);
    else shift_code = value.toUpperCase();
  }
  return { shift_code, hours, night_hours, absence_code };
}

export default function AdditionalTimesheetPanel({ month, language }: { month: string; language: CodeLanguage }) {
  const [grid, setGrid] = useState<MonthGrid | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [copyPreview, setCopyPreview] = useState<DayCopyPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editingRow, setEditingRow] = useState<GridDisplayRow | null>(null);
  const [selectedEmployee, setSelectedEmployee] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const next = await getMonthGrid("timesheet_extra", month);
    setGrid(next);
    setDrafts({});
  }, [month]);
  useEffect(() => {
    let active = true;
    getMonthGrid("timesheet_extra", month).then((next) => { if (active) { setGrid(next); setDrafts({}); } })
      .catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [month]);

  const saved = useMemo(() => new Map((grid?.assignment_cells ?? [])
    .map((cell) => [keyFor(cell.row_key || `a:${cell.assignment_id}`, cell.date), cell])), [grid]);
  const rows = grid?.display_rows ?? [];
  const highlightedDays = new Set(grid?.days.filter((day) => isHighlightedDay(day, grid.included_holidays)) ?? []);
  const selectionKey = (row: GridDisplayRow) => `${grid?.unit_id}:${month}:${employeeBlockKey(row)}`;
  const isSelected = (row: GridDisplayRow) => selectedEmployee === selectionKey(row);
  const rowColor = (row: GridDisplayRow, day?: string) =>
    timesheetCellColor(isSelected(row), day ? highlightedDays.has(day) : false);
  const rowStyle = (row: GridDisplayRow, day?: string) => {
    const backgroundColor = rowColor(row, day);
    return backgroundColor ? { backgroundColor, color: "#111827" } : undefined;
  };
  const move = async (row: GridDisplayRow, scope: "employee" | "line", direction: -1 | 1) => {
    if (!grid || busy || Object.keys(drafts).length) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await moveMainRow({ month, kind: "timesheet_extra", scope,
        employee_id: row.employee_id ?? null, row_key: row.row_key!, direction,
        expected_revision: grid.revision });
      await refresh();
      if (result.changed) setNotice("Порядок строк сохранён.");
      else setError("Перемещение не выполнено: в этом направлении нет соседней строки или сотрудника.");
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const moveBlocked = busy || Object.keys(drafts).length > 0;
  const currentValue = (rowKey: string, day: string) => {
    const cell = saved.get(keyFor(rowKey, day));
    if (!cell) return "";
    if (cell.hours != null && cell.night_hours != null && cell.night_hours > 0)
      return `${cell.hours}/${cell.night_hours}`;
    return displayAbsenceCode(cell.absence_code, language) ||
      (cell.hours == null ? cell.shift_code || "" : String(cell.hours));
  };
  const save = async (employee: number, assignment: number, rowKey: string, day: string) => {
    if (!grid || busy) return;
    const key = keyFor(rowKey, day);
    if (!(key in drafts)) return;
    const raw = drafts[key].trim();
    if (raw === currentValue(rowKey, day)) {
      setDrafts((old) => { const next = { ...old }; delete next[key]; return next; });
      return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      const result = rowKey.startsWith("x:")
        ? await putExtraTimesheetLineCell({ month, row_key: rowKey, work_date: day,
            expected_revision: grid.revision, ...parseValue(raw) })
        : await putExtraTimesheetCell({ month, employee_id: employee,
            assignment_id: assignment, work_date: day, expected_revision: grid.revision,
            ...parseValue(raw) });
      await refresh();
      setNotice(result.approved_reset ? `${day}: метка дополнительного табеля сброшена на 0.` : `${day}: сохранено.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const chooseMode = async (day: string, mode: 0 | 1 | 2) => {
    if (!grid || busy) return;
    setBusy(true); setError("");
    try {
      if (mode === 2) setCopyPreview(await previewDayCopy("timesheet_extra", month, day));
      else { await setDayMode("timesheet_extra", month, day, mode, grid.revision); await refresh(); }
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const confirmCopy = async () => {
    if (!copyPreview) return;
    setBusy(true); setError("");
    try {
      const result = await applyDayCopy(copyPreview);
      setCopyPreview(null);
      await refresh();
      setNotice(`${result.source_date} → ${copyPreview.work_date}: скопировано ${result.written_cells}, метка 2.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };

  return <section id="additional-timesheet" aria-label="Дополнительный табель" className="space-y-3 border-t-4 border-indigo-500 pt-5">
    <h2 className="text-xl font-semibold">Дополнительный табель · {month}</h2>
    <AdditionalSchedulePanel month={month} language={language} formOnly onLinesAdded={refresh} />
    <button type="button" disabled={busy || !grid}
      onClick={() => void downloadTimesheetExcel(month, language, "timesheet_extra")
        .then((filename) => setNotice(`Скачан файл ${filename}.`))
        .catch((reason) => setError(gridErrorMessage(reason)))}
      className="rounded border px-4 py-2 disabled:opacity-50">Выгрузить в Excel</button>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {notice && <p role="status" className="text-green-700">{notice}</p>}
    {!grid && !error && <p>Загрузка дополнительного табеля…</p>}
    {grid && <>
      {rows.length === 0 && <p>Строки появятся после переноса утверждённых дат дополнительного графика.</p>}
      <CalendarDayLegend language={language} highlightDays />
      <GridViewport language={language}>
        <table className="table-fixed border-collapse text-sm" data-testid="additional-timesheet-table"
          style={{ width: TIMESHEET_FIXED_WIDTH + grid.days.length * TIMESHEET_DAY_WIDTH + TIMESHEET_TOTALS_WIDTH }}>
          <colgroup>{TIMESHEET_COLUMN_WIDTHS.map((width, index) => <col key={index} style={{ width }} />)}
            {grid.days.map((day) => <col key={day} style={{ width: TIMESHEET_DAY_WIDTH }} />)}
            {totals.map((key, index) => <col key={key} style={{ width: TIMESHEET_TOTAL_WIDTHS[index] }} />)}</colgroup>
          <thead><tr className="bg-zinc-100 dark:bg-zinc-800">
            <th className="sticky z-30 min-w-12 border-r bg-zinc-100 p-2 text-zinc-900" style={{ left: TIMESHEET_COLUMN_LEFT[0] }}>№</th>
            <th className="sticky z-30 min-w-48 border-r bg-zinc-100 p-2 text-left text-zinc-900" style={{ left: TIMESHEET_COLUMN_LEFT[1] }}>{language === "ru" ? "Сотрудник" : "Қызметкер"}</th>
            <th className="sticky z-30 min-w-44 border-r bg-zinc-100 p-2 text-left text-zinc-900" style={{ left: TIMESHEET_COLUMN_LEFT[2] }}>{language === "ru" ? "Должность" : "Лауазым"}</th>
            <th className="sticky z-30 min-w-20 border-r bg-zinc-100 p-2 text-center text-zinc-900 shadow-[2px_0_4px_rgba(0,0,0,0.15)]" style={{ left: TIMESHEET_COLUMN_LEFT[3] }}>{language === "ru" ? "Ставка / доля" : "Мөлшерлеме / үлес"}</th>
            {grid.days.map((day) => <CalendarDayHeader key={day} day={day}
              holidays={grid.included_holidays} workingWeekends={grid.working_weekend_dates} language={language} highlightDays />)}
            {labels[language].map((label, index) => <th key={label} title={label} aria-label={label}
              className="break-words border-r bg-blue-50 px-0.5 py-1 text-center text-[11px] leading-tight dark:bg-blue-950">{SCHEDULE_SHORT[language][index]}</th>)}
          </tr></thead>
          <tbody>{rows.map((row) => <tr key={row.row_key || row.assignment_id} data-assignment-id={row.assignment_id}
            data-employee-id={row.employee_id ?? undefined} data-row-key={row.row_key}
            data-source-row={row.source_row ?? undefined} data-reference={row.is_reference ? "true" : undefined}
            data-selected={isSelected(row) ? "true" : undefined} className="border-t">
            <td className="sticky z-20 border-r bg-white p-2 dark:bg-zinc-900"
              style={{ left: TIMESHEET_COLUMN_LEFT[0], ...rowStyle(row) }}>{row.display_number ?? ""}</td>
            <th scope="row" title={row.employee_name} className="sticky z-20 border-r bg-white p-2 text-left font-medium dark:bg-zinc-900"
              style={{ left: TIMESHEET_COLUMN_LEFT[1], ...rowStyle(row) }}>
              <TimesheetEmployeeMarker name={row.employee_name} selected={isSelected(row)}
                onToggle={() => setSelectedEmployee((old) => old === selectionKey(row) ? null : selectionKey(row))} />
              {row.short_name ?? row.employee_name}</th>
            <td className="sticky z-20 border-r bg-white p-2 dark:bg-zinc-900"
              style={{ left: TIMESHEET_COLUMN_LEFT[2], ...rowStyle(row) }}><div className="flex items-center gap-2"><span>{(language === "kk" && row.position_name_kk) || row.position_name || ""}</span>
              {!row.is_reference && <ScheduleRowMoveButtons row={row} blocked={moveBlocked}
                onMove={(scope, direction) => void move(row, scope, direction)} />}
              </div>{row.replacement_employee_name && <span className="block text-xs">{row.replacement_employee_name}</span>}
              {row.is_reference && <span className="block text-xs text-zinc-600">Для сверки</span>}
              {!row.is_reference && row.row_key && <button type="button" className="mt-1 block rounded border px-1.5 py-0.5 text-xs"
                onClick={() => setEditingRow(row)}>Изменить строку</button>}</td>
            <td className="sticky z-20 border-r bg-white p-2 text-center shadow-[2px_0_4px_rgba(0,0,0,0.15)] dark:bg-zinc-900"
              style={{ left: TIMESHEET_COLUMN_LEFT[3], ...rowStyle(row) }}>{typeof row.rate_display === "number" ? String(row.rate_display).replace(".", ",") : row.rate_display ?? ""}</td>
            {grid.days.map((day, dayIndex) => { const key = keyFor(row.row_key || `a:${row.assignment_id}`, day);
              const onAppointment = (!row.start_date || row.start_date <= day) && (!row.end_date || row.end_date >= day);
              return <td key={day} data-date={day} className="border-r p-0.5" style={rowStyle(row, day)}>
              {row.is_reference ? <span className="block w-full text-center text-xs" aria-label={`${row.employee_name}, ${day}, справочная отметка`}>
                {typeof row.days_display?.[dayIndex] === "string"
                  ? displayAbsenceCode(String(row.days_display[dayIndex]), language)
                  : row.days_display?.[dayIndex] ?? ""}</span> : <input aria-label={`${row.employee_name}, ${day}, дополнительный табель`}
                className={`w-full min-w-0 rounded border px-0.5 py-1 text-center text-xs ${rowColor(row, day) ? "bg-transparent text-zinc-900" : "bg-white dark:bg-zinc-900"}`}
                value={key in drafts ? drafts[key] : currentValue(row.row_key || `a:${row.assignment_id}`, day)}
                onChange={(event) => setDrafts((old) => ({ ...old, [key]: event.target.value }))}
                onBlur={() => void save(Number(row.employee_id), Number(row.assignment_id), row.row_key || `a:${row.assignment_id}`, day)}
                onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
                disabled={busy || !onAppointment} />}</td>; })}
            {totals.map((key) => <td key={key} className="border-r bg-blue-50 px-0.5 py-1 text-center text-xs font-semibold dark:bg-blue-950" style={rowStyle(row)}
              aria-label={`${row.employee_name}, ${labels[language][totals.indexOf(key)]}`}>
              {row.totals_display?.[key] ?? ""}</td>)}
          </tr>)}</tbody>
          <tfoot><tr className="border-t bg-blue-950 font-semibold text-white"><td colSpan={4} className="p-2">День утверждён</td>
            {grid.days.map((day) => <td key={day} data-date={day} className="p-1 text-center"
              style={highlightedDays.has(day) ? { backgroundColor: timesheetCellColor(false, true), color: "#111827" } : undefined}><DayModeControl day={day}
              mode={grid.day_approvals?.find((item) => item.date === day)?.mode ?? 0}
              disabled={busy || rows.length === 0} onSelect={(mode) => chooseMode(day, mode)} language={language} /></td>)}
            <td colSpan={8} className="p-2">0 — открыт; 1 — утвердить; 2 — копировать предыдущий рабочий день и утвердить</td>
          </tr></tfoot>
        </table>
      </GridViewport>
      {copyPreview && <DayCopyDialog preview={copyPreview} busy={busy} error={error}
        onClose={() => setCopyPreview(null)} onConfirm={() => void confirmCopy()} />}
      {editingRow?.row_key && <div role="dialog" aria-modal="true" aria-label="Изменить строку дополнительного табеля"
        className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
        <div className="max-h-[90vh] w-full max-w-xl space-y-3 overflow-auto rounded-xl bg-white p-5 text-zinc-900 dark:bg-zinc-900 dark:text-white">
          <h3 className="text-xl font-semibold">Изменить строку · Дополнительный табель</h3>
          <p>{editingRow.employee_name} · {editingRow.position_name} · {editingRow.rate_raw ?? editingRow.rate_display ?? ""}</p>
          <div data-testid="grid-row-edit-actions" className="flex flex-nowrap items-start gap-2 overflow-x-auto">{grid && <GridRowRemovalControl month={month} kind="timesheet_extra"
            rowKey={editingRow.row_key} revision={grid.revision}
            blockedReason={Object.keys(drafts).length ? "Сначала сохраните изменённые дневные отметки." : ""}
            onRemoved={async () => { await refresh(); setEditingRow(null);
              setNotice("Строка убрана из дополнительного табеля."); }} />}
          <button type="button" className="shrink-0 rounded border px-4 py-2" onClick={() => setEditingRow(null)}>Отмена</button></div>
        </div>
      </div>}
    </>}
  </section>;
}
