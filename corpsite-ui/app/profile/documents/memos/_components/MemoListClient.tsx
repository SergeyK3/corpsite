"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "../../_components/DocumentsSubnav";
import { listMemos, type MemoSummary } from "../_lib/memoApi.client";
import { groupAccessibleMemos, memoMatchesQuery } from "../_lib/memoListGroups";
import MemoReviewPanel from "./MemoReviewPanel";

type Box = "all" | "incoming" | "outgoing" | "linked";
const boxes: { id: Box; label: string }[] = [
  { id: "all", label: "Все доступные" },
  { id: "incoming", label: "Входящие" },
  { id: "outgoing", label: "Отправленные и черновики" },
  { id: "linked", label: "Связанные" },
];

function dateLabel(value: string | null) {
  return value ? new Date(value).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" }) : "—";
}

export default function MemoListClient() {
  const [box, setBox] = useState<Box>("all");
  const [items, setItems] = useState<MemoSummary[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [openedMemoId, setOpenedMemoId] = useState<number | null>(null);

  useEffect(() => {
    let live = true;
    setLoading(true);
    listMemos(box)
      .then(result => { if (live) { setItems(result.items); setError(""); } })
      .catch(() => { if (live) setError("Не удалось загрузить записки."); })
      .finally(() => { if (live) setLoading(false); });
    return () => { live = false; };
  }, [box]);

  const normalizedQuery = query.trim().toLocaleLowerCase("ru-RU");
  const chains = useMemo(() => groupAccessibleMemos(items)
    .filter(chain => chain.memos.some(item => memoMatchesQuery(item, normalizedQuery))), [items, normalizedQuery]);
  const visible = useMemo(() => items.filter(item => memoMatchesQuery(item, normalizedQuery)), [items, normalizedQuery]);
  const hasRows = box === "all" ? chains.length > 0 : visible.length > 0;

  function memoRow(item: MemoSummary) {
    return <tr key={item.id} className="border-t border-zinc-200 dark:border-zinc-700" data-testid={`memo-list-row-${item.id}`}>
      <td className="p-3"><span className="font-medium">№ {item.id}</span> · {item.subject}</td>
      <td className="p-3">{item.author_name}</td>
      <td className="p-3">{item.recipient_name}</td>
      <td className="p-3">{dateLabel(item.submitted_at)}</td>
      <td className="p-3">{item.status === "SUBMITTED" ? "Отправлена" : "Черновик"}</td>
      <td className="p-3"><button type="button" onClick={() => setOpenedMemoId(item.id)} className="text-blue-700 underline">Открыть</button></td>
    </tr>;
  }

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-5">
      <DocumentsSubnav active="memos" />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-zinc-600 dark:text-zinc-400">Внутренние докладные записки и их связи.</p>
        <div className="flex items-center gap-3">
          <Link href="/profile/documents/memos/tasks" className="text-blue-700 underline">Мои поручения</Link>
          <Link href="/profile/documents/memos/new" className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white">+ Создать</Link>
        </div>
      </div>
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Папки записок">
        {boxes.map(item => <button key={item.id} type="button" role="tab" aria-selected={box === item.id}
          onClick={() => setBox(item.id)} className={box === item.id
            ? "rounded-lg bg-blue-100 px-3 py-2 text-sm font-semibold text-blue-900"
            : "rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700"}>{item.label}</button>)}
      </div>
      <input aria-label="Поиск по теме записки" value={query} onChange={event => setQuery(event.target.value)}
             placeholder="Поиск по теме или участнику" className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {loading ? <p>Загрузка…</p> : !hasRows ? <p>Записок в этой папке нет.</p> :
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
          <table className="w-full text-left text-sm">
            <thead><tr className="bg-zinc-50 dark:bg-zinc-900">
              <th className="p-3">Тема</th><th className="p-3">Автор</th><th className="p-3">Адресат</th>
              <th className="p-3">Отправлена</th><th className="p-3">Статус</th><th className="p-3">Действие</th>
            </tr></thead>
            {box === "all" ? chains.map(chain => <tbody key={chain.root.id} data-testid={`memo-chain-${chain.root.id}`}>
              <tr className="border-t border-zinc-200 bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900">
                <th colSpan={6} scope="rowgroup" className="px-3 py-2 text-left font-semibold">Цепочка № {chain.root.id}</th>
              </tr>
              {chain.memos.map(memoRow)}
            </tbody>) : <tbody>{visible.map(memoRow)}</tbody>}
          </table>
        </div>}
      {openedMemoId !== null && <MemoReviewPanel memoId={openedMemoId} onClose={() => setOpenedMemoId(null)} />}
    </div>
  </PositionCabinetSectionShell>;
}
