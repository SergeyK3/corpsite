"use client";

import * as React from "react";
import { confirmExistingEmployeeIin } from "../_lib/personnelMigrationApi.client";

type Props = { employeeId: number; onSaved: () => void };

export default function LinkedEmployeeIinConfirmation({ employeeId, onSaved }: Props) {
  const [iin, setIin] = React.useState("");
  const [confirmed, setConfirmed] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (saving || iin.length !== 12 || !confirmed) return;
    setSaving(true);
    setError("");
    try {
      await confirmExistingEmployeeIin(employeeId, iin);
      setIin("");
      setConfirmed(false);
      onSaved();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось подтвердить ИИН.");
    } finally {
      setSaving(false);
    }
  }

  return <form onSubmit={(event) => void submit(event)} className="mt-4 space-y-3 rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm dark:border-amber-900 dark:bg-amber-950/30" aria-label="Подтверждение ИИН связанной карточки">
    <h3 className="font-medium">Подтвердить ИИН</h3>
    <p>Сверьте ИИН с кадровым документом. Он будет записан в существующую личную карточку; связь с сотрудником сохранится.</p>
    <label className="block">ИИН из документа
      <input aria-label="ИИН из документа" type="text" inputMode="numeric" autoComplete="off" maxLength={12}
        value={iin} onChange={(event) => setIin(event.target.value.replace(/\D/g, "").slice(0, 12))}
        className="mt-1 block w-full max-w-xs rounded border p-2 font-mono" />
    </label>
    <label className="flex items-start gap-2"><input type="checkbox" checked={confirmed}
      onChange={(event) => setConfirmed(event.target.checked)} />ИИН сверен с кадровым документом</label>
    <button type="submit" disabled={saving || iin.length !== 12 || !confirmed}
      className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">{saving ? "Сохранение…" : "Подтвердить ИИН"}</button>
    {error ? <p role="alert" className="text-red-700">{error}</p> : null}
  </form>;
}
