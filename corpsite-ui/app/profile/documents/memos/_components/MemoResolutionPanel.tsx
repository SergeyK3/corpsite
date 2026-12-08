"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  createMemoResolution, createMemoResolutionWithAttachment, downloadMemoResolutionAttachment,
  getMemoResolution, listMemoRecipients,
  memoOrderStatusLabel,
  type MemoRecipient, type MemoResolution, type MemoResolutionInput,
} from "../_lib/memoApi.client";

const empty: MemoResolutionInput = {
  resolution_text: "",
  task1_responsible_user_id: 0,
  task1_collaborator_role_text: "Юрист",
  task1_instruction: "",
  task2_responsible_user_id: 0,
  task2_collaborator_user_id: 0,
  task2_instruction: "",
  task2_due_date: null,
};

const resultLabels = {
  LETTER_DRAFT: "Проект письма",
  REGULATION_DRAFT: "Временное положение",
  ORDER_DRAFT: "Проект приказа",
};

export default function MemoResolutionPanel({ memoId, onSaved }: { memoId: number; onSaved?: () => void }) {
  const [resolution, setResolution] = useState<MemoResolution | null>(null);
  const [recipients, setRecipients] = useState<MemoRecipient[]>([]);
  const [form, setForm] = useState<MemoResolutionInput>(empty);
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [file, setFile] = useState<File | null>(null);

  useEffect(() => {
    let live = true;
    getMemoResolution(memoId).then(value => { if (live) setResolution(value); })
      .catch(() => { if (live) setError("Не удалось загрузить резолюцию."); });
    return () => { live = false; };
  }, [memoId]);

  useEffect(() => {
    if (!showForm) return;
    let live = true;
    listMemoRecipients().then(value => { if (live) setRecipients(value.items); })
      .catch(() => { if (live) setError("Не удалось загрузить сотрудников."); });
    return () => { live = false; };
  }, [showForm]);

  function set<K extends keyof MemoResolutionInput>(key: K, value: MemoResolutionInput[K]) {
    setForm(current => ({ ...current, [key]: value }));
  }

  async function save() {
    if (!form.resolution_text.trim() || !form.task1_instruction.trim() || !form.task2_instruction.trim()
      || !form.task1_responsible_user_id || !form.task2_responsible_user_id
      || !form.task2_collaborator_user_id || !form.task1_collaborator_role_text.trim()) {
      setError("Заполните текст резолюции, оба поручения и исполнителей.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const saved = file ? await createMemoResolutionWithAttachment(memoId, form, file)
        : await createMemoResolution(memoId, form);
      setResolution(saved);
      setShowForm(false);
      onSaved?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось сохранить резолюцию.");
    } finally { setBusy(false); }
  }

  if (!resolution && !error) return <p className="text-sm">Загрузка резолюции…</p>;
  if (resolution && !resolution.id && !resolution.can_resolve) return null;
  return <section className="space-y-4 rounded-lg border border-zinc-200 p-4 dark:border-zinc-700">
    <h3 className="text-lg font-semibold">Резолюция и поручения</h3>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {resolution?.id ? <>
      <p className="whitespace-pre-wrap text-sm">{resolution.resolution_text}</p>
      {resolution.attachment && <p className="text-sm">Вложение резолюции: {resolution.attachment.file_name}{" "}
        <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoResolutionAttachment(memoId, resolution.attachment!.file_name)
          .catch(() => setError("Вложение резолюции недоступно."))}>Скачать DOCX</button></p>}
      <div className="grid gap-3">
        {resolution.tasks.map(task => <div key={task.id} className="rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-700">
          <p className="font-semibold">Поручение № {task.ordinal}: {task.status === "DONE" ? "Завершено" : "В работе"}</p>
          <p className="mt-1 whitespace-pre-wrap">{task.instruction}</p>
          <p className="mt-1">Ответственный: {task.responsible_name}</p>
          <p>Совместно: {task.collaborator_name || task.collaborator_role}</p>
          <p>Срок: {task.due_date ? new Date(`${task.due_date}T12:00:00`).toLocaleDateString("ru-RU") : "не установлен"}</p>
          <Link href={`/profile/documents/memos/tasks/${task.id}`} className="text-blue-700 underline">Открыть поручение</Link>
          {(task.results || []).map(result => <p key={result.id}><Link
            href={`/profile/documents/memos/results/${result.id}`} className="text-blue-700 underline">
            {resultLabels[result.kind]} · проект
          </Link></p>)}
          {(task.results || []).filter(result => result.kind === "ORDER_DRAFT" &&
            result.order_document_id && ["REGISTERED", "PUBLISHED"].includes(result.order_status || ""))
            .map(result => <p key={`order-${result.id}`}><Link
              href={`/directory/operational-orders/documents/${result.order_document_id}`}
              className="text-blue-700 underline">
              Открыть приказ
            </Link>{" · "}Статус приказа: {memoOrderStatusLabel(result.order_status)}
              {result.registration_number ? ` · № ${result.registration_number}` : ""}</p>)}
        </div>)}
      </div>
    </> : resolution?.can_resolve ? <>
      {!showForm ? <button type="button" onClick={() => setShowForm(true)}
        className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white">Наложить резолюцию</button> :
        <div className="space-y-4">
          <div>
            <label htmlFor="memo-resolution-text" className="block text-sm font-medium">Текст резолюции</label>
            <textarea id="memo-resolution-text" value={form.resolution_text} onChange={event => set("resolution_text", event.target.value)}
              rows={5} maxLength={10000} className="mt-1 w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
          </div>
          <div>
            <label htmlFor="memo-resolution-file" className="block text-sm font-medium">Приложить Word-файл к резолюции (необязательно)</label>
            <input id="memo-resolution-file" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              onChange={event => { setFile(event.target.files?.[0] || null); setError(""); }} className="mt-1 block w-full text-sm" />
            {file && <p className="mt-1 text-sm">Выбран файл: {file.name}{" "}
              <button type="button" className="text-blue-700 underline" onClick={() => {
                setFile(null); const input = document.getElementById("memo-resolution-file") as HTMLInputElement | null;
                if (input) input.value = "";
              }}>Убрать</button></p>}
          </div>
          <div className="space-y-2 rounded-lg border border-zinc-200 p-3 dark:border-zinc-700">
            <h4 className="font-semibold">Поручение 1 · срок два календарных дня</h4>
            <label htmlFor="memo-task1-responsible" className="block text-sm">Ответственный</label>
            <select id="memo-task1-responsible" value={form.task1_responsible_user_id}
              onChange={event => set("task1_responsible_user_id", Number(event.target.value))}
              className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900">
              <option value={0}>Выберите сотрудника</option>
              {recipients.map(person => <option key={person.user_id} value={person.user_id}>{person.full_name} · {person.position_name}</option>)}
            </select>
            <label htmlFor="memo-task1-collaborator" className="block text-sm">Совместно с</label>
            <input id="memo-task1-collaborator" value={form.task1_collaborator_role_text}
              onChange={event => set("task1_collaborator_role_text", event.target.value)} maxLength={120}
              className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
            <label htmlFor="memo-task1-instruction" className="block text-sm">Поручение</label>
            <textarea id="memo-task1-instruction" value={form.task1_instruction}
              onChange={event => set("task1_instruction", event.target.value)} rows={3} maxLength={2000}
              className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
          </div>
          <div className="space-y-2 rounded-lg border border-zinc-200 p-3 dark:border-zinc-700">
            <h4 className="font-semibold">Поручение 2</h4>
            <label htmlFor="memo-task2-responsible" className="block text-sm">Ответственный</label>
            <select id="memo-task2-responsible" value={form.task2_responsible_user_id}
              onChange={event => set("task2_responsible_user_id", Number(event.target.value))}
              className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900">
              <option value={0}>Выберите сотрудника</option>
              {recipients.map(person => <option key={person.user_id} value={person.user_id}>{person.full_name} · {person.position_name}</option>)}
            </select>
            <label htmlFor="memo-task2-collaborator" className="block text-sm">Совместно с сотрудником</label>
            <select id="memo-task2-collaborator" value={form.task2_collaborator_user_id}
              onChange={event => set("task2_collaborator_user_id", Number(event.target.value))}
              className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900">
              <option value={0}>Выберите сотрудника</option>
              {recipients.map(person => <option key={person.user_id} value={person.user_id}>{person.full_name} · {person.position_name}</option>)}
            </select>
            <label htmlFor="memo-task2-instruction" className="block text-sm">Поручение</label>
            <textarea id="memo-task2-instruction" value={form.task2_instruction}
              onChange={event => set("task2_instruction", event.target.value)} rows={3} maxLength={2000}
              className="w-full rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
            <label htmlFor="memo-task2-due" className="block text-sm">Срок по решению директора (необязательно)</label>
            <input id="memo-task2-due" type="date" value={form.task2_due_date || ""}
              onChange={event => set("task2_due_date", event.target.value || null)}
              className="rounded-lg border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-900" />
          </div>
          <button type="button" disabled={busy} onClick={() => void save()}
            className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">Сохранить резолюцию и два поручения</button>
        </div>}
    </> : <p className="text-sm text-zinc-500">Резолюция не наложена.</p>}
  </section>;
}
