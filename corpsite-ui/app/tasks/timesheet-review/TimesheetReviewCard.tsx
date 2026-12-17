"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { apiFetchJson, buildHeaders, readJsonSafe, resolveApiUrl, toApiError } from "@/lib/api";
import { useCurrentUser } from "@/lib/currentUser";
import { downloadExcelBlob } from "@/lib/tableExport";

type Review = { task_id: number; reviewer_role: string; reviewer_name: string; status: string;
  decided_at: string | null; reason: string | null; decided_by_name?: string | null };
type Cell = { employee_id: number; date: string; hours: number | null; night_hours: number | null;
  absence_code: string | null; shift_code: string | null };
type Snapshot = { month: string; unit_name: string; calendar_year: number;
  employees: Array<{ employee_id: number; employee_name: string }>; cells: Cell[];
  totals: { days: number; hours: number; night_hours: number };
  personnel_summary: { employees?: Array<{ employee_name?: string; actions?: Array<{ event_label?: string;
    event_type?: string; period_start?: string; period_end?: string; order_number?: string;
    basis_summary?: string; order_url?: string | null }> }> } };
type Version = { version_id: number; version_number: number; status: string; sent_at: string;
  sender_name: string; reviews: Review[] };
type Card = { version_number: number; version_status: string; reviewer_role: string;
  task_status: string; can_review: boolean; claimed_by_user_id: number | null; claimed_by_name: string | null;
  snapshot: Snapshot; reviews: Review[]; history: Version[] };
const roleLabel: Record<string, string> = { head: "Руководитель отделения", hr: "Кадровик", economist: "Экономист" };
const decisionLabel: Record<string, string> = { pending: "ожидает решения", approved: "подтвердил",
  returned: "вернул", closed: "закрыта" };

