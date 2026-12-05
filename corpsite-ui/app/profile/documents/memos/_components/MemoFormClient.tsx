"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "../../_components/DocumentsSubnav";
import { getIncomingDocument } from "@/app/directory/incoming-information/_lib/api.client";
import { createMemo, createMemoWithAttachment, getMemo, listMemoRecipients, submitMemo, type MemoRecipient } from "../_lib/memoApi.client";

export default function MemoFormClient() {
  const router = useRouter();
  const [recipients, setRecipients] = useState<MemoRecipient[]>([]);
  const [recipientQuery, setRecipientQuery] = useState("");
  const [recipientId, setRecipientId] = useState("");
  const [selectedRecipient, setSelectedRecipient] = useState<MemoRecipient | null>(null);
  const [searchingRecipient, setSearchingRecipient] = useState(false);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [parentId, setParentId] = useState<number | null>(null);
  const [parentSubject, setParentSubject] = useState("");
  const [incomingId, setIncomingId] = useState<number | null>(null);
  const [incomingNumber, setIncomingNumber] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const recipientInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let live = true;
    if (!searchingRecipient || !recipientQuery.trim()) { setRecipients([]); return; }
    const timeout = window.setTimeout(() => {
      listMemoRecipients(recipientQuery).then(result => { if (live) setRecipients(result.items); })
        .catch(() => { if (live) setError("Не удалось загрузить адресатов."); });
    }, 200);
    return () => { live = false; window.clearTimeout(timeout); };
  }, [recipientQuery, searchingRecipient]);

  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("parent");
    const id = Number(raw);
    if (!raw || !Number.isInteger(id) || id < 1) return;
    setParentId(id);
    getMemo(id).then(memo => setParentSubject(memo.subject))
      .catch(() => setError("Связанная записка недоступна."));
  }, []);

  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("incoming_document_id");
    const id = Number(raw);
    if (!raw || !Number.isSafeInteger(id) || id < 1) return;
    setIncomingId(id);
    getIncomingDocument(id).then(source => {
      if (source.document_type_code !== "LETTER") throw new Error("Source is not a letter");
      setIncomingNumber(source.registration_number);
    }).catch(() => setError("Входящее письмо недоступно."));
  }, []);

  async function save(send: boolean) {
    if (!recipientId) { setError("Выберите адресата."); recipientInput.current?.focus(); return; }
    if (!subject.trim()) { setError("Заполните поле «Тема»."); return; }
    if (!body.trim()) { setError("Заполните поле «Текст»."); return; }
    if (parentId && !parentSubject) { setError("Связанная записка недоступна."); return; }
    if (incomingId && !incomingNumber) { setError("Входящее письмо недоступно."); return; }
    setBusy(true);
    setError("");
    try {
      const payload = { recipient_user_id: Number(recipientId), subject: subject.trim(),
        body: body.trim(), ...(parentId ? { parent_memo_id: parentId } : {}),
        ...(incomingId ? { incoming_document_id: incomingId } : {}) };
      const draft = file ? await createMemoWithAttachment(payload, file) : await createMemo(payload);
      if (send) await submitMemo(draft.id);
      router.push(`/profile/documents/memos/${draft.id}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось сохранить записку.");
    } finally {
      setBusy(false);
    }
  }

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-5">
      <DocumentsSubnav active="memos" />
      <Link href="/profile/documents/memos" className="text-sm text-blue-700 underline">К запискам</Link>
      <h2 className="text-xl font-semibold">Новая докладная записка</h2>
      {parentId && <p className="rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-900">
        Связана с запиской № {parentId}: {parentSubject || "Загрузка…"}
      </p>}
      {incomingId && <p className="rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-900">
        Основание: входящее письмо {incomingNumber || "Загрузка…"}
      </p>}
      <div className="space-y-2">
        <label htmlFor="memo-recipient-query" className="block text-sm font-medium">Адресат</label>
        <input ref={recipientInput} id="memo-recipient-query" value={recipientQuery}
          onFocus={() => { if (!selectedRecipient) setSearchingRecipient(true); }} onChange={event => {
          setRecipientQuery(event.target.value); setRecipientId(""); setSelectedRecipient(null);
          setSearchingRecipient(true); setError("");
        }} placeholder="Начните вводить имя или фамилию, например Ораз"
          className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
        {selectedRecipient && <p className="text-sm text-blue-800">Выбран: {selectedRecipient.full_name} · {selectedRecipient.position_name} · {selectedRecipient.unit_name}{" "}
          <button type="button" onClick={() => {
            setRecipientId(""); setSelectedRecipient(null); setRecipientQuery(""); setRecipients([]);
            setSearchingRecipient(true); setError(""); recipientInput.current?.focus();
          }} className="ml-2 underline">Изменить адресата</button></p>}
        {searchingRecipient && recipientQuery.trim() && <div role="listbox" aria-label="Результаты поиска адресата" className="max-h-52 overflow-auto rounded-lg border dark:border-zinc-700">
          {recipients.map(person => <button type="button" role="option" aria-selected={recipientId === String(person.user_id)}
            key={person.user_id} onClick={() => {
              setRecipientId(String(person.user_id)); setSelectedRecipient(person);
              setRecipientQuery(person.full_name); setSearchingRecipient(false); setError("");
            }}
            className="block w-full border-b px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800">
            {person.full_name} · {person.position_name} · {person.unit_name}
          </button>)}
          {!recipients.length && <p className="px-3 py-2 text-sm text-zinc-500">Адресаты не найдены</p>}
        </div>}
      </div>
      <div className="space-y-2">
        <label htmlFor="memo-subject" className="block text-sm font-medium">Тема</label>
        <input id="memo-subject" value={subject} onChange={event => { setSubject(event.target.value); setError(""); }} maxLength={300}
          className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
      </div>
      <div className="space-y-2">
        <label htmlFor="memo-body" className="block text-sm font-medium">Текст</label>
        <textarea id="memo-body" value={body} onChange={event => { setBody(event.target.value); setError(""); }} rows={12} maxLength={20000}
          className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
      </div>
      <div className="space-y-2">
        <label htmlFor="memo-word-file" className="block text-sm font-medium">Прикрепить Word-файл</label>
        <input ref={fileInput} id="memo-word-file" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={event => {
            const next = event.target.files?.[0] || null;
            if (next && !next.name.toLowerCase().endsWith(".docx")) {
              setError("Выберите файл .docx."); event.target.value = ""; return;
            }
            setFile(next); setError("");
          }} className="block w-full text-sm" />
        {file && <p className="text-sm">Выбран файл: {file.name} <button type="button"
          onClick={() => { setFile(null); setError(""); if (fileInput.current) fileInput.current.value = ""; }}
          className="ml-2 text-blue-700 underline">Убрать</button></p>}
      </div>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={busy} onClick={() => void save(false)}
          className="rounded-lg border border-zinc-300 px-4 py-2 text-sm disabled:opacity-50">Сохранить черновик</button>
        <button type="button" disabled={busy} onClick={() => void save(true)}
          className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">Отправить</button>
      </div>
    </div>
  </PositionCabinetSectionShell>;
}
