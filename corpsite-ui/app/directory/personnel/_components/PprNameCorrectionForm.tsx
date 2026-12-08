"use client";

import * as React from "react";
import { formatThrownError } from "@/lib/i18n";
import { correctPprName, type PprNameCorrectionResult } from "../_lib/pprNameCorrectionApi.client";
import type { PprCompositeReadResponse } from "../_lib/pprQueryTypes";

type Props = {
  personId: number;
  general: PprCompositeReadResponse["general"];
  onSaved: (result: PprNameCorrectionResult) => void;
  onCancel: () => void;
};

export default function PprNameCorrectionForm({ personId, general, onSaved, onCancel }: Props) {
  const [lastName, setLastName] = React.useState(general.last_name ?? "");
  const [firstName, setFirstName] = React.useState(general.first_name ?? "");
  const [middleName, setMiddleName] = React.useState(general.middle_name ?? "");
  const [reason, setReason] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || !lastName.trim() || !firstName.trim() || reason.trim().length < 3) return;
    setSaving(true);
    setError(null);
    try {
      const result = await correctPprName(personId, {
        expected_full_name: general.full_name,
        last_name: lastName.trim(), first_name: firstName.trim(),
        middle_name: middleName.trim() || null, reason: reason.trim(),
      });
      onSaved(result);
    } catch (cause) {
      setError(formatThrownError(cause, { fallback: "Не удалось исправить ФИО." }));
    } finally {
      setSaving(false);
    }
  }

  return <form data-testid="ppr-name-correction-form" onSubmit={(event) => void submit(event)}
    className="mt-4 grid gap-3 rounded-lg border border-blue-200 bg-blue-50/40 p-4 text-sm dark:border-blue-900 dark:bg-blue-950/20">
    <p className="font-medium">Исправить ФИО</p>
    <p>Текущее ФИО: {general.full_name}</p>
    <label>Фамилия *<input aria-label="Фамилия" required maxLength={200} value={lastName}
      onChange={(event) => setLastName(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
    <label>Имя *<input aria-label="Имя" required maxLength={200} value={firstName}
      onChange={(event) => setFirstName(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
    <label>Отчество<input aria-label="Отчество" maxLength={200} value={middleName}
      onChange={(event) => setMiddleName(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
    <label>Причина исправления *<textarea aria-label="Причина исправления" required minLength={3} maxLength={1000}
      value={reason} onChange={(event) => setReason(event.target.value)} rows={2}
      className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
    {error ? <p role="alert" className="text-red-700 dark:text-red-300">{error}</p> : null}
    <div className="flex justify-end gap-2">
      <button type="button" disabled={saving} onClick={onCancel} className="rounded border px-3 py-2">Отмена</button>
      <button type="submit" disabled={saving || !lastName.trim() || !firstName.trim() || reason.trim().length < 3}
        className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">
        {saving ? "Сохранение…" : "Сохранить ФИО"}
      </button>
    </div>
  </form>;
}
