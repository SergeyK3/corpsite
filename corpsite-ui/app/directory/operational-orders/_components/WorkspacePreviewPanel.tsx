"use client";

import * as React from "react";
import Link from "next/link";
import {
  getDocument, getDocumentLocalizations, getInitiatingMemo, getPublicationState, getServiceOrderFile,
  getWorkspace, mapOoApiError,
} from "../_lib/api";
import type { InitiatingMemoLink, PublicationState } from "../_lib/api";
import { formatDateOnly, formatPartyReference } from "../_lib/mappers";
import { documentStatusLabel, draftingPathLabel } from "../_lib/status";
import type { DocumentSummary, WorkspaceDetail } from "../_lib/types";
import DraftWorkspaceEditor from "./DraftWorkspaceEditor";

type Block = { locale: string; block_type: string; sequence: number; text: string };
type Preview = {
  detail: WorkspaceDetail;
  document: DocumentSummary | null;
  publication: PublicationState | null;
  version: number;
  blocks: Block[];
};
type Props = { workspaceId: number; onClose: () => void; onSaved?: (detail: WorkspaceDetail) => void };

function person(name: string | null | undefined, position: string | null | undefined,
                type: string | null | undefined, reference: string | null | undefined): string {
  const display = name?.trim() || (type && reference ? formatPartyReference(type, reference) : "Не указано");
  return position?.trim() ? `${display} · ${position.trim()}` : display;
}

export function effectiveDateNote(value: string | null | undefined, today: string): string {
  if (!value) return "Не указана";
  const formatted = value.split("-").reverse().join(".");
  return value > today ? `Вступит в силу с ${formatted}` : `Вступил в силу ${formatted}`;
}

function todayInQyzylorda(): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Qyzylorda",
  }).formatToParts(new Date());
  const part = (key: string) => parts.find(item => item.type === key)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

