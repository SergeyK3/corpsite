"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  completeMemoTask, createOrderWorkspaceFromResult, downloadMemoAttachment, downloadMemoResolutionAttachment,
  downloadMemoTaskResult, getMemoReviewChain, uploadMemoTaskResult,
  type MemoDetail, type MemoReviewChain, type MemoTask, type MemoTaskResult,
} from "../_lib/memoApi.client";
import MemoResolutionPanel from "./MemoResolutionPanel";

const resultNames: Record<MemoTaskResult["kind"], string> = {
  LETTER_DRAFT: "Проект письма в Минздрав",
  REGULATION_DRAFT: "Временное положение",
  ORDER_DRAFT: "Проект производственного приказа",
};

const orderStatuses: Record<string, string> = {
  CREATED: "Создан", READY_FOR_SIGNING: "Готов к подписанию", SIGNED: "Подписан",
  REGISTERED: "Зарегистрирован", PUBLISHED: "Опубликован",
};

function date(value: string | null | undefined) {
  return value ? new Date(value).toLocaleString("ru-RU") : "Не указана";
}

function MemoStage({ memo, label, selected }: { memo: MemoDetail; label: string; selected: boolean }) {
  const [error, setError] = useState("");
  return <section className={`rounded-xl border p-4 ${selected ? "border-blue-600 bg-blue-50 dark:bg-blue-950/30" : "border-zinc-200 dark:border-zinc-700"}`}
    aria-current={selected ? "step" : undefined} data-testid={`memo-review-memo-${memo.id}`}>
    <p className="text-xs font-semibold uppercase tracking-wide text-zinc-500">{label}{selected ? " · Открыта из списка" : ""}</p>
    <h3 className="mt-1 font-semibold">Записка № {memo.id} · {memo.subject}</h3>
    <p className="mt-1 text-sm">{memo.author_name} → {memo.recipient_name}</p>
    <p className="text-sm text-zinc-600 dark:text-zinc-400">{date(memo.submitted_at || memo.created_at)} · {memo.status === "SUBMITTED" ? "Отправлена" : "Черновик"}</p>
    <details className="mt-3" open={selected}>
      <summary className="cursor-pointer text-sm text-blue-700">Текст и вложение</summary>
      <p className="mt-2 whitespace-pre-wrap rounded-lg border p-3 text-sm dark:border-zinc-700">{memo.body}</p>
      {memo.attachment ? <p className="mt-2 text-sm">{memo.attachment.file_name}{" "}
        <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoAttachment(memo.id, memo.attachment!.file_name)
          .catch(() => setError("Не удалось открыть вложение записки."))}>Скачать DOCX</button></p>
        : <p className="mt-2 text-sm text-zinc-500">Вложение отсутствует.</p>}
      {error && <p role="alert" className="mt-1 text-sm text-red-700">{error}</p>}
    </details>
    {memo.director_continuations?.length ? <div className="mt-3 space-y-2">
      {memo.director_continuations.map(continuation => <p key={continuation.id} className="text-sm">
        {continuation.status === "DRAFT" ? "Черновик" : "Записка"} директору № {continuation.id}: {continuation.subject}{" "}
        <Link href={`/profile/documents/memos/${continuation.id}`} className="text-blue-700 underline">Открыть</Link>
      </p>)}
    </div> : memo.can_forward_to_director && <Link href={`/profile/documents/memos/new?parent=${memo.id}`}
      className="mt-3 inline-block rounded border border-blue-700 px-3 py-2 text-sm text-blue-700">Создать связанную записку директору</Link>}
  </section>;
}

