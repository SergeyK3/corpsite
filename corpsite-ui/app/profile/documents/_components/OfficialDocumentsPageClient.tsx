"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "./DocumentsSubnav";
import { listOfficialOrders, type OfficialOrder } from "../_lib/officialOrdersApi.client";

export default function OfficialDocumentsPageClient() {
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [items, setItems] = useState<OfficialOrder[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    listOfficialOrders(search, offset)
      .then((result) => {
        if (alive) { setItems(result.items); setTotal(result.total); setError(""); }
      })
      .catch(() => { if (alive) setError("Не удалось загрузить опубликованные приказы."); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [search, offset]);

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-5">
      <DocumentsSubnav active="orders" />
      <div>
        <p className="text-sm text-zinc-600 dark:text-zinc-400">Опубликованные производственные приказы, доступные вам для чтения.</p>
      </div>
      <form className="flex gap-2" onSubmit={(event) => { event.preventDefault(); setOffset(0); setLoading(true); setSearch(query); }}>
        <input aria-label="Поиск по номеру и заголовку" value={query} onChange={(event) => setQuery(event.target.value)}
               className="w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900" />
        <button type="submit" className="rounded-lg bg-blue-700 px-4 py-2 text-white">Найти</button>
      </form>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {loading ? <p>Загрузка…</p> : items.length === 0 ? <p>Доступных приказов нет.</p> :
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
          <table className="w-full text-left text-sm">
            <thead><tr className="bg-zinc-50 dark:bg-zinc-900"><th className="p-3">Номер</th><th className="p-3">Дата</th><th className="p-3">Заголовок</th><th className="p-3">Действие</th></tr></thead>
            <tbody>{items.map((item) => <tr key={item.document_id} className="border-t border-zinc-200 dark:border-zinc-700">
              <td className="p-3">{item.number}</td><td className="p-3">{item.date}</td>
              <td className="p-3">{item.title}</td>
              <td className="p-3"><Link className="text-blue-700 underline" href={`/profile/documents/${item.document_id}`}>Открыть</Link></td>
            </tr>)}</tbody>
          </table>
        </div>}
      {total > 50 && <div className="flex gap-3 text-sm">
        <button disabled={offset === 0} onClick={() => { setLoading(true); setOffset(Math.max(0, offset - 50)); }}>Назад</button>
        <span>{offset + 1}–{Math.min(offset + 50, total)} из {total}</span>
        <button disabled={offset + 50 >= total} onClick={() => { setLoading(true); setOffset(offset + 50); }}>Далее</button>
      </div>}
    </div>
  </PositionCabinetSectionShell>;
}
