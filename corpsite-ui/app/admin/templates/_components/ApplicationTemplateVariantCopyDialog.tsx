"use client";

import { useEffect, useState } from "react";
import type { ApplicationTemplateDraft } from "../_lib/applicationTemplateDraft";
import {
  createApplicationTemplateFromVersion, listApplicationTemplateVersions,
  type ApplicationTemplateCatalogItem, type ApplicationTemplateVersion, type ApplicationTypeCode,
} from "../_lib/applicationTemplatesApi.client";

const fields: { key: keyof ApplicationTemplateDraft; label: string }[] = [
  { key: "header_ru", label: "Шапка RU" }, { key: "title_ru", label: "Заголовок RU" },
  { key: "body_ru", label: "Текст RU" }, { key: "signature_ru", label: "Подпись RU" },
  { key: "header_kk", label: "Шапка KK" }, { key: "title_kk", label: "Заголовок KK" },
  { key: "body_kk", label: "Текст KK" }, { key: "signature_kk", label: "Подпись KK" },
];

type Props = {
  catalog: ApplicationTemplateCatalogItem[];
  initialTemplateId: number;
  initialVersionId: number;
  onClose: () => void;
  onCreated: (templateId: number, typeCode: ApplicationTypeCode) => void;
};

export default function ApplicationTemplateVariantCopyDialog({ catalog, initialTemplateId, initialVersionId, onClose, onCreated }: Props) {
  const [sourceTemplateId, setSourceTemplateId] = useState(initialTemplateId);
  const [versions, setVersions] = useState<ApplicationTemplateVersion[]>([]);
  const [sourceVersionId, setSourceVersionId] = useState(initialVersionId);
  const [targetType, setTargetType] = useState<ApplicationTypeCode>(catalog.find(item => item.template_id === initialTemplateId)?.type_code ?? "LEAVE.ANNUAL.GRANT");
  const [nameRu, setNameRu] = useState("");
  const [nameKk, setNameKk] = useState("");
  const [values, setValues] = useState<ApplicationTemplateDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    listApplicationTemplateVersions(sourceTemplateId)
      .then(rows => {
        if (!active) return;
        setVersions(rows);
        setSourceVersionId(current => rows.some(row => row.version_id === current) ? current : rows[0]?.version_id ?? 0);
      })
      .catch(() => { if (active) setError("Не удалось загрузить версии исходного шаблона."); });
    return () => { active = false; };
  }, [sourceTemplateId]);
  useEffect(() => {
    const version = versions.find(row => row.version_id === sourceVersionId);
    setValues(version ? {
      header_ru: version.header_ru, header_kk: version.header_kk,
      title_ru: version.title_ru, title_kk: version.title_kk,
      body_ru: version.body_ru, body_kk: version.body_kk,
      signature_ru: version.signature_ru, signature_kk: version.signature_kk,
    } : null);
  }, [versions, sourceVersionId]);
  const source = versions.find(row => row.version_id === sourceVersionId);
  const types = catalog.filter(item => item.is_default);
  async function create() {
    if (!source || !values || !nameRu.trim() || !nameKk.trim()) { setError("Укажите названия RU и KK и выберите исходную версию."); return; }
    setBusy(true); setError("");
    try {
      const result = await createApplicationTemplateFromVersion({ sourceVersionId: source.version_id,
        expectedRevision: source.revision, targetTypeCode: targetType, nameRu, nameKk }, values);
      onCreated(result.template_id, targetType);
    } catch (cause) {
      const issue = cause as { details?: { detail?: { message?: string } }; message?: string };
      setError(issue.details?.detail?.message ?? issue.message ?? "Не удалось создать черновик.");
    } finally { setBusy(false); }
  }
  return <div role="dialog" aria-modal="true" aria-label="Создать шаблон заявления на основе версии" data-testid="application-variant-copy-dialog" className="fixed inset-0 z-50 overflow-y-auto bg-black/50 p-4">
    <div className="mx-auto max-w-5xl space-y-4 rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-900">
      <div className="flex justify-between gap-3"><h3 className="text-lg font-semibold">Создать на основе версии</h3><button type="button" onClick={onClose} aria-label="Закрыть">✕</button></div>
      <div className="grid gap-3 md:grid-cols-3">
        <label className="text-sm">Исходный шаблон<select className="mt-1 w-full rounded border p-2" value={sourceTemplateId} onChange={event => { setSourceTemplateId(Number(event.target.value)); setVersions([]); }}>
          {catalog.filter(item => item.has_draft || item.has_published).map(item => <option key={item.template_id} value={item.template_id}>{item.name_ru} (ID {item.template_id})</option>)}</select></label>
        <label className="text-sm">Исходная версия<select className="mt-1 w-full rounded border p-2" value={sourceVersionId} onChange={event => setSourceVersionId(Number(event.target.value))}>
          {versions.map(version => <option key={version.version_id} value={version.version_id}>№{version.version_number} · {version.status} · ID {version.version_id}</option>)}</select></label>
        <label className="text-sm">Вид заявления<select className="mt-1 w-full rounded border p-2" value={targetType} onChange={event => setTargetType(event.target.value as ApplicationTypeCode)}>
          {types.map(item => <option key={item.template_id} value={item.type_code}>{item.name_ru}</option>)}</select></label>
        <label className="text-sm">Новое название RU<input className="mt-1 w-full rounded border p-2" value={nameRu} onChange={event => setNameRu(event.target.value)} /></label>
        <label className="text-sm">Жаңа атауы KK<input className="mt-1 w-full rounded border p-2" value={nameKk} onChange={event => setNameKk(event.target.value)} /></label>
      </div>
      <p className="text-sm text-zinc-600">Тексты и поля подстановки перенесены из выбранной версии. При смене вида заявления недостающие или несовместимые поля потребуется исправить перед публикацией.</p>
      {values ? <div className="grid max-h-[50vh] gap-3 overflow-y-auto md:grid-cols-2">{fields.map(field => <label key={field.key} className="text-sm">{field.label}
        <textarea rows={field.key.startsWith("body") || field.key.startsWith("header") ? 5 : 2} className="mt-1 w-full rounded border p-2 font-mono text-xs" value={values[field.key]} onChange={event => setValues(current => current ? { ...current, [field.key]: event.target.value } : current)} />
      </label>)}</div> : <p>Загрузка текста версии…</p>}
      {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
      <div className="flex gap-2"><button type="button" onClick={create} disabled={busy || !values} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Сохранение…" : "Сохранить новый черновик"}</button><button type="button" onClick={onClose} className="rounded border px-4 py-2 text-sm">Отмена</button></div>
    </div>
  </div>;
}