function TaskStage({ task, refresh }: { task: MemoTask; refresh: () => Promise<void> }) {
  const [files, setFiles] = useState<Partial<Record<MemoTaskResult["kind"], File>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const kinds: MemoTaskResult["kind"][] = task.ordinal === 1
    ? ["LETTER_DRAFT"] : ["REGULATION_DRAFT", "ORDER_DRAFT"];

  async function add(kind: MemoTaskResult["kind"]) {
    const file = files[kind];
    if (!file) { setError("Выберите DOCX для результата."); return; }
    const related = kind === "ORDER_DRAFT" ? task.results?.find(item => item.kind === "REGULATION_DRAFT")?.id : undefined;
    if (kind === "ORDER_DRAFT" && !related) { setError("Сначала добавьте временное положение."); return; }
    setBusy(true); setError("");
    try {
      await uploadMemoTaskResult(task.id, kind, file, related);
      setFiles(current => ({ ...current, [kind]: undefined }));
      await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось добавить результат."); }
    finally { setBusy(false); }
  }

  async function complete() {
    setBusy(true); setError("");
    try { await completeMemoTask(task.id); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось завершить поручение."); }
    finally { setBusy(false); }
  }

  async function createOrder(resultId: number) {
    setBusy(true); setError("");
    try { await createOrderWorkspaceFromResult(resultId); await refresh(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось создать рабочий проект приказа."); }
    finally { setBusy(false); }
  }

  return <section className="rounded-xl border border-zinc-200 p-4 dark:border-zinc-700" data-testid={`memo-review-task-${task.ordinal}`}>
    <p className="text-xs font-semibold uppercase tracking-wide text-zinc-500">Поручение {task.ordinal}</p>
    <h3 className="mt-1 font-semibold">{task.ordinal === 1 ? "Письмо в Минздрав" : "Временное положение и приказ"}</h3>
    <p className="mt-1 whitespace-pre-wrap text-sm">{task.instruction}</p>
    <p className="mt-2 text-sm">Ответственный: {task.responsible_name}</p>
    <p className="text-sm">Совместно: {task.collaborator_name || task.collaborator_role || "не указано"}</p>
    <p className="text-sm">Создано: {date(task.created_at)} · Срок: {task.due_date ? date(`${task.due_date}T12:00:00`) : "Не указан"}</p>
    <p className="text-sm">Статус: {task.status === "DONE" ? "Завершено" : "В работе"}</p>
    <div className="mt-3 space-y-2">
      {(task.results || []).map(result => <div key={result.id} className="rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-900">
        <p className="font-medium">{resultNames[result.kind]} · № {result.id} · {result.status === "DRAFT" ? "Проект" : result.status}</p>
        <p className="text-zinc-600 dark:text-zinc-400">Добавлен: {date(result.created_at)}</p>
        <p>{result.file_name}{" "}<button type="button" className="text-blue-700 underline"
          onClick={() => void downloadMemoTaskResult(result.id, result.file_name)
            .catch(() => setError("Не удалось открыть результат."))}>Скачать DOCX</button></p>
        {result.order_document_id && <p className="mt-1">Производственный приказ{" "}
          <Link href={`/directory/operational-orders/documents/${result.order_document_id}`}
            className="text-blue-700 underline">открыть карточку</Link>
          {result.registration_number ? ` · № ${result.registration_number}` : ""}
          {` · ${orderStatuses[result.order_status || ""] || result.order_status || "Статус не указан"}`}</p>}
        {result.kind === "ORDER_DRAFT" && result.order_workspace_id && !result.order_document_id &&
          <p className="mt-1">Производственный приказ · Рабочий проект ·{" "}
            <Link href={`/directory/operational-orders/workspaces/${result.order_workspace_id}`}
              className="text-blue-700 underline">открыть карточку</Link></p>}
        {result.kind === "ORDER_DRAFT" && !result.order_workspace_id && task.can_add_result &&
          <button type="button" disabled={busy} onClick={() => void createOrder(result.id)}
            className="mt-2 rounded border border-blue-700 px-3 py-1 text-blue-700 disabled:opacity-50">Создать рабочий проект приказа</button>}
      </div>)}
      {task.can_add_result && kinds.filter(kind => !(task.results || []).some(item => item.kind === kind))
        .map(kind => <div key={kind} className="rounded-lg border p-3 text-sm dark:border-zinc-700">
          <label htmlFor={`memo-review-result-${task.id}-${kind}`} className="block font-medium">{resultNames[kind]}</label>
          <input id={`memo-review-result-${task.id}-${kind}`} type="file" accept=".docx" className="mt-1 block"
            onChange={event => setFiles(current => ({ ...current, [kind]: event.target.files?.[0] }))} />
          <button type="button" disabled={busy || (kind === "ORDER_DRAFT" && !(task.results || []).some(item => item.kind === "REGULATION_DRAFT"))}
            onClick={() => void add(kind)} className="mt-2 rounded border border-blue-700 px-3 py-1 text-blue-700 disabled:opacity-50">Добавить результат</button>
        </div>)}
    </div>
    {task.can_complete && <button type="button" disabled={busy} onClick={() => void complete()}
      className="mt-3 rounded bg-blue-700 px-3 py-2 text-sm text-white disabled:opacity-50">Завершить поручение {task.ordinal}</button>}
    {error && <p role="alert" className="mt-2 text-sm text-red-700">{error}</p>}
  </section>;
}

export default function MemoReviewPanel({ memoId, onClose }: { memoId: number; onClose: () => void }) {
  const [chain, setChain] = useState<MemoReviewChain | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const refresh = useCallback(async () => {
    try { setChain(await getMemoReviewChain(memoId)); setError(""); }
    catch { setError("Ход рассмотрения недоступен или доступ отозван."); }
    finally { setLoading(false); }
  }, [memoId]);

  useEffect(() => { setLoading(true); void refresh(); }, [refresh]);

  return <div className="fixed inset-0 z-50 flex justify-end bg-black/50"
    onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
    <aside role="dialog" aria-modal="true" aria-label="Ход рассмотрения"
      className="flex h-full w-full max-w-4xl flex-col overflow-y-auto bg-white p-5 shadow-xl dark:bg-zinc-950">
      <div className="flex items-start justify-between gap-4">
        <h2 className="text-xl font-semibold">Ход рассмотрения</h2>
        <button type="button" onClick={onClose} className="rounded border px-3 py-1 text-sm dark:border-zinc-700">Закрыть</button>
      </div>
      {loading && <p role="status" className="mt-5">Загрузка цепочки…</p>}
      {error && <p role="alert" className="mt-5 text-red-700">{error}</p>}
      {chain && <div className="mt-5 space-y-4">
        <MemoStage memo={chain.source} label="1. Исходная докладная" selected={chain.opened_memo_id === chain.source.id} />
        {chain.linked_memo ? <MemoStage memo={chain.linked_memo}
          label={chain.linked_stage_kind === "director_handoff" ? "2. Записка директору" : "2. Связанная записка"}
          selected={chain.opened_memo_id === chain.linked_memo.id} />
          : <section className="rounded-xl border border-dashed p-4 text-sm dark:border-zinc-700">
            2. Связанная записка · {chain.linked_restricted ? "Содержимое недоступно по вашим правам" : "Ещё не создана"}
          </section>}
        {(chain.linked_stage_kind === "director_handoff" || chain.resolution?.id || chain.can_resolve || chain.tasks.length > 0) &&
        <section className="rounded-xl border border-zinc-200 p-4 dark:border-zinc-700" data-testid="memo-review-resolution-stage">
          <p className="text-xs font-semibold uppercase tracking-wide text-zinc-500">3. Резолюция директора</p>
          {chain.resolution?.id ? <>
            <p className="mt-1 text-sm">№ {chain.resolution.id} · {chain.linked_memo?.recipient_name || "Директор"} · {date(chain.resolution.created_at)} · Наложена</p>
            <details className="mt-2"><summary className="cursor-pointer text-sm text-blue-700">Текст и вложение резолюции</summary>
              <p className="mt-2 whitespace-pre-wrap text-sm">{chain.resolution.resolution_text}</p>
              {chain.resolution.attachment && <p className="mt-2 text-sm">{chain.resolution.attachment.file_name}{" "}
                <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoResolutionAttachment(chain.linked_memo!.id, chain.resolution!.attachment!.file_name)
                  .catch(() => setError("Не удалось открыть вложение резолюции."))}>Скачать DOCX</button></p>}
            </details>
          </> : chain.can_resolve && chain.linked_memo ? <MemoResolutionPanel memoId={chain.linked_memo.id} onSaved={() => void refresh()} />
            : <p className="mt-1 text-sm text-zinc-500">{chain.linked_restricted ? "Содержимое недоступно по вашим правам" : "Резолюция ещё не наложена"}</p>}
          <div className="mt-4 space-y-3" aria-label="Поручения по резолюции">
            {chain.tasks.length ? chain.tasks.map(task => <TaskStage key={task.id} task={task} refresh={refresh} />)
              : <p className="rounded-xl border border-dashed p-4 text-sm dark:border-zinc-700">Поручения ещё не созданы или недоступны по вашим правам.</p>}
          </div>
        </section>}
      </div>}
    </aside>
  </div>;
}
