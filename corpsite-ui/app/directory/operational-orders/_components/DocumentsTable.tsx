"use client";

import Link from "next/link";

import type { OperationalOrderJournalRow } from "../_lib/types";
import { documentStatusLabel } from "../_lib/status";

type Props = {
  items: OperationalOrderJournalRow[];
  loading: boolean;
};

function orderDate(value: string | null): string {
  if (!value) return "—";
  const [year, month, day] = value.split("-");
  return year && month && day ? `${day}.${month}.${year}` : value;
}

export default function DocumentsTable({ items, loading }: Props) {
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
            <th className="px-3 py-2">Действие</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={`${item.source}-${item.record_id}`} className="border-t border-zinc-100 dark:border-zinc-800" data-testid={`oo-journal-row-${item.source.toLowerCase()}-${item.record_id}`}>
              <td className="whitespace-nowrap px-3 py-2">{item.order_number || "—"}</td>
              <td className="whitespace-nowrap px-3 py-2">{orderDate(item.order_date)}</td>
              <td className="min-w-64 px-3 py-2">{item.title || "—"}</td>
              <td className="px-3 py-2">{item.source === "ARCHIVE" ? "Архив" : "В системе"}</td>
              <td className="px-3 py-2">{item.source === "ARCHIVE" ? "Подтверждён" : documentStatusLabel(item.status)}</td>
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
