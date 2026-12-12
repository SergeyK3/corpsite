"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

type SourceDay = { day: number; address: string; raw: string | number; kind?: string; outside_month?: boolean };
type Confirmation = { work_day: number; night_hours: number; basis: string; start_at: string | null; end_at: string | null };
type ReferenceRow = {
  excel_row: number; section: string; employee_name: string; position_name: string;
  rate_raw: string | null; row_kind: string; source_days: SourceDay[];
  excel: Record<string, string>; calculated: Record<string, string>;
  calculated_night: number; night_difference: number; night_status: string;
  candidate_days: SourceDay[]; confirmations: Confirmation[]; notes: string[];
};
type Reference = {
  month: string; unit_name: string; rows_count: number; employees_count: number;
  doctors_count: number; totals: Record<string, { excel: number; calculated: number }>;
  rows: ReferenceRow[]; source_warnings: string[];
};

const path = "/directory/test-surg1-nov2026-timesheet";
const metrics: Array<[string, string]> = [
  ["days", "Отработанные дни"], ["hours", "Часы"], ["night", "Ночные часы"],
  ["leave", "Отпуск"], ["sick", "Больничный"], ["trip", "Командировка"],
];
const format = (value: number | string) => Number(value).toLocaleString("ru-RU", { maximumFractionDigits: 2 });

async function request<T>(suffix = "", method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(resolveApiUrl(path + suffix), {
    method, cache: "no-store",
    headers: buildHeaders({ Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) }),
    body: body ? JSON.stringify(body) : undefined,
  });
  const result = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, result, { method, url: path + suffix });
  return result as T;
}

