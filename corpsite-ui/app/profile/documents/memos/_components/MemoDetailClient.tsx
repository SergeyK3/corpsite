"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "../../_components/DocumentsSubnav";
import { downloadMemoAttachment, getMemo, removeMemoAttachment, replaceMemoAttachment,
  submitMemo, type MemoDetail } from "../_lib/memoApi.client";
import MemoResolutionPanel from "./MemoResolutionPanel";
import MemoDecisionPanel from "./MemoDecisionPanel";

export default function MemoDetailClient() {
  const params = useParams();
  const id = Number(params.memoId);
  const [memo, setMemo] = useState<MemoDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    getMemo(id).then(result => { if (live) { setMemo(result); setError(""); } })
      .catch(() => { if (live) setError("Записка недоступна или доступ отозван."); });
    return () => { live = false; };
  }, [id]);

  async function submit() {
    setBusy(true);
    try { setMemo(await submitMemo(id)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось отправить записку."); }
    finally { setBusy(false); }
  }

  async function replace(file: File | null) {
    if (!file) return;
    setBusy(true); setError("");
    try { setMemo(await replaceMemoAttachment(id, file)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось сохранить вложение."); }
    finally { setBusy(false); }
  }

  async function remove() {
    setBusy(true); setError("");
    try { setMemo(await removeMemoAttachment(id)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось убрать вложение."); }
    finally { setBusy(false); }
  }

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-5">
      <DocumentsSubnav active="memos" />
      <Link href="/profile/documents/memos" className="text-sm text-blue-700 underline">К запискам</Link>
      {error ? <p role="alert" className="text-red-700">{error}</p> : !memo ? <p>Загрузка…</p> : <>
        <div>
          <p className="text-sm text-zinc-500">Докладная записка № {memo.id} · {memo.status === "SUBMITTED" ? "Отправлена" : "Черновик"}</p>
          <h2 className="mt-2 text-xl font-semibold">{memo.subject}</h2>
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="font-medium">От</dt><dd>{memo.author_name}, {memo.author_position}, {memo.author_unit}</dd>
          <dt className="font-medium">Кому</dt><dd>{memo.recipient_name}, {memo.recipient_position}</dd>
          <dt className="font-medium">Отправлена</dt><dd>{memo.submitted_at ? new Date(memo.submitted_at).toLocaleString("ru-RU") : "—"}</dd>
        </dl>
        <div className="whitespace-pre-wrap rounded-lg border border-zinc-200 p-4 text-sm dark:border-zinc-700">{memo.body}</div>
        <section className="space-y-2 rounded-lg border p-4 text-sm dark:border-zinc-700">
          <h3 className="font-medium">Вложение</h3>
          {memo.attachment ? <div className="flex flex-wrap items-center gap-3">
            <span>{memo.attachment.file_name}</span>
            <button type="button" onClick={() => void downloadMemoAttachment(id, memo.attachment!.file_name)
              .catch(() => setError("Вложение недоступно или доступ отозван."))}
              className="text-blue-700 underline">Скачать Word-файл</button>
            {memo.can_submit && <button type="button" disabled={busy} onClick={() => void remove()}
              className="text-blue-700 underline disabled:opacity-50">Убрать</button>}
          </div> : <p className="text-zinc-500">Файл не прикреплён.</p>}
          {memo.can_submit && <div><label htmlFor="memo-replace-file" className="block font-medium">
            {memo.attachment ? "Заменить Word-файл" : "Прикрепить Word-файл"}</label>
            <input id="memo-replace-file" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              disabled={busy} onChange={event => { void replace(event.target.files?.[0] || null); event.target.value = ""; }}
              className="mt-1 block w-full" /></div>}
        </section>
        {memo.parent && <p className="text-sm">Основание: <Link href={`/profile/documents/memos/${memo.parent.id}`}
          className="text-blue-700 underline">{memo.parent.subject}</Link></p>}
        {memo.incoming_document_id && <p className="text-sm">Входящее письмо: <Link
          href={`/directory/incoming-information/documents/${memo.incoming_document_id}`}
          className="text-blue-700 underline">{memo.incoming_registration_number || `№ ${memo.incoming_document_id}`}</Link></p>}
        <div className="flex flex-wrap gap-3">
          {memo.can_submit && <button type="button" disabled={busy} onClick={() => void submit()}
            className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">Отправить</button>}
          {memo.can_link && <Link href={`/profile/documents/memos/new?parent=${memo.id}`}
            className="rounded-lg border border-blue-700 px-4 py-2 text-sm text-blue-700">Создать связанную записку</Link>}
        </div>
        {memo.parent_memo_id === null && <MemoDecisionPanel memoId={id} />}
        <MemoResolutionPanel memoId={id} />
      </>}
    </div>
  </PositionCabinetSectionShell>;
}
