"use client";

import * as React from "react";
import {
  confirmExistingEmployeeIin,
  runActiveEmployeePersonCardPreflight,
  type ActiveEmployeePersonCardPreflight,
} from "../_lib/personnelMigrationApi.client";

type Props = { employeeId: number; onCreatePerson: () => void };

export default function ConfirmEmployeeIinAction({ employeeId, onCreatePerson }: Props) {
  const [preflight, setPreflight] = React.useState<ActiveEmployeePersonCardPreflight | null>(null);
  const [iin, setIin] = React.useState("");
  const [documentConfirmed, setDocumentConfirmed] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [saved, setSaved] = React.useState(false);

  const refresh = React.useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setPreflight(await runActiveEmployeePersonCardPreflight(employeeId));
    } catch {
      setError("Не удалось проверить ИИН сотрудника. Повторите проверку.");
    } finally {
      setLoading(false);
    }
  }, [employeeId]);

  React.useEffect(() => { void refresh(); }, [refresh]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (saving || iin.length !== 12 || !documentConfirmed) return;
    setSaving(true);
    setError("");
    try {
      await confirmExistingEmployeeIin(employeeId, iin);
      setIin("");
      setDocumentConfirmed(false);
      setSaved(true);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось подтвердить ИИН.");
    } finally {
      setSaving(false);
    }
  }

  if (loading && !preflight) return <p className="mt-3 text-sm">Проверка ИИН…</p>;
  if (!preflight) return <div className="mt-3 text-sm" role="status">{error}<button type="button" onClick={() => void refresh()} className="ml-2 underline">Повторить</button></div>;
  if (preflight.iin.present && !saved) return null;

  return <section className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm" aria-label="Подтверждение ИИН сотрудника">
    {saved || preflight.iin.present ? <>
      <p role="status">ИИН подтверждён для существующего сотрудника. Теперь создайте и привяжите личную карточку.</p>
      <button type="button" onClick={onCreatePerson} className="mt-3 rounded bg-blue-600 px-3 py-2 text-white">Создать рабочую личную карточку</button>
    </> : <form onSubmit={(event) => void submit(event)} className="space-y-3">
      <h3 className="font-medium">Подтвердить ИИН</h3>
      <p>Сверьте ИИН с кадровым документом. Будет дополнена существующая запись сотрудника; личная карточка и назначение пока не создаются.</p>
      <label className="block">ИИН из документа
        <input aria-label="ИИН из документа" type="text" inputMode="numeric" autoComplete="off" maxLength={12}
          value={iin} onChange={(event) => setIin(event.target.value.replace(/\D/g, "").slice(0, 12))}
          className="mt-1 block w-full max-w-xs rounded border p-2 font-mono" />
      </label>
      <label className="flex items-start gap-2"><input type="checkbox" checked={documentConfirmed}
        onChange={(event) => setDocumentConfirmed(event.target.checked)} />ИИН сверен с кадровым документом</label>
      <button type="submit" disabled={saving || iin.length !== 12 || !documentConfirmed}
        className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">{saving ? "Сохранение…" : "Подтвердить ИИН"}</button>
    </form>}
    {error ? <p role="alert" className="mt-2 text-red-700">{error}</p> : null}
  </section>;
}
