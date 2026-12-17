"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { GridDisplayRow, MonthGrid } from "./cabinetGridApi.client";
import { getMonthGrid, gridErrorMessage } from "./cabinetGridApi.client";
import { displayAbsenceCode, normalizeAbsenceCode } from "./absenceCodes";
import { applyDayCopy, previewDayCopy, setDayMode, type DayCopyPreview } from "./dayModeApi.client";
import DayCopyDialog from "./DayCopyDialog";
import ScheduleGridTable from "./ScheduleGridTable";
import RowDetailsFields, { type ReplacementSearchItem } from "./RowDetailsFields";
import GridRowRemovalControl from "./GridRowRemovalControl";
import ScheduleDraftSourcePreview from "./ScheduleDraftSourcePreview";
import type { DraftPreview } from "./scheduleDraftApi.client";
import type { ScheduleLanguage } from "./scheduleLayout";
import {
  addExtraLines, addExtraTimesheetLines, addManualExtraLine, updateManualExtraLine, applyExtraDraft, approveAllExtraDays, downloadExtraScheduleExcel,
  getExtraSchedule, previewExtraDraft, putExtraCell, putExtraLineCell, refreshExtraRows,
  searchExtraCandidates, updateExtraLine,
  type ExtraCandidate, type ExtraCandidates, type ExtraLineDraft, type ExtraManualCandidate, type ExtraManualEmployee,
} from "./extraScheduleApi.client";
import { moveMainRow } from "./mainRowApi.client";

const decimalPattern = /^\d{1,2}(?:[.,]\d{1,2})?$/;
const shiftPattern = /^(\d{2}):(\d{2})-(\d{2}):(\d{2})$/;
const formatRate = (rate: number | null) => rate == null ? "" :
  (Number.isInteger(rate) ? rate.toFixed(1) : String(rate)).replace(".", ",");
const keyFor = (assignmentId: number | null | undefined, employeeId: number, day: string, rowKey?: string) =>
  `${rowKey?.startsWith("x:") ? rowKey : `a:${assignmentId ?? employeeId}`}:${day}`;

type ExtraLineField = "assignment_id" | "position_name" | "rate_display" | "replacement_employee_id" | "replacement_row_key";
type ExtraLineErrors = Record<number, Partial<Record<ExtraLineField, string>>>;
const lineForSave = (line: ExtraLineDraft): ExtraLineDraft => {
  const position = line.position_name.trim();
  const rate = line.rate_display.trim();
  return { ...line, position_name: position,
    rate_display: rate || (position.toLocaleLowerCase("ru") === "факт" ? "Факт" : rate) };
};
function validateLines(lines: ExtraLineDraft[], manualRate?: string): ExtraLineErrors {
  const errors: ExtraLineErrors = {};
  lines.forEach((line, index) => {
    const row: Partial<Record<ExtraLineField, string>> = {};
    if (!line.assignment_id && manualRate === undefined) row.assignment_id = "Выберите кадровое назначение.";
    if (!line.position_name.trim()) row.position_name = "Укажите должность или основание.";
    const rate = line.rate_display.trim().replace(/\s/g, "");
    if (!rate) row.rate_display = "Укажите ставку, процент или «Факт».";
    else if (rate.toLocaleLowerCase("ru") !== "факт" && rate !== manualRate?.replace(/\s/g, "")) {
      const match = rate.match(/^(\d{1,3}(?:[.,]\d{1,3})?)(%)?$/);
      const value = match ? Number(match[1].replace(",", ".")) / (match[2] ? 100 : 1) : NaN;
      if (!Number.isFinite(value) || value <= 0 || value > 2)
        row.rate_display = "Укажите ставку от 0 до 2, процент до 200% или «Факт».";
    }
    if (line.replacement_employee_id && line.replacement_row_key)
      row.replacement_row_key = "Выберите одного замещаемого сотрудника.";
    if (Object.keys(row).length) errors[index] = row;
  });
  return errors;
}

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

