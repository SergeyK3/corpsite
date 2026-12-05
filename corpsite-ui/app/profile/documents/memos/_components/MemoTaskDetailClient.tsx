"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "../../_components/DocumentsSubnav";
import { completeMemoTask, createOrderWorkspaceFromResult, downloadMemoTaskResult, getMemo, getMemoTask, uploadMemoTaskResult,
  memoOrderStatusLabel, type MemoTask, type MemoTaskResult } from "../_lib/memoApi.client";

const labels: Record<MemoTaskResult["kind"], string> = {
  LETTER_DRAFT: "Проект письма в Минздрав",
  REGULATION_DRAFT: "Проект временного положения",
  ORDER_DRAFT: "Проект производственного приказа",
};

export default function MemoTaskDetailClient() {
  const params = useParams();
  const router = useRouter();
  const id = Number(params.taskId);
  const [task, setTask] = useState<MemoTask | null>(null);
  const [sourceMemo, setSourceMemo] = useState<{ id: number; incoming_document_id?: number | null; incoming_registration_number?: string | null } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState<Partial<Record<MemoTaskResult["kind"], File>>>({});

  useEffect(() => {
    let live = true;
    getMemoTask(id).then(value => {
      if (!live) return;
      setTask(value);
      getMemo(value.memo_id).then(memo => { if (live) setSourceMemo(memo); }).catch(() => {});
    })
      .catch(() => { if (live) setError("Поручение недоступно или доступ отозван."); });
    return () => { live = false; };
  }, [id]);

  async function complete() {
    setBusy(true);
    try {
      setTask(await completeMemoTask(id));
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось завершить поручение.");
    } finally { setBusy(false); }
  }

  async function addResult(kind: MemoTaskResult["kind"]) {
    const file = files[kind];
    if (!file) { setError("Выберите файл DOCX."); return; }
    const related = kind === "ORDER_DRAFT" ? task?.results?.find(item => item.kind === "REGULATION_DRAFT")?.id : undefined;
    if (kind === "ORDER_DRAFT" && !related) {
      setError("Сначала добавьте проект временного положения.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await uploadMemoTaskResult(id, kind, file, related);
      setTask(await getMemoTask(id));
      setFiles(current => ({ ...current, [kind]: undefined }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось сохранить результат.");
    } finally { setBusy(false); }
  }

  async function createOrder(resultId: number) {
    setBusy(true); setError("");
    try {
      const created = await createOrderWorkspaceFromResult(resultId);
      router.push(`/directory/operational-orders/workspaces/${created.workspace_id}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось создать рабочий проект приказа.");
    } finally { setBusy(false); }
  }

  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-5">
      <DocumentsSubnav active="memos" />
      <Link href="/profile/documents/memos/tasks" className="text-sm text-blue-700 underline">К поручениям</Link>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {!task ? (!error && <p>Загрузка…</p>) : <>
        <h2 className="text-xl font-semibold">Поручение № {task.ordinal} по записке № {task.memo_id}</h2>
        {sourceMemo && <p className="flex flex-wrap gap-4 text-sm">
          <Link href={`/profile/documents/memos/${sourceMemo.id}`} className="text-blue-700 underline">Открыть исходную записку № {sourceMemo.id}</Link>
          {sourceMemo.incoming_document_id && <Link href={`/directory/incoming-information/documents/${sourceMemo.incoming_document_id}`}
            className="text-blue-700 underline">Открыть исходное письмо {sourceMemo.incoming_registration_number || `№ ${sourceMemo.incoming_document_id}`}</Link>}
        </p>}
        <p>Статус: {task.status === "DONE" ? "Завершено" : "В работе"}</p>
        <p className="whitespace-pre-wrap rounded-lg border border-zinc-200 p-4 dark:border-zinc-700">{task.instruction}</p>
        <p>Ответственный: {task.responsible_name}</p>
        <p>Совместно: {task.collaborator_name || task.collaborator_role}</p>
        <p>Срок: {task.due_date ? new Date(`${task.due_date}T12:00:00`).toLocaleDateString("ru-RU") : "не установлен"}</p>
        {task.can_complete && <button type="button" disabled={busy} onClick={() => void complete()}
          className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">Завершить поручение</button>}
        <section className="space-y-3 rounded-lg border border-zinc-200 p-4 dark:border-zinc-700">
          <h3 className="font-semibold">Результаты поручения</h3>
          {(task.results || []).map(result => <div key={result.id} className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <Link href={`/profile/documents/memos/results/${result.id}`} className="text-blue-700 underline">
              {labels[result.kind]} · {result.file_name}
            </Link>
            <button type="button" className="text-blue-700 underline"
              onClick={() => void downloadMemoTaskResult(result.id, result.file_name).catch(cause =>
                setError(cause instanceof Error ? cause.message : "Не удалось скачать DOCX."))}>Скачать DOCX</button>
            {result.kind === "ORDER_DRAFT" && result.order_workspace_id &&
              <Link href={`/directory/operational-orders/workspaces/${result.order_workspace_id}`}
                className="text-blue-700 underline">Открыть карточку проекта № {result.order_workspace_id}</Link>}
            {result.kind === "ORDER_DRAFT" && !result.order_workspace_id && task.can_add_result &&
              <button type="button" disabled={busy} onClick={() => void createOrder(result.id)}
                className="rounded border border-blue-700 px-2 py-1 text-sm text-blue-700 disabled:opacity-50">Создать карточку проекта из DOCX</button>}
          </div>)}
          {(task.results || []).filter(result => result.kind === "ORDER_DRAFT" &&
            result.order_document_id && ["REGISTERED", "PUBLISHED"].includes(result.order_status || ""))
            .map(result => <p key={`order-${result.id}`}><Link
              href={`/directory/operational-orders/documents/${result.order_document_id}`}
              className="text-blue-700 underline">
              Открыть приказ
            </Link>{" · "}Статус приказа: {memoOrderStatusLabel(result.order_status)}
              {result.registration_number ? ` · № ${result.registration_number}` : ""}</p>)}
          {task.can_add_result && (task.ordinal === 1
            ? (["LETTER_DRAFT"] as const) : (["REGULATION_DRAFT", "ORDER_DRAFT"] as const))
            .filter(kind => !(task.results || []).some(result => result.kind === kind))
            .map(kind => <div key={kind} className="space-y-2 rounded-lg bg-zinc-50 p-3 dark:bg-zinc-900">
              <label htmlFor={`memo-result-${kind}`} className="block text-sm font-medium">{labels[kind]}</label>
              <input id={`memo-result-${kind}`} type="file" accept=".docx" className="block text-sm"
                onChange={event => setFiles(current => ({ ...current,
                  [kind]: event.target.files?.[0] }))} />
              <button type="button" disabled={busy || (kind === "ORDER_DRAFT" && !(task.results || []).some(result => result.kind === "REGULATION_DRAFT"))}
                onClick={() => void addResult(kind)}
                className="rounded-lg border border-blue-700 px-3 py-2 text-sm text-blue-700 disabled:opacity-50">
                Сохранить проект
              </button>
            </div>)}
        </section>
      </>}
    </div>
  </PositionCabinetSectionShell>;
}
