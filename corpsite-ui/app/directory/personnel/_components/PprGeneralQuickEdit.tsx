"use client";

import * as React from "react";
import { apiFetchJson } from "@/lib/api";
import type { PprCompositeReadResponse } from "../_lib/pprQueryTypes";

type General = PprCompositeReadResponse["general"];
export type GeneralEditField = "name" | "iin" | "birth_date";

export default function PprGeneralQuickEdit({ personId, general, editing, onClose, onSaved }: {
  personId: number;
  general: General;
  editing: GeneralEditField | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [lastName, setLastName] = React.useState(general.last_name ?? "");
  const [firstName, setFirstName] = React.useState(general.first_name ?? "");
  const [middleName, setMiddleName] = React.useState(general.middle_name ?? "");
  const [iin, setIin] = React.useState(general.iin ?? "");
  const [birthDate, setBirthDate] = React.useState(general.birth_date ?? "");
  const [confirm, setConfirm] = React.useState(false);
  const [reason, setReason] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    if (editing) return;
    setLastName(general.last_name ?? "");
    setFirstName(general.first_name ?? "");
    setMiddleName(general.middle_name ?? "");
    setIin(general.iin ?? "");
    setBirthDate(general.birth_date ?? "");
  }, [editing, general.last_name, general.first_name, general.middle_name, general.iin, general.birth_date]);

  const changed = editing === "name"
    ? lastName.trim() !== (general.last_name ?? "") || firstName.trim() !== (general.first_name ?? "") || middleName.trim() !== (general.middle_name ?? "")
    : editing === "iin" ? iin.trim() !== (general.iin ?? "")
      : editing === "birth_date" ? birthDate !== (general.birth_date ?? "") : false;

  async function save() {
    if (!editing || !changed || busy || reason.trim().length < 3) return;
    setBusy(true);
    setError("");
    try {
      if (editing === "name") {
        await apiFetchJson(`/api/ppr/persons/${personId}/general/name`, { method: "PUT", body: {
          expected_full_name: general.full_name,
          last_name: lastName.trim(), first_name: firstName.trim(),
          middle_name: middleName.trim() || null, reason: reason.trim(),
        } });
      } else {
        await apiFetchJson(`/api/ppr/persons/${personId}/general/identity`, { method: "PUT", body: {
          expected_updated_at: general.updated_at,
          ...(editing === "iin" ? { iin: iin.trim() } : { birth_date: birthDate }),
          reason: reason.trim(),
        } });
      }
      setConfirm(false);
      setReason("");
      onClose();
      onSaved();
    } catch (cause) {
      const failure = cause as { message?: string };
      setError(failure.message || "Не удалось сохранить исправление. Введённые данные сохранены.");
    } finally {
      setBusy(false);
    }
  }

  if (!editing) return null;
  return <div data-testid="ppr-general-quick-edit" className="mt-4 rounded-lg border border-blue-200 p-4 text-sm dark:border-blue-900">
    <h3 className="font-medium">{editing === "name" ? "ФИО" : editing === "iin" ? "ИИН" : "Дата рождения"}</h3>
    {editing === "name" ? <div className="mt-3 grid gap-3 sm:grid-cols-3">
      <label>Фамилия<input aria-label="Фамилия" value={lastName} maxLength={200} onChange={(event) => setLastName(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
      <label>Имя<input aria-label="Имя" value={firstName} maxLength={200} onChange={(event) => setFirstName(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
      <label>Отчество<input aria-label="Отчество" value={middleName} maxLength={200} onChange={(event) => setMiddleName(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
    </div> : editing === "iin" ? <label className="mt-3 block">ИИН<input aria-label="ИИН" inputMode="numeric" maxLength={12} value={iin}
      onChange={(event) => setIin(event.target.value.replace(/\D/g, "").slice(0, 12))} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
      : <label className="mt-3 block">Дата рождения<input aria-label="Дата рождения" type="date" value={birthDate}
        onChange={(event) => setBirthDate(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>}
    <div className="mt-3 flex gap-2">
      {changed ? <button type="button" data-testid="ppr-general-save" disabled={busy} onClick={() => setConfirm(true)}
        className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">Сохранить</button> : null}
      <button type="button" disabled={busy} onClick={onClose} className="rounded border px-3 py-2">Закрыть</button>
    </div>
    {confirm ? <div role="dialog" aria-modal="true" aria-label="Основание исправления" className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
      <div className="w-full max-w-lg rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-950">
        <h4 className="font-semibold">Основание исправления</h4>
        <label className="mt-3 block">Укажите основание *<textarea aria-label="Основание" value={reason} minLength={3} maxLength={1000}
          onChange={(event) => setReason(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-950" /></label>
        {error ? <p role="alert" className="mt-2 text-red-700">{error}</p> : null}
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" disabled={busy} onClick={() => setConfirm(false)} className="rounded border px-3 py-2">Вернуться к форме</button>
          <button type="button" data-testid="ppr-general-confirm" disabled={busy || reason.trim().length < 3}
            onClick={() => void save()} className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">Подтвердить и сохранить</button>
        </div>
      </div>
    </div> : null}
  </div>;
}
