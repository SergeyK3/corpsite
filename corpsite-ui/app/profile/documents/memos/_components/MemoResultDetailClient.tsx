"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "../../_components/DocumentsSubnav";
import { downloadMemoTaskResult, getMemoTaskResult, memoOrderStatusLabel,
  type MemoTaskResult } from "../_lib/memoApi.client";

const labels: Record<MemoTaskResult["kind"], string> = {
  LETTER_DRAFT: "Проект письма в Минздрав",
  REGULATION_DRAFT: "Проект временного положения",
  ORDER_DRAFT: "Проект производственного приказа",
};

export default function MemoResultDetailClient() {
  const params = useParams();
  const id = Number(params.resultId);
  const [result, setResult] = useState<MemoTaskResult | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getMemoTaskResult(id).then(value => { if (live) setResult(value); })
      .catch(() => { if (live) setError("Результат недоступен или доступ отозван."); });
    return () => { live = false; };
  }, [id]);

  return <PositionCabinetSectionShell title="Документы"><div className="space-y-5">
    <DocumentsSubnav active="memos" />
    {error ? <p role="alert" className="text-red-700">{error}</p> : !result ? <p>Загрузка…</p> : <>
      <Link href={`/profile/documents/memos/tasks/${result.task_id}`} className="text-sm text-blue-700 underline">К поручению</Link>
      <h2 className="text-xl font-semibold">{labels[result.kind]}</h2>
      <p>Статус: проект · исходящие или регистрационные реквизиты не присвоены.</p>
      <p>Файл: {result.file_name}</p>
      <button type="button" onClick={() => void downloadMemoTaskResult(result.id, result.file_name).catch(() =>
        setError("Не удалось открыть файл."))} className="rounded-lg bg-blue-700 px-4 py-2 text-sm text-white">
        Скачать DOCX
      </button>
      {result.related_result_id && <p>Связанное положение: <Link
        href={`/profile/documents/memos/results/${result.related_result_id}`}
        className="text-blue-700 underline">открыть проект положения</Link></p>}
      {result.order_link?.document_id && result.order_link.order_status &&
        ["REGISTERED", "PUBLISHED"].includes(result.order_link.order_status) &&
        <p><Link
          href={`/directory/operational-orders/documents/${result.order_link.document_id}`}
          className="text-blue-700 underline">
          Открыть приказ
        </Link>{" · "}Статус приказа: {memoOrderStatusLabel(result.order_link.order_status)}
          {result.order_link.registration_number ? ` · № ${result.order_link.registration_number}` : ""}
          {result.order_link.registration_date ? ` · ${new Date(`${result.order_link.registration_date}T12:00:00`).toLocaleDateString("ru-RU")}` : ""}</p>}
    </>}
  </div></PositionCabinetSectionShell>;
}
