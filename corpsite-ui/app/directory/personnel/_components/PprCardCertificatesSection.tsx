"use client";

import type { PprQualificationCategoryRecordResponse } from "../_lib/pprQueryTypes";

export type CardCertificate = {
  document_id: number;
  kind: string;
  kind_name: string;
  specialty: string | null;
  training_title?: string | null;
  number: string | null;
  issued_at: string | null;
  valid_until: string | null;
  file_url?: string | null;
  source_text?: string | null;
  control_list_source_id?: number | null;
  lifecycle_status: string;
  verification_status: string | null;
  control_list_document_checked?: boolean | null;
};

export function displayCertificateDate(value: string | null): string {
  if (!value) return "—";
  const [year, month, day] = value.split("-");
  return day && month && year ? `${day}.${month}.${year}` : value;
}

function categorySourceId(category: PprQualificationCategoryRecordResponse): number | null {
  const match = /^control-list:\d+:(\d+)$/.exec(category.source_fingerprint || "");
  return match ? Number(match[1]) : null;
}

export function groupCategoryCertificates(categories: PprQualificationCategoryRecordResponse[], certificates: CardCertificate[]) {
  const linked = new Map<number, CardCertificate[]>();
  const unmatched: CardCertificate[] = [];
  categories.forEach((_, index) => linked.set(index, []));
  for (const certificate of certificates.filter((item) => item.kind === "SPECIALIST_CERTIFICATION")) {
    const sameSource = certificate.control_list_source_id == null ? [] : categories.flatMap((category, index) =>
      categorySourceId(category) === certificate.control_list_source_id ? [index] : []);
    const specialty = (certificate.specialty || "").trim().toLocaleLowerCase("ru");
    const sameSpecialty = specialty ? categories.flatMap((category, index) =>
      category.specialty.trim().toLocaleLowerCase("ru") === specialty ? [index] : []) : [];
    const candidates = sameSource.length ? sameSource : certificate.control_list_source_id == null
      ? sameSpecialty : sameSpecialty.filter((index) => categorySourceId(categories[index]) == null);
    if (candidates.length === 1) linked.get(candidates[0])!.push(certificate);
    else unmatched.push(certificate);
  }
  return { linked, unmatched };
}

export function CardCertificateDetails({ item, context }: { item: CardCertificate; context: "category" | "training" }) {
  const fileUrl = String(item.file_url || "").trim();
  const safeUrl = /^https?:\/\//i.test(fileUrl);
  return <div className="space-y-1 text-xs" data-testid={`ppr-linked-certificate-${item.document_id}`}>
    <div className="font-medium">{context === "category" ? "Связанный сертификат" : "Сертификат обучения"}: {item.kind_name}</div>
    {item.training_title ? <div>Обучение: {item.training_title}</div> : null}
    {item.specialty ? <div>Специальность: {item.specialty}</div> : null}
    <div>Номер: {item.number || "—"}</div>
    <div>Дата выдачи: {displayCertificateDate(item.issued_at)}</div>
    <div>Срок сертификата: {displayCertificateDate(item.valid_until)}</div>
    <div>{item.control_list_document_checked === true ? "Сверено с документом" :
      item.control_list_document_checked === false ? "Требует сверки с документом" :
      item.verification_status === "VERIFIED" ? "Документ подтверждён" : "Файл документа не проверен"}</div>
    {fileUrl ? <div>Файл: {safeUrl ? <a href={fileUrl} target="_blank" rel="noopener noreferrer" className="text-blue-700 underline">Открыть</a> : <span className="break-all">{fileUrl}</span>}</div> : null}
    {item.source_text ? <details><summary>Исходный текст</summary><p className="whitespace-pre-wrap">{item.source_text}</p></details> : null}
  </div>;
}
