"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { downloadTimesheetExcel, getMonthGrid, getTimesheetApproval, gridErrorMessage, previewTimesheetSubmission,
  putMonthGridCell, sendTimesheet, type GridKind, type MonthGrid, type GridDisplayRow,
  type TimesheetApprovalState, type TimesheetSendPreview } from "./cabinetGridApi.client";
import PersonnelSummaryDialog from "./PersonnelSummaryDialog";
import ScheduleTransferDialog from "./ScheduleTransferDialog";
import ScheduleTransferPreviewButton from "./ScheduleTransferPreviewButton";
import { getTestSurg1ReferenceAvailability } from "../_lib/testSurg1ReferenceApi.client";
import { displayAbsenceCode, normalizeAbsenceCode, type CodeLanguage } from "./absenceCodes";
import ScheduleGridTable from "./ScheduleGridTable";
import ScheduleRosterControls from "./ScheduleRosterControls";
import { readDocumentMonth, writeDocumentMonth } from "./documentMonth";
import CalendarDayHeader, { CalendarDayLegend } from "./CalendarDayHeader";
import ScheduleDraftSourcePreview from "./ScheduleDraftSourcePreview";
import { getScheduleGridView, downloadScheduleGridExcel } from "./scheduleGridViewApi.client";
import ScheduleLanguageSwitch from "./ScheduleLanguageSwitch";
import { SCHEDULE_TEXT, type ScheduleLanguage } from "./scheduleLayout";
import { applyScheduleDraft, approveAllScheduleDays, previewScheduleDraft, putScheduleAssignmentCell, setScheduleDayApproval,
  type DraftPreview } from "./scheduleDraftApi.client";

