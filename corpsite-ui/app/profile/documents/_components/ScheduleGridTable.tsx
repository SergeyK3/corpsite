"use client";

import { Fragment, type Dispatch, type SetStateAction } from "react";
import type { MonthGrid } from "./cabinetGridApi.client";
import type { ScheduleViewEmployee } from "./scheduleGridViewApi.client";
import { SCHEDULE_TOTALS, SCHEDULE_SHORT, SCHEDULE_EXPLANATIONS, SCHEDULE_HEADERS, type ScheduleLanguage } from "./scheduleLayout";
import CalendarDayHeader, { CalendarDayLegend } from "./CalendarDayHeader";
import { displayAbsenceCode } from "./absenceCodes";

export default function ScheduleGridTable({ grid, drafts, setDrafts, currentValue, save, busy, language, onToggleDay }: {
  grid: MonthGrid;
  drafts: Record<string, string>;
  setDrafts: Dispatch<SetStateAction<Record<string, string>>>;
  currentValue: (employeeId: number, day: string, assignmentId?: number | null) => string;
  save: (employeeId: number, day: string, assignmentId?: number | null) => Promise<void>;
  busy: boolean;
  language: ScheduleLanguage;
  onToggleDay: (day: string, approved: boolean) => Promise<void>;
}) {
  const employees = (grid.display_rows ?? grid.employees) as ScheduleViewEmployee[];
  return <div className="space-y-2"><CalendarDayLegend language={language} />
    <div className="max-w-full overflow-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
    <table className="border-collapse text-sm" data-testid="common-schedule-table">
      <thead><tr className="bg-zinc-100 dark:bg-zinc-800">
        {SCHEDULE_HEADERS[language].prefix.map((title) =>
          <th key={title} scope="col" className="min-w-24 border-r px-2 py-2 text-left">{title}</th>)}
        {grid.days.map((day) => <CalendarDayHeader key={day} day={day} holidays={grid.included_holidays}
          workingWeekends={grid.working_weekend_dates} language={language} />)}
        {SCHEDULE_TOTALS.map(([key], index) => <th key={key} scope="col"
          title={SCHEDULE_EXPLANATIONS[language][index]} aria-label={SCHEDULE_EXPLANATIONS[language][index]}
          className="min-w-16 border-r bg-blue-50 px-1.5 py-2 text-center dark:bg-blue-950">{SCHEDULE_SHORT[language][index]}</th>)}
        {SCHEDULE_HEADERS[language].suffix.map((title) =>
          <th key={title} scope="col" className="min-w-24 border-r px-2 py-2 text-left">{title}</th>)}
      </tr></thead>
      <tbody>{employees.map((employee, index) => <Fragment key={employee.source_row ?? employee.assignment_id ?? employee.row_key ?? `e:${employee.employee_id}`}>
        {index > 0 && employees[index - 1].block !== employee.block &&
          <tr data-block="Дополнительный" aria-hidden="true"><td
            colSpan={grid.days.length + 15} className="h-3 border-0 bg-transparent p-0" /></tr>}
        {(index === 0 || employees[index - 1].position_group !== employee.position_group || employees[index - 1].block !== employee.block) &&
          <tr data-group={employee.position_group} className="bg-blue-950 text-white"><th scope="rowgroup"
            colSpan={grid.days.length + 15} className="border-t px-3 py-2 text-left font-semibold">
            {language === "ru" ? employee.position_group : employee.position_group_kk}</th></tr>}
        <tr data-row-key={employee.row_key ?? undefined} data-employee-id={employee.employee_id ?? undefined} data-assignment-id={employee.assignment_id ?? undefined}
          data-source-row={employee.source_row ?? undefined} data-reference={employee.is_reference ? "true" : undefined}
          className="border-t">
        <td className="border-r p-2">{employee.row_number}</td>
        <th scope="row" className="min-w-48 border-r bg-white p-2 text-left font-medium dark:bg-zinc-900">
          {employee.employee_name}
        </th>
        <td className="border-r p-2">{employee.position_name ?? ""}</td>
        <td className="border-r p-2">{employee.rate_raw ?? ""}</td>
        {grid.days.map((day) => {
          const key = `a:${employee.assignment_id ?? employee.employee_id}:${day}`;
          return <td key={day} className="border-r p-1">
            {employee.is_reference ? <span className="block min-w-12 px-1 py-1 text-center"
              aria-label={`${employee.employee_name}, ${day}, справочная отметка`}>
              {typeof employee.days_display?.[Number(day.slice(-2)) - 1] === "string"
                ? displayAbsenceCode(String(employee.days_display?.[Number(day.slice(-2)) - 1]), language)
                : employee.days_display?.[Number(day.slice(-2)) - 1] ?? ""}</span> :
            <input aria-label={`${employee.employee_name}, ${day}, назначение ${employee.assignment_id ?? "нет"}`}
              value={key in drafts ? drafts[key] : currentValue(employee.employee_id!, day, employee.assignment_id)}
              onChange={(event) => setDrafts((old) => ({ ...old, [key]: event.target.value }))}
              onBlur={() => void save(employee.employee_id!, day, employee.assignment_id)}
              onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
              disabled={busy || !employee.assignment_id} className="w-28 rounded border border-zinc-300 bg-white px-1 py-1 text-center dark:bg-zinc-900" />}
          </td>;
        })}
        {SCHEDULE_TOTALS.map(([key]) => <td key={key} className="border-r bg-blue-50 px-2 py-2 text-center dark:bg-blue-950">
          {key === "hours" && employee.norm_hours !== null ?
            <span className="whitespace-nowrap" title={language === "ru" ? "Расчётная норма черновика" : "Жобаның есептік нормасы"}>
              {employee.totals?.hours ?? 0} {language === "ru" ? "ч / норма" : "сағ / норма"} {employee.norm_hours} {language === "ru" ? "ч" : "сағ"} / {employee.deviation_hours && employee.deviation_hours > 0 ? "+" : ""}{employee.deviation_hours ?? 0} {language === "ru" ? "ч" : "сағ"}
            </span> : employee.totals?.[key] ?? ""}
        </td>)}
        <td className="border-r p-2">{employee.basis_index ?? ""}</td>
        <td className="border-r p-2">{employee.status}</td>
        <td className="max-w-72 overflow-hidden text-ellipsis whitespace-nowrap border-r p-2" title={employee.note ?? undefined}>{employee.note ?? ""}</td>
      </tr></Fragment>)}</tbody>
      <tfoot><tr className="border-t bg-blue-950 font-semibold text-white">
        <td colSpan={4} className="p-2">{language === "ru" ? "День утверждён" : "Күн бекітілді"}</td>
        {grid.days.map((day) => { const approved = grid.day_approvals?.find((item) => item.date === day)?.approved ?? false;
          return <td key={day} className="p-1 text-center"><button type="button" disabled={busy}
            aria-label={`${language === "ru" ? "День утверждён" : "Күн бекітілді"} ${day}`}
            aria-pressed={approved} onClick={() => void onToggleDay(day, !approved)}
            className={`w-7 rounded ${approved ? "bg-green-500 text-black" : "bg-zinc-600 text-white"}`}>{approved ? 1 : 0}</button></td>; })}
        <td colSpan={11} className="p-2">{language === "ru" ? "0 — черновик; 1 — утверждено для всего подразделения" : "0 — жоба; 1 — барлық бөлімше үшін бекітілген"}</td>
      </tr></tfoot>
    </table>
  </div></div>;
}
