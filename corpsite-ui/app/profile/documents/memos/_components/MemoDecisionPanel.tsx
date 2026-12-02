"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  getSourceMemoDecision, memoOrderStatusLabel,
  type SourceMemoDecision,
} from "../_lib/memoApi.client";

const resultLabels = {
  LETTER_DRAFT: "Открыть проект письма",
  REGULATION_DRAFT: "Открыть положение",
  ORDER_DRAFT: "Открыть проект приказа",
};

export default function MemoDecisionPanel({ memoId }: { memoId: number }) {
  const [decision, setDecision] = useState<SourceMemoDecision | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let live = true;
    getSourceMemoDecision(memoId)
      .then(value => { if (live) setDecision(value); })
      .catch(() => { if (live) setError(true); });
    return () => { live = false; };
  }, [memoId]);

  return <section className="space-y-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-700">
    <h3 className="text-lg font-semibold">Решение по записке</h3>
    {error ? <p role="alert" className="text-sm text-red-700">Не удалось загрузить решение.</p>
      : !decision ? <p className="text-sm">Загрузка…</p>
        : decision.tasks.length === 0
          ? <p className="text-sm text-zinc-500">Адресованных вам поручений пока нет.</p>
          : decision.tasks.map(task => <div key={task.id}
              className="space-y-2 rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-700">
              <p className="font-semibold">Поручение № {task.ordinal} · {task.status === "DONE" ? "Завершено" : "В работе"}</p>
              <p className="whitespace-pre-wrap">{task.instruction}</p>
              <Link href={`/profile/documents/memos/tasks/${task.id}`} className="text-blue-700 underline">
                Открыть поручение
              </Link>
              {(task.results || []).map(result => <p key={result.id}>
                <Link href={`/profile/documents/memos/results/${result.id}`} className="text-blue-700 underline">
                  {resultLabels[result.kind]}
                </Link>
              </p>)}
              {(task.results || []).filter(result => result.kind === "ORDER_DRAFT" &&
                result.order_document_id && ["REGISTERED", "PUBLISHED"].includes(result.order_status || ""))
                .map(result => <p key={`order-${result.id}`}>
                  <Link href={`/directory/operational-orders/documents/${result.order_document_id}`}
                    className="text-blue-700 underline">Открыть приказ</Link>
                  {" · "}Статус приказа: {memoOrderStatusLabel(result.order_status)}
                  {result.registration_number ? ` · № ${result.registration_number}` : ""}
                </p>)}
            </div>)}
  </section>;
}
