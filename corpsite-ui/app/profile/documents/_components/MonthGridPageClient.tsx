"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { downloadTimesheetExcel, getMonthGrid, getTimesheetApproval, gridErrorMessage, previewTimesheetSubmission,
  putMonthGridCell, sendTimesheet, type GridKind, type MonthGrid,
  type TimesheetApprovalState, type TimesheetSendPreview } from "./cabinetGridApi.client";
import PersonnelSummaryDialog from "./PersonnelSummaryDialog";
import ScheduleTransferDialog from "./ScheduleTransferDialog";
import { getTestSurg1ReferenceAvailability } from "../_lib/testSurg1ReferenceApi.client";
import { displayAbsenceCode, normalizeAbsenceCode, type CodeLanguage } from "./absenceCodes";

const thisMonth = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
};
const cellKey = (employeeId: number, day: string) => `${employeeId}:${day}`;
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
  const [grid, setGrid] = useState<MonthGrid | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [summaryOpen, setSummaryOpen] = useState(false);
  const [transferOpen, setTransferOpen] = useState(false);
  const [referenceAvailable, setReferenceAvailable] = useState(false);
  const [codeLanguage, setCodeLanguage] = useState<CodeLanguage>("ru");
  const [approval, setApproval] = useState<TimesheetApprovalState | null>(null);
  const [sendPreview, setSendPreview] = useState<TimesheetSendPreview | null>(null);
  const [sendOpen, setSendOpen] = useState(false);
  const approvalLocked = approval?.status === "head_review" || approval?.status === "parallel_review" || approval?.status === "agreed";

  useEffect(() => {
    if (kind === "timesheet") getTestSurg1ReferenceAvailability().then(setReferenceAvailable).catch(() => setReferenceAvailable(false));
  }, [kind]);

  const refresh = useCallback(async () => {
    const data = await getMonthGrid(kind, month);
    setGrid(data); setDrafts({});
    if (kind === "timesheet") setApproval(await getTimesheetApproval(month));
  }, [kind, month]);
  useEffect(() => {
    let alive = true;
    getMonthGrid(kind, month).then(async (data) => {
      const state = kind === "timesheet" ? await getTimesheetApproval(month) : null;
      if (alive) { setGrid(data); setApproval(state); setDrafts({}); setError(""); }
    })
      .catch((reason) => { if (alive) { setGrid(null); setError(gridErrorMessage(reason)); } });
    return () => { alive = false; };
  }, [kind, month]);

  const cells = new Map(grid?.cells.map((cell) => [cellKey(cell.employee_id, cell.date), cell]) || []);
  const currentValue = (employeeId: number, day: string) => {
    const cell = cells.get(cellKey(employeeId, day));
    if (!cell) return "";
    if (kind === "schedule" && cell.shift_start_at && cell.shift_end_at)
      return `${cell.shift_start_at.slice(11, 16)}-${cell.shift_end_at.slice(11, 16)}`;
    if (cell.hours != null && cell.night_hours != null && cell.night_hours > 0)
      return `${cell.hours}/${cell.night_hours}`;
    return displayAbsenceCode(cell.absence_code, codeLanguage) || (cell.hours == null ? cell.shift_code || "" : String(cell.hours));
  };
  const save = async (employeeId: number, day: string) => {
    if (!grid || busy || approvalLocked) return;
    const key = cellKey(employeeId, day);
    if (!(key in drafts)) return;
    const raw = drafts[key].trim();
    if (raw === currentValue(employeeId, day)) { setDrafts((previous) => { const next = { ...previous }; delete next[key]; return next; }); return; }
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
      await putMonthGridCell(kind, {
        month, employee_id: employeeId, work_date: day, expected_revision: grid.revision,
        shift_code: shiftCode, hours, night_hours: nightHours, absence_code: absenceCode,
        shift_start_at: shiftStartAt, shift_end_at: shiftEndAt,
      });
      await refresh();
      setNotice(`Сохранено: ${day.split("-").reverse().join(".")}.`);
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

  return <PositionCabinetSectionShell title={kind === "schedule" ? "График смен" : "Табель"}>
    <div className="space-y-4">
      {kind === "timesheet" && <fieldset className="flex flex-wrap gap-3 text-sm" aria-label="Язык кодов табеля">
        <legend className="font-medium">Коды причин</legend>
        <label><input type="radio" name="timesheet-code-language" checked={codeLanguage === "ru"} onChange={() => setCodeLanguage("ru")} /> Русские коды</label>
        <label><input type="radio" name="timesheet-code-language" checked={codeLanguage === "kk"} onChange={() => setCodeLanguage("kk")} /> Казахские коды</label>
      </fieldset>}
      <div className="flex flex-wrap items-end gap-4">
        <label className="block text-sm font-medium">Месяц
          <input type="month" aria-label={kind === "schedule" ? "Месяц графика" : "Месяц табеля"} value={month}
            onChange={(event) => { setMonth(event.target.value); setGrid(null); setNotice(""); }}
            className="mt-1 block rounded border border-zinc-300 bg-white px-3 py-2 dark:bg-zinc-900" />
        </label>
        {grid && <p className="pb-2 text-sm">Отделение: <strong>{grid.unit_name}</strong></p>}
      </div>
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
          ? `Используется производственный календарь за ${grid.calendar_year} год.`
          : grid.available_calendar_year != null
            ? `Производственный календарь за ${grid.available_calendar_year} год будет привязан при первом сохранении.`
            : grid.calendar_message}
      </p>}
      <p className="text-sm text-zinc-600 dark:text-zinc-300">{kind === "schedule"
        ? "Введите часы, часы/ночные (например, 8/2), время смены 20:00-08:00 или код. Перерыв из времени не вычитается."
        : "Введите фактические часы/ночные (например, 8/2), часы или код отсутствия. Ночные часы входят в общие."}</p>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {kind === "timesheet" && referenceAvailable && !grid &&
        <p className="text-sm">Для сверки ноябрьского эталона откройте «Сверка „Хирургии 1“ — ноябрь 2026».</p>}
      {notice && <p role="status" className="text-green-700">{notice}</p>}
      {!grid && !error && <p>Загрузка сетки…</p>}
      {grid && <div className="max-w-full overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
        <table className="border-collapse text-sm"><thead><tr className="bg-zinc-100 dark:bg-zinc-800">
          <th scope="col" className="sticky left-0 z-20 min-w-48 border-r bg-zinc-100 p-2 text-left dark:bg-zinc-800">Сотрудник</th>
          {grid.days.map((day) => {
            const holiday = grid.included_holidays.includes(day);
            return <th key={day} scope="col"
              className={`min-w-16 border-r px-1 py-2 text-center ${holiday ? "bg-amber-200 text-amber-950 dark:bg-amber-900 dark:text-amber-100" : ""}`}>
              {Number(day.slice(-2))}{holiday && <span className="block text-[10px] font-semibold" aria-label={`Праздник ${day}`}>Праздник</span>}
            </th>;
          })}
          {kind === "timesheet" && ["Дни", "Часы", "Ночные часы", "Отпуск", "Больничн."].map((title) =>
            <th key={title} scope="col" className="min-w-24 border-r bg-blue-50 px-2 py-2 text-center dark:bg-blue-950">{title}</th>)}
        </tr></thead><tbody>{grid.employees.map((employee) => <tr key={employee.employee_id} className="border-t">
          <th scope="row" className="sticky left-0 z-10 border-r bg-white p-2 text-left font-medium dark:bg-zinc-900">{employee.employee_name}</th>
          {grid.days.map((day) => { const key = cellKey(employee.employee_id, day); const cell = cells.get(key);
            return <td key={day} className={`border-r p-1 ${cell?.source === "HR_EVENT" ? "bg-blue-50 dark:bg-blue-950" : ""}`}>
              <input aria-label={`${employee.employee_name}, ${day}`}
                value={key in drafts ? drafts[key] : currentValue(employee.employee_id, day)}
                onChange={(event) => setDrafts((old) => ({ ...old, [key]: event.target.value }))}
                onBlur={() => void save(employee.employee_id, day)}
                onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
                disabled={busy || (kind === "timesheet" && approvalLocked)} className={`${kind === "schedule" ? "w-28" : "w-16"} rounded border border-zinc-300 bg-white px-1 py-1 text-center dark:bg-zinc-900`} />
              {kind === "schedule" && cell?.shift_start_at && <small className="block text-center text-[10px]">
                {cell.hours} ч / {cell.night_hours || 0} ноч.</small>}
            </td>; })}
          {kind === "timesheet" && (() => {
            const values = grid.days.map((day) => cells.get(cellKey(employee.employee_id, day)));
            const days = values.filter((cell) => cell?.hours != null && cell.hours > 0).length;
            const hours = Math.round(values.reduce((sum, cell) => sum + (cell?.hours || 0), 0) * 100) / 100;
            const nightHours = Math.round(values.reduce((sum, cell) => sum + (cell?.night_hours || 0), 0) * 100) / 100;
            const leave = values.filter((cell) => cell?.absence_code === "О" || cell?.absence_code === "ОТ").length;
            const sick = values.filter((cell) => cell?.absence_code === "Б").length;
            return [days, hours, nightHours, leave, sick].map((value, index) =>
              <td key={index} className="border-r bg-blue-50 px-2 py-2 text-center font-semibold dark:bg-blue-950"
                aria-label={`${employee.employee_name}, ${["Дни", "Часы", "Ночные часы", "Отпуск", "Больничн."][index]}`}>{value}</td>);
          })()}
        </tr>)}</tbody></table>
      </div>}
    </div>
    {summaryOpen && grid && <PersonnelSummaryDialog month={month} unitId={grid.unit_id}
      onClose={() => setSummaryOpen(false)} onApplied={() => { void refresh(); }} />}
    {transferOpen && grid && <ScheduleTransferDialog month={month} unitId={grid.unit_id}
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
