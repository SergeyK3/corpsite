"use client";

import { useEffect, useRef, useState } from "react";
import {
  APPLICATION_TYPE_CODE,
  UNPAID_APPLICATION_TYPE_CODE,
  copyApplicationTemplate,
  getApplicationTemplate,
  type ApplicationTemplateState,
  type ApplicationTemplateVersion,
} from "../_lib/applicationTemplatesApi.client";

type Props = {
  source: ApplicationTemplateVersion;
  sourceName: string;
  onClose: () => void;
  onOpenTarget: () => void;
};

export default function ApplicationTemplateCopyDialog({ source, sourceName, onClose, onOpenTarget }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [target, setTarget] = useState<ApplicationTemplateState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => { node?.close(); };
  }, []);
  useEffect(() => {
    let active = true;
    getApplicationTemplate(UNPAID_APPLICATION_TYPE_CODE)
      .then(state => { if (active) setTarget(state); })
      .catch(() => { if (active) setError("Не удалось проверить целевой тип. Повторите открытие окна."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  async function create() {
    if (!target || target.draft || busy) return;
    setBusy(true);
    setError("");
    try {
      await copyApplicationTemplate(UNPAID_APPLICATION_TYPE_CODE, {
        typeCode: APPLICATION_TYPE_CODE,
        versionId: source.version_id,
        revision: source.revision,
      });
      onOpenTarget();
    } catch (cause) {
      const failure = cause as { status?: number; details?: { detail?: { code?: string; message?: string } } };
      if (failure?.status === 409 && failure.details?.detail?.code === "TEMPLATE_TARGET_DRAFT_EXISTS") {
        try { setTarget(await getApplicationTemplate(UNPAID_APPLICATION_TYPE_CODE)); }
        catch { setError("Черновик уже создан. Закройте окно и откройте целевой тип в каталоге."); }
      } else {
        setError(failure?.details?.detail?.message || "Не удалось создать копию. Обновите страницу и повторите попытку.");
      }
    } finally {
      setBusy(false);
    }
  }

  return <dialog ref={dialog} aria-labelledby="application-copy-heading" onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}
    className="m-auto max-h-[90vh] w-[min(95vw,38rem)] overflow-y-auto rounded-xl border border-zinc-300 bg-white p-6 text-zinc-900 shadow-xl backdrop:bg-black/50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-50"
    data-testid="application-template-copy-dialog">
    <h4 id="application-copy-heading" className="text-lg font-semibold">Копировать шаблон заявления</h4>
    <p className="mt-3 text-sm" data-testid="application-copy-source">Источник: {sourceName} · версия №{source.version_number} ({source.status === "PUBLISHED" ? "опубликована" : "черновик"})</p>
    <p className="mt-2 text-sm">Целевой тип: {target?.name_ru ?? "Заявление на отпуск без сохранения заработной платы"} / {target?.name_kk ?? "Жалақы сақталмайтын демалысқа өтініш"}.</p>
    <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">Копия получит отдельный неопубликованный черновик. Исходная версия останется без изменений.</p>
    {loading ? <p className="mt-3 text-sm">Проверка целевого шаблона…</p> : null}
    {target?.draft ? <p className="mt-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" data-testid="application-copy-existing-draft">У целевого типа уже есть черновик №{target.draft.version_number}. Откройте его для редактирования.</p> : null}
    {error ? <p role="alert" className="mt-3 text-sm text-red-700">{error}</p> : null}
    <div className="mt-5 flex flex-wrap gap-2">
      {target?.draft ? <button type="button" onClick={onOpenTarget} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white">Открыть черновик</button>
        : <button type="button" onClick={() => void create()} disabled={loading || busy || !target} className="rounded bg-blue-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Создание…" : "Создать копию"}</button>}
      <button type="button" onClick={onClose} disabled={busy} className="rounded border px-4 py-2 text-sm disabled:opacity-50">Отмена</button>
    </div>
  </dialog>;
}
