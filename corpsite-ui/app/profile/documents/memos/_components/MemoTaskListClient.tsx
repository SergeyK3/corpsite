"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { loadWithTimeout } from "@/lib/loadWithTimeout";
import DocumentsSubnav from "../../_components/DocumentsSubnav";
import { listMemoTasks, type MemoTask } from "../_lib/memoApi.client";

export default function MemoTaskListClient() {
  const [tasks, setTasks] = useState<MemoTask[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<"ALL" | "OPEN" | "DONE">("ALL");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    loadWithTimeout(listMemoTasks(), "Не удалось загрузить поручения")
      .then(value => { if (live) setTasks(value.items); })
      .catch(cause => { if (live) setError(cause instanceof Error ? cause.message : "Не удалось загрузить поручения."); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [retry]);

  const groups = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase("ru-RU").replace(/^№\s*/, "");
    const filtered = tasks.filter(task =>
      (filter === "ALL" || task.status === filter) &&
      (!needle || (/^\d+$/.test(needle) && String(task.memo_id) === needle) ||
        task.memo_subject.toLocaleLowerCase("ru-RU").includes(needle)));
    const byMemo = new Map<number, MemoTask[]>();
    for (const task of filtered) {
      const group = byMemo.get(task.memo_id) || [];
      group.push(task);
      byMemo.set(task.memo_id, group);
    }
    return Array.from(byMemo, ([memoId, items]) => ({ memoId, subject: items[0].memo_subject, items }));
  }, [tasks, query, filter]);

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-4">
      <DocumentsSubnav active="memos" />
      <Link href="/profile/documents/memos" className="text-sm text-blue-700 underline">К запискам</Link>
      <h2 className="text-xl font-semibold">Мои поручения</h2>
      <div className="flex flex-wrap items-end gap-3">
        <label className="min-w-56 flex-1 text-sm" htmlFor="memo-task-search">Поиск по номеру и теме записки
          <input id="memo-task-search" type="search" value={query} onChange={event => setQuery(event.target.value)}
            placeholder="Например, 9 или временное положение"
            className="mt-1 block w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-950" />
        </label>
        <div role="group" aria-label="Статус поручения" className="flex gap-1">
          {([["ALL", "Все"], ["OPEN", "В работе"], ["DONE", "Завершённые"]] as const).map(([value, label]) =>
            <button key={value} type="button" onClick={() => setFilter(value)} aria-pressed={filter === value}
              className={`rounded-lg border px-3 py-2 text-sm ${filter === value ? "border-blue-700 bg-blue-700 text-white" : "border-zinc-300 dark:border-zinc-700"}`}>{label}</button>)}
        </div>
      </div>
      {error && <div role="alert" className="space-x-3 text-sm text-red-700"><span>{error}</span>
        <button type="button" onClick={() => setRetry(value => value + 1)} className="underline">Повторить</button></div>}
      {loading ? <p>Загрузка…</p> : groups.length === 0 ? <p>{tasks.length ? "По вашему запросу поручений нет." : "Доступных поручений нет."}</p> :
        <div className="space-y-3">{groups.map(group => <section key={group.memoId} className="overflow-hidden rounded-lg border border-zinc-200 dark:border-zinc-700">
          <h3 className="border-b border-zinc-200 bg-zinc-50 px-3 py-2 text-sm font-semibold dark:border-zinc-700 dark:bg-zinc-900">
            Записка № {group.memoId} · {group.subject}
          </h3>
          <div className="divide-y divide-zinc-200 dark:divide-zinc-700">{group.items.map(task =>
            <div key={task.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-3 py-2 text-sm">
              <div className="min-w-0 flex-1">
                <p><span className="font-medium">Поручение № {task.ordinal}</span>
                  <span className="ml-2 text-xs text-zinc-600 dark:text-zinc-400">{task.status === "DONE" ? "Завершено" : "В работе"}</span></p>
                <p className="line-clamp-2 text-zinc-700 dark:text-zinc-300">{task.instruction}</p>
              </div>
              <Link href={`/profile/documents/memos/tasks/${task.id}`} className="shrink-0 text-blue-700 underline">Открыть поручение</Link>
            </div>)}</div>
        </section>)}</div>}
    </div>
  </PositionCabinetSectionShell>;
}
