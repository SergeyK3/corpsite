"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { getPersonnelSummary, type PersonnelSummary } from "../_lib/personnelSummaryApi.client";
import { PersonnelSummaryTable } from "../personnel-summary/PersonnelSummaryPageClient";

const currentMonth = () => {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
};
const selectedMonth = (value: string | null) =>
  value && /^\d{4}-(0[1-9]|1[0-2])$/.test(value) ? value : currentMonth();

export default function PersonnelSummariesPageClient() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const month = selectedMonth(searchParams.get("month"));
  const [summary, setSummary] = useState<PersonnelSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    getPersonnelSummary(month)
      .then(result => { if (active) { setSummary(result); setError(""); } })
      .catch(() => { if (active) { setSummary(null); setError("Не удалось получить сводку отделения. Повторите попытку."); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [month]);

  const actions = summary?.employees.flatMap(employee => employee.actions) ?? [];
  return <div className="space-y-4">
    <div className="flex flex-wrap items-end gap-3">
      <label className="text-sm">Календарный месяц
        <input aria-label="Календарный месяц сводки" type="month" value={month}
          onChange={event => router.replace(`${pathname}?month=${encodeURIComponent(event.target.value)}`)}
          className="mt-1 block rounded border border-zinc-300 bg-white px-2 py-2 dark:bg-zinc-900" />
      </label>
      {summary && <p className="pb-2 text-sm">Отделение: <strong>{summary.unit_name}</strong></p>}
    </div>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {loading && <p role="status">Загрузка кадровой сводки…</p>}
    {!loading && !error && actions.length === 0 && <p>За выбранный месяц кадровых действий по отделению нет.</p>}
    {!loading && !error && summary && actions.length > 0 && <PersonnelSummaryTable summary={summary} cabinetView />}
  </div>;
}
