"use client";

import { useEffect, useState, type FormEvent } from "react";
import { apiFetchJson } from "@/lib/api";
import AdminSystemStaffFilterBar from "../AdminSystemStaffFilterBar";

type DiagnosticTask = {
  id: number;
  ordinal: number;
  status: "OPEN" | "DONE";
  responsible: string;
  collaborator: string | null;
  collaborator_role: string | null;
  due_date: string | null;
};
type DiagnosticMemo = {
  id: number;
  sender: string;
  recipient: string;
  submitted_at: string | null;
  status: "DRAFT" | "SUBMITTED";
  parent_memo_id: number | null;
  child_memo_ids: number[];
  has_resolution: boolean;
  tasks: DiagnosticTask[];
};
type DiagnosticPage = {
  items: DiagnosticMemo[];
  total: number;
  limit: number;
  offset: number;
};
type Filters = { number: string; sender: string; recipient: string };

const PAGE_SIZE = 50;
const empty: Filters = { number: "", sender: "", recipient: "" };

function dateLabel(value: string | null) {
  return value ? new Date(value).toLocaleDateString("ru-RU") : "—";
}

export default function MemoDiagnosticsTab() {
  const [form, setForm] = useState<Filters>(empty);
  const [filters, setFilters] = useState<Filters>(empty);
  const [offset, setOffset] = useState(0);
  const [fio, setFio] = useState("");
  const [page, setPage] = useState<DiagnosticPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let live = true;
    setLoading(true);
    apiFetchJson<DiagnosticPage>("/api/admin/internal-memo-diagnostics", {
      query: {
        memo_number: filters.number ? Number(filters.number) : undefined,
        sender: filters.sender || undefined,
        recipient: filters.recipient || undefined,
        fio: fio || undefined,
        limit: PAGE_SIZE,
        offset,
      },
    }).then(value => { if (live) { setPage(value); setError(""); } })
      .catch(() => { if (live) setError("Не удалось загрузить диагностику записок."); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [filters, offset, fio]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOffset(0);
    setFilters({ number: form.number.trim(), sender: form.sender.trim(),
      recipient: form.recipient.trim() });
  }

  return <section className="space-y-4" data-testid="memo-diagnostics">
    <AdminSystemStaffFilterBar capabilities={{ group: false, unit: false, position: false, fio: true, reason: "Записи содержат снимки имён без надёжной связи с отделением и должностью. Поиск охватывает автора, получателя и исполнителей." }} onApply={next => { setFio(next.fio || ""); setOffset(0); }} />
    <div>
      <h2 className="text-xl font-semibold">Диагностика записок</h2>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">Только реквизиты и состояние маршрута. Тексты и файлы здесь не открываются.</p>
    </div>
    <form onSubmit={search} className="flex flex-wrap items-end gap-3">
      <label className="text-sm">Номер записки
        <input type="number" min="1" value={form.number}
          onChange={event => setForm(value => ({ ...value, number: event.target.value }))}
          className="mt-1 block rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
      </label>
      <label className="text-sm">Отправитель
        <input value={form.sender} onChange={event => setForm(value => ({ ...value, sender: event.target.value }))}
          className="mt-1 block rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
      </label>
      <label className="text-sm">Адресат
        <input value={form.recipient} onChange={event => setForm(value => ({ ...value, recipient: event.target.value }))}
          className="mt-1 block rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
      </label>
      <button type="submit" className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white">Найти</button>
      <button type="button" onClick={() => { setForm(empty); setFilters(empty); setOffset(0); }}
        className="rounded-lg border border-zinc-300 px-4 py-2 text-sm">Сбросить</button>
    </form>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {loading ? <p>Загрузка…</p> : page && <>
      <p className="text-sm">Найдено: {page.total}</p>
      <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
        <table className="w-full min-w-[1050px] text-left text-sm">
          <thead className="bg-zinc-50 dark:bg-zinc-900"><tr>
            <th className="p-3">№</th><th className="p-3">Отправитель</th>
            <th className="p-3">Адресат</th><th className="p-3">Отправлена</th>
            <th className="p-3">Статус</th><th className="p-3">Связи</th>
            <th className="p-3">Резолюция</th><th className="p-3">Поручения</th>
          </tr></thead>
          <tbody>{page.items.map(memo => <tr key={memo.id} className="border-t border-zinc-200 align-top dark:border-zinc-700">
            <td className="p-3">№ {memo.id}</td>
            <td className="p-3">{memo.sender}</td><td className="p-3">{memo.recipient}</td>
            <td className="p-3">{dateLabel(memo.submitted_at)}</td>
            <td className="p-3">{memo.status === "SUBMITTED" ? "Отправлена" : "Черновик"}</td>
            <td className="p-3">{memo.parent_memo_id ? `Исходная № ${memo.parent_memo_id}` : "—"}
              {memo.child_memo_ids.length > 0 && <div>Связанные: {memo.child_memo_ids.map(id => `№ ${id}`).join(", ")}</div>}
            </td>
            <td className="p-3">{memo.has_resolution ? "Есть" : "Нет"}</td>
            <td className="p-3">{memo.tasks.length === 0 ? "—" : memo.tasks.map(task =>
              <div key={task.id} className="mb-2 last:mb-0">
                <strong>№ {task.ordinal} · {task.status === "DONE" ? "Завершено" : "В работе"}</strong>
                <div>Ответственный: {task.responsible}</div>
                <div>Совместно: {task.collaborator || task.collaborator_role || "—"}</div>
                <div>Срок: {dateLabel(task.due_date)}</div>
              </div>)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {page.items.length === 0 && <p className="text-sm">Записок по запросу нет.</p>}
      <div className="flex items-center gap-3 text-sm">
        <button type="button" disabled={offset === 0} onClick={() => setOffset(value => Math.max(0, value - PAGE_SIZE))}
          className="rounded border px-3 py-1 disabled:opacity-50">Назад</button>
        <span>{page.total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE_SIZE, page.total)} из {page.total}</span>
        <button type="button" disabled={offset + PAGE_SIZE >= page.total}
          onClick={() => setOffset(value => value + PAGE_SIZE)}
          className="rounded border px-3 py-1 disabled:opacity-50">Далее</button>
      </div>
    </>}
  </section>;
}
