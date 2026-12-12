"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetchJson } from "@/lib/api";

type Holiday = { date: string; label: string; included: 0 | 1 };
type Calendar = { year: number; holidays: Holiday[]; kurban_ait_source: string };
type CreationResult = {
  year: number;
  status: "created" | "exists" | "date_unavailable";
};

const creationMessages: Record<CreationResult["status"], string> = {
  created: "Календарь создан.",
  exists: "Календарь уже создан.",
  date_unavailable: "Не удалось получить опубликованную дату Курбан-айта. Повторите попытку позже.",
};

export default function ProductionCalendarTab() {
  const [calendars, setCalendars] = useState<Calendar[]>([]);
  const [selectedYear, setSelectedYear] = useState<number>();
  const [results, setResults] = useState<CreationResult[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const selected = calendars.find(calendar => calendar.year === selectedYear);

  const refresh = useCallback(async (preferredYear?: number) => {
    const data = await apiFetchJson<{ current_year: number; calendars: Calendar[] }>("/admin/production-calendars");
    setCalendars(data.calendars);
    setSelectedYear(previous => {
      const year = preferredYear ?? previous ?? data.current_year;
      return data.calendars.find(calendar => calendar.year === year)?.year ?? data.calendars.at(-1)?.year;
    });
  }, []);

  useEffect(() => {
    void refresh()
      .catch(error => setError(String(error)))
      .finally(() => setLoading(false));
  }, [refresh]);

  async function createCalendars() {
    setCreating(true);
    setError("");
    setResults([]);
    try {
      const data = await apiFetchJson<{ results: CreationResult[] }>("/admin/production-calendars", { method: "POST" });
      setResults(data.results);
      await refresh(data.results.filter(result => result.status === "created").at(-1)?.year);
    } catch (error) {
      setError(String(error));
    } finally {
      setCreating(false);
    }
  }

  return (
    <section className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Производственный календарь</h2>
        <button type="button" disabled={loading || creating} onClick={() => void createCalendars()}
          className="rounded-lg bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50">
          {creating ? "Проверяем календари…" : "Создать новый календарь"}
        </button>
      </div>

      {loading && <p role="status">Загружаем календари…</p>}
      {error && <p role="alert" className="text-red-700 dark:text-red-300">{error}</p>}
      {results.length > 0 && (
        <ul role="status" className="space-y-1">
          {results.map(result => <li key={result.year}>{result.year} — {creationMessages[result.status]}</li>)}
        </ul>
      )}
      {calendars.length > 0 && (
        <nav aria-label="Годы производственного календаря" className="flex flex-wrap gap-2">
          {calendars.map(calendar => (
            <button type="button" key={calendar.year} onClick={() => setSelectedYear(calendar.year)}
              aria-pressed={calendar.year === selectedYear}
              className="rounded-lg border px-4 py-1.5 aria-pressed:bg-blue-700 aria-pressed:text-white">
              {calendar.year}
            </button>
          ))}
        </nav>
      )}
      {!loading && !error && !selected && <p>Годовые календари ещё не созданы.</p>}
      {selected && (
        <div className="space-y-3">
          <div className="overflow-x-auto">
            <table className="w-full text-left" aria-label={`Праздники за ${selected.year} год`}>
              <thead className="border-b bg-zinc-50 dark:bg-zinc-900">
                <tr>
                  <th scope="col" className="px-3 py-2">Дата</th>
                  <th scope="col" className="px-3 py-2">Праздник / примечание</th>
                  <th scope="col" className="px-3 py-2 text-center">Учитывать</th>
                </tr>
              </thead>
              <tbody>
                {selected.holidays.map(holiday => (
                  <tr key={`${holiday.date}-${holiday.label}`} className="border-b border-zinc-200 dark:border-zinc-800">
                    <td className="whitespace-nowrap px-3 py-2">
                      <time dateTime={holiday.date}>{holiday.date.split("-").reverse().join(".")}</time>
                    </td>
                    <td className="px-3 py-2">{holiday.label}</td>
                    <td className="px-3 py-2 text-center">{holiday.included}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <a className="text-blue-700 underline dark:text-blue-300" href={selected.kurban_ait_source}
            target="_blank" rel="noreferrer">Источник даты Курбан-айта</a>
        </div>
      )}
    </section>
  );
}
