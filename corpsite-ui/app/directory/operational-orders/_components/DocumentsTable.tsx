"use client";

import * as React from "react";
import Link from "next/link";

import type { OperationalOrderJournalRow } from "../_lib/types";
import type { OperationalOrderDeletePreview } from "../_lib/api";
import { documentStatusLabel } from "../_lib/status";

type Props = {
  items: OperationalOrderJournalRow[];
  loading: boolean;
  selectedKeys?: Set<string>;
  onToggle?: (item: OperationalOrderJournalRow) => void;
  deleteChecks?: Map<string, OperationalOrderDeletePreview>;
};

function orderDate(value: string | null): string {
  if (!value) return "—";
  const [year, month, day] = value.split("-");
  return year && month && day ? `${day}.${month}.${year}` : value;
}

export default function DocumentsTable({ items, loading, selectedKeys, onToggle, deleteChecks }: Props) {
  const [expanded, setExpanded] = React.useState<Set<string>>(() => new Set());
  if (loading) return <div className="rounded-xl border px-4 py-8 text-center text-sm text-zinc-500" data-testid="oo-documents-loading">Загрузка приказов…</div>;
  if (!items.length) return <div className="rounded-xl border border-dashed px-4 py-8 text-center text-sm text-zinc-500" data-testid="oo-documents-empty">Приказы не найдены</div>;

  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800" data-testid="oo-documents-table">
      <table className="min-w-full text-sm">
        <thead className="bg-zinc-50 text-left text-xs uppercase tracking-wide text-zinc-500 dark:bg-zinc-900">
          <tr>
            <th className="px-3 py-2">Номер</th>
            <th className="px-3 py-2">Дата приказа</th>
            <th className="px-3 py-2">Заголовок</th>
            <th className="px-3 py-2">Источник</th>
            <th className="px-3 py-2">Статус</th>
            {onToggle ? <th className="px-3 py-2">Блокеры удаления</th> : null}
            <th className="px-3 py-2">Действие</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={`${item.source}-${item.record_id}`} className="border-t border-zinc-100 dark:border-zinc-800" data-testid={`oo-journal-row-${item.source.toLowerCase()}-${item.record_id}`}>
              <td className="whitespace-nowrap px-3 py-2">
                {onToggle ? <input type="checkbox" className="mr-2 align-middle"
                  aria-label={`Выбрать приказ ${item.source} ID ${item.record_id}`}
                  checked={selectedKeys?.has(`${item.source}:${item.record_id}`) ?? false}
                  onChange={() => onToggle(item)} /> : null}
                {item.order_number || `ID ${item.record_id}`}
              </td>
              <td className="whitespace-nowrap px-3 py-2">{orderDate(item.order_date)}</td>
              <td className="min-w-64 px-3 py-2">{item.title || "—"}</td>
              <td className="px-3 py-2">{item.source === "ARCHIVE" ? "Архив" : "В системе"}</td>
              <td className="px-3 py-2">{item.source === "ARCHIVE" ? "Подтверждён" : documentStatusLabel(item.status)}</td>
              {onToggle ? <td className="min-w-52 px-3 py-2" data-testid={`oo-delete-blockers-${item.source.toLowerCase()}-${item.record_id}`}>
                {(() => {
                  const key = `${item.source}:${item.record_id}`;
                  const check = deleteChecks?.get(key);
                  if (!check) return <span className="text-zinc-500">Не проверено</span>;
                  if (check.ready) return <span className="text-emerald-700">0 · Можно удалить</span>;
                  if (!check.blockers.length) return <span className="text-zinc-500">Не проверено</span>;
                  const open = expanded.has(key);
                  const archiveReturn = item.source === "ARCHIVE" && check.blockers.some((b) => b.code === "ARCHIVE_REVIEW_REQUIRED");
                  return <>
                    <button type="button" className="text-amber-700 underline dark:text-amber-300"
                      aria-expanded={open} aria-label={`Показать блокеры приказа ${item.source} ID ${item.record_id}`}
                      onClick={() => setExpanded((current) => {
                        const next = new Set(current);
                        if (next.has(key)) next.delete(key); else next.add(key);
                        return next;
                      })}>{check.blockers.length}{archiveReturn ? " · Вернуть на проверку" : " · Есть блокеры"}</button>
                    {open ? <div className="mt-2 text-xs" data-testid={`oo-delete-blockers-details-${item.source.toLowerCase()}-${item.record_id}`}>
                      <ul className="list-disc pl-4">{check.blockers.map((blocker) => <li key={blocker.code}>{blocker.message}</li>)}</ul>
                      {archiveReturn ? <Link className="mt-1 inline-block text-blue-600 underline"
                        href={`/directory/operational-orders?tab=archive-review&row_id=${item.record_id}`}>Вернуть на проверку</Link> : null}
                    </div> : null}
                  </>;
                })()}
              </td> : null}
              <td className="px-3 py-2">
                <Link className="text-blue-600 hover:underline" href={item.source === "ARCHIVE"
                  ? `/directory/operational-orders?tab=archive-review&row_id=${item.record_id}`
                  : `/directory/operational-orders/documents/${item.record_id}`}>
                  Открыть
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