export default function TimesheetReviewCard({ taskId }: { taskId: number }) {
  const [card, setCard] = useState<Card | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const me = useCurrentUser();
  const refresh = useCallback(async () => {
    setCard(await apiFetchJson<Card>(`/directory/timesheet-review-tasks/${taskId}`));
  }, [taskId]);
  useEffect(() => { void refresh().catch((e) => setError(String(e))); }, [refresh]);
  const changeClaim = async (release: boolean) => {
    setBusy(true); setError("");
    try {
      await apiFetchJson(`/directory/timesheet-review-tasks/${taskId}/${release ? "release" : "claim"}`, { method: "POST" });
      await refresh();
    } catch (e) { setError(String(e)); }
    finally { setBusy(false); }
  };
  const decide = async (decision: "approve" | "return") => {
    if (decision === "return" && reason.trim().length < 5) {
      setError("Укажите причину возврата (не менее 5 символов)."); return;
    }
    setBusy(true); setError("");
    try {
      await apiFetchJson(`/directory/timesheet-review-tasks/${taskId}/decision`,
        { method: "POST", body: { decision, reason } });
      await refresh();
    } catch (e) { setError(String(e)); }
    finally { setBusy(false); }
  };
  const download = async () => {
    setBusy(true); setError("");
    try {
      const path = `/directory/timesheet-review-tasks/${taskId}/export`;
      const response = await fetch(resolveApiUrl(path), { headers: buildHeaders(), cache: "no-store" });
      if (!response.ok) throw toApiError(response.status, await readJsonSafe(response));
      downloadExcelBlob(await response.blob(),
        `timesheet-${card?.snapshot.month ?? "review"}-v${card?.version_number ?? 1}.xlsx`);
    } catch (e) { setError(String(e)); }
    finally { setBusy(false); }
  };
  if (!card) return <main className="mx-auto max-w-7xl p-6"><Link href="/tasks">← Мои задачи</Link>
    <p role={error ? "alert" : "status"}>{error || "Загрузка табеля…"}</p></main>;
  const s = card.snapshot;
  const days = Array.from({ length: new Date(Number(s.month.slice(0, 4)), Number(s.month.slice(5, 7)), 0).getDate() }, (_, i) => i + 1);
  const cellMap = new Map(s.cells.map((cell) => [`${cell.employee_id}:${Number(cell.date.slice(-2))}`, cell]));
  return <main className="mx-auto max-w-7xl space-y-5 p-6">
    <Link href={card.reviewer_role === "economist" ? "/economics/timesheets" : "/tasks"}
      className="text-blue-700 underline">← Табели на согласовании</Link>
    <h1 className="text-2xl font-bold">Проверка табеля · версия №{card.version_number}</h1>
    <p>{s.unit_name} · {s.month} · Производственный календарь {s.calendar_year}</p>
    <p>Отправленная версия: {s.totals.days} дней · {s.totals.hours} часов · {s.totals.night_hours} ночных часов</p>
    <button type="button" disabled={busy} onClick={() => void download()}
      className="rounded border border-blue-700 px-3 py-2 text-sm text-blue-700 dark:text-blue-300">
      Выгрузить отправленную версию в Excel
    </button>
    <div className="overflow-x-auto rounded border"><table className="border-collapse text-xs">
      <thead><tr><th className="sticky left-0 bg-white p-2 text-left text-zinc-900 dark:bg-zinc-900 dark:text-white">Сотрудник</th>
        {days.map((day) => <th key={day} className="border p-1">{day}</th>)}
        <th className="border p-2">Дни</th><th className="border p-2">Часы</th><th className="border p-2">Ночные</th></tr></thead>
      <tbody>{s.employees.map((employee) => {
        const values = days.map((day) => cellMap.get(`${employee.employee_id}:${day}`));
        return <tr key={employee.employee_id}><th className="sticky left-0 bg-white p-2 text-left text-zinc-900 dark:bg-zinc-900 dark:text-white">{employee.employee_name}</th>
          {values.map((cell, i) => <td key={i} className="border p-1 text-center">{cell?.absence_code ||
            (cell?.hours == null ? cell?.shift_code || "·" : `${cell.hours}${cell.night_hours ? `/${cell.night_hours}` : ""}`)}</td>)}
          <td className="border p-2">{values.filter((cell) => (cell?.hours || 0) > 0).length}</td>
          <td className="border p-2">{values.reduce((n, cell) => n + (cell?.hours || 0), 0)}</td>
          <td className="border p-2">{values.reduce((n, cell) => n + (cell?.night_hours || 0), 0)}</td>
        </tr>;
      })}</tbody></table></div>
    <section><h2 className="text-lg font-semibold">Кадровая сводка</h2>
      {s.personnel_summary.employees?.length ? s.personnel_summary.employees.map((employee, i) =>
        <div key={i} className="border-b py-2">{employee.employee_name}
          {employee.actions?.map((event, j) => <p key={j}>{event.event_label || event.event_type} · {event.period_start || ""} {event.period_end || ""} {event.basis_summary || ""} {event.order_url && event.order_url.startsWith("/")
            ? <Link href={event.order_url} className="text-blue-700 underline">Приказ {event.order_number || ""}</Link>
            : event.order_number || ""}</p>)}
        </div>) : <p>За этот месяц событий нет.</p>}
    </section>
    <section><h2 className="text-lg font-semibold">История решений</h2>
      {card.history.map((version) => <div key={version.version_id} className="mt-2 rounded border p-3">
        <strong>Версия №{version.version_number}</strong> · {version.sender_name} · {new Date(version.sent_at).toLocaleString("ru-RU")}
        {version.reviews.map((review) => <p key={review.task_id}>{roleLabel[review.reviewer_role]} · {review.decided_by_name || review.reviewer_name}: {decisionLabel[review.status] || review.status}
          {review.decided_at && ` · ${new Date(review.decided_at).toLocaleString("ru-RU")}`}
          {review.reason && ` · Причина: ${review.reason}`}</p>)}
      </div>)}
    </section>
    {card.task_status === "pending" && card.can_review && <div className="space-y-2 rounded border p-4">
      {card.claimed_by_user_id === me?.user_id ? <button type="button" disabled={busy}
        onClick={() => void changeClaim(true)} className="rounded border px-3 py-2">Вернуть в общую очередь</button> :
        card.claimed_by_user_id ? <p>В работе: {card.claimed_by_name}</p> :
        <button type="button" disabled={busy} onClick={() => void changeClaim(false)}
          className="rounded bg-blue-700 px-3 py-2 text-white">Взять в работу</button>}
      <label className="block">Причина возврата
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 block w-full rounded border p-2" minLength={5} />
      </label>
      {card.claimed_by_user_id === me?.user_id && <div className="flex gap-2"><button type="button" disabled={busy} onClick={() => void decide("approve")}
        className="rounded bg-blue-700 px-4 py-2 text-white">{card.reviewer_role === "head" ? "Согласовать" : "Подтвердить проверку"}</button>
        <button type="button" disabled={busy} onClick={() => void decide("return")}
          className="rounded bg-red-700 px-4 py-2 text-white">Вернуть на доработку</button></div>}
    </div>}
    {error && <p role="alert" className="text-red-700">{error}</p>}
  </main>;
}
