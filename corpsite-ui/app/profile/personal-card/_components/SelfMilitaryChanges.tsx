"use client";

import * as React from "react";
import type { PprMilitaryRecordResponse } from "@/app/directory/personnel/_lib/pprQueryTypes";
import { militaryRecordKindLabel } from "@/app/directory/personnel/_lib/pprCardPresentation";
import { formatPersonnelDayDateForDisplay } from "@/lib/personnelDayDate";
import { buildMilitaryServiceRecordPayload, militaryRecordToFormState,
  validateMilitaryServiceFormForSubmit, type MilitaryServiceFormState } from
  "@/app/directory/personnel/_lib/pprMilitaryServiceForm";
import { EMPTY_MILITARY_FORM, MilitaryRecordFormFields } from
  "@/app/directory/personnel/_components/PprCardMilitarySection";
import { resubmitMyCardChangeRequest, submitMyCardChangeRequest, type CardChangeRequest } from "../_lib/selfPersonalCardApi.client";
import { ChangeModal, changeError } from "./SelfChangeControls";

type Props = {
  records: PprMilitaryRecordResponse[];
  requests: CardChangeRequest[];
  onSaved: (request: CardChangeRequest) => Promise<void>;
};

const columns = [
  ["record_kind", "Вид записи"], ["military_rank", "Воинское звание"],
  ["registration_category", "Категория учёта"], ["fitness_category", "Категория годности"],
  ["registered_at", "Дата постановки"], ["notes", "Примечание"],
] as const;
function displayValue(key: typeof columns[number][0], value: unknown): string {
  if (value == null || value === "") return "—";
  if (key === "record_kind") return militaryRecordKindLabel(String(value));
  if (key === "registered_at") return formatPersonnelDayDateForDisplay(String(value), "document");
  return String(value);
}

export default function SelfMilitaryChanges({ records, requests, onSaved }: Props) {
  const [open, setOpen] = React.useState(false);
  const [target, setTarget] = React.useState<PprMilitaryRecordResponse | null>(null);
  const [retry, setRetry] = React.useState<CardChangeRequest | null>(null);
  const [form, setForm] = React.useState<MilitaryServiceFormState>(EMPTY_MILITARY_FORM);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const pendingAddition = requests.some((item) => item.request_kind === "addition" && item.status === "pending");

  function begin(record: PprMilitaryRecordResponse | null, request: CardChangeRequest | null = null) {
    setTarget(record); setRetry(request);
    setForm(request ? militaryRecordToFormState(request.proposed as PprMilitaryRecordResponse)
      : record ? militaryRecordToFormState(record) : EMPTY_MILITARY_FORM);
    setError(""); setOpen(true);
  }

  async function submit() {
    if (busy) return;
    const valid = validateMilitaryServiceFormForSubmit(form);
    if (!valid.ok) { setError(valid.message); return; }
    setBusy(true); setError("");
    try {
      const body = {
        section: "military" as const,
        request_kind: target ? "correction" as const : "addition" as const,
        ...(target?.record_id ? { record_id: target.record_id, expected_updated_at: target.updated_at } : {}),
        proposed: buildMilitaryServiceRecordPayload(form) as Record<string, unknown>,
      };
      const accepted = retry ? await resubmitMyCardChangeRequest(retry, body) : await submitMyCardChangeRequest(body);
      setOpen(false); setRetry(null);
      await onSaved(accepted);
    } catch (caught) { setError(changeError(caught, "Не удалось отправить сведения воинского учёта.")); }
    finally { setBusy(false); }
  }

  return <div className="space-y-3">
    {records.length === 0 && <button type="button" disabled={pendingAddition}
      data-testid="self-military-add" className="mt-3 text-sm text-blue-700 underline disabled:opacity-50"
      onClick={() => begin(null)}>Добавить сведения</button>}
    <div className="overflow-x-auto"><table className="w-full min-w-[900px] table-fixed text-left text-sm" aria-label="Воинский учёт">
      <thead className="bg-zinc-50"><tr>{columns.map(([, label]) => <th key={label} className="px-2 py-2">{label}</th>)}<th className="w-44 px-2 py-2">Действия</th></tr></thead>
      <tbody>
        {records.map((record, index) => <tr key={record.record_id ?? index} className="border-t">
          {columns.map(([key]) => <td key={key} className="break-words px-2 py-2">{displayValue(key, record[key])}</td>)}
          <td className="px-2 py-2"><button type="button" disabled={requests.some((item) => item.status === "pending" && item.record_id === record.record_id)}
            className="text-blue-700 underline disabled:opacity-50" onClick={() => begin(record)}>Предложить исправление</button></td>
        </tr>)}
        {records.length === 0 && <tr><td colSpan={columns.length + 1} className="px-2 py-3 text-zinc-500">Сведения пока не заполнены.</td></tr>}
      </tbody>
    </table></div>
    {requests.filter((item) => item.status !== "withdrawn").map((item) => <div key={item.request_id}
      data-testid={`self-military-request-${item.request_id}`} className="rounded border p-3 text-sm">
      <strong>{item.request_kind === "addition" ? "Новая запись" : "Исправление"}: {item.status === "pending" ? "На проверке у кадровика" : item.status === "approved" ? "Одобрено" : "Возвращено на доработку"}</strong>
      <p className="mt-1">Предложено: {String(item.proposed.record_kind ?? "—")}, {String(item.proposed.military_rank ?? item.proposed.obligation_status ?? "—")}</p>
      {item.reason && <p>Комментарий кадровика: {item.reason}</p>}
      {item.status === "returned" && <button type="button" className="mt-2 text-blue-700 underline"
        onClick={() => begin(records.find((record) => record.record_id === item.record_id) ?? null, item)}>Исправить и отправить повторно</button>}
    </div>)}
    {open && <ChangeModal title={target ? "Исправление воинского учёта" : "Добавление сведений воинского учёта"}
      onClose={() => { if (!busy) setOpen(false); }}>
      <p className="my-3 text-sm text-zinc-600">Сведения появятся в карточке после одобрения кадровиком.</p>
      <MilitaryRecordFormFields form={form} onChange={setForm} />
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <button type="button" disabled={busy} onClick={() => void submit()}
        className="mt-4 rounded bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">Отправить на проверку</button>
    </ChangeModal>}
  </div>;
}
