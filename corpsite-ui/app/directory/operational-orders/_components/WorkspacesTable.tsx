"use client";

import * as React from "react";
import Link from "next/link";

import type { WorkspaceDetail, WorkspaceSummary } from "../_lib/types";
import type { WorkspaceDeletePreview } from "../_lib/api";
import { formatDateOnly } from "../_lib/mappers";
import WorkspaceStageBadge from "./WorkspaceStageBadge";
import WorkspacePreviewPanel from "./WorkspacePreviewPanel";

type Props = {
  items: WorkspaceSummary[];
  loading: boolean;
  emptyMessage?: string;
  selectedIds?: Set<number>;
  onToggle?: (item: WorkspaceSummary) => void;
  onSaved?: (detail: WorkspaceDetail) => void;
  deleteChecks?: Map<number, WorkspaceDeletePreview>;
};

export default function WorkspacesTable({ items, loading, emptyMessage, selectedIds, onToggle, onSaved, deleteChecks }: Props) {
  const [previewId, setPreviewId] = React.useState<number | null>(null);
  const [expandedBlockers, setExpandedBlockers] = React.useState<Set<number>>(() => new Set());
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
      <table className="w-full min-w-[1100px] table-fixed text-sm">
        <colgroup><col className="w-[6%]" /><col className={onToggle ? "w-[36%]" : "w-[51%]"} /><col className="w-[15%]" /><col className="w-[10%]" /><col className="w-[10%]" />{onToggle ? <col className="w-[15%]" /> : null}<col className="w-[8%]" /></colgroup>
        <thead className="bg-zinc-50 text-left text-xs uppercase tracking-wide text-zinc-500 dark:bg-zinc-900">
          <tr>
            <th className="px-3 py-2">ID</th>
            <th className="px-3 py-2">Название приказа</th>
            <th className="px-3 py-2">Стадия</th>
            <th className="px-3 py-2">Создан</th>
            <th className="px-3 py-2">Обновлён</th>
            {onToggle ? <th className="px-3 py-2">Блокеры удаления</th> : null}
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
                {onToggle ? <input type="checkbox" className="mr-2" aria-label={`Выбрать проект ID ${item.workspace_id}`}
                  checked={selectedIds?.has(item.workspace_id) || false} onChange={() => onToggle(item)} /> : null}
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
              {onToggle ? <td className="align-top px-3 py-2" data-testid={`oo-workspace-delete-blockers-${item.workspace_id}`}>
                {(() => {
                  const check = deleteChecks?.get(item.workspace_id);
                  if (!check || check.batch_ready === undefined || !check.batch_blockers) return <span className="text-zinc-500">Не проверено</span>;
                  if (check.batch_ready) return <span className="text-emerald-700">0 · Можно удалить</span>;
                  if (!check.batch_blockers.length) return <span className="text-zinc-500">Не проверено</span>;
                  const open = expandedBlockers.has(item.workspace_id);
                  return <>
                    <button type="button" className="text-amber-700 underline dark:text-amber-300"
                      aria-expanded={open} aria-label={`Показать блокеры проекта ID ${item.workspace_id}`}
                      onClick={() => setExpandedBlockers((current) => {
                        const next = new Set(current);
                        if (next.has(item.workspace_id)) next.delete(item.workspace_id);
                        else next.add(item.workspace_id);
                        return next;
                      })}>{check.batch_blockers.length} · Есть блокеры</button>
                    {open ? <ul className="mt-2 list-disc pl-4 text-xs" data-testid={`oo-workspace-delete-blockers-details-${item.workspace_id}`}>
                      {check.batch_blockers.map((blocker) => <li key={blocker.code}>{blocker.message}</li>)}
                    </ul> : null}
                  </>;
                })()}
              </td> : null}
              <td className="px-3 py-2"><button type="button" onClick={() => setPreviewId(item.workspace_id)} className="rounded border px-2 py-1 text-xs dark:border-zinc-700">Просмотреть</button></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    {previewId !== null ? <WorkspacePreviewPanel workspaceId={previewId} onClose={() => setPreviewId(null)} onSaved={onSaved} /> : null}
  </>);
}
