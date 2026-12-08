"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { loadWithTimeout } from "@/lib/loadWithTimeout";
import { getPendingMemoOrderApprovals, type PendingMemoOrderApproval } from "@/app/directory/operational-orders/_lib/memoOrderApi";
import DocumentsSubnav from "../_components/DocumentsSubnav";

export default function PendingApprovalsPageClient() {
  const [items, setItems] = useState<PendingMemoOrderApproval[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  const reload = useCallback(() => setRetry(value => value + 1), []);
  useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    loadWithTimeout(getPendingMemoOrderApprovals(), "Не удалось загрузить проекты на согласование")
      .then(result => { if (live) setItems(result.items); })
      .catch(cause => { if (live) setError(cause instanceof Error ? cause.message : "Не удалось загрузить проекты на согласование."); })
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
      <DocumentsSubnav active="approvals" />
      <h2 className="text-xl font-semibold">На согласование</h2>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">Проекты, по которым сейчас ожидается ваша виза.</p>
      {error && <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-red-700">
        <span>{error}</span><button type="button" className="underline" onClick={reload}>Повторить</button>
      </div>}
      {loading ? <p>Загрузка…</p> : items.length === 0 ? <p>Проектов, ожидающих вашей визы, нет.</p> :
        <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
          <table className="w-full text-left text-sm">
            <thead><tr className="bg-zinc-50 dark:bg-zinc-900"><th className="p-3">Проект</th>
              <th className="p-3">Ответственный за подготовку</th><th className="p-3">Действие</th></tr></thead>
            <tbody>{items.map(item => <tr key={item.workspace_id} className="border-t border-zinc-200 dark:border-zinc-700">
              <td className="p-3"><span className="font-medium">Проект приказа № {item.workspace_id}</span>
                <span className="mt-1 block">{item.title}</span></td>
              <td className="p-3">{item.preparer_name}<span className="mt-1 block text-xs text-zinc-500">Версия материалов {item.material_version_no}</span></td>
              <td className="p-3"><Link className="text-blue-700 underline"
                href={`/directory/operational-orders/workspaces/${item.workspace_id}?round=${item.round_id}`}>Открыть актуальный раунд</Link></td>
            </tr>)}</tbody>
          </table>
        </div>}
    </div>
  </PositionCabinetSectionShell>;
}
