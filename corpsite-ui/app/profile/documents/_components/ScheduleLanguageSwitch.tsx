"use client";

import { SCHEDULE_TEXT, type ScheduleLanguage } from "./scheduleLayout";

export default function ScheduleLanguageSwitch({ language, onChange }: {
  language: ScheduleLanguage; onChange: (language: ScheduleLanguage) => void;
}) {
  return <div role="group" aria-label={SCHEDULE_TEXT[language].switchLabel}
    className="inline-flex overflow-hidden rounded border border-zinc-300 text-xs dark:border-zinc-600">
    {(["ru", "kk"] as const).map((value) => <button key={value} type="button"
      aria-pressed={language === value} onClick={() => onChange(value)}
      className={`px-2.5 py-1.5 ${language === value ? "bg-blue-700 font-semibold text-white" : "bg-white text-zinc-800 hover:bg-zinc-100 dark:bg-zinc-900 dark:text-zinc-100"}`}>
      {value === "ru" ? "Русский" : "Қазақша"}
    </button>)}
  </div>;
}