export default function ReferenceTimesheetClient() {
  const [data, setData] = useState<Reference | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [day, setDay] = useState<number | null>(null);
  const [mode, setMode] = useState<"time" | "hours">("time");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [night, setNight] = useState("");
  const [basis, setBasis] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let mounted = true;
    request<Reference>().then((result) => { if (mounted) { setData(result); setError(""); } })
      .catch((reason) => { if (mounted) setError(String(reason)); });
    return () => { mounted = false; };
  }, []);

  const active = data?.rows.find((row) => row.excel_row === selected);
  const selectedDay = active?.candidate_days.find((cell) => cell.day === day);
  const selectedConfirmation = active?.confirmations.find((item) => item.work_day === day);
  const changeDay = (value: number) => {
    setDay(value);
    const confirmation = active?.confirmations.find((item) => item.work_day === value);
    setMode(confirmation?.start_at ? "time" : "hours");
    setStart(confirmation?.start_at?.slice(0, 16) || `2026-11-${String(value).padStart(2, "0")}T22:00`);
    setEnd(confirmation?.end_at?.slice(0, 16) || "");
    setNight(confirmation ? String(confirmation.night_hours) : "");
    setBasis(confirmation?.basis || "");
    setNotice("");
  };
  const save = async () => {
    if (selected == null || day == null || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await request<Reference>("/night-confirmation", "PUT", {
        excel_row: selected, work_day: day,
        start_at: mode === "time" ? start || null : null,
        end_at: mode === "time" ? end || null : null,
        night_hours: mode === "hours" && night !== "" ? Number(night.replace(",", ".")) : null,
        basis,
      });
      setData(result);
      setNotice(`Подтверждение сохранено для строки ${selected}, ${day} ноября.`);
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  };
  const remove = async () => {
    if (selected == null || day == null || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await request<Reference>(`/night-confirmation/${selected}/${day}`, "DELETE");
      setData(result); setNight(""); setBasis(""); setEnd("");
      setNotice(`Подтверждение удалено для строки ${selected}, ${day} ноября.`);
    } catch (reason) { setError(String(reason)); }
    finally { setBusy(false); }
  };
  const download = async () => {
    setError("");
    try {
      const response = await fetch(resolveApiUrl(path + "/export"), {
        cache: "no-store", headers: buildHeaders({ Accept: "text/csv" }),
      });
      if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method: "GET", url: path + "/export" });
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url; link.download = "Хирургия_1_ноябрь_2026_сверка_TEST.csv";
      link.click(); URL.revokeObjectURL(url);
    } catch (reason) { setError(String(reason)); }
  };

  return <PositionCabinetSectionShell title="Сверка табеля — Хирургия 1, ноябрь 2026">
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link href="/profile/documents/timesheet" className="text-blue-700 underline">← Табель</Link>
        {data && <button type="button" onClick={() => void download()}
          className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white">Скачать сверку из TEST</button>}
      </div>
      <p className="text-sm text-zinc-600">Отдельный эталон по строкам Excel. Кадровые карточки и рабочий табель не изменяются.</p>
      {error && <p role="alert" className="rounded bg-red-50 p-3 text-red-800">{error}</p>}
      {notice && <p role="status" className="rounded bg-green-50 p-3 text-green-800">{notice}</p>}
      {!data && !error && <p>Загрузка сверки…</p>}
      {data && <>
        <div className="flex flex-wrap gap-3 text-sm">
          <span className="rounded bg-zinc-100 px-3 py-2 text-zinc-900">Строк: <b data-testid="reference-row-count">{data.rows_count}</b></span>
          <span className="rounded bg-zinc-100 px-3 py-2 text-zinc-900">Сотрудников: <b>{data.employees_count}</b></span>
          <span className="rounded bg-zinc-100 px-3 py-2 text-zinc-900">Врачей: <b>{data.doctors_count}</b></span>
        </div>
        <div className="flex flex-wrap gap-3">
          {metrics.map(([key, title]) => <div key={key} className={`min-w-36 rounded border p-3 text-sm ${key === "night" ? "border-amber-400 bg-amber-50 text-zinc-900" : "border-zinc-200"}`}>
            <div className="font-semibold">{title}</div>
            <div>Excel: {format(data.totals[key].excel)}</div>
            <div>TEST: {format(data.totals[key].calculated)}</div>
            <div className={data.totals[key].calculated !== data.totals[key].excel ? "font-bold text-amber-800" : "text-green-700"}>
              Разница: {format(data.totals[key].calculated - data.totals[key].excel)}
            </div>
          </div>)}
        </div>
        <div className="rounded border border-amber-200 bg-amber-50 p-3 text-sm text-zinc-900">
          <b>Замечания к исходному Excel</b>
          <ul className="mt-1 list-disc pl-5">{data.source_warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        </div>
        <p className="text-sm">Выберите номер строки, чтобы уточнить ночные часы конкретной смены. Пока подтверждения нет, расхождение остаётся видимым.</p>
        <div className="max-h-[68vh] overflow-auto rounded border border-zinc-300">
          <table className="border-collapse text-xs text-zinc-900" data-testid="reference-timesheet">
            <thead className="sticky top-0 z-20 bg-zinc-100"><tr>
              {["Excel", "Сотрудник", "Должность", "Ставка", "Ночные Excel", "Ночные TEST", "Разница", "Статус"].map((heading) =>
                <th key={heading} className="min-w-20 border p-2 text-left">{heading}</th>)}
              {Array.from({ length: 30 }, (_, index) => <th key={index} className="min-w-10 border p-1 text-center">{index + 1}</th>)}
              {["Дни Excel/TEST", "Часы Excel/TEST", "Отпуск Excel/TEST", "Больничный Excel/TEST", "Командировка Excel/TEST"].map((heading) =>
                <th key={heading} className="min-w-28 border p-2 text-center">{heading}</th>)}
            </tr></thead>
            <tbody>{data.rows.map((row) => {
              const byDay = new Map(row.source_days.map((item) => [item.day, item]));
              const flagged = row.night_status !== "Сверено";
              return <tr key={row.excel_row} data-testid="reference-row" className={`border-t ${flagged ? "bg-amber-50" : "bg-white"}`}>
                <td className="sticky left-0 z-10 border bg-inherit p-1"><button type="button"
                  onClick={() => { setSelected(row.excel_row); setDay(null); setError(""); setNotice(""); }}
                  className="font-semibold text-blue-700 underline" aria-label={`Открыть строку Excel ${row.excel_row}`}>
                    {row.excel_row}</button></td>
                <td className="min-w-56 border p-2 font-medium">{row.employee_name}</td>
                <td className="min-w-44 border p-2">{row.position_name}</td>
                <td className="border p-2">{row.rate_raw || "—"}</td>
                <td className="border p-2 text-center">{format(row.excel.night)}</td>
                <td className="border p-2 text-center">{format(row.calculated_night)}</td>
                <td className={`border p-2 text-center font-bold ${flagged ? "text-amber-900" : "text-green-700"}`}>{format(row.night_difference)}</td>
                <td className="min-w-48 border p-2">{row.night_status}</td>
                {Array.from({ length: 30 }, (_, index) => <td key={index} className="border p-1 text-center"
                  title={byDay.get(index + 1)?.address || ""}>{byDay.get(index + 1)?.raw ?? ""}</td>)}
                {(["days", "hours", "leave", "sick", "trip"] as const).map((metric) =>
                  <td key={metric} className="border p-2 text-center">{format(row.excel[metric])} / {format(row.calculated[metric])}</td>)}
              </tr>;
            })}</tbody>
          </table>
        </div>
        {active && <section className="rounded border border-blue-300 bg-blue-50 p-4 text-zinc-900" aria-label={`Уточнение строки Excel ${active.excel_row}`}>
          <h2 className="text-lg font-semibold">Строка {active.excel_row}: {active.employee_name}</h2>
          <p>{active.position_name}; ставка: {active.rate_raw || "—"}. Ночные: Excel {format(active.excel.night)}, TEST {format(active.calculated_night)}, разница {format(active.night_difference)}.</p>
          {active.notes.length > 0 && <ul className="my-2 list-disc pl-5 text-sm">{active.notes.map((note) => <li key={note}>{note}</li>)}</ul>}
          {active.candidate_days.length > 0 ? <>
            <label className="mt-3 block text-sm font-medium">Дата смены
              <select value={day ?? ""} onChange={(event) => changeDay(Number(event.target.value))}
                className="ml-2 rounded border border-zinc-400 bg-white p-2">
                <option value="">Выберите дату</option>
                {active.candidate_days.map((cell) => <option key={cell.day} value={cell.day}>
                  {cell.day}.11.2026 — {cell.raw} ч ({cell.address})</option>)}
              </select>
            </label>
            {selectedDay && <div className="mt-3 space-y-3 text-sm">
              <p>Исходная ячейка {selectedDay.address}: {selectedDay.raw} общих часов.</p>
              <div className="flex gap-5">
                <label><input type="radio" checked={mode === "time"} onChange={() => setMode("time")} /> Время начала и окончания</label>
                <label><input type="radio" checked={mode === "hours"} onChange={() => setMode("hours")} /> Явные ночные часы</label>
              </div>
              {mode === "time" ? <div className="flex flex-wrap gap-3">
                <label>Начало <input type="datetime-local" value={start} onChange={(event) => setStart(event.target.value)} className="ml-2 rounded border bg-white p-2 text-zinc-900" /></label>
                <label>Окончание <input type="datetime-local" value={end} onChange={(event) => setEnd(event.target.value)} className="ml-2 rounded border bg-white p-2 text-zinc-900" /></label>
              </div> : <label>Ночные часы <input type="number" min="0" max={Number(selectedDay.raw)} step="0.01"
                value={night} onChange={(event) => setNight(event.target.value)} className="ml-2 w-28 rounded border bg-white p-2 text-zinc-900" /></label>}
              <label className="block">Основание (например, журнал смен или подпись ответственного)
                <input value={basis} onChange={(event) => setBasis(event.target.value)} maxLength={500}
                  className="mt-1 block w-full rounded border bg-white p-2 text-zinc-900" /></label>
              <button type="button" onClick={() => void save()} disabled={busy || basis.trim().length < 3}
                className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">Сохранить подтверждение</button>
              {selectedConfirmation && <button type="button" onClick={() => void remove()} disabled={busy}
                className="ml-3 rounded border border-red-700 px-4 py-2 font-semibold text-red-800 disabled:opacity-50">
                Удалить подтверждение</button>}
            </div>}
            {active.confirmations.length > 0 && <p className="mt-3 text-sm">Подтверждено: {active.confirmations.map((item) =>
              `${item.work_day}.11 — ${format(item.night_hours)} ч (${item.basis})`).join("; ")}</p>}
          </> : <p className="mt-3 text-sm">Для этой строки уточнение ночных часов не требуется.</p>}
        </section>}
      </>}
    </div>
  </PositionCabinetSectionShell>;
}
