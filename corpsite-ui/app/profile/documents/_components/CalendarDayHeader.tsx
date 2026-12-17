"use client";

import type { ScheduleLanguage } from "./scheduleLayout";

export function calendarDayKind(day: string, holidays: readonly string[], workingWeekends: readonly string[]) {
  const weekday = new Date(`${day}T00:00:00Z`).getUTCDay();
  const holiday = holidays.includes(day);
  const weekend = (weekday === 0 || weekday === 6) && !workingWeekends.includes(day);
  return { weekday, holiday, weekend };
}

export default function CalendarDayHeader({ day, holidays, workingWeekends = [], language }: {
  day: string; holidays: readonly string[]; workingWeekends?: readonly string[]; language: ScheduleLanguage;
}) {
  const { weekday, holiday, weekend } = calendarDayKind(day, holidays, workingWeekends);
  const label = holiday ? (language === "ru" ? "П" : "М") : weekday === 6
    ? (language === "ru" ? "Сб" : "Сн") : weekday === 0
      ? (language === "ru" ? "Вс" : "Жс") : "";
  const holidayTitle = language === "ru" ? "Праздник" : "Мереке";
  return <th scope="col" data-date={day} data-day-kind={holiday ? "holiday" : weekend ? "weekend" : "workday"}
    title={holiday ? holidayTitle : undefined}
    className={`min-w-16 border-r px-1 py-1 text-center ${holiday ? "bg-yellow-200 text-yellow-950 dark:bg-yellow-800 dark:text-yellow-50" : ""}`}>
    <span className="block text-base font-bold leading-tight">{Number(day.slice(-2))}</span>
    {label && <span className={`block text-[11px] font-semibold leading-tight ${weekend ? "text-red-700 dark:text-red-300" : ""}`}
      aria-label={holiday ? holidayTitle : undefined}>{label}</span>}
  </th>;
}

export function CalendarDayLegend({ language }: { language: ScheduleLanguage }) {
  return <div className="flex flex-wrap gap-3 text-xs" aria-label={language === "ru" ? "Обозначения дней" : "Күн белгілері"}>
    <span className="font-semibold text-red-700 dark:text-red-300">{language === "ru" ? "Сб / Вс — выходной" : "Сн / Жс — демалыс"}</span>
    <span className="rounded bg-yellow-200 px-2 py-0.5 font-semibold text-yellow-950">
      {language === "ru" ? "П — Праздник" : "М — Мереке"}</span>
  </div>;
}
