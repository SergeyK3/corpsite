"use client";

import type { GridDisplayRow } from "./cabinetGridApi.client";

export const TIMESHEET_COLUMN_WIDTHS = [48, 192, 224, 80] as const;
export const TIMESHEET_COLUMN_LEFT = [0, 48, 240, 464] as const;
export const TIMESHEET_DAY_WIDTH = 48;
export const SCHEDULE_DAY_WIDTH = 48;
export const TIMESHEET_TOTAL_WIDTHS = [44, 54, 54, 64, 40, 38, 38, 38] as const;
export const TIMESHEET_TOTALS_WIDTH = TIMESHEET_TOTAL_WIDTHS.reduce((sum, width) => sum + width, 0);
export const TIMESHEET_FIXED_WIDTH = 544;

export function isHighlightedDay(day: string, holidays: readonly string[]): boolean {
  const weekday = new Date(`${day}T00:00:00Z`).getUTCDay();
  return weekday === 0 || weekday === 6 || holidays.includes(day);
}

export function employeeBlockKey(row: GridDisplayRow): string {
  return row.employee_id != null ? `employee:${row.employee_id}` :
    `row:${row.source_row ?? row.row_key ?? row.assignment_id ?? row.employee_name}`;
}

export function timesheetCellColor(selected: boolean, highlightedDay: boolean): string | undefined {
  if (selected) return highlightedDay ? "#C5E5D9" : "#DDF1DB";
  return highlightedDay ? "#D8EAF9" : undefined;
}

export function TimesheetEmployeeMarker({ name, selected, onToggle }: {
  name: string; selected: boolean; onToggle: () => void;
}) {
  return <button type="button" onClick={onToggle} aria-pressed={selected}
    aria-label={`${selected ? "Снять выделение" : "Выделить сотрудника"}: ${name}`}
    className={`mr-2 inline-block h-3 w-3 shrink-0 rounded-full border border-green-700 align-middle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-green-700 ${selected ? "bg-green-600" : "bg-transparent"}`} />;
}
