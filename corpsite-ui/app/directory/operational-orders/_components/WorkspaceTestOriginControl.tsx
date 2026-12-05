"use client";

import * as React from "react";
import { confirmWorkspaceTestOrigin, mapOoApiError, type WorkspaceDeletePreview } from "../_lib/api";

export default function WorkspaceTestOriginControl({ workspaceId, title, preview, onMarked }: {
  workspaceId: number;
  title: string;
  preview: WorkspaceDeletePreview;
  onMarked: (preview: WorkspaceDeletePreview) => void;
}) {
  const [open, setOpen] = React.useState(false);
  const [confirmedTitle, setConfirmedTitle] = React.useState("");
  const [evidence, setEvidence] = React.useState("");
  const [acknowledged, setAcknowledged] = React.useState(false);
  const [pending, setPending] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  if (preview.test_origin?.confirmed) {
    return <p className="text-sm" data-testid={`oo-test-origin-${workspaceId}`}>
      Тестовое происхождение подтверждено: пользователь ID {preview.test_origin.actor_user_id}, {preview.test_origin.confirmed_at ? new Date(preview.test_origin.confirmed_at).toLocaleString("ru-RU") : "дата не указана"}.
    </p>;
  }

  async function mark() {
    if (!preview.snapshot_hash || !acknowledged || confirmedTitle.trim() !== title.trim() || evidence.trim().length < 20 || pending) return;
    setPending(true);
    setError(null);
    try {
      const updated = await confirmWorkspaceTestOrigin(workspaceId, {
        confirmed_title: confirmedTitle.trim(), evidence: evidence.trim(),
        expected_snapshot_hash: preview.snapshot_hash,
      });
      onMarked(updated);
      setOpen(false);
    } catch (cause) {
      setError(mapOoApiError(cause, "Не удалось подтвердить тестовое происхождение."));
    } finally { setPending(false); }
  }

  return <div className="mt-2 rounded border border-amber-300 p-3 text-sm" data-testid={`oo-test-origin-control-${workspaceId}`}>
    <button type="button" className="rounded border px-2 py-1" onClick={() => setOpen(!open)}>
      Подтвердить тестовое происхождение
    </button>
    {open ? <div className="mt-3 space-y-2">
      <p>Проект ID {workspaceId}. Введите точное название и основание подтверждения.</p>
      <label className="block">Точное название проекта
        <input type="text" value={confirmedTitle} onChange={(event) => setConfirmedTitle(event.target.value)}
          className="mt-1 w-full rounded border px-2 py-1 dark:bg-zinc-900" />
      </label>
      <label className="block">Основание тестового происхождения
        <textarea value={evidence} onChange={(event) => setEvidence(event.target.value)} rows={3}
          className="mt-1 w-full rounded border px-2 py-1 dark:bg-zinc-900" />
      </label>
      <label className="flex items-start gap-2"><input type="checkbox" checked={acknowledged}
        onChange={(event) => setAcknowledged(event.target.checked)} />Подтверждаю, что это тестовый проект ID {workspaceId}.</label>
      {error ? <p role="alert" className="text-red-700">{error}</p> : null}
      <button type="button" className="rounded bg-amber-600 px-3 py-1 text-white disabled:opacity-50"
        disabled={!acknowledged || confirmedTitle.trim() !== title.trim() || evidence.trim().length < 20 || pending}
        onClick={() => void mark()}>{pending ? "Сохранение…" : "Сохранить отметку"}</button>
    </div> : null}
  </div>;
}
