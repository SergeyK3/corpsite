import type { DocumentStatus } from "../_lib/cardDocumentStatus";

export default function RecordDocumentStatus({ status }: { status: DocumentStatus }) {
  return <div className="text-xs leading-5" data-testid="record-document-status">
    <span className={status.label === "Одобрен кадровиком" ? "text-emerald-700 dark:text-emerald-300" :
      status.label === "Возвращён на исправление" ? "text-rose-700 dark:text-rose-300" :
      "text-zinc-700 dark:text-zinc-200"}>{status.label}</span>
    {status.label === "Замена на проверке" && <span className="block text-zinc-600 dark:text-zinc-300">На проверке у кадровика</span>}
    {status.comment && <details className="mt-1"><summary className="cursor-pointer text-blue-700 dark:text-blue-300">Комментарий кадровика</summary>
      <p className="max-w-64 whitespace-normal break-words text-zinc-700 dark:text-zinc-200">{status.comment}</p></details>}
  </div>;
}
