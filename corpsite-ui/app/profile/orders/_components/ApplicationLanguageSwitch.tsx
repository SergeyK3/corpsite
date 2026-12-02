"use client";

import type { ApplicationLocale } from "../_lib/myApplicationsApi.client";

type Props = {
  locale: ApplicationLocale;
  onChange: (locale: ApplicationLocale) => void;
};

export default function ApplicationLanguageSwitch({ locale, onChange }: Props) {
  return <fieldset className="mb-3 inline-flex overflow-hidden rounded-md border border-blue-600" aria-label="Язык просмотра заявления" data-testid="application-language-switcher">
    <legend className="sr-only">Язык просмотра заявления</legend>
    {(["ru", "kk"] as const).map((value, index) => <button key={value} type="button"
      className={`${index ? "border-l border-blue-600 " : ""}px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${locale === value ? "bg-blue-600 text-white" : "bg-white text-blue-700 hover:bg-blue-50 dark:bg-zinc-950 dark:text-blue-300 dark:hover:bg-blue-950"}`}
      aria-pressed={locale === value} onClick={() => onChange(value)}>{value === "ru" ? "Русский" : "Қазақша"}</button>)}
  </fieldset>;
}
