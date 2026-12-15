"use client";

import { useCallback, useEffect, useState } from "react";
import type { MonthGrid } from "./cabinetGridApi.client";
import { gridErrorMessage } from "./cabinetGridApi.client";
import { displayAbsenceCode, normalizeAbsenceCode } from "./absenceCodes";
import { applyDayCopy, previewDayCopy, setDayMode, type DayCopyPreview } from "./dayModeApi.client";
import DayCopyDialog from "./DayCopyDialog";
import ScheduleGridTable from "./ScheduleGridTable";
import ScheduleDraftSourcePreview from "./ScheduleDraftSourcePreview";
import type { DraftPreview } from "./scheduleDraftApi.client";
import type { ScheduleLanguage } from "./scheduleLayout";
import {
  addExtraRow, applyExtraDraft, approveAllExtraDays, downloadExtraScheduleExcel,
  getExtraSchedule, previewExtraDraft, putExtraCell, refreshExtraRows,
  removeExtraRow, searchExtraCandidates, type ExtraCandidate, type ExtraCandidates,
} from "./extraScheduleApi.client";

const decimalPattern = /^\d{1,2}(?:[.,]\d{1,2})?$/;
const shiftPattern = /^(\d{2}):(\d{2})-(\d{2}):(\d{2})$/;
const keyFor = (assignmentId: number | null | undefined, employeeId: number, day: string) =>
  `a:${assignmentId ?? employeeId}:${day}`;

function parsedCell(raw: string, day: string) {
  let hours: number | null = null;
  let night_hours: number | null = null;
  let absence_code: string | null = null;
  let shift_code: string | null = null;
  let shift_start_at: string | null = null;
  let shift_end_at: string | null = null;
  if (raw) {
    const shift = raw.match(shiftPattern);
    if (shift) {
      const start = `${shift[1]}:${shift[2]}`;
      const end = `${shift[3]}:${shift[4]}`;
      const endDate = new Date(`${day}T00:00:00Z`);
      if (end <= start) endDate.setUTCDate(endDate.getUTCDate() + 1);
      shift_start_at = `${day}T${start}:00`;
      shift_end_at = `${endDate.toISOString().slice(0, 10)}T${end}:00`;
    } else if (raw.includes("/") && raw.split("/").length === 2 &&
        raw.split("/").every((part) => decimalPattern.test(part.trim()))) {
      const [total, night] = raw.split("/").map((part) => Number(part.trim().replace(",", ".")));
      hours = total; night_hours = night;
    } else if (decimalPattern.test(raw)) hours = Number(raw.replace(",", "."));
    else if (normalizeAbsenceCode(raw)) absence_code = normalizeAbsenceCode(raw);
    else shift_code = raw.toUpperCase();
  }
  return { hours, night_hours, absence_code, shift_code, shift_start_at, shift_end_at };
}