export default function WorkspacePreviewPanel({ workspaceId, onClose, onSaved }: Props) {
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [language, setLanguage] = React.useState<"ru" | "kk">("ru");
  const [pdfUrl, setPdfUrl] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [fileError, setFileError] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [editing, setEditing] = React.useState(false);
  const [memoLink, setMemoLink] = React.useState<InitiatingMemoLink | null>(null);
  const [memoLinkError, setMemoLinkError] = React.useState(false);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setPreview(null);
    setPdfUrl(null);
    setError(null);
    setFileError(null);
    setEditing(false);
    setMemoLink(null);
    setMemoLinkError(false);
    void (async () => {
      try {
        const detail = await getWorkspace(workspaceId);
        const documentId = detail.workspace.document_id;
        let next: Preview;
        if (documentId) {
          // Both document endpoints verify card access and exact official-content grants.
          const document = await getDocument(documentId);
          const current = document.current_version;
          if (!current) throw new Error("У официального документа нет текущей версии.");
          const localizations = await getDocumentLocalizations(documentId, current.version_number);
          if (localizations.version_number !== current.version_number) {
            throw new Error("Версия документа изменилась. Откройте просмотр заново.");
          }
          const publication = ["REGISTERED", "PUBLISHED"].includes(document.document.status)
            ? await getPublicationState(documentId) : null;
          next = {
            detail, document: document.document, publication, version: current.version_number,
            blocks: localizations.items.map(item => ({
              locale: item.locale, block_type: item.block_type,
              sequence: item.sequence, text: item.official_text,
            })),
          };
        } else {
          next = {
            detail, document: null, publication: null, version: detail.workspace.version,
            blocks: detail.blocks.map(item => ({
              locale: item.locale, block_type: item.block_type, sequence: item.sequence,
              text: item.workspace_effective_text?.trim() || item.submitted_text,
            })),
          };
        }
        if (!cancelled) {
          setPreview(next);
          setLanguage(next.blocks.some(item => item.locale === "ru") ? "ru" : "kk");
        }
      } catch (cause) {
        if (!cancelled) setError(mapOoApiError(cause, "Не удалось открыть приказ"));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [workspaceId]);

  React.useEffect(() => {
    if (!preview) return;
    let active = true;
    void getInitiatingMemo(workspaceId).then(result => {
      if (active) setMemoLink(result);
    }).catch(() => { if (active) setMemoLinkError(true); });
    return () => { active = false; };
  }, [preview?.detail.workspace.workspace_id, workspaceId]);

  React.useEffect(() => {
    const documentId = preview?.document?.document_id;
    if (!documentId || !preview.publication?.pdf_ready) return;
    let active = true;
    let url: string | null = null;
    void getServiceOrderFile(documentId).then(blob => {
      if (!active) return;
      url = URL.createObjectURL(blob);
      setPdfUrl(url);
    }).catch(cause => {
      if (active) setFileError(mapOoApiError(cause, "Официальный PDF недоступен"));
    });
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [preview]);

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  async function openAttachment(resultId: number, name: string) {
    const documentId = preview?.document?.document_id;
    if (!documentId) return;
    setFileError(null);
    try {
      // The file endpoint repeats the card grant check and verifies this exact linked file.
      const blob = await getServiceOrderFile(documentId, resultId);
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = name;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (cause) {
      setFileError(mapOoApiError(cause, "Приложение недоступно"));
    }
  }

  const ws = preview?.detail.workspace;
  const document = preview?.document;
  const status = document && !["CREATED", "READY_FOR_SIGNATURE"].includes(document.status)
    ? documentStatusLabel(document.status) : "Рабочий проект";
  const hasRu = preview?.blocks.some(item => item.locale === "ru") ?? false;
  const hasKk = preview?.blocks.some(item => item.locale === "kk") ?? false;
  const textBlocks = preview?.blocks.filter(item => item.locale === language && item.block_type !== "ATTACHMENT_REFERENCE")
    .sort((a, b) => (a.block_type === "TITLE" ? 0 : 1) - (b.block_type === "TITLE" ? 0 : 1) || a.sequence - b.sequence) ?? [];
  const attachmentReferences = preview?.blocks.filter(item =>
    item.locale === language && item.block_type === "ATTACHMENT_REFERENCE") ?? [];
  const sameAuthor = ws?.content_author_type === ws?.initiator_type &&
    ws?.content_author_reference === ws?.initiator_reference;
  const effectiveDate = document?.effective_date ?? preview?.publication?.effective_date;
  const showPdf = document?.status === "PUBLISHED" && preview?.publication?.pdf_ready;
  const canEdit = !document && preview?.detail.can_edit === true;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/50" onMouseDown={event => { if (event.target === event.currentTarget) onClose(); }}>
      <aside role="dialog" aria-modal="true" aria-label={`Просмотр приказа #${workspaceId}`}
        className="flex h-full w-full max-w-4xl flex-col overflow-y-auto bg-white p-5 shadow-xl dark:bg-zinc-950">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-lg font-semibold">{ws?.proposed_title || `Приказ #${workspaceId}`}</h2>
            {preview && <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-300">{status} · Версия {preview.version}</p>}
          </div>
          <div className="flex gap-2">
            {canEdit && !editing && <button type="button" onClick={() => setEditing(true)}
              className="rounded border px-3 py-1 text-sm dark:border-zinc-700">Редактировать проект</button>}
            <button type="button" onClick={onClose} className="rounded border px-3 py-1 text-sm dark:border-zinc-700">Закрыть</button>
          </div>
        </div>
        {loading && <p className="mt-6 text-sm" role="status">Загрузка версии приказа…</p>}
        {error && <p className="mt-6 rounded border border-red-300 p-3 text-sm text-red-700" role="alert">{error}</p>}
        {preview && <section className="mt-4 text-sm">
          {memoLink?.can_open && memoLink.memo_id ? <Link
            href={`/profile/documents/memos/${memoLink.memo_id}`}
            className="inline-block rounded border border-blue-700 px-3 py-2 text-blue-700">
            Просмотреть инициирующую записку
          </Link> : memoLink?.linked ? <p>Инициирующая записка недоступна.</p>
            : memoLink ? <p>Инициирующая записка не привязана.</p>
              : memoLinkError ? <p>Не удалось проверить связь с запиской.</p>
                : <p>Проверка связи с запиской…</p>}
        </section>}
        {ws && preview && editing && <DraftWorkspaceEditor detail={preview.detail}
          onSaved={detail => {
            setPreview(current => current ? {
              ...current, detail,
              blocks: detail.blocks.map(item => ({ locale: item.locale, block_type: item.block_type,
                sequence: item.sequence, text: item.workspace_effective_text?.trim() || item.submitted_text })),
              version: detail.workspace.version,
            } : current);
            setEditing(false);
            onSaved?.(detail);
          }} onCancel={() => setEditing(false)} />}
        {ws && preview && !editing && <>
          <section className="mt-5 rounded-xl border p-4 text-sm dark:border-zinc-700">
            <h3 className="mb-3 font-semibold">Реквизиты</h3>
            <dl className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
              <div><dt className="text-zinc-500">Подразделение</dt><dd>{ws.submitting_org_unit_name || "Не указано"}</dd></div>
              {sameAuthor ? <div><dt className="text-zinc-500">Автор и инициатор</dt><dd>{person(ws.content_author_display_name || ws.initiator_display_name, ws.content_author_position || ws.initiator_position, ws.content_author_type, ws.content_author_reference)}</dd></div> : <>
                <div><dt className="text-zinc-500">Автор</dt><dd>{person(ws.content_author_display_name, ws.content_author_position, ws.content_author_type, ws.content_author_reference)}</dd></div>
                <div><dt className="text-zinc-500">Инициатор</dt><dd>{person(ws.initiator_display_name, ws.initiator_position, ws.initiator_type, ws.initiator_reference)}</dd></div>
              </>}
              <div><dt className="text-zinc-500">Внёс проект</dt><dd>{person(ws.record_creator_display_name, ws.record_creator_position, "PERSON", String(ws.creation_actor_user_id || ws.record_creator_user_id))}</dd></div>
              <div><dt className="text-zinc-500">Подписан</dt><dd>{formatDateOnly(document?.signed_at)}</dd></div>
              <div><dt className="text-zinc-500">Регистрация</dt><dd>{document?.registration_number || "Не указана"} · {formatDateOnly(document?.registration_date)}</dd></div>
              <div><dt className="text-zinc-500">Опубликован</dt><dd>{formatDateOnly(document?.published_at)}</dd></div>
              <div><dt className="text-zinc-500">Дата вступления в силу</dt><dd>{effectiveDateNote(effectiveDate, todayInQyzylorda())}</dd></div>
            </dl>
          </section>
          <section className="mt-5 rounded-xl border p-4 dark:border-zinc-700">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">Документ</h3>
              {hasRu && hasKk && <div role="group" aria-label="Язык документа" className="flex gap-1">
                <button type="button" aria-pressed={language === "ru"} onClick={() => setLanguage("ru")} className="rounded border px-2 py-1 text-sm">Русский</button>
                <button type="button" aria-pressed={language === "kk"} onClick={() => setLanguage("kk")} className="rounded border px-2 py-1 text-sm">Қазақша</button>
              </div>}
            </div>
            {showPdf && <>
              {pdfUrl ? <iframe title="Официальный PDF приказа" src={pdfUrl} className="mt-4 h-[65vh] w-full rounded border" /> : <p className="mt-3 text-sm">Загрузка официального PDF…</p>}
              {pdfUrl && <a href={pdfUrl} download={`${document?.registration_number || "order"}.pdf`} className="mt-2 inline-block text-sm text-blue-700 underline">Скачать официальный PDF</a>}
              <details className="mt-3 text-sm"><summary className="cursor-pointer">Текст утверждённой версии</summary>
                <div className="mt-2 space-y-3">{textBlocks.map((block, index) =>
                  <p key={`${block.block_type}-${block.sequence}-${index}`} className="whitespace-pre-wrap break-words leading-6">{block.text}</p>)}</div>
              </details>
            </>}
            {!showPdf && <div className="mt-4 space-y-3">
              {textBlocks.length ? textBlocks.map((block, index) =>
                <p key={`${block.block_type}-${block.sequence}-${index}`} className="whitespace-pre-wrap break-words text-sm leading-6">{block.text}</p>)
                : <p className="text-sm text-zinc-500">Текст этой версии отсутствует.</p>}
            </div>}
          </section>
          {(preview.publication?.attachments.length || attachmentReferences.length) ? <section className="mt-4 rounded-xl border p-4 dark:border-zinc-700">
            <h3 className="font-semibold">Приложения</h3>
            {preview.publication?.attachments.map(item =>
              <button type="button" key={item.id} onClick={() => void openAttachment(item.id, item.name)}
                className="mt-2 block text-left text-sm text-blue-700 underline">{item.name}</button>)}
            {!preview.publication?.attachments.length && attachmentReferences.map((item, index) =>
              <p key={index} className="mt-2 text-sm">{item.text}</p>)}
          </section> : null}
          {fileError && <p role="alert" className="mt-3 text-sm text-red-700">{fileError}</p>}
          <section className="mt-4 rounded-xl border p-4 text-sm dark:border-zinc-700">
            <h3 className="font-semibold">Хронология</h3>
            <ol className="mt-2 space-y-1">
              <li>Рабочий проект · {formatDateOnly(ws.created_at)}</li>
              {document?.signed_at && <li>Подписан · {formatDateOnly(document.signed_at)}</li>}
              {document?.registered_at && <li>Зарегистрирован · {formatDateOnly(document.registration_date || document.registered_at)}</li>}
              {document?.published_at && <li>Опубликован · {formatDateOnly(document.published_at)}</li>}
              <li>{effectiveDateNote(effectiveDate, todayInQyzylorda())}</li>
            </ol>
          </section>
          <details className="mt-4 pb-8 text-sm text-zinc-600">
            <summary className="cursor-pointer">Подробности</summary>
            <dl className="mt-2 grid gap-2 sm:grid-cols-2">
              <div><dt>ID проекта</dt><dd>{ws.workspace_id}</dd></div>
              <div><dt>ID документа</dt><dd>{document?.document_id ?? "—"}</dd></div>
              <div><dt>ID подразделения</dt><dd>{ws.submitting_org_unit_id}</dd></div>
              <div><dt>ID автора</dt><dd>{ws.content_author_reference}</dd></div>
              <div><dt>ID инициатора</dt><dd>{ws.initiator_reference ?? "—"}</dd></div>
              <div><dt>ID внёсшего</dt><dd>{ws.record_creator_user_id}</dd></div>
              <div><dt>Источник проекта</dt><dd>{draftingPathLabel(ws.drafting_path)}</dd></div>
            </dl>
          </details>
        </>}
      </aside>
    </div>
  );
}
