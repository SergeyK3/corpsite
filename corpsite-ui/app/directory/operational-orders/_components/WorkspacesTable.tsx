"use client";

import * as React from "react";
import Link from "next/link";

import type { WorkspaceDetail, WorkspaceSummary } from "../_lib/types";
import { formatDateOnly } from "../_lib/mappers";
import WorkspaceStageBadge from "./WorkspaceStageBadge";
import WorkspacePreviewPanel from "./WorkspacePreviewPanel";

type Props = {
  items: WorkspaceSummary[];
  loading: boolean;
  emptyMessage?: string;
  onSaved?: (detail: WorkspaceDetail) => void;
};

export default function WorkspacesTable({ items, loading, emptyMessage, onSaved }: Props) {
  const [previewId, setPreviewId] = React.useState<number | null>(null);
  if (loading) {
    return (
      <div className="rounded-xl border px-4 py-8 text-center text-sm text-zinc-500" data-testid="oo-workspaces-loading">
        Загрузка рабочих проектов…
      </div>
    );
  }

  if (!items.length) {
    return (
      <div
        className="rounded-xl border border-dashed px-4 py-8 text-center text-sm text-zinc-500"
        data-testid="oo-workspaces-empty"
      >
        {emptyMessage ?? "Рабочие проекты не найдены"}
      </div>
    );
  }

  return (<>
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800" data-testid="oo-workspaces-table">
      <table className="w-full min-w-[900px] table-fixed text-sm">
        <colgroup><col className="w-[6%]" /><col className="w-[48%]" /><col className="w-[15%]" /><col className="w-[10%]" /><col className="w-[10%]" /><col className="w-[11%]" /></colgroup>
        <thead className="bg-zinc-50 text-left text-xs uppercase tracking-wide text-zinc-500 dark:bg-zinc-900">
          <tr>
            <th className="px-3 py-2">ID</th>
            <th className="px-3 py-2">Название приказа</th>
            <th className="px-3 py-2">Стадия</th>
            <th className="px-3 py-2">Создан</th>
            <th className="px-3 py-2">Обновлён</th>
            <th className="px-3 py-2">Действия</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr
              key={item.workspace_id}
              className="border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-900/50"
              data-testid={`oo-workspace-row-${item.workspace_id}`}
            >
              <td className="px-3 py-2">
                <Link href={`/directory/operational-orders/workspaces/${item.workspace_id}`} className="text-blue-600 hover:underline">
                  {item.workspace_id}
                </Link>
              </td>
              <td className="whitespace-normal break-words px-3 py-2 leading-5">{item.proposed_title || "—"}</td>
              <td className="px-3 py-2">
                <WorkspaceStageBadge stage={item.stage} />
              </td>
              <td className="whitespace-nowrap px-3 py-2">{formatDateOnly(item.created_at)}</td>
              <td className="whitespace-nowrap px-3 py-2">{formatDateOnly(item.updated_at)}</td>
              <td className="px-3 py-2"><button type="button" onClick={() => setPreviewId(item.workspace_id)} className="rounded border px-2 py-1 text-xs dark:border-zinc-700">Просмотреть</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    {previewId !== null ? <WorkspacePreviewPanel workspaceId={previewId} onClose={() => setPreviewId(null)} onSaved={onSaved} /> : null}
  </>);
}