export default function AdditionalSchedulePanel({ month, language, onExistsChange }: {
  month: string; language: ScheduleLanguage; onExistsChange: (exists: boolean) => void;
}) {
  const [grid, setGrid] = useState<MonthGrid | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [addOpen, setAddOpen] = useState(false);
  const [removeOpen, setRemoveOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [candidates, setCandidates] = useState<ExtraCandidates | null>(null);
  const [selectedAssignment, setSelectedAssignment] = useState("");
  const [selectedRow, setSelectedRow] = useState("");
  const [draftPreview, setDraftPreview] = useState<DraftPreview | null>(null);
  const [copyPreview, setCopyPreview] = useState<DayCopyPreview | null>(null);

  const refresh = useCallback(async () => {
    const data = await getExtraSchedule(month);
    setGrid(data); setDrafts({});
  }, [month]);
  useEffect(() => {
    let active = true;
    getExtraSchedule(month).then((data) => { if (active) { setGrid(data); setDrafts({}); setError(""); onExistsChange(!!data.exists); } })
      .catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [month, onExistsChange]);
  useEffect(() => {
    if (!addOpen) return;
    let active = true;
    const timer = window.setTimeout(() => {
      searchExtraCandidates(month, search).then((data) => { if (active) setCandidates(data); })
        .catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [addOpen, month, search]);

  const cells = new Map(grid?.cells.map((cell) => [keyFor(cell.assignment_id, cell.employee_id, cell.date), cell]) ?? []);
  const currentValue = (employeeId: number, day: string, assignmentId?: number | null) => {
    const cell = cells.get(keyFor(assignmentId, employeeId, day));
    if (!cell) return "";
    if (cell.shift_start_at && cell.shift_end_at)
      return `${cell.shift_start_at.slice(11, 16)}-${cell.shift_end_at.slice(11, 16)}`;
    if (cell.hours != null && cell.night_hours != null && cell.night_hours > 0)
      return `${cell.hours}/${cell.night_hours}`;
    return displayAbsenceCode(cell.absence_code, language) ||
      (cell.hours == null ? cell.shift_code || "" : String(cell.hours));
  };
  const save = async (employeeId: number, day: string, assignmentId?: number | null) => {
    if (!grid || !assignmentId || busy) return;
    const key = keyFor(assignmentId, employeeId, day);
    if (!(key in drafts)) return;
    const raw = drafts[key].trim();
    if (raw === currentValue(employeeId, day, assignmentId)) {
      setDrafts((old) => { const next = { ...old }; delete next[key]; return next; });
      return;
    }
    setBusy(true); setError("");
    try {
      const result = await putExtraCell({ month, assignment_id: assignmentId, work_date: day,
        expected_revision: grid.revision, ...parsedCell(raw, day) });
      await refresh();
      setNotice(result.approved_reset ? `${day}: метка дополнительного графика сброшена на 0.` : `${day}: сохранено.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const add = async () => {
    if (!grid || !selectedAssignment) return;
    setBusy(true); setError("");
    try {
      await addExtraRow(month, Number(selectedAssignment), grid.revision);
      await refresh(); setAddOpen(false); setSelectedAssignment(""); setSearch("");
      setNotice("Строка добавлена в дополнительный график.");
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const remove = async () => {
    if (!grid || !selectedRow) return;
    setBusy(true); setError("");
    try {
      await removeExtraRow(month, selectedRow, grid.revision);
      await refresh(); setRemoveOpen(false); setSelectedRow("");
      setNotice("Строка убрана из дополнительного графика.");
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const refreshPersonnel = async () => {
    if (!grid) return;
    setBusy(true); setError("");
    try {
      const result = await refreshExtraRows(month, grid.revision);
      await refresh();
      setNotice(`Сверено с кадровыми данными: обновлено строк ${result.changed_rows}.` +
        (result.stale.length ? ` Требуют проверки: ${result.stale.map((row) => row.employee_name).join(", ")}.` : ""));
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const setMode = async (day: string, mode: 0 | 1 | 2) => {
    if (!grid || busy) return;
    if (Object.keys(drafts).length) { setError("Сначала сохраните изменённые ячейки дополнительного графика."); return; }
    setBusy(true); setError("");
    try {
      if (mode === 2) setCopyPreview(await previewDayCopy("schedule_extra", month, day));
      else { await setDayMode("schedule_extra", month, day, mode, grid.revision); await refresh(); }
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const confirmCopy = async () => {
    if (!copyPreview) return;
    setBusy(true); setError("");
    try {
      const result = await applyDayCopy(copyPreview);
      setCopyPreview(null); await refresh();
      setNotice(`Дополнительный график: скопировано ${result.written_cells}, метка дня 2.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const showDraft = async () => {
    setBusy(true); setError("");
    try { setDraftPreview(await previewExtraDraft(month)); }
    catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const fillDraft = async () => {
    if (!draftPreview) return;
    setBusy(true); setError("");
    try {
      const result = await applyExtraDraft(draftPreview);
      setDraftPreview(null); await refresh();
      setNotice(`Дополнительный график: заполнено ячеек ${result.written_cells}.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const clearApprovals = async () => {
    if (!grid || Object.keys(drafts).length) return;
    const approved = grid.day_approvals?.filter((item) => item.approved).length ?? 0;
    setBusy(true); setError("");
    try {
      const result = await approveAllExtraDays(month, grid.revision, grid.days.length - approved, false);
      await refresh(); setNotice(`Дополнительный график: снято утверждений ${result.changed_days}.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const candidateGroups: Array<[string, ExtraCandidate[]]> = candidates ?
    [["Своё отделение", candidates.own], ["Другие отделения", candidates.other]] : [];
  const rows = (grid?.display_rows ?? []).filter((row) => row.row_key && !row.is_reference);

  return <section id="additional-schedule" className="space-y-3 border-t-4 border-indigo-500 pt-5" aria-label="Дополнительный график">
    {!grid && !error && <p>Загрузка дополнительного графика…</p>}
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {notice && <p role="status" className="text-green-700">{notice}</p>}
    {grid?.exists && <>
      <h2 className="text-xl font-semibold">Дополнительный график · {month}</h2>
      <div className="flex flex-wrap gap-2" aria-label="Действия дополнительного графика">
        <button type="button" className="rounded border px-3 py-2" disabled={busy}
          onClick={() => { void downloadExtraScheduleExcel(month, language).catch((reason) => setError(gridErrorMessage(reason))); }}>
          Выгрузить в Excel · Дополнительный график</button>
        <button type="button" className="rounded bg-indigo-700 px-3 py-2 text-white" disabled={busy}
          onClick={() => { setAddOpen(true); setCandidates(null); }}>+ <span className="sr-only">Добавить строку</span></button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy || !rows.length}
          onClick={() => setRemoveOpen(true)}>Убрать из графика</button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy}
          onClick={() => void refreshPersonnel()}>Обновить состав из кадровых данных</button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy}
          onClick={() => void showDraft()}>Заполнить черновик месяца · Дополнительный график</button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy || !grid.day_approvals?.some((day) => day.approved)}
          onClick={() => void clearApprovals()}>Снять утверждение · Дополнительный график</button>
      </div>
      <ScheduleGridTable grid={grid} drafts={drafts} setDrafts={setDrafts}
        currentValue={currentValue} save={save} busy={busy} language={language} onSetDayMode={setMode} />
      {draftPreview && <div className="space-y-2 rounded border border-indigo-400 p-3" aria-label="Черновик дополнительного графика">
        <h3 className="font-semibold">Заполнить черновик месяца · Дополнительный график: {draftPreview.changes.length} ячеек</h3>
        <ScheduleDraftSourcePreview preview={draftPreview} language={language} />
        <button type="button" className="rounded bg-indigo-700 px-3 py-2 text-white disabled:opacity-50"
          disabled={busy || !draftPreview.changes.length} onClick={() => void fillDraft()}>Применить к дополнительному графику</button>
        <button type="button" className="ml-2 rounded border px-3 py-2" onClick={() => setDraftPreview(null)}>Закрыть</button>
      </div>}
      {copyPreview && <DayCopyDialog preview={copyPreview} busy={busy} error={error}
        onClose={() => setCopyPreview(null)} onConfirm={() => void confirmCopy()} />}
      {addOpen && <div role="dialog" aria-modal="true" aria-label="Добавить строку в дополнительный график"
        className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
        <div className="max-h-[90vh] w-full max-w-2xl space-y-3 overflow-auto rounded-xl bg-white p-5 text-zinc-900 dark:bg-zinc-900 dark:text-white">
          <h3 className="text-xl font-semibold">Добавить строку · Дополнительный график</h3>
          <p>{grid.unit_name} · {month}. Выберите кадровое назначение.</p>
          <label className="block">Поиск ФИО в других отделениях
            <input type="search" value={search} onChange={(event) => { setSearch(event.target.value); setSelectedAssignment(""); }}
              className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
          <label className="block">Сотрудник и назначение
            <select value={selectedAssignment} onChange={(event) => setSelectedAssignment(event.target.value)}
              className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
              <option value="">Выберите сотрудника и назначение</option>
              {candidateGroups.map(([title, group]) => <optgroup key={title} label={title}>
                {group.map((item) => <option key={item.assignment_id} value={item.assignment_id}
                  disabled={item.already_added}>
                  {item.employee_name} · {item.unit_name} · {item.position_name} · {item.rate ?? ""}
                  {item.already_added ? " · уже добавлен" : ""}
                </option>)}
              </optgroup>)}
            </select></label>
          {search.trim().length > 0 && search.trim().length < 2 &&
            <p className="text-sm">Для поиска в других отделениях введите не менее двух символов.</p>}
          <div className="flex gap-2"><button type="button" onClick={() => void add()}
            disabled={busy || !selectedAssignment} className="rounded bg-indigo-700 px-4 py-2 text-white disabled:opacity-50">Добавить строку</button>
            <button type="button" className="rounded border px-4 py-2" onClick={() => setAddOpen(false)}>Отмена</button></div>
        </div>
      </div>}
      {removeOpen && <div role="dialog" aria-modal="true" aria-label="Убрать строку из дополнительного графика"
        className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
        <div className="w-full max-w-xl space-y-3 rounded-xl bg-white p-5 text-zinc-900 dark:bg-zinc-900 dark:text-white">
          <h3 className="text-xl font-semibold">Убрать из графика · Дополнительный график</h3>
          <select value={selectedRow} onChange={(event) => setSelectedRow(event.target.value)}
            className="w-full rounded border p-2 dark:bg-zinc-900">
            <option value="">Выберите строку</option>
            {rows.map((row) => <option key={row.row_key} value={row.row_key}>
              {row.employee_name} · {row.position_name}</option>)}
          </select>
          <p>Сохранённые ячейки останутся в истории сетки; строка не попадёт в перенос.</p>
          <div className="flex gap-2"><button type="button" onClick={() => void remove()}
            disabled={busy || !selectedRow} className="rounded bg-rose-700 px-4 py-2 text-white disabled:opacity-50">Убрать строку</button>
            <button type="button" className="rounded border px-4 py-2" onClick={() => setRemoveOpen(false)}>Отмена</button></div>
        </div>
      </div>}
    </>}
  </section>;
}
