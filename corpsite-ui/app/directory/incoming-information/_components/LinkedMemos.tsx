"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { listLinkedMemos } from "../_lib/api.client";

type Memo = { id: number; subject: string; status: string; author_name: string; recipient_name: string };

export default function LinkedMemos({ incomingDocumentId }: { incomingDocumentId: number }) {
  const [items, setItems] = useState<Memo[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    listLinkedMemos(incomingDocumentId).then(result => { if (live) setItems(result.items); })
      .catch(() => { if (live) setError("Не удалось загрузить связанные записки."); });
    return () => { live = false; };
  }, [incomingDocumentId]);
  return <section className="space-y-3 rounded-xl border p-4 dark:border-zinc-800">
    <h2 className="font-semibold">Связанные докладные записки</h2>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {items.length ? <ul className="space-y-2 text-sm">{items.map(memo => <li key={memo.id}>
      <Link href={`/profile/documents/memos/${memo.id}`} className="text-blue-700 underline">{memo.subject}</Link>
      <span className="ml-2 text-zinc-500">{memo.status === "SUBMITTED" ? "Отправлена" : "Черновик"} · {memo.author_name}</span>
    </li>)}</ul> : !error && <p className="text-sm text-zinc-500">Доступных записок пока нет.</p>}
    <Link href={`/profile/documents/memos/new?incoming_document_id=${incomingDocumentId}`}
      className="inline-block rounded border border-blue-700 px-3 py-2 text-sm text-blue-700">Создать докладную по письму</Link>
  </section>;
}
