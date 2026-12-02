"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import DocumentsSubnav from "./DocumentsSubnav";
import { downloadOfficialOrderAttachment, getOfficialOrder, openOfficialOrderPdf, type OfficialOrder } from "../_lib/officialOrdersApi.client";

function date(value: string | null | undefined): string {
  return value ? value.slice(0, 10).split("-").reverse().join(".") : "Не указана";
}

function effectiveDate(value: string | null | undefined): string {
  if (!value) return "Не указана";
  const parts = new Intl.DateTimeFormat("en-GB", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Qyzylorda",
  }).formatToParts(new Date());
  const part = (key: string) => parts.find(item => item.type === key)?.value ?? "";
  const today = `${part("year")}-${part("month")}-${part("day")}`;
  return value > today ? `Вступит в силу с ${date(value)}` : `Вступил в силу ${date(value)}`;
}

export default function OfficialDocumentCardClient() {
  const params = useParams();
  const documentId = Number(params.documentId);
  const [item, setItem] = useState<OfficialOrder | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    getOfficialOrder(documentId)
      .then((result) => { if (alive) setItem(result); })
      .catch(() => { if (alive) setError("Приказ недоступен или доступ отозван."); });
    return () => { alive = false; };
  }, [documentId]);
  return <PositionCabinetSectionShell title="Документы">
    <div className="space-y-4">
      <DocumentsSubnav active="orders" />
      <Link href="/profile/documents" className="text-sm text-blue-700 underline">К списку документов</Link>
      {error ? <p role="alert" className="text-red-700">{error}</p> : !item ? <p>Загрузка…</p> : <>
        <h1 className="text-2xl font-semibold">{item.title}</h1>
        <dl className="grid grid-cols-[auto_1fr] gap-3 text-sm">
          <dt>Номер</dt><dd>{item.number}</dd>
          <dt>Дата приказа</dt><dd>{item.date}</dd>
          <dt>Статус</dt><dd>Опубликован</dd>
          <dt>Подписан</dt><dd>{date(item.signed_at)}</dd>
          <dt>Зарегистрирован</dt><dd>{date(item.registered_at)}</dd>
          <dt>Опубликован</dt><dd>{date(item.published_at)}</dd>
          <dt>Вступление в силу</dt><dd>{effectiveDate(item.effective_date)}</dd>
        </dl>
        <button className="rounded-lg bg-blue-700 px-4 py-2 text-white" onClick={() => {
          openOfficialOrderPdf(documentId).catch(() => setError("PDF недоступен или доступ отозван."));
        }}>Открыть PDF</button>
        {item.attachments?.length ? <section className="space-y-2">
          <h2 className="font-semibold">Приложения</h2>
          {item.attachments.map(attachment => <button type="button" key={attachment.id}
            className="block text-left text-blue-700 underline"
            onClick={() => downloadOfficialOrderAttachment(documentId, attachment.id, attachment.name)
              .catch(() => setError("Приложение недоступно или доступ отозван."))}>
            {attachment.name}
          </button>)}
        </section> : null}
      </>}
    </div>
  </PositionCabinetSectionShell>;
}