const thisMonth = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
};
const cellKey = (employeeId: number, day: string) => `${employeeId}:${day}`;
const TIMESHEET_TOTAL_KEYS = ["days", "hours", "night", "holiday_weekend", "admin_leave", "leave", "sick", "trip"];
const TIMESHEET_TOTAL_LABELS: Record<CodeLanguage, string[]> = {
  ru: ["Отработано дней", "Всего часов", "Ночные часы", "Часы в праздничные и выходные дни", "Административные дни", "Трудовой отпуск", "Больничный", "Командировка"],
  kk: ["Барлық күні", "Барлық сағаттар", "Түнгі сағаттар", "Мереке және демалыс сағаттары", "Әкімшілік рұқсаты", "Кезекті еңбек демалысы", "Еңбекке жарамсыздық парағы", "Іссапар"],
};
const shiftPattern = /^([01]\d|2[0-3]):([0-5]\d)\s*[-–]\s*([01]\d|2[0-3]):([0-5]\d)$/;
const decimalPattern = /^\d+(?:[.,]\d+)?$/;
const nextDate = (value: string) => {
  const day = new Date(`${value}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + 1);
  return day.toISOString().slice(0, 10);
};
const reviewStatusText = (review: { status: string; opened_at: string | null }, versionStatus: string) => {
  if (review.status === "approved") return "подтвердил";
  if (review.status === "returned") return "вернул";
  if (review.status === "pending") return "ожидает решения";
  if (review.status === "closed" && versionStatus === "returned")
    return review.opened_at ? "Проверка отменена после возврата" : "Этап не начался из-за возврата";
  return "ожидает этапа";
};
const versionStatusText = (status: string) => status === "returned" ? "Возвращён на доработку" :
  status === "agreed" ? "Согласован" : status === "head_review" ? "У руководителя" :
  status === "parallel_review" ? "Проверка кадровика и экономиста" : "Черновик";

export default function MonthGridPageClient({ kind }: { kind: GridKind }) {
  const [month, setMonth] = useState(thisMonth);
  const [monthReady, setMonthReady] = useState(false);
  const [grid, setGrid] = useState<MonthGrid | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [transferOpen, setTransferOpen] = useState(false);
  const [transferMode, setTransferMode] = useState<"preview" | "transfer">("preview");
  const [draftPreview, setDraftPreview] = useState<DraftPreview | null>(null);
  const [referenceAvailable, setReferenceAvailable] = useState(false);
  const [codeLanguage, setCodeLanguage] = useState<CodeLanguage>("ru");
  const [scheduleLanguage, setScheduleLanguage] = useState<ScheduleLanguage>("ru");
  const [approval, setApproval] = useState<TimesheetApprovalState | null>(null);
  const [sendPreview, setSendPreview] = useState<TimesheetSendPreview | null>(null);
  const [sendOpen, setSendOpen] = useState(false);
  const approvalLocked = approval?.status === "head_review" || approval?.status === "parallel_review" || approval?.status === "agreed";

  useEffect(() => {
    const selected = readDocumentMonth();
    if (selected) setMonth(selected);
    setMonthReady(true);
  }, [kind]);
  useEffect(() => {
    if (monthReady) writeDocumentMonth(month);
  }, [month, monthReady]);

  useEffect(() => {
    if (kind === "timesheet") getTestSurg1ReferenceAvailability().then(setReferenceAvailable).catch(() => setReferenceAvailable(false));
  }, [kind]);

  const refresh = useCallback(async () => {
    const data = kind === "schedule" ? await getScheduleGridView(month) : await getMonthGrid(kind, month);
    setGrid(data); setDrafts({});
    if (kind === "timesheet") setApproval(await getTimesheetApproval(month));
  }, [kind, month]);
  useEffect(() => {
    let alive = true;
    (kind === "schedule" ? getScheduleGridView(month) : getMonthGrid(kind, month)).then(async (data) => {
      const state = kind === "timesheet" ? await getTimesheetApproval(month) : null;
      if (alive) { setGrid(data); setApproval(state); setDrafts({}); setError(""); }
    })
      .catch((reason) => { if (alive) { setGrid(null); setError(gridErrorMessage(reason)); } });
    return () => { alive = false; };
  }, [kind, month]);

  const cells = new Map(grid?.cells.map((cell) => [kind === "schedule"
    ? `a:${cell.assignment_id ?? cell.employee_id}:${cell.date}` : cellKey(cell.employee_id, cell.date), cell]) || []);
  for (const cell of grid?.assignment_cells ?? [])
    cells.set(`a:${cell.assignment_id}:${cell.date}`, cell);
  const displayRows: GridDisplayRow[] = grid?.display_rows ?? grid?.employees ?? [];
  const secondaryAssignmentIds = new Set(displayRows.filter((row) => row.is_secondary_timesheet)
    .map((row) => row.assignment_id));
  const scheduleApprovedCount = grid?.day_approvals?.filter((day) => day.approved).length ?? 0;
  const scheduleDayCount = grid?.days.length ?? 0;
  const scheduleAllApproved = scheduleDayCount > 0 && scheduleApprovedCount === scheduleDayCount;
  const suppressedAbsences = new Set(grid?.suppressed_absence_keys ?? []);
  const currentValue = (employeeId: number, day: string, assignmentId?: number | null) => {
    const assignmentKey = `a:${assignmentId ?? employeeId}:${day}`;
    const key = kind === "schedule" || secondaryAssignmentIds.has(assignmentId)
      ? assignmentKey : cellKey(employeeId, day);
    if (suppressedAbsences.has(key)) return "";
    const cell = cells.get(key);
    if (!cell) return "";
    if (kind === "schedule" && cell.shift_start_at && cell.shift_end_at)
      return `${cell.shift_start_at.slice(11, 16)}-${cell.shift_end_at.slice(11, 16)}`;
    if (cell.hours != null && cell.night_hours != null && cell.night_hours > 0)
      return `${cell.hours}/${cell.night_hours}`;
    return displayAbsenceCode(cell.absence_code, kind === "schedule" ? scheduleLanguage : codeLanguage) ||
      (cell.hours == null ? cell.shift_code || "" : String(cell.hours));
  };
  const save = async (employeeId: number, day: string, assignmentId?: number | null) => {
    if (!grid || busy || approvalLocked) return;
    const key = kind === "schedule" ? `a:${assignmentId ?? employeeId}:${day}` : cellKey(employeeId, day);
    if (!(key in drafts)) return;
    const raw = drafts[key].trim();
    if (raw === currentValue(employeeId, day, assignmentId)) { setDrafts((previous) => { const next = { ...previous }; delete next[key]; return next; }); return; }
    let hours: number | null = null;
    let nightHours: number | null = null;
    let absenceCode: string | null = null;
    let shiftCode: string | null = null;
    let shiftStartAt: string | null = null;
    let shiftEndAt: string | null = null;
    if (raw) {
      const shift = kind === "schedule" ? raw.match(shiftPattern) : null;
      if (shift) {
        const startTime = `${shift[1]}:${shift[2]}`;
        const endTime = `${shift[3]}:${shift[4]}`;
        shiftStartAt = `${day}T${startTime}:00`;
        shiftEndAt = `${endTime <= startTime ? nextDate(day) : day}T${endTime}:00`;
      } else if (raw.includes("/") && raw.split("/").length === 2
          && raw.split("/").every((part) => decimalPattern.test(part.trim()))) {
        const [total, night] = raw.split("/").map((part) => Number(part.trim().replace(",", ".")));
        hours = total; nightHours = night;
      } else if (decimalPattern.test(raw)) hours = Number(raw.replace(",", "."));
      else if (normalizeAbsenceCode(raw)) absenceCode = normalizeAbsenceCode(raw);
      else shiftCode = raw.toUpperCase();
    }
    setBusy(true); setError(""); setNotice("");
    try {
      const result = kind === "schedule" && assignmentId ? await putScheduleAssignmentCell({
        month, assignment_id: assignmentId, work_date: day, expected_revision: grid.revision,
        shift_code: shiftCode, hours, night_hours: nightHours, absence_code: absenceCode,
        shift_start_at: shiftStartAt, shift_end_at: shiftEndAt,
      }) : await putMonthGridCell(kind, {
        month, employee_id: employeeId, work_date: day, expected_revision: grid.revision,
        shift_code: shiftCode, hours, night_hours: nightHours, absence_code: absenceCode,
        shift_start_at: shiftStartAt, shift_end_at: shiftEndAt,
      });
      await refresh();
      setNotice(kind === "schedule" && "approved_reset" in result && result.approved_reset ?
        `${day.split("-").reverse().join(".")}: утверждение дня сброшено на 0.` :
        `${kind === "schedule" ? SCHEDULE_TEXT[scheduleLanguage].saved : "Сохранено"}: ${day.split("-").reverse().join(".")}.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };

  const showDraftPreview = async () => {
    setBusy(true); setError("");
    try { setDraftPreview(await previewScheduleDraft(month)); }
    catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const applyDraft = async () => {
    if (!draftPreview) return;
    setBusy(true); setError("");
    try {
      const result = await applyScheduleDraft(draftPreview);
      setDraftPreview(null); await refresh();
      setNotice(scheduleLanguage === "ru" ? `Записано клеток черновика: ${result.written_cells}.` :
        `Жоба ұяшықтары жазылды: ${result.written_cells}.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const toggleScheduleDay = async (day: string, approved: boolean) => {
    if (!grid) return;
    setBusy(true); setError("");
    try {
      await setScheduleDayApproval(month, day, approved, grid.revision);
      await refresh();
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };

  const setAllDayApprovals = async (approved: boolean) => {
    if (!grid || kind !== "schedule" || busy || Object.keys(drafts).length > 0) return;
    const pending = scheduleDayCount - scheduleApprovedCount;
    const changing = approved ? pending : scheduleApprovedCount;
    if (!changing) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await approveAllScheduleDays(month, grid.revision, pending, undefined, approved);
      await refresh();
      setNotice(scheduleLanguage === "ru"
        ? `${approved ? "Утверждено дат" : "Снято утверждение для дат"}: ${result.changed_days}. Перенос в табель не выполнен.`
        : `${approved ? "Бекітілген" : "Бекітуі алынған"} күндер: ${result.changed_days}. Табельге көшірілген жоқ.`);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };

  const openSend = async () => {
    setBusy(true); setError("");
    try { setSendPreview(await previewTimesheetSubmission(month)); setSendOpen(true); }
    catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const confirmSend = async () => {
    if (!sendPreview) return;
    setBusy(true); setError("");
    try {
      await sendTimesheet(month, sendPreview.grid_revision);
      setSendOpen(false); setSendPreview(null);
      await refresh();
      setNotice("Табель отправлен руководителю отделения.");
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const exportExcel = async () => {
    setBusy(true); setError("");
    try { setNotice(`Скачан файл ${await downloadTimesheetExcel(month, codeLanguage)}.`); }
    catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };

  return <PositionCabinetSectionShell title={kind === "schedule" ? SCHEDULE_TEXT[scheduleLanguage].title : "Табель"}>
    <div className="space-y-4">
      {kind === "timesheet" && <fieldset className="flex flex-wrap gap-3 text-sm" aria-label="Язык кодов табеля">
        <legend className="font-medium">Коды причин</legend>
        <label><input type="radio" name="timesheet-code-language" checked={codeLanguage === "ru"} onChange={() => setCodeLanguage("ru")} /> Русские коды</label>
        <label><input type="radio" name="timesheet-code-language" checked={codeLanguage === "kk"} onChange={() => setCodeLanguage("kk")} /> Казахские коды</label>
      </fieldset>}
      <div className="flex flex-wrap items-end gap-4">
        <label className="block text-sm font-medium">{kind === "schedule" ? SCHEDULE_TEXT[scheduleLanguage].month : "Месяц"}
          <input type="month" aria-label={kind === "schedule" ? SCHEDULE_TEXT[scheduleLanguage].month : "Месяц табеля"} value={month}
            onChange={(event) => { setMonth(event.target.value); setGrid(null); setNotice(""); }}
            className="mt-1 block rounded border border-zinc-300 bg-white px-3 py-2 dark:bg-zinc-900" />
        </label>
        {grid && <p className="pb-2 text-sm">{kind === "schedule" ? SCHEDULE_TEXT[scheduleLanguage].unit : "Отделение"}: <strong>{grid.unit_name}</strong></p>}
        {kind === "schedule" && grid && <ScheduleLanguageSwitch language={scheduleLanguage} onChange={setScheduleLanguage} />}
      </div>
      {kind === "schedule" && grid && <div className="flex flex-wrap items-start gap-1 text-xs xl:flex-nowrap" data-testid="schedule-actions">
        <button type="button" disabled={busy}
          onClick={() => { void downloadScheduleGridExcel(month, scheduleLanguage).catch((reason) => setError(gridErrorMessage(reason))); }}
          className="min-w-0 max-w-full rounded bg-teal-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white disabled:opacity-50">{SCHEDULE_TEXT[scheduleLanguage].download}</button>
        <button type="button" disabled={busy} onClick={() => void showDraftPreview()}
          className="min-w-0 max-w-full rounded bg-blue-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white disabled:opacity-50">{SCHEDULE_TEXT[scheduleLanguage].draft}</button>
        <button type="button" onClick={() => void setAllDayApprovals(!scheduleAllApproved)}
          disabled={busy || Object.keys(drafts).length > 0}
          className={`min-w-0 max-w-full rounded px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white disabled:opacity-50 ${scheduleAllApproved ? "bg-zinc-700" : "bg-green-700"}`}>
          {scheduleLanguage === "ru" ? (scheduleAllApproved ? "Снять утверждение" : "Утвердить") :
            (scheduleAllApproved ? "Бекітуді алып тастау" : "Бекіту")}</button>
        <span className="shrink-0 text-sm" aria-live="polite" data-testid="schedule-approval-count">
          {scheduleLanguage === "ru" ? `Утверждено: ${scheduleApprovedCount} из ${scheduleDayCount}` :
            `Бекітілді: ${scheduleApprovedCount} / ${scheduleDayCount}`}</span>
        <ScheduleTransferPreviewButton busy={busy} language={scheduleLanguage}
          onClick={() => { setTransferMode("preview"); setTransferOpen(true); }} />
        <button type="button" disabled={busy} onClick={() => { setTransferMode("transfer"); setTransferOpen(true); }}
          className="min-w-0 max-w-full rounded bg-indigo-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white disabled:opacity-50">
          {scheduleLanguage === "ru" ? "Перенести в табель" : "Табельге көшіру"}</button>
        {grid.roster_edit_available && <ScheduleRosterControls grid={grid} onChanged={refresh} />}
      </div>}
      {kind === "schedule" && draftPreview && <section className="space-y-2 rounded border border-blue-400 p-3" aria-label="Предпросмотр заполнения черновика">
        <h2 className="font-semibold">{SCHEDULE_TEXT[scheduleLanguage].draftPreview}: {draftPreview.changes.length} {scheduleLanguage === "ru" ? "клеток" : "ұяшық"}</h2>
        <p className="text-sm">{SCHEDULE_TEXT[scheduleLanguage].draftSource} {scheduleLanguage === "ru" ? "Рабочих дней" : "Жұмыс күндері"}: {draftPreview.working_days.length}.</p>
        <ScheduleDraftSourcePreview preview={draftPreview} language={scheduleLanguage} />
        {draftPreview.changes.some((change) => change.absence_code) && <div className="max-h-40 overflow-auto rounded border p-2 text-sm" aria-label="Коды подтверждённых периодов">
          {draftPreview.changes.filter((change) => change.absence_code).map((change) =>
            <div key={change.key}>{change.employee_name} · {change.date}: {change.absence_code} · {change.source_date}–{change.period_end}</div>)}</div>}
        {draftPreview.skipped.length > 0 && <p className="text-sm">{SCHEDULE_TEXT[scheduleLanguage].manual}: {draftPreview.skipped.length}</p>}
        <button type="button" onClick={() => void applyDraft()} disabled={busy || draftPreview.changes.length === 0}
          className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50">{SCHEDULE_TEXT[scheduleLanguage].applyDraft}</button>
        <button type="button" onClick={() => setDraftPreview(null)} className="ml-2 rounded border px-3 py-2">{SCHEDULE_TEXT[scheduleLanguage].close}</button>
      </section>}
      {kind === "timesheet" && grid && <div className="flex flex-wrap gap-2" aria-label="Действия с табелем">
        <button type="button" onClick={() => setSummaryOpen(true)} disabled={approvalLocked}
          className="rounded border px-4 py-2 disabled:opacity-50">Получить кадровую сводку</button>
        <button type="button" onClick={() => setTransferOpen(true)} disabled={approvalLocked}
          className="rounded border px-4 py-2 disabled:opacity-50">Перенести смены из графика</button>
        {referenceAvailable ? <Link href="/profile/documents/timesheet/reconciliation"
          className="rounded border px-4 py-2">Сверка — «Хирургия 1», ноябрь 2026</Link>
          : <button type="button" disabled title="Для выбранного месяца нет эталона Excel"
              className="rounded border px-4 py-2 opacity-50">Сверка</button>}
        <button type="button" onClick={() => void openSend()} disabled={busy || approvalLocked}
          className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">
          {approval?.status === "returned" ? `Отправить версию №${(approval.versions[0]?.version_number || 0) + 1}` : "Согласовать"}
        </button>
        <button type="button" onClick={() => void exportExcel()} disabled={busy}
          className="rounded border px-4 py-2 disabled:opacity-50">Выгрузить в Excel</button>
      </div>}
      {kind === "timesheet" && approval && <div className="space-y-2 text-sm">
        <p role="status">Статус: <strong>{approval.status === "draft" ? "Черновик" :
          approval.status === "head_review" ? "У руководителя" :
          approval.status === "parallel_review" ? "Проверка кадровика и экономиста" :
          approval.status === "returned" ? "Возвращён на доработку" : "Согласован"}</strong>
          {approval.versions[0] && ` · Версия №${approval.versions[0].version_number}`}</p>
        {approval.versions[0]?.reviews.map((review) => <p key={review.task_id}>
          {review.reviewer_role === "head" ? "Руководитель" : review.reviewer_role === "hr" ? "Кадровик" : "Экономист"}:
          {` ${review.reviewer_name} — ${reviewStatusText(review, approval.status)}`}
          {review.decided_at && ` · ${new Date(review.decided_at).toLocaleString("ru-RU")}`}
          {review.reason && ` · Причина: ${review.reason}`}
        </p>)}
        {approval.versions.length > 1 && <details><summary>История предыдущих версий</summary>
          {approval.versions.slice(1).map((version) => <div key={version.version_id} className="p-2">
            Версия №{version.version_number} · {versionStatusText(version.status)} · {version.sender_name} · {new Date(version.sent_at).toLocaleString("ru-RU")}
            {version.reviews.map((review) => <p key={review.task_id} className="pl-4">{review.reviewer_name}: {reviewStatusText(review, version.status)}{review.reason && ` — ${review.reason}`}</p>)}
          </div>)}</details>}
      </div>}
      {grid && <p className="text-sm" role="status">
        {grid.calendar_year != null
          ? kind === "schedule" ? `${SCHEDULE_TEXT[scheduleLanguage].calendarUsed} ${grid.calendar_year}.` : `Используется производственный календарь за ${grid.calendar_year} год.`
          : grid.available_calendar_year != null
            ? kind === "schedule" ? `${SCHEDULE_TEXT[scheduleLanguage].calendarAvailable} ${grid.available_calendar_year}.` : `Производственный календарь за ${grid.available_calendar_year} год будет привязан при первом сохранении.`
            : kind === "schedule" && scheduleLanguage === "kk" ? "Өндірістік күнтізбе қолжетімсіз." : grid.calendar_message}
      </p>}
      {kind === "timesheet" && <p className="text-sm text-zinc-600 dark:text-zinc-300">
        Введите фактические часы/ночные (например, 8/2), часы или код отсутствия. Ночные часы входят в общие.</p>}
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {kind === "timesheet" && referenceAvailable && !grid &&
        <p className="text-sm">Для сверки ноябрьского эталона откройте «Сверка „Хирургии 1“ — ноябрь 2026».</p>}
      {notice && <p role="status" className="text-green-700">{notice}</p>}
      {!grid && !error && <p>{kind === "schedule" ? SCHEDULE_TEXT[scheduleLanguage].loading : "Загрузка сетки…"}</p>}
      {grid && (kind === "schedule" ? <ScheduleGridTable grid={grid} drafts={drafts} setDrafts={setDrafts}
        currentValue={currentValue} save={save} busy={busy} language={scheduleLanguage} onToggleDay={toggleScheduleDay} /> : <div className="space-y-2"><CalendarDayLegend language={codeLanguage} /><div className="max-w-full overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
        <table className="border-collapse text-sm"><thead><tr className="bg-zinc-100 dark:bg-zinc-800">
          <th scope="col" className="min-w-12 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">№</th>
          <th scope="col" className="sticky left-0 z-20 min-w-48 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">{codeLanguage === "ru" ? "Сотрудник" : "Қызметкер"}</th>
          <th scope="col" className="min-w-44 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">{codeLanguage === "ru" ? "Должность" : "Лауазым"}</th>
          <th scope="col" className="min-w-32 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">{codeLanguage === "ru" ? "Табельный номер" : "Табельдік нөмір"}</th>
          <th scope="col" className="min-w-20 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">{codeLanguage === "ru" ? "Ставка" : "Мөлшерлеме"}</th>
          {grid.days.map((day) => <CalendarDayHeader key={day} day={day} holidays={grid.included_holidays}
            workingWeekends={grid.working_weekend_dates} language={codeLanguage} />)}
          {TIMESHEET_TOTAL_LABELS[codeLanguage].map((title) =>
            <th key={title} scope="col" className="min-w-36 max-w-48 whitespace-normal border-r bg-blue-50 px-2 py-2 text-center leading-tight dark:bg-blue-950">{title}</th>)}
          <th scope="col" className="min-w-28 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">Статус</th>
        </tr></thead><tbody>{displayRows.map((employee, index) => <Fragment key={employee.source_row ?? employee.employee_id}>
          {index > 0 && displayRows[index - 1].block !== employee.block &&
            <tr data-block="Дополнительный" aria-hidden="true"><td
              colSpan={grid.days.length + 14} className="h-3 border-0 bg-transparent p-0" /></tr>}
          {(index === 0 || displayRows[index - 1].position_group !== employee.position_group || displayRows[index - 1].block !== employee.block) &&
            <tr data-group={employee.position_group} className="bg-blue-950 text-white">
              <th scope="rowgroup" colSpan={grid.days.length + 14} className="border-t px-3 py-2 text-left font-semibold">
                {employee.position_group ?? "Должность не определена"}</th>
            </tr>}
          <tr data-employee-id={employee.employee_id ?? undefined} data-assignment-id={employee.assignment_id ?? undefined}
            data-source-row={employee.source_row ?? undefined} data-reference={employee.is_reference ? "true" : undefined}
            className="border-t">
          <td className="border-r p-2">{employee.display_number ?? ""}</td>
          <th scope="row" title={employee.employee_name} className="sticky left-0 z-10 border-r bg-white p-2 text-left font-medium dark:bg-zinc-900">
            {employee.short_name ?? employee.employee_name}
          </th>
          <td className="min-w-44 border-r p-2">{employee.position_name ?? ""}</td>
          <td className="min-w-32 border-r p-2">{employee.personnel_number ?? ""}</td>
          <td className="min-w-20 border-r p-2 text-center">{typeof employee.rate_display === "number" ? String(employee.rate_display).replace(".", ",") : employee.rate_display ?? ""}</td>
          {grid.days.map((day, dayIndex) => { const key = employee.is_secondary_timesheet
              ? `a:${employee.assignment_id}:${day}` : cellKey(employee.employee_id ?? 0, day); const cell = cells.get(key);
            return <td key={day} className={`border-r p-1 ${cell?.source === "HR_EVENT" ? "bg-blue-50 dark:bg-blue-950" : ""}`}>
              {employee.is_reference ? <span className="block min-w-16 px-1 py-1 text-center"
                aria-label={`${employee.employee_name}, ${day}, справочная отметка`}>
                {typeof employee.days_display?.[dayIndex] === "string"
                  ? displayAbsenceCode(String(employee.days_display?.[dayIndex]), codeLanguage)
                  : employee.days_display?.[dayIndex] ?? ""}</span> : employee.is_secondary_timesheet ?
                <span className="block min-w-16 px-1 py-1 text-center" aria-label={`${employee.employee_name}, ${day}, ${employee.position_name}`}>
                  {currentValue(employee.employee_id!, day, employee.assignment_id)}
                </span> :
              <input aria-label={`${employee.employee_name}, ${day}`}
                value={key in drafts ? drafts[key] : currentValue(employee.employee_id!, day)}
                onChange={(event) => setDrafts((old) => ({ ...old, [key]: event.target.value }))}
                onBlur={() => void save(employee.employee_id!, day)}
                onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
                disabled={busy || approvalLocked} className="w-16 rounded border border-zinc-300 bg-white px-1 py-1 text-center dark:bg-zinc-900" />}
            </td>; })}
          {TIMESHEET_TOTAL_KEYS.map((key, index) =>
            <td key={key} className="min-w-36 border-r bg-blue-50 px-2 py-2 text-center font-semibold dark:bg-blue-950"
              aria-label={`${employee.employee_name}, ${TIMESHEET_TOTAL_LABELS[codeLanguage][index]}`}>
              {employee.totals_display?.[key] ?? ""}</td>)}
          <td className="border-r p-2 font-semibold" title={employee.note ?? undefined}>
            {employee.is_reference ? "Для сверки" : "Учтено"}</td>
        </tr></Fragment>)}</tbody></table>
      </div></div>)}
    </div>
    {summaryOpen && grid && <PersonnelSummaryDialog month={month} unitId={grid.unit_id}
      onClose={() => setSummaryOpen(false)} onApplied={() => { void refresh(); }} />}
    {transferOpen && grid && <ScheduleTransferDialog month={month} unitId={grid.unit_id} language={kind === "schedule" ? scheduleLanguage : "ru"} startConfirm={transferMode === "transfer"}
      onClose={() => setTransferOpen(false)} onApplied={() => { void refresh(); }} />}
    {sendOpen && sendPreview && <div role="dialog" aria-modal="true" aria-label="Отправка табеля на согласование"
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-xl space-y-4 rounded-xl bg-white p-6 shadow-2xl dark:bg-zinc-900">
        <h2 className="text-xl font-bold">Отправить версию №{sendPreview.version_number}</h2>
        <p>{sendPreview.unit_name} · {sendPreview.month} · Производственный календарь {sendPreview.calendar_year}</p>
        <p>Итого: {sendPreview.totals.days} дней · {sendPreview.totals.hours} часов · {sendPreview.totals.night_hours} ночных часов</p>
        <ol className="list-inside list-decimal">{sendPreview.route.map((reviewer) => <li key={reviewer.role}>
          {reviewer.role === "head" ? "Руководитель отделения" : reviewer.role === "hr" ? "Кадровик" : "Экономист"}: {reviewer.name}
          {reviewer.role === "hr" && " (параллельно с экономистом)"}
        </li>)}</ol>
        {error && <p role="alert" className="text-red-700">{error}</p>}
        <div className="flex gap-2"><button type="button" onClick={() => void confirmSend()} disabled={busy}
          className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">Отправить</button>
          <button type="button" onClick={() => setSendOpen(false)} className="rounded border px-4 py-2">Отмена</button></div>
      </div>
    </div>}
  </PositionCabinetSectionShell>;
}
