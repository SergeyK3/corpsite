"use client";

import { useEffect, useState } from "react";
import type { GridKind } from "./cabinetGridApi.client";
import { gridErrorMessage } from "./cabinetGridApi.client";
import { getGridRowRemovalPreview, removeGridRow, type GridRowRemovalPreview } from "./gridRowRemovalApi.client";

export default function GridRowRemovalControl({ month, kind, rowKey, revision, onRemoved,
  blockedReason = "" }: {
  month: string; kind: GridKind; rowKey: string; revision: number;
  onRemoved: () => Promise<void>; blockedReason?: string;
}) {
  const [preview, setPreview] = useState<GridRowRemovalPreview | null>(null);
  const [reason, setReason] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const label = kind.endsWith("timesheet") || kind.startsWith("timesheet")
    ? "Убрать из табеля" : "Убрать из графика";

  useEffect(() => {
    let active = true;
    setPreview(null); setReason(""); setConfirming(false);
    getGridRowRemovalPreview(month, kind, rowKey).then((result) => {
      if (active) { setPreview(result); setReason(result.can_remove ? "" : result.reason || "Строку нельзя убрать."); }
    }).catch((error) => { if (active) setReason(gridErrorMessage(error)); });
    return () => { active = false; };
  }, [month, kind, rowKey, revision]);

  const confirm = async () => {
    if (!preview || !preview.can_remove || blockedReason || busy) return;
    if (preview.revision !== revision) {
      setReason("Сетка изменилась. Откройте строку заново."); return;
    }
    setBusy(true); setReason("");
    try {
      await removeGridRow(month, kind, rowKey, revision);
      await onRemoved();
    } catch (error) { setReason(gridErrorMessage(error)); }
    finally { setBusy(false); }
  };

  return <>
    <div className="shrink-0 space-y-1" data-row-removal={rowKey}>
      <button type="button" disabled={!preview?.can_remove || !!blockedReason || busy}
        onClick={() => setConfirming(true)} className="whitespace-nowrap rounded border border-rose-600 px-4 py-2 text-rose-700 disabled:opacity-50">
        {label}</button>
      {(reason || blockedReason) && <p role="alert" className="max-w-64 text-sm text-rose-700 dark:text-rose-300">
        {blockedReason || reason}</p>}
      {!preview && !reason && <p className="max-w-64 text-sm text-zinc-500">Проверка возможности исключения…</p>}
    </div>
    {confirming && <div className="fixed inset-0 z-[120] flex items-center justify-center bg-black/70 p-4">
      <div role="alertdialog" aria-modal="true" aria-label={`Подтверждение исключения строки · ${label}`}
        className="max-h-[90vh] w-full max-w-xl space-y-2 overflow-auto rounded-xl border border-rose-400 bg-white p-5 text-zinc-900 shadow-xl dark:bg-zinc-900 dark:text-white">
        <p className="font-semibold">{label} за {month}?</p>
        <p>{preview?.employee_name} · {preview?.position_name || "Основание не указано"} · {preview?.rate_display || "Ставка не указана"}</p>
        <p>Заполненных дней: {preview?.filled_count ?? 0}.</p>
        <p className="text-sm">Исключается только выбранная строка. Её сохранённые данные остаются в истории.</p>
        {reason && <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">{reason}</p>}
        <div className="flex gap-2"><button type="button" disabled={busy}
          onClick={() => void confirm()} className="rounded bg-rose-700 px-4 py-2 text-white disabled:opacity-50">
          Подтвердить исключение</button>
          <button type="button" disabled={busy} onClick={() => { setConfirming(false); setReason(""); }}
            className="rounded border px-4 py-2">Назад</button></div>
      </div>
    </div>}
  </>;
}