export default function AdditionalSchedulePanel({ month, language, onExistsChange, formOnly = false, onLinesAdded }: {
  month: string; language: ScheduleLanguage; onExistsChange?: (exists: boolean) => void;
  formOnly?: boolean; onLinesAdded?: () => Promise<void>;
}) {
  const [grid, setGrid] = useState<MonthGrid | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [addOpen, setAddOpen] = useState(false);
  const [editKey, setEditKey] = useState("");
  const [search, setSearch] = useState("");
  const [candidates, setCandidates] = useState<ExtraCandidates | null>(null);
  const [candidateLoading, setCandidateLoading] = useState(false);
  const [candidateError, setCandidateError] = useState("");
  const [selectedEmployee, setSelectedEmployee] = useState("");
  const [selectedManual, setSelectedManual] = useState<ExtraManualCandidate | null>(null);
  const [selectedManualEmployee, setSelectedManualEmployee] = useState<ExtraManualEmployee | null>(null);
  const [monthRoster, setMonthRoster] = useState<MonthGrid | null>(null);
  const [rosterError, setRosterError] = useState("");
  const [replacementQueries, setReplacementQueries] = useState<Record<number, string>>({});
  const [newLines, setNewLines] = useState<ExtraLineDraft[]>([]);
  const [requestId, setRequestId] = useState("");
  const [lineErrors, setLineErrors] = useState<ExtraLineErrors>({});
  const [formError, setFormError] = useState("");
  const dialogContentRef = useRef<HTMLDivElement>(null);
  const [draftPreview, setDraftPreview] = useState<DraftPreview | null>(null);
  const [copyPreview, setCopyPreview] = useState<DayCopyPreview | null>(null);

  const refresh = useCallback(async () => {
    const data = await getExtraSchedule(month);
    setGrid(data); setDrafts({});
  }, [month]);
  useEffect(() => {
    let active = true;
    getExtraSchedule(month).then((data) => { if (active) { setGrid(data); setDrafts({}); setError(""); onExistsChange?.(!!data.exists); } })
      .catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [month, onExistsChange]);
  useEffect(() => {
    if (!addOpen && !editKey) return;
    let active = true;
    setCandidateLoading(true);
    setCandidateError("");
    const timer = window.setTimeout(() => {
      searchExtraCandidates(month, search).then((data) => {
        if (active) { setCandidates(data); setCandidateLoading(false); }
      }).catch((reason) => {
        if (active) { setCandidates(null); setCandidateError(reason instanceof TypeError
          ? "Сервер временно недоступен. Повторите поиск." : gridErrorMessage(reason)); setCandidateLoading(false); }
      });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [addOpen, editKey, month, search]);
  useEffect(() => {
    if (!addOpen && !editKey) return;
    let active = true;
    getMonthGrid("timesheet", month).then((data) => { if (active) { setMonthRoster(data); setRosterError(""); } })
      .catch((reason) => { if (active) setRosterError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [addOpen, editKey, month]);

  const cells = new Map(grid?.cells.map((cell) => [keyFor(cell.assignment_id, cell.employee_id, cell.date, cell.row_key), cell]) ?? []);
  const currentValue = (employeeId: number, day: string, assignmentId?: number | null, rowKey?: string) => {
    const cell = cells.get(keyFor(assignmentId, employeeId, day, rowKey));
    if (!cell) return "";
    if (cell.shift_start_at && cell.shift_end_at)
      return `${cell.shift_start_at.slice(11, 16)}-${cell.shift_end_at.slice(11, 16)}`;
    if (cell.hours != null && cell.night_hours != null && cell.night_hours > 0)
      return `${cell.hours}/${cell.night_hours}`;
    return displayAbsenceCode(cell.absence_code, language) ||
      (cell.hours == null ? cell.shift_code || "" : String(cell.hours));
  };
  const save = async (employeeId: number, day: string, assignmentId?: number | null, rowKey?: string) => {
    if (!grid || (!assignmentId && !rowKey?.startsWith("x:")) || busy) return;
    const key = keyFor(assignmentId, employeeId, day, rowKey);
    if (!(key in drafts)) return;
    const raw = drafts[key].trim();
    if (raw === currentValue(employeeId, day, assignmentId, rowKey)) {
      setDrafts((old) => { const next = { ...old }; delete next[key]; return next; });
      return;
    }
    setBusy(true); setError("");
    try {
      const result = rowKey?.startsWith("x:")
        ? await putExtraLineCell({ month, row_key: rowKey, work_date: day,
            expected_revision: grid.revision, ...parsedCell(raw, day) })
        : await putExtraCell({ month, assignment_id: assignmentId!, work_date: day,
            expected_revision: grid.revision, ...parsedCell(raw, day) });
      await refresh();
      setNotice(result.approved_reset ? `${day}: метка дополнительного графика сброшена на 0.` : `${day}: сохранено.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const add = async () => {
    if (!grid) return;
    setFormError("");
    if ((!selectedEmployee && !selectedManual) || !newLines.length) {
      setFormError("Выберите сотрудницу и добавьте хотя бы одну строку. Запрос не отправлен.");
      dialogContentRef.current?.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    const lines = newLines.map(lineForSave);
    const validation = validateLines(lines, selectedManual?.rate_display);
    if (Object.keys(validation).length) {
      setLineErrors(validation);
      setFormError("Исправьте отмеченные поля. Запрос не отправлен, все строки сохранены в форме.");
      const index = Number(Object.keys(validation)[0]);
      const field = Object.keys(validation[index])[0];
      window.requestAnimationFrame(() => {
        const input = dialogContentRef.current?.querySelector<HTMLElement>(
          `fieldset[data-line-index="${index}"] [data-field="${field}"]`);
        input?.scrollIntoView({ behavior: "smooth", block: "center" });
        input?.focus({ preventScroll: true });
      });
      return;
    }
    setLineErrors({});
    setBusy(true);
    try {
      if (editKey && selectedManual) await updateManualExtraLine({
        month, row_key: editKey, position_name: lines[0].position_name,
        rate_display: lines[0].rate_display,
        replacement_employee_id: lines[0].replacement_employee_id,
        replacement_row_key: lines[0].replacement_row_key ?? null,
        expected_revision: grid.revision });
      else if (editKey) await updateExtraLine(month, editKey, lines[0], grid.revision);
      else {
        const id = requestId || window.crypto.randomUUID();
        if (!requestId) setRequestId(id);
        if (selectedManual) {
          if (!monthRoster) throw new Error("Основной табель ещё загружается. Повторите сохранение.");
          await addManualExtraLine({ month, source_row_key: selectedManual.source_row_key,
            source_revision: monthRoster.revision, position_name: lines[0].position_name,
            rate_display: lines[0].rate_display,
            replacement_employee_id: lines[0].replacement_employee_id,
            replacement_row_key: lines[0].replacement_row_key ?? null,
            expected_revision: grid.revision, request_id: id });
        } else if (formOnly) {
          const target = await getMonthGrid("timesheet_extra", month);
          await addExtraTimesheetLines(month, Number(selectedEmployee), lines, target.revision, id);
        } else await addExtraLines(month, Number(selectedEmployee), lines, grid.revision, id);
      }
      if (formOnly) await onLinesAdded?.();
      else await refresh();
      setAddOpen(false); setEditKey(""); setSelectedEmployee(""); setSelectedManual(null);
      setNewLines([]); setSearch("");
      setRequestId(""); setFormError(""); setLineErrors({});
      setNotice(editKey ? "Строка изменена." : `Сохранено строк: ${lines.length}.`);
    } catch (reason) {
      const detail = (reason as { details?: { detail?: unknown } })?.details?.detail;
      let index: number | null = null;
      let field: ExtraLineField | null = null;
      let message = "";
      if (detail && typeof detail === "object" && !Array.isArray(detail)) {
        const item = detail as { line_index?: unknown; field?: unknown; message?: unknown };
        if (typeof item.line_index === "number") index = item.line_index;
        if (typeof item.field === "string" &&
            ["assignment_id", "position_name", "rate_display", "replacement_employee_id", "replacement_row_key"].includes(item.field))
          field = item.field as ExtraLineField;
        if (typeof item.message === "string") message = item.message;
      }
      if (Array.isArray(detail) && detail.length) {
        const first = detail[0] as { loc?: Array<string | number>; msg?: string };
        const lineIndex = first.loc?.find((part) => typeof part === "number");
        const fieldName = first.loc?.at(-1);
        if (typeof lineIndex === "number") index = lineIndex;
        if (typeof fieldName === "string" &&
            ["assignment_id", "position_name", "rate_display", "replacement_employee_id", "replacement_row_key"].includes(fieldName))
          field = fieldName as ExtraLineField;
        message = first.msg ?? "Проверьте значение поля.";
      }
      if (index !== null && field && index < newLines.length) {
        setLineErrors({ [index]: { [field]: message || "Проверьте значение поля." } });
        setFormError("Сервер отклонил отмеченную строку. Введённые данные сохранены в форме.");
        window.requestAnimationFrame(() => {
          const input = dialogContentRef.current?.querySelector<HTMLElement>(
            `fieldset[data-line-index="${index}"] [data-field="${field}"]`);
          input?.scrollIntoView({ behavior: "smooth", block: "center" });
          input?.focus({ preventScroll: true });
        });
      } else {
        setFormError(gridErrorMessage(reason));
        dialogContentRef.current?.scrollTo({ top: 0, behavior: "smooth" });
      }
    }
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
  const rows = (grid?.display_rows ?? []).filter((row) => row.row_key && !row.is_reference);
  const moveRow = async (row: GridDisplayRow, scope: "employee" | "line", direction: -1 | 1) => {
    if (!grid || busy || !row.row_key || !row.employee_order_key) return;
    if (Object.keys(drafts).length) {
      setError("Сначала сохраните изменённые отметки графика.");
      return;
    }
    setBusy(true); setError("");
    try {
      const result = await moveMainRow({ month, kind: "schedule_extra", scope,
        employee_id: row.employee_id, row_key: row.row_key, direction,
        expected_revision: grid.revision });
      await refresh();
      if (result.changed) setNotice("Порядок строк сохранён.");
      else setError("Перемещение не выполнено: в этом направлении нет соседней строки или сотрудника.");
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const allCandidates = Array.from(new Map([...(candidates?.own ?? []),
    ...(candidates?.other ?? []), ...(candidates?.matches ?? [])]
    .map((item) => [item.assignment_id, item])).values());
  const ownEmployees = Array.from(new Map((candidates?.own ?? [])
    .map((item) => [item.employee_id, item])).values());
  const matchingEmployees = Array.from(new Map((candidates?.matches ?? [])
    .map((item) => [`${item.employee_id}:${item.org_unit_id}`, item])).values());
  const matchingManual = candidates?.manual_matches ?? [];
  const manualEmployees = candidates?.manual_employees ?? [];
  const matchingManualEmployees = manualEmployees.filter((item) => search.trim().length >= 2 &&
    item.employee_name.toLocaleLowerCase("ru").startsWith(search.trim().toLocaleLowerCase("ru")));
  const employeeAssignments = allCandidates.filter((item) => String(item.employee_id) === selectedEmployee);
  const selectedEmployeeName = allCandidates.find((item) => String(item.employee_id) === selectedEmployee);
  const replacementCandidates = Array.from(new Map([...(candidates?.own ?? []),
    ...(monthRoster?.display_rows ?? []).filter((item) => item.employee_id != null && item.assignment_id != null)
      .map((item) => ({ employee_id: item.employee_id!, employee_name: item.employee_name,
        position_name: item.position_name, unit_name: monthRoster?.unit_name ?? "" }))]
    .filter((item) => String(item.employee_id) !== selectedEmployee)
    .map((item) => [item.employee_id, item])).values());
  const referenceReplacements = (monthRoster?.display_rows ?? [])
    .filter((item) => item.row_key?.startsWith("s:") && item.assignment_id == null && item.is_reference
      && item.block !== "Дополнительный" && item.block !== "Дополнительный график")
    .map((item) => ({ row_key: item.row_key!, employee_name: item.employee_name,
      position_name: item.position_name, unit_name: monthRoster?.unit_name ?? "",
      source_row: item.source_row }));
  const replacementMatches = (index: number): ReplacementSearchItem[] => {
    const prefix = (replacementQueries[index] ?? "").trim().toLocaleLowerCase("ru");
    if (prefix.length < 2) return [];
    return Array.from(new Map([
      ...referenceReplacements.filter((item) => item.employee_name.toLocaleLowerCase("ru").startsWith(prefix)
        && item.row_key !== selectedManual?.source_row_key)
        .map((item) => ({ value: item.row_key, employee_name: item.employee_name,
          position_name: item.position_name, unit_name: item.unit_name, source_row: item.source_row })),
      ...replacementCandidates.filter((item) => item.employee_name.toLocaleLowerCase("ru").startsWith(prefix))
        .map((item) => ({ value: String(item.employee_id), employee_name: item.employee_name,
          position_name: item.position_name, unit_name: item.unit_name }))]
      .map((item) => [item.value, item])).values())
      .sort((a, b) => a.employee_name.localeCompare(b.employee_name, "ru") ||
        String(a.position_name ?? "").localeCompare(String(b.position_name ?? ""), "ru"));
  };
  const updateLine = (index: number, value: Partial<ExtraLineDraft>) => {
    setNewLines((old) => old.map((line, rowIndex) => rowIndex === index ? { ...line, ...value } : line));
    setFormError("");
    setLineErrors((old) => {
      const next = { ...old, [index]: { ...old[index] } };
      for (const field of Object.keys(value) as ExtraLineField[]) delete next[index][field];
      if (!Object.keys(next[index]).length) delete next[index];
      return next;
    });
  };
  const defaultLine = (assignment: ExtraCandidate): ExtraLineDraft => ({
    assignment_id: assignment.assignment_id, position_name: assignment.position_name,
    rate_display: formatRate(assignment.rate),
    replacement_employee_id: null, replacement_row_key: null,
  });
  const firstLine = (assignments: ExtraCandidate[]): ExtraLineDraft => assignments.length === 1
    ? defaultLine(assignments[0])
    : { assignment_id: 0, position_name: "", rate_display: "", replacement_employee_id: null };
  const chooseEmployee = (employeeId: string) => {
    setSelectedEmployee(employeeId); setSelectedManual(null); setSelectedManualEmployee(null); setLineErrors({}); setFormError("");
    const assignments = allCandidates.filter((item) => String(item.employee_id) === employeeId);
    setNewLines(assignments.length ? [firstLine(assignments)] : []);
  };
  const chooseManual = (candidate: ExtraManualCandidate) => {
    setSelectedManual(candidate); setSelectedEmployee(""); setLineErrors({}); setFormError("");
    setNewLines([{ assignment_id: 0, position_name: candidate.position_name,
      rate_display: candidate.rate_display, replacement_employee_id: null, replacement_row_key: null }]);
  };
  const chooseManualEmployee = (employee: ExtraManualEmployee) => {
    setSelectedManualEmployee(employee);
    chooseManual(employee.source_rows.find((row) => !row.already_added) ?? employee.source_rows[0]);
  };
  const assignmentLabel = (assignment: ExtraCandidate) => {
    const kind = assignment.is_primary || assignment.employment_type === "primary"
      ? "основное" : assignment.employment_type === "internal_combo"
        ? "совместительство" : assignment.employment_type || "назначение";
    const rate = assignment.rate == null ? "ставка не указана"
      : `${formatRate(assignment.rate)} ставки`;
    return `№ ${assignment.assignment_id} · ${kind} · ${rate} · ${assignment.position_name} · ${assignment.unit_name}`;
  };

  const addDialog = grid && (addOpen || editKey) && <div role="dialog" aria-modal="true"
    aria-label={formOnly ? "Добавить строки дополнительного табеля" : "Добавить или изменить строки дополнительного графика"}
        className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
        <div ref={dialogContentRef} className="max-h-[90vh] w-full max-w-3xl space-y-3 overflow-auto rounded-xl bg-white p-5 text-zinc-900 dark:bg-zinc-900 dark:text-white">
          <h3 className="text-xl font-semibold">{editKey ? "Изменить строку" : "Добавить строки"} · {formOnly ? "Дополнительный табель" : "Дополнительный график"}</h3>
          <p>{grid.unit_name} · {month}</p>
          {formError && <p role="alert" className="rounded border border-red-400 bg-red-50 p-2 text-red-800 dark:bg-red-950 dark:text-red-200">{formError}</p>}
          {!editKey && <div className="space-y-2"><label className="block">Поиск сотрудницы по всей организации
            <input type="search" value={search} onChange={(event) => {
              setSearch(event.target.value); setCandidates(null); setCandidateError("");
              setSelectedEmployee(""); setSelectedManual(null); setSelectedManualEmployee(null); setNewLines([]); setLineErrors({}); setFormError("");
            }} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
            {search.trim().length >= 2 && <div aria-label="Совпадения по всей организации"
              className="max-h-40 overflow-auto rounded border">
              {candidateLoading && <p className="px-2 py-1 text-sm">Поиск сотрудниц…</p>}
              {!candidateLoading && !candidateError && matchingEmployees.map((item) =>
                <button key={`${item.employee_id}:${item.org_unit_id}`} type="button"
                  className={`block w-full px-2 py-1 text-left hover:bg-indigo-100 dark:hover:bg-indigo-950 ${selectedEmployee === String(item.employee_id) ? "bg-indigo-50 dark:bg-indigo-950" : ""}`}
                  onClick={() => chooseEmployee(String(item.employee_id))}>
                  {item.employee_name} · {item.unit_name}
                </button>)}
              {!formOnly && !candidateLoading && !candidateError && matchingManualEmployees.map((item) =>
                <button key={`manual-employee:${item.employee_id}`} type="button"
                  className="block w-full px-2 py-1 text-left hover:bg-indigo-100 dark:hover:bg-indigo-950"
                  onClick={() => chooseManualEmployee(item)}>
                  {item.employee_name} · {item.unit_name} · Из основного табеля
                </button>)}
              {!formOnly && !candidateLoading && !candidateError && matchingManual.map((item) =>
                <button key={item.source_row_key} type="button" className="block w-full px-2 py-1 text-left hover:bg-indigo-100 dark:hover:bg-indigo-950"
                  onClick={() => chooseManual(item)}>
                  {item.employee_name} · Из основного табеля · строка {item.source_row} · {item.position_name} · {item.rate_display}
                </button>)}
              {!candidateLoading && !candidateError && candidates && !matchingEmployees.length && !matchingManualEmployees.length && !matchingManual.length &&
                <p className="px-2 py-1 text-sm">Совпадений по всей организации нет.</p>}
            </div>}
            {candidateError && <p role="alert" className="text-sm text-red-600">Не удалось найти сотрудниц: {candidateError}</p>}
          </div>}
          {!editKey && <label className="block">Сотрудница текущего отделения
            <select value={selectedManualEmployee ? `m:${selectedManualEmployee.employee_id}` :
              ownEmployees.some((item) => String(item.employee_id) === selectedEmployee) ? selectedEmployee : ""}
              onChange={(event) => { const value = event.target.value;
                if (value.startsWith("m:")) {
                  const employee = manualEmployees.find((item) => `m:${item.employee_id}` === value);
                  if (employee) chooseManualEmployee(employee);
                } else { setSelectedManualEmployee(null); chooseEmployee(value); }
              }}
              className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
              <option value="">Выберите сотрудницу текущего отделения</option>
              {ownEmployees.map((item) => <option key={item.employee_id} value={item.employee_id}>
                {item.employee_name}
              </option>)}
              {!formOnly && manualEmployees.map((item) => <option key={`m:${item.employee_id}`} value={`m:${item.employee_id}`}>
                {item.employee_name} · Из основного табеля
              </option>)}
            </select>
            {candidateLoading && <span className="mt-1 block text-sm">Загрузка списка текущего отделения…</span>}
          </label>}
          {!editKey && selectedEmployeeName &&
            <p className="rounded border border-indigo-300 p-2 text-sm">Выбрана: {selectedEmployeeName.employee_name} · {selectedEmployeeName.unit_name}</p>}
          {!editKey && selectedManual &&
            <p className="rounded border border-indigo-300 p-2 text-sm">Выбрана: {selectedManual.employee_name} · Из основного табеля · строка {selectedManual.source_row}</p>}
          {!editKey && selectedManualEmployee && selectedManualEmployee.source_rows.length > 1 &&
            <label className="block">Исходная строка основного табеля
              <select className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900"
                value={selectedManual?.source_row_key ?? ""}
                onChange={(event) => { const source = selectedManualEmployee.source_rows.find((row) => row.source_row_key === event.target.value);
                  if (source) chooseManual(source); }}>
                {selectedManualEmployee.source_rows.map((row) => <option key={row.source_row_key} value={row.source_row_key}>
                  Строка {row.source_row} · {row.position_name} · {row.rate_display}{row.already_added ? " · уже добавлена" : ""}
                </option>)}
              </select>
            </label>}
          {editKey && <p>Сотрудница: {rows.find((row) => row.row_key === editKey)?.employee_name}</p>}
          {editKey && !selectedEmployee && <p className="rounded border p-2 text-sm">
            {rows.find((row) => row.row_key === editKey)?.position_name} · {rows.find((row) => row.row_key === editKey)?.rate_raw}
          </p>}
          {(selectedEmployee || selectedManual) && newLines.map((line, index) => <fieldset key={index} data-line-index={index}
            className={`space-y-2 rounded border p-3 ${lineErrors[index] ? "border-red-500" : ""}`}>
            <legend className="px-1 font-semibold">Строка {index + 1}</legend>
            {selectedManual ? <p className="rounded border p-2 text-sm">Из основного табеля · строка {selectedManual.source_row} · {selectedManual.employee_name}</p> :
            <label className="block">Кадровое назначение
              <select data-field="assignment_id" aria-invalid={!!lineErrors[index]?.assignment_id}
                disabled={!!editKey && editKey.startsWith("a:")}
                value={line.assignment_id} onChange={(event) => {
                const assignment = employeeAssignments.find((item) => item.assignment_id === Number(event.target.value));
                if (assignment) updateLine(index, { assignment_id: assignment.assignment_id,
                  position_name: assignment.position_name,
                  rate_display: formatRate(assignment.rate) });
              }} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
                {!line.assignment_id && <option value={0}>Выберите назначение</option>}
                {editKey && !employeeAssignments.some((item) => item.assignment_id === line.assignment_id) &&
                  <option value={line.assignment_id}>{line.assignment_id} · {line.position_name}</option>}
                {employeeAssignments.map((item) => <option key={item.assignment_id} value={item.assignment_id}>
                  {assignmentLabel(item)}
                </option>)}
              </select>
              {lineErrors[index]?.assignment_id && <p role="alert" className="text-sm text-red-600">{lineErrors[index].assignment_id}</p>}</label>}
            {!selectedManual && employeeAssignments.length > 1 && <div className="rounded border border-indigo-200 p-2 text-sm">
              <p className="font-medium">Действующие назначения за {month}: выберите нужное</p>
              <ul className="list-disc pl-5">{employeeAssignments.map((item) =>
                <li key={item.assignment_id}>{assignmentLabel(item)}</li>)}</ul>
            </div>}
            <RowDetailsFields month={month} value={line}
              onChange={(change) => updateLine(index, change)}
              replacements={replacementCandidates} referenceReplacements={referenceReplacements}
              replacementSearch={{ query: replacementQueries[index] ?? "",
                onQuery: (query) => setReplacementQueries((old) => ({ ...old, [index]: query })),
                onSelect: () => {}, items: replacementMatches(index),
                loading: !monthRoster && !rosterError, error: rosterError }}
              errors={lineErrors[index]} />
            {!editKey && newLines.length > 1 && <button type="button" className="rounded border px-2 py-1"
              onClick={() => { setNewLines((old) => old.filter((_, rowIndex) => rowIndex !== index));
                setLineErrors({}); setFormError(""); }}>Убрать строку</button>}
          </fieldset>)}
          {selectedEmployee && !editKey && <button type="button" className="rounded border px-3 py-2" disabled={newLines.length >= 20}
            onClick={() => { if (employeeAssignments.length) setNewLines((old) => [...old, firstLine(employeeAssignments)]); }}>
            Ещё строка</button>}
          <div data-testid="grid-row-edit-actions" className="flex flex-nowrap items-start gap-2 overflow-x-auto">{(!editKey || !!selectedEmployee || !!selectedManual) && <button type="button" onClick={() => void add()}
            disabled={busy}
            className="shrink-0 rounded bg-indigo-700 px-4 py-2 text-white disabled:opacity-50">{editKey ? "Сохранить строку" : "Сохранить все строки"}</button>}
          {editKey && grid && <GridRowRemovalControl month={month} kind="schedule_extra"
            rowKey={editKey} revision={grid.revision}
            blockedReason={Object.keys(drafts).length ? "Сначала сохраните изменённые дневные отметки." : ""}
            onRemoved={async () => { await refresh(); setEditKey(""); setSelectedEmployee(""); setSelectedManual(null);
              setNotice("Строка убрана из дополнительного графика."); }} />}
            <button type="button" className="shrink-0 rounded border px-4 py-2" onClick={() => { setAddOpen(false); setEditKey(""); setSelectedManual(null); }}>Отмена</button></div>
        </div>
      </div>;
  if (formOnly) return <div>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {notice && <p role="status" className="text-green-700">{notice}</p>}
    <button type="button" className="rounded bg-indigo-700 px-3 py-2 text-white" disabled={busy || !grid}
      onClick={() => { setAddOpen(true); setEditKey(""); setSelectedEmployee(""); setSelectedManual(null);
        setNewLines([]); setSearch(""); setReplacementQueries({}); setCandidates(null);
        setRequestId(window.crypto.randomUUID()); setLineErrors({}); setFormError(""); }}>
      {"\u0414\u043e\u0431\u0430\u0432\u0438\u0442\u044c \u0441\u0442\u0440\u043e\u043a\u0438"}</button>
    {addDialog}
  </div>;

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
          onClick={() => { setAddOpen(true); setEditKey(""); setSelectedEmployee(""); setSelectedManual(null);
            setNewLines([]); setSearch(""); setReplacementQueries({}); setCandidates(null); setRequestId(window.crypto.randomUUID());
            setLineErrors({}); setFormError(""); }}>+ <span className="sr-only">Добавить строку</span></button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy}
          onClick={() => void refreshPersonnel()}>Обновить состав из кадровых данных</button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy}
          onClick={() => void showDraft()}>Заполнить черновик месяца · Дополнительный график</button>
        <button type="button" className="rounded border px-3 py-2" disabled={busy || !grid.day_approvals?.some((day) => day.approved)}
          onClick={() => void clearApprovals()}>Снять утверждение · Дополнительный график</button>
      </div>
      <ScheduleGridTable grid={grid} drafts={drafts} setDrafts={setDrafts}
        currentValue={currentValue} save={save} busy={busy} language={language} onSetDayMode={setMode}
        rowActions={(row) => {
          if (!row.row_key) return null;
          const manualEdit = !!row.source_row_key;
          const editable = !row.is_reference && row.employee_id != null && row.assignment_id != null;
          return <div className="mt-1 flex flex-wrap gap-1" aria-label={`Действия со строкой ${row.employee_name} ${row.position_name}`}>
            <button type="button" className="rounded border px-1.5 py-0.5 text-xs" disabled={busy}
              onClick={() => {
                setAddOpen(false); setEditKey(row.row_key!);
                setSelectedEmployee(editable ? String(row.employee_id) : "");
                setSelectedManual(manualEdit ? { source_row_key: row.source_row_key!,
                  source_row: row.source_row ?? null, employee_name: row.employee_name,
                  position_name: row.position_name ?? "", rate_display: row.rate_raw ?? "",
                  unit_name: grid.unit_name } : null);
                setReplacementQueries({});
                setLineErrors({}); setFormError(""); setSearch(row.employee_name); setCandidates(null);
                setNewLines(editable || manualEdit ? [{ assignment_id: row.assignment_id ?? 0, position_name: row.position_name ?? "",
                  rate_display: row.rate_raw ?? "1,0",
                  replacement_employee_id: row.replacement_employee_id ?? null,
                  replacement_row_key: row.replacement_row_key ?? null }] : []);
              }}>Изменить строку</button>
            {row.show_employee_move && <>
              <button type="button" className="rounded border px-1.5 py-0.5 text-xs"
                aria-label={`${row.employee_name}: блок выше`}
                disabled={busy || !!Object.keys(drafts).length || !row.can_move_employee_up}
                onClick={() => void moveRow(row, "employee", -1)}>Выше</button>
              <button type="button" className="rounded border px-1.5 py-0.5 text-xs"
                aria-label={`${row.employee_name}: блок ниже`}
                disabled={busy || !!Object.keys(drafts).length || !row.can_move_employee_down}
                onClick={() => void moveRow(row, "employee", 1)}>Ниже</button>
            </>}
            {(row.can_move_line_up || row.can_move_line_down) && <>
              <button type="button" className="rounded border px-1.5 py-0.5 text-xs"
                aria-label={`${row.employee_name}, ${row.position_name}: строку выше`}
                disabled={busy || !!Object.keys(drafts).length || !row.can_move_line_up}
                onClick={() => void moveRow(row, "line", -1)}>Строку выше</button>
              <button type="button" className="rounded border px-1.5 py-0.5 text-xs"
                aria-label={`${row.employee_name}, ${row.position_name}: строку ниже`}
                disabled={busy || !!Object.keys(drafts).length || !row.can_move_line_down}
                onClick={() => void moveRow(row, "line", 1)}>Строку ниже</button>
            </>}
          </div>;
        }} />
      {draftPreview && <div className="space-y-2 rounded border border-indigo-400 p-3" aria-label="Черновик дополнительного графика">
        <h3 className="font-semibold">Заполнить черновик месяца · Дополнительный график: {draftPreview.changes.length} ячеек</h3>
        <ScheduleDraftSourcePreview preview={draftPreview} language={language} />
        <button type="button" className="rounded bg-indigo-700 px-3 py-2 text-white disabled:opacity-50"
          disabled={busy || !draftPreview.changes.length} onClick={() => void fillDraft()}>Применить к дополнительному графику</button>
        <button type="button" className="ml-2 rounded border px-3 py-2" onClick={() => setDraftPreview(null)}>Закрыть</button>
      </div>}
      {copyPreview && <DayCopyDialog preview={copyPreview} busy={busy} error={error}
        onClose={() => setCopyPreview(null)} onConfirm={() => void confirmCopy()} />}
      {addDialog}
    </>}
  </section>;
}
