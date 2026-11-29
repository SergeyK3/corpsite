"use client";

import * as React from "react";
import { formatPersonnelDayDateForDisplay, isValidPersonnelDayDateIso, parsePersonnelDayDateInput } from "@/lib/personnelDayDate";
import type { PprGeneralResponse } from "@/app/directory/personnel/_lib/pprQueryTypes";
import { resubmitMyCardChangeRequest, submitMyCardChangeRequest, type CardChangeRequest } from "../_lib/selfPersonalCardApi.client";
import { ChangeModal, changeError } from "./SelfChangeControls";

type Field = "iin" | "birth_date";
type Props = {
  general: PprGeneralResponse;
  iin: string | null;
  requests: CardChangeRequest[];
  onSaved: (request: CardChangeRequest) => Promise<void>;
};

function maskedBirth(raw: string): string {
  const digits = raw.replace(/\D/g, "").slice(0, 8);
  if (digits.length <= 2) return digits;
  if (digits.length <= 4) return `${digits.slice(0, 2)}.${digits.slice(2)}`;
  return `${digits.slice(0, 2)}.${digits.slice(2, 4)}.${digits.slice(4)}`;
}

export default function SelfGeneralChanges({ general, iin, requests, onSaved }: Props) {
  const [field, setField] = React.useState<Field | null>(null);
  const [draft, setDraft] = React.useState("");
  const [retry, setRetry] = React.useState<CardChangeRequest | null>(null);
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const pending = requests.some((item) => item.status === "pending");
  const currentIin = iin ?? general.iin ?? "";

  function open(next: Field, request: CardChangeRequest | null = null) {
    setField(next);
    setRetry(request);
    setDraft(request ? String(request.proposed[next] ?? "") :
      next === "iin" ? currentIin : formatPersonnelDayDateForDisplay(general.birth_date, "birth"));
    setError("");
  }

  async function submit() {
    if (!field || busy || pending) return;
    let value = draft.trim();
    if (field === "iin") {
      value = value.replace(/\D/g, "");
      if (!/^\d{12}$/.test(value)) { setError("ИИН должен содержать ровно 12 цифр."); return; }
    } else {
      value = parsePersonnelDayDateInput(value);
      if (!isValidPersonnelDayDateIso(value)) { setError("Укажите полную дату в формате ДД.ММ.ГГГГ."); return; }
    }
    setBusy(true); setError("");
    try {
      const body = { section: "general" as const, request_kind: "correction" as const,
        expected_updated_at: general.updated_at, proposed: { [field]: value } };
      const accepted = retry
        ? await resubmitMyCardChangeRequest(retry, body)
        : await submitMyCardChangeRequest(body);
      setField(null); setRetry(null);
      await onSaved(accepted);
    } catch (caught) { setError(changeError(caught, "Не удалось отправить сведения.")); }
    finally { setBusy(false); }
  }

  return <>
    <dl className="grid gap-3 sm:grid-cols-2">
      {(["iin", "birth_date"] as const).map((key) => {
        const value = key === "iin" ? currentIin : general.birth_date;
        return <div key={key}>
          <dt className="text-sm text-zinc-500">{key === "iin" ? "ИИН" : "Дата рождения"}</dt>
          <dd className="mt-1 flex flex-wrap items-center gap-3">
            <span>{value ? key === "birth_date" ? formatPersonnelDayDateForDisplay(value, "birth") : value : key === "iin" ? "Не указан" : "Не указана"}</span>
            <button type="button" disabled={pending} data-testid={`self-general-edit-${key}`}
              className="text-sm text-blue-700 underline disabled:opacity-50 dark:text-blue-300"
              onClick={() => open(key)}>{value ? "Предложить исправление" : "Заполнить"}</button>
          </dd>
        </div>;
      })}
    </dl>
    {requests.filter((item) => item.status !== "withdrawn").map((item) => {
      const key = "iin" in item.proposed ? "iin" : "birth_date";
      const label = key === "iin" ? "ИИН" : "Дата рождения";
      return <div key={item.request_id} className="mt-3 rounded border p-3 text-sm" data-testid={`self-general-request-${item.request_id}`}>
        <strong>{label}: {item.status === "pending" ? "На проверке у кадровика" : item.status === "approved" ? "Одобрено" : "Возвращено на доработку"}</strong>
        <p className="mt-1">Предложено: {key === "birth_date" ? formatPersonnelDayDateForDisplay(String(item.proposed[key] ?? ""), "birth") : String(item.proposed[key] ?? "—")}</p>
        {item.reason && <p>Комментарий кадровика: {item.reason}</p>}
        {item.status === "returned" && <button type="button" className="mt-2 text-blue-700 underline" onClick={() => open(key, item)}>Исправить и отправить повторно</button>}
      </div>;
    })}
    {field && <ChangeModal title={field === "iin" ? "Изменение ИИН" : "Изменение даты рождения"} onClose={() => { if (!busy) setField(null); }}>
      <p className="mt-3 text-sm text-zinc-600">Новое значение появится в карточке после одобрения кадровиком.</p>
      <label className="mt-4 block text-sm">{field === "iin" ? "ИИН" : "Дата рождения"}
        <input type="text" inputMode="numeric" autoComplete="off" value={draft}
          maxLength={field === "iin" ? 12 : 10} placeholder={field === "iin" ? "12 цифр" : "ДД.ММ.ГГГГ"}
          data-testid={field === "iin" ? "self-general-iin-input" : "self-general-birth-input"}
          onChange={(event) => setDraft(field === "iin" ? event.target.value.replace(/\D/g, "").slice(0, 12) : maskedBirth(event.target.value))}
          className="mt-1 w-full rounded border border-zinc-300 px-3 py-2 dark:border-zinc-700 dark:bg-zinc-950" />
      </label>
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <button type="button" disabled={busy} onClick={() => void submit()}
        className="mt-4 rounded bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">Отправить на проверку</button>
    </ChangeModal>}
  </>;
}
