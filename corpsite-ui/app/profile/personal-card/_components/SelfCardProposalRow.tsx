"use client";

import * as React from "react";
import CardDocumentOpenButton from "./CardDocumentOpenButton";
import { cardCompareColumns, compareCellValue, type CompareSection } from "@/app/directory/personnel/self-change-review/CardRequestCompare";
import { withdrawMyCardChangeRequest, type CardChangeRequest, type CardDocument } from "../_lib/selfPersonalCardApi.client";
import { formatThrownError } from "@/lib/i18n";

export function SelfCardFileCell({ document }: { document: CardDocument | null | undefined }) {
  if (!document) return <span className="text-zinc-500">Нет файла</span>;
  return <div className="space-y-1" data-testid={`self-card-file-${document.document_id}`}>
    <span className="block max-w-48 break-all text-xs" title={document.original_name}>{document.original_name}</span>
    <CardDocumentOpenButton document={document} label="Просмотреть документ" compact />
  </div>;
}

export default function SelfCardProposalRow({ section, request, onRetry, onChanged }: {
  section: CompareSection; request: CardChangeRequest;
  onRetry: (request: CardChangeRequest) => void; onChanged: (message?: string) => Promise<void>;
}) {
  const [busy, setBusy] = React.useState(false);
  const [closed, setClosed] = React.useState(false);
  const [error, setError] = React.useState("");
  const returned = request.status === "returned";
  const deletion = request.request_kind === "deletion";
  const addition = request.request_kind === "addition";
  const closableReturned = returned;
  const hasDocument = section === "education" || section === "training" || section === "category";
  const replacement = request.current_document && request.proposed_document &&
    request.current_document.document_id !== request.proposed_document.document_id;
  const status = returned ? "Возвращено на доработку" : deletion ? "Удаление на проверке у кадровика" :
    replacement ? "Замена на проверке" : "На проверке у кадровика";

  async function withdraw() {
    if (!window.confirm("Отозвать заявку?")) return;
    setBusy(true); setError("");
    try { await withdrawMyCardChangeRequest(request); await onChanged(); }
    catch (caught) { setError(formatThrownError(caught, { fallback: "Не удалось отозвать заявку." })); }
    finally { setBusy(false); }
  }

  async function closeReturned() {
    if (!window.confirm("Удалить возвращённую заявку? История её обработки сохранится.")) return;
    setBusy(true); setError("");
    try {
      await withdrawMyCardChangeRequest(request);
      setClosed(true);
      await onChanged("Возвращённая заявка удалена");
    } catch (caught) { setError(formatThrownError(caught, { fallback: "Не удалось удалить возвращённую заявку." })); }
    finally { setBusy(false); }
  }

  if (closed) return null;
  return <tr data-testid={`self-proposal-row-${request.request_id}`}
    className={`border-t align-top text-sm ${returned ? "outline outline-1 outline-rose-400 bg-rose-50/40 dark:bg-rose-950/20" : "bg-blue-50/40 dark:bg-blue-950/20"}`}>
    <th scope="row" className="whitespace-nowrap px-2 py-2 text-left font-semibold">{addition ? "Новая запись" : deletion ? "Удалить запись" : "Предложено"}</th>
    {cardCompareColumns[section].map((column) => {
      const value = compareCellValue(section, column, request.proposed);
      const changed = !addition && value !== compareCellValue(section, column, request.current);
      return <td key={column.key} className={`px-2 py-2 ${changed ? "bg-amber-100 font-semibold dark:bg-amber-950/50" : ""}`}>{value}</td>;
    })}
    {hasDocument && <td className={`px-2 py-2 ${replacement || (deletion && request.current_document) ? "bg-amber-100 dark:bg-amber-950/50" : ""}`}>
      <SelfCardFileCell document={request.proposed_document} />
    </td>}
    <td className="px-2 py-2 text-xs"><strong className={returned ? "text-rose-700" : "text-blue-800"}>{status}</strong>
      {returned && request.reason && <p className="mt-1 max-w-52 whitespace-normal break-words">Комментарий кадровика: {request.reason}</p>}
    </td>
    <td className="px-2 py-2">
      {closableReturned && <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} className="whitespace-nowrap text-xs text-blue-700 underline disabled:opacity-50" onClick={() => onRetry(request)}>{section === "education" && deletion ? "Повторно отправить" : "Изменить"}</button>
        <button type="button" disabled={busy} className="whitespace-nowrap text-xs text-rose-700 underline disabled:opacity-50" onClick={() => void closeReturned()}>Удалить заявку</button>
      </div>}
      {request.status === "pending" && <button type="button" disabled={busy} className="text-xs text-rose-700 underline disabled:opacity-50" onClick={() => void withdraw()}>Отозвать заявку</button>}
      {error && <p role="alert" className="mt-1 text-xs text-rose-700">{error}</p>}
    </td>
  </tr>;
}
