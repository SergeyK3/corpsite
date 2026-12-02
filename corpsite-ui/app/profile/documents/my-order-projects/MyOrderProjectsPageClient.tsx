"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { loadWithTimeout } from "@/lib/loadWithTimeout";
import {
  getMyPreparedMemoOrderProjects,
  type MyPreparedMemoOrderProject,
} from "@/app/directory/operational-orders/_lib/memoOrderApi";
import { workspaceStageLabel } from "@/app/directory/operational-orders/_lib/status";
import DocumentsSubnav from "../_components/DocumentsSubnav";
import DirectOrderProjectForm from "./DirectOrderProjectForm";

export default function MyOrderProjectsPageClient() {
  const [items, setItems] = useState<MyPreparedMemoOrderProject[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [canCreate, setCanCreate] = useState(false);
  const [showCreate, setShowCreate] = useState(false);

  const reload = useCallback(() => {
    setLoading(true);
    setError("");
    setRetry(value => value + 1);
  }, []);
  useEffect(() => {
    let live = true;
    loadWithTimeout(getMyPreparedMemoOrderProjects(), "Не удалось загрузить мои проекты приказов")
      .then(result => { if (live) { setItems(result.items); setCanCreate(result.can_create); } })
      .catch(cause => { if (live) setError(cause instanceof Error ? cause.message : "Не удалось загрузить мои проекты приказов."); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [retry]);

  useEffect(() => {
    const onFocus = () => reload();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [reload]);

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-4">
      <DocumentsSubnav active="my-order-projects" />
      <h2 className="text-xl font-semibold">Мои проекты приказов</h2>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">Проекты, которые вы создали или за подготовку которых отвечаете.</p>
      {canCreate && <button type="button" className="rounded bg-blue-700 px-4 py-2 text-sm font-medium text-white"
        onClick={() => setShowCreate(true)}>Создать проект приказа</button>}
      {canCreate && showCreate && <DirectOrderProjectForm onCancel={() => setShowCreate(false)} />}
      {error && <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-red-700">
        <span>{error}</span><button type="button" className="underline" onClick={reload}>Повторить</button>
      </div>}
      {loading ? <p>Загрузка…</p> : items.length === 0 ? <p>Назначенных вам проектов приказов нет.</p> :
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
          <table className="w-full text-left text-sm">
            <thead><tr className="bg-zinc-50 dark:bg-zinc-900">
              <th className="p-3">Номер</th><th className="p-3">Название</th>
              <th className="p-3">Текущий этап</th><th className="p-3">Действие</th>
            </tr></thead>
            <tbody>{items.map(item => <tr key={item.workspace_id} className="border-t border-zinc-200 dark:border-zinc-700">
              <td className="p-3 font-medium">№ {item.workspace_id}</td>
              <td className="p-3">{item.title}</td>
              <td className="p-3">{workspaceStageLabel(item.stage)}</td>
              <td className="p-3"><Link className="text-blue-700 underline"
                href={`/directory/operational-orders/workspaces/${item.workspace_id}`}>Открыть проект</Link></td>
            </tr>)}</tbody>
          </table>
        </div>}
    </div>
  </PositionCabinetSectionShell>;
}
