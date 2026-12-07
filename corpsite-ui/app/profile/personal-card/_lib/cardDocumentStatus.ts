import type { CardChangeRequest, CardRecordDocument } from "./selfPersonalCardApi.client";

export type DocumentStatus = {
  label: "Нет документа" | "На проверке у кадровика" | "Одобрен кадровиком" |
    "Возвращён на исправление" | "Замена на проверке" |
    "Сверено с документом" | "Из контрольного списка · требует сверки с документом";
  comment?: string;
};

export function latestDocumentRequest(requests: CardChangeRequest[], recordId: number): CardChangeRequest | undefined {
  return requests.find((item) => item.record_id === recordId && item.proposed_document);
}

export function recordDocumentStatus(document: CardRecordDocument | undefined,
  requests: CardChangeRequest[], recordId: number): DocumentStatus {
  const latest = latestDocumentRequest(requests, recordId);
  const newFile = latest?.proposed_document?.document_id !== latest?.current_document?.document_id;
  if (latest?.status === "pending" && newFile) return { label: document ? "Замена на проверке" : "На проверке у кадровика" };
  if (latest?.status === "returned" && newFile) return { label: "Возвращён на исправление", comment: latest.reason };
  return { label: document ? "Одобрен кадровиком" : "Нет документа" };
}
