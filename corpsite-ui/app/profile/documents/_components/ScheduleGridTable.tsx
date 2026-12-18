"use client";

import { Fragment, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import type { MonthGrid } from "./cabinetGridApi.client";
import type { ScheduleViewEmployee } from "./scheduleGridViewApi.client";
import { SCHEDULE_TOTALS, SCHEDULE_SHORT, SCHEDULE_EXPLANATIONS, SCHEDULE_HEADERS, type ScheduleLanguage } from "./scheduleLayout";
import CalendarDayHeader, { CalendarDayLegend } from "./CalendarDayHeader";
import { displayAbsenceCode } from "./absenceCodes";
import DayModeControl from "./DayModeControl";
import GridViewport from "./GridViewport";
import { employeeBlockKey, isHighlightedDay, timesheetCellColor, TimesheetEmployeeMarker,
  TIMESHEET_COLUMN_LEFT, TIMESHEET_COLUMN_WIDTHS, TIMESHEET_FIXED_WIDTH,
  SCHEDULE_DAY_WIDTH, TIMESHEET_TOTAL_WIDTHS, TIMESHEET_TOTALS_WIDTH } from "./timesheetGridVisuals";

const SCHEDULE_SUFFIX_WIDTHS = [72, 90, 192] as const;

export default function ScheduleGridTable({ grid, drafts, setDrafts, currentValue, save, busy, language, onSetDayMode, rowActions }: {
  grid: MonthGrid;
  drafts: Record<string, string>;
  setDrafts: Dispatch<SetStateAction<Record<string, string>>>;
  currentValue: (employeeId: number, day: string, assignmentId?: number | null, rowKey?: string) => string;
  save: (employeeId: number, day: string, assignmentId?: number | null, rowKey?: string) => Promise<void>;
  busy: boolean;
  language: ScheduleLanguage;
  onSetDayMode: (day: string, mode: 0 | 1 | 2) => Promise<void>;
  rowActions?: (row: ScheduleViewEmployee) => ReactNode;
}) {
  const employees = (grid.display_rows ?? grid.employees) as ScheduleViewEmployee[];
  const [selectedEmployee, setSelectedEmployee] = useState<string | null>(null);
  const highlightedDays = new Set(grid.days.filter((day) => isHighlightedDay(day, grid.included_holidays)));
  const manualBlockKeys = new Map<string, string>();
  for (const row of employees) {
    if (row.employee_id != null || !row.employee_order_key || !row.row_key) continue;
    const previous = manualBlockKeys.get(row.employee_order_key);
    if (!previous || row.row_key < previous) manualBlockKeys.set(row.employee_order_key, row.row_key);
  }
  const selectionKey = (row: ScheduleViewEmployee) => {
    const blockKey = row.employee_id == null && row.employee_order_key
      ? `manual:${manualBlockKeys.get(row.employee_order_key) ?? row.row_key}`
      : employeeBlockKey(row);
    return `${grid.unit_id}:${grid.days[0]}:${blockKey}`;
  };
  const isSelected = (row: ScheduleViewEmployee) => selectedEmployee === selectionKey(row);
  const rowStyle = (row: ScheduleViewEmployee, day?: string) => {
    const backgroundColor = timesheetCellColor(isSelected(row), day ? highlightedDays.has(day) : false);
    return backgroundColor ? { backgroundColor, color: "#111827" } : undefined;
  };
  return <div className="space-y-2"><CalendarDayLegend language={language} highlightDays />
    <GridViewport language={language}>
    <table className="table-fixed border-collapse text-sm" data-testid="common-schedule-table"
      style={{ width: TIMESHEET_FIXED_WIDTH + grid.days.length * SCHEDULE_DAY_WIDTH +
        TIMESHEET_TOTALS_WIDTH + SCHEDULE_SUFFIX_WIDTHS.reduce((sum, width) => sum + width, 0) }}>
      <colgroup>{TIMESHEET_COLUMN_WIDTHS.map((width, index) => <col key={index} style={{ width }} />)}
        {grid.days.map((day) => <col key={day} style={{ width: SCHEDULE_DAY_WIDTH }} />)}
        {SCHEDULE_TOTALS.map(([key], index) => <col key={key} style={{ width: TIMESHEET_TOTAL_WIDTHS[index] }} />)}
        {SCHEDULE_SUFFIX_WIDTHS.map((width, index) => <col key={index} style={{ width }} />)}</colgroup>
      <thead><tr className="bg-zinc-100 dark:bg-zinc-800">
        {SCHEDULE_HEADERS[language].prefix.map((title, index) =>
          <th key={title} scope="col" className={`sticky z-30 border-r bg-zinc-100 px-2 py-2 text-left dark:bg-zinc-800 ${index === 3 ? "shadow-[2px_0_4px_rgba(0,0,0,0.15)]" : ""}`}
            style={{ left: TIMESHEET_COLUMN_LEFT[index] }}>{index === 0 ? "№" : title}</th>)}
        {grid.days.map((day) => <CalendarDayHeader key={day} day={day} holidays={grid.included_holidays}
          workingWeekends={grid.working_weekend_dates} language={language} highlightDays />)}
        {SCHEDULE_TOTALS.map(([key], index) => <th key={key} scope="col"
          title={SCHEDULE_EXPLANATIONS[language][index]} aria-label={SCHEDULE_EXPLANATIONS[language][index]}
          className="break-words border-r bg-blue-50 px-0.5 py-1 text-center text-[11px] leading-tight dark:bg-blue-950">{SCHEDULE_SHORT[language][index]}</th>)}
        {SCHEDULE_HEADERS[language].suffix.map((title) =>
          <th key={title} scope="col" className="break-words border-r px-1 py-1 text-left text-xs leading-tight">{title}</th>)}
      </tr></thead>
      <tbody>{employees.map((employee, index) => <Fragment key={employee.row_key ?? employee.source_row ?? employee.assignment_id ?? `e:${employee.employee_id}`}>
        {index > 0 && employees[index - 1].block !== employee.block &&
          <tr data-block="Дополнительный" aria-hidden="true">
            <td colSpan={4} className="sticky left-0 z-20 h-3 border-0 bg-white p-0 dark:bg-zinc-900" />
            {grid.days.map((day) => <td key={day} data-date={day} className="h-3 border-0 p-0"
              style={highlightedDays.has(day) ? { backgroundColor: timesheetCellColor(false, true) } : undefined} />)}
            <td colSpan={11} className="h-3 border-0 p-0" /></tr>}
        {(index === 0 || employees[index - 1].position_group !== employee.position_group || employees[index - 1].block !== employee.block) &&
          <tr data-group={employee.position_group} className="bg-blue-950 text-white">
            <th scope="rowgroup" colSpan={4} className="sticky left-0 z-20 border-t bg-blue-950 px-3 py-2 text-left font-semibold">
              {language === "ru" ? employee.position_group : employee.position_group_kk}</th>
            {grid.days.map((day) => <td key={day} data-date={day} className="bg-blue-950"
              style={highlightedDays.has(day) ? { backgroundColor: timesheetCellColor(false, true) } : undefined} />)}
            <td colSpan={11} className="bg-blue-950" /></tr>}
        <tr data-row-key={employee.row_key ?? undefined} data-employee-id={employee.employee_id ?? undefined} data-assignment-id={employee.assignment_id ?? undefined}
          data-source-row={employee.source_row ?? undefined} data-reference={employee.is_reference ? "true" : undefined}
          data-selected={isSelected(employee) ? "true" : undefined}
          className="border-t">
        <td className="sticky z-20 border-r bg-white p-2 dark:bg-zinc-900"
          style={{ left: TIMESHEET_COLUMN_LEFT[0], ...rowStyle(employee) }}>{employee.row_number}</td>
        <th scope="row" title={employee.employee_name} className="sticky z-20 border-r bg-white p-2 text-left font-medium dark:bg-zinc-900"
          style={{ left: TIMESHEET_COLUMN_LEFT[1], ...rowStyle(employee) }}>
          <TimesheetEmployeeMarker name={employee.employee_name} selected={isSelected(employee)}
            onToggle={() => setSelectedEmployee((old) => old === selectionKey(employee) ? null : selectionKey(employee))} />
          {employee.short_name ?? employee.employee_name}
        </th>
        <td className="sticky z-20 border-r bg-white p-2 dark:bg-zinc-900"
          style={{ left: TIMESHEET_COLUMN_LEFT[2], ...rowStyle(employee) }}>
          {(language === "kk" && employee.position_name_kk) || employee.position_name || ""}
          {(language === "kk" ? employee.replacement_caption_kk : employee.replacement_caption_ru) &&
            <span className={`block text-xs ${isSelected(employee) ? "text-zinc-700" : "text-zinc-600 dark:text-zinc-300"}`}>
              {language === "kk" ? employee.replacement_caption_kk : employee.replacement_caption_ru}
            </span>}
          {rowActions?.(employee)}</td>
        <td className="sticky z-20 border-r bg-white p-2 text-center shadow-[2px_0_4px_rgba(0,0,0,0.15)] dark:bg-zinc-900"
          style={{ left: TIMESHEET_COLUMN_LEFT[3], ...rowStyle(employee) }}>{employee.rate_raw ?? ""}</td>
        {grid.days.map((day) => {
          const key = `${employee.row_key?.startsWith("x:") ? employee.row_key : `a:${employee.assignment_id ?? employee.employee_id}`}:${day}`;
          return <td key={day} data-date={day} className="border-r p-1" style={rowStyle(employee, day)}>
            {employee.is_reference ? <span className="block w-full px-0.5 py-1 text-center text-xs"
              aria-label={`${employee.employee_name}, ${day}, справочная отметка`}>
              {typeof employee.days_display?.[Number(day.slice(-2)) - 1] === "string"
                ? displayAbsenceCode(String(employee.days_display?.[Number(day.slice(-2)) - 1]), language)
                : employee.days_display?.[Number(day.slice(-2)) - 1] ?? ""}</span> :
            <input aria-label={`${employee.employee_name}, ${day}, назначение ${employee.assignment_id ?? "нет"}`}
              value={key in drafts ? drafts[key] : currentValue(employee.employee_id!, day, employee.assignment_id, employee.row_key)}
              onChange={(event) => setDrafts((old) => ({ ...old, [key]: event.target.value }))}
              onBlur={() => void save(employee.employee_id!, day, employee.assignment_id, employee.row_key)}
              onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }}
              disabled={busy || (!employee.assignment_id && !employee.row_key?.startsWith("x:"))}
              className={`w-full min-w-0 rounded border border-zinc-300 px-0.5 py-1 text-center text-[11px] ${rowStyle(employee, day) ? "bg-transparent text-zinc-900" : "bg-white dark:bg-zinc-900"}`} />}
          </td>;
        })}
        {SCHEDULE_TOTALS.map(([key]) => <td key={key} className="border-r bg-blue-50 px-0.5 py-1 text-center text-xs dark:bg-blue-950"
          style={rowStyle(employee)}>
          {key === "hours" && employee.norm_hours !== null ?
            <span title={`${language === "ru" ? "Норма" : "Норма"}: ${employee.norm_hours}; ${language === "ru" ? "отклонение" : "ауытқу"}: ${employee.deviation_hours ?? 0}`}>
              {employee.totals?.hours ?? ""}
            </span> : employee.totals?.[key] ?? ""}
        </td>)}
        <td className="break-all border-r px-1 py-1 text-xs" style={rowStyle(employee)}>{employee.basis_index ?? ""}</td>
        <td className="border-r p-2" style={rowStyle(employee)}>{employee.status}</td>
        <td className="max-w-72 overflow-hidden text-ellipsis whitespace-nowrap border-r p-2"
          style={rowStyle(employee)} title={employee.note ?? undefined}>{employee.note ?? ""}</td>
      </tr></Fragment>)}</tbody>
      <tfoot><tr className="border-t bg-blue-950 font-semibold text-white">
        <td colSpan={4} className="sticky left-0 z-20 bg-blue-950 p-2">{language === "ru" ? "День утверждён" : "Күн бекітілді"}</td>
        {grid.days.map((day) => { const mode = grid.day_approvals?.find((item) => item.date === day)?.mode ?? 0;
          return <td key={day} data-date={day} className="p-1 text-center"
            style={highlightedDays.has(day) ? { backgroundColor: timesheetCellColor(false, true), color: "#111827" } : undefined}><DayModeControl day={day} mode={mode}
            disabled={busy} language={language} onSelect={(value) => onSetDayMode(day, value)} /></td>; })}
        <td colSpan={11} className="p-2">0 — открыт; 1 — утвердить текущий день; 2 — скопировать предыдущий рабочий день и утвердить</td>
      </tr></tfoot>
    </table>
  </GridViewport></div>;
}
