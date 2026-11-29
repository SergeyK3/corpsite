"use client";

import * as React from "react";
import PersonnelDayDateField, { focusPersonnelDayDateField } from "@/lib/PersonnelDayDateField";
import { validatePersonnelDayDateInput } from "@/lib/personnelDayDate";
import { relationshipTypeLabel, relationshipTypeOptions } from "@/app/directory/personnel/_lib/pprCardPresentation";
import { api, changeError, ChangeModal } from "./SelfChangeControls";
import { formatPersonnelDayDateForDisplay } from "@/lib/personnelDayDate";

type Relative = { record_id: number; updated_at: string; relationship_type: string; full_name: string;
  birth_date?: string | null; birth_place?: string | null; organization_name?: string | null;
  residence_address?: string | null; notes?: string | null };
type Proposal = Omit<Relative, "record_id" | "updated_at">;
type Request = { request_id: string; request_kind: "correction" | "addition" | "deletion"; relative_id: number | null;
  expected_updated_at: string | null; proposed: Proposal; status: "pending" | "returned" | "approved" | "withdrawn";
  revision: number; reason: string; approved_relative_id: number | null };

const buttonClass = "rounded-md border border-blue-600 px-3 py-1.5 text-sm font-medium text-blue-700 hover:bg-blue-50 dark:text-blue-300";
const fieldClass = "mt-1 w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950";
const sameAddressValue = "Проживает со мной";
const fields = ["relationship_type", "full_name", "birth_date", "birth_place", "organization_name", "residence_address", "notes"] as const;
const blank: Proposal = { relationship_type: "", full_name: "", birth_date: null, birth_place: null,
  organization_name: null, residence_address: null, notes: null };

function values(record: Relative | Proposal): Proposal {
  return Object.fromEntries(fields.map((key) => [key, record[key] ?? null])) as Proposal;
}

export default function SelfRelativeChanges({ records, onSaved }: { records: Relative[]; onSaved: () => Promise<void> }) {
  const [requests, setRequests] = React.useState<Request[]>([]);
  const [open, setOpen] = React.useState(false);
  const [mode, setMode] = React.useState<"addition" | "correction">("correction");
  const [selected, setSelected] = React.useState<Relative | null>(null);
  const [returned, setReturned] = React.useState<Request | null>(null);
  const [draft, setDraft] = React.useState<Proposal | null>(null);
  const [sameAddress, setSameAddress] = React.useState(false);
  const [detailsOpen, setDetailsOpen] = React.useState(false);
  const [error, setError] = React.useState("");
  const [success, setSuccess] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [deletionRetry, setDeletionRetry] = React.useState<Request | null>(null);
  const requestSnapshot = React.useRef<string | null>(null);
  const onSavedRef = React.useRef(onSaved);
  React.useEffect(() => { onSavedRef.current = onSaved; }, [onSaved]);

  React.useEffect(() => {
    let active = true;
    const refresh = () => { void api<{ items: Request[] }>("/api/ppr/me/relative-change-requests")
      .then((data) => { if (active) {
        setRequests(data.items);
        const snapshot = JSON.stringify(data.items.map((item) => [item.request_id, item.status, item.revision]));
        if (requestSnapshot.current !== snapshot) { requestSnapshot.current = snapshot; void onSavedRef.current(); }
      } })
      .catch(() => { if (active) setError("Не удалось загрузить заявки."); }); };
    refresh();
    window.addEventListener("focus", refresh);
    const timer = window.setInterval(refresh, 15000);
    return () => { active = false; window.removeEventListener("focus", refresh); window.clearInterval(timer); };
  }, []);

  const latestFor = (record: Relative) => requests.find((item) => (item.status === "pending" || item.status === "returned") &&
    (item.relative_id === record.record_id || item.approved_relative_id === record.record_id));
  const editableRecords = records.filter((record) => latestFor(record)?.status !== "pending");
  const pendingAddition = requests.find((item) => item.request_kind === "addition" && item.status === "pending");
  const additions = requests.filter((item) => item.request_kind === "addition" && (item.status === "pending" || item.status === "returned"));

  async function removeRecord(record: Relative) {
    if (!window.confirm(`Удалить запись «${record.full_name}»? Она останется в карточке до одобрения кадровиком.`)) return;
    setError("");
    try { const updated = await api<Request>(`/api/ppr/me/relatives/${record.record_id}/delete-change-requests`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_updated_at: record.updated_at }) });
      setRequests((old) => [updated, ...old]); setSuccess("Заявка сохранена и отправлена кадровику");
    } catch (caught) { setError(changeError(caught, "Не удалось отправить заявку на удаление.")); }
  }

  async function withdrawRequest(request: Request) {
    if (!window.confirm(request.status === "returned" ? "Удалить возвращённую заявку? История обработки сохранится." : "Отозвать заявку?")) return;
    setError("");
    try { await api(`/api/ppr/me/relative-change-requests/${request.request_id}/withdraw`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ expected_revision: request.revision }) });
      setRequests((old) => old.filter((item) => item.request_id !== request.request_id));
      setSuccess(request.status === "returned" ? "Возвращённая заявка удалена" : "Заявка отозвана");
    } catch (caught) { setError(changeError(caught, "Не удалось закрыть заявку.")); }
  }

  async function resendDeletion() {
    if (!deletionRetry) return;
    const record = records.find((item) => item.record_id === deletionRetry.relative_id);
    if (!record) { setError("Запись не найдена. Обновите карточку."); return; }
    setError("");
    try { const updated = await api<Request>(`/api/ppr/me/relative-change-requests/${deletionRetry.request_id}/resubmit-deletion`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: deletionRetry.revision, expected_updated_at: record.updated_at }) });
      setRequests((old) => [updated, ...old.filter((item) => item.request_id !== updated.request_id)]);
      setDeletionRetry(null); setSuccess("Заявка сохранена и отправлена кадровику");
    } catch (caught) { setError(changeError(caught, "Не удалось отправить заявку повторно.")); }
  }

  function edit(record: Relative, previous?: Request) {
    const initial = values(previous?.proposed ?? record);
    setMode("correction"); setSelected(record); setReturned(previous ?? null); setDraft(initial);
    setSameAddress(initial.residence_address === sameAddressValue);
    setDetailsOpen(false); setError(""); setOpen(true);
  }

  function add(previous?: Request) {
    const initial = values(previous?.proposed ?? blank);
    setMode("addition"); setSelected(null); setReturned(previous ?? null); setDraft(initial);
    setSameAddress(initial.residence_address === sameAddressValue);
    setDetailsOpen(false); setError(""); setOpen(true);
  }

  function update(key: keyof Proposal, value: string | null) {
    setDraft((old) => old ? { ...old, [key]: value } : old);
  }

  function relationship(value: string) {
    if (!draft) return;
    if (value === "son" || value === "daughter") {
      const together = !draft.residence_address || draft.residence_address === sameAddressValue;
      setSameAddress(together);
      setDraft({ ...draft, relationship_type: value,
        residence_address: together ? sameAddressValue : draft.residence_address });
    } else {
      setSameAddress(false);
      setDraft({ ...draft, relationship_type: value,
        residence_address: draft.residence_address === sameAddressValue ? null : draft.residence_address });
    }
  }

  async function send() {
    if (!draft || (mode === "correction" && !selected) || busy) return;
    const birthError = validatePersonnelDayDateInput(draft.birth_date ?? "", "birth");
    if (birthError) { setError(`Дата рождения: ${birthError}`); focusPersonnelDayDateField(document.body, "birth_date"); return; }
    setBusy(true); setError("");
    try {
      const path = returned ? `/api/ppr/me/relative-change-requests/${returned.request_id}/resubmit`
        : mode === "addition" ? "/api/ppr/me/relatives/change-requests"
        : `/api/ppr/me/relatives/${selected!.record_id}/change-requests`;
      const body = { proposed: draft,
        ...(mode === "correction" ? { expected_updated_at: selected!.updated_at } : {}),
        ...(returned ? { expected_revision: returned.revision } : {}) };
      const updated = await api<Request>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      setRequests((old) => [updated, ...old.filter((item) => item.request_id !== updated.request_id)]);
      setOpen(false);
      setSuccess("Заявка сохранена и отправлена кадровику");
    } catch (caught) { setError(changeError(caught, "Не удалось отправить заявку.")); }
    finally { setBusy(false); }
  }

  const child = draft?.relationship_type === "son" || draft?.relationship_type === "daughter";
  return <div className="mt-3 space-y-3" data-testid="self-relative-changes">
    {success && <p role="status" className="rounded border border-green-300 bg-green-50 p-2 text-sm text-green-900">{success}</p>}
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-semibold">Родственники</h2>
      <button type="button" className={`${buttonClass} disabled:opacity-50`} disabled={!!pendingAddition} onClick={() => add()}>Добавить запись</button>
    </div>
    <p className="text-sm text-zinc-600">Новая запись или исправление действующей записи поступят кадровику на проверку. Сведения принимаются со слов сотрудника, подтверждающие документы не требуются.</p>
    {pendingAddition && <p className="text-sm text-amber-800">Новый родственник уже на проверке. Дождитесь решения кадровика.</p>}
    <div className="overflow-x-auto"><table className="w-full min-w-[1250px] table-fixed text-left text-sm" aria-label="Родственники"><thead className="bg-zinc-50"><tr>
      <th className="w-24 px-2 py-2">Версия</th><th className="px-2 py-2">ФИО</th><th className="px-2 py-2">Степень родства</th>
      <th className="px-2 py-2">Дата рождения</th><th className="px-2 py-2">Организация</th><th className="px-2 py-2">Адрес</th>
      <th className="px-2 py-2">Примечание</th><th className="w-44 px-2 py-2">Статус</th><th className="w-56 px-2 py-2">Действия</th>
    </tr></thead><tbody>
    {records.flatMap((record) => {
      const request = latestFor(record); const pending = request?.status === "pending";
      const row = (item: Partial<Proposal>, version: string, key: string, status: React.ReactNode, actions: React.ReactNode) =>
        <tr key={key} data-testid={key} className={`border-t align-top ${version === "Предложено" && request?.status === "returned" ? "outline outline-1 outline-rose-400 bg-rose-50/40" : ""}`}>
          <th scope="row" className="px-2 py-2 text-left">{version}</th><td className="break-words px-2 py-2">{item.full_name || "—"}</td>
          <td className="break-words px-2 py-2">{relationshipTypeLabel(item.relationship_type ?? null)}</td>
          <td className="px-2 py-2">{item.birth_date ? formatPersonnelDayDateForDisplay(item.birth_date, "birth") : "—"}</td>
          <td className="break-words px-2 py-2">{item.organization_name || "—"}</td><td className="break-words px-2 py-2">{item.residence_address || "—"}</td>
          <td className="break-words px-2 py-2">{item.notes || "—"}</td><td className="px-2 py-2">{status}</td>
          <td className="px-2 py-2"><div className="flex flex-wrap gap-2 [&_button]:whitespace-nowrap">{actions}</div></td></tr>;
      const active = row(record, "Сейчас", `self-relative-record-${record.record_id}`, "Действует", <>
        <button type="button" disabled={pending} className="text-blue-700 underline disabled:opacity-50" onClick={() => edit(record)}>Изменить</button>
        <button type="button" disabled={pending} className="text-rose-700 underline disabled:opacity-50" onClick={() => void removeRecord(record)}>Удалить</button></>);
      if (!request) return [active];
      const proposed = row(request.request_kind === "deletion" ? record : request.proposed, request.request_kind === "deletion" ? "Удалить запись" : "Предложено",
        `self-relative-proposal-${request.request_id}`, <>{request.status === "pending" ? "На проверке у кадровика" : "Возвращено на доработку"}
          {request.status === "returned" && request.reason && <p className="mt-1">Комментарий кадровика: {request.reason}</p>}</>,
        request.status === "pending" ? <button type="button" className="text-rose-700 underline" onClick={() => void withdrawRequest(request)}>Отозвать заявку</button> : <>
          <button type="button" className="text-blue-700 underline" onClick={() => request.request_kind === "deletion" ? setDeletionRetry(request) : edit(record, request)}>Изменить</button>
          <button type="button" className="text-rose-700 underline" onClick={() => void withdrawRequest(request)}>Удалить заявку</button></>);
      return [active, proposed];
    })}
    {additions.map((request) => <tr key={request.request_id} data-testid={`self-relative-proposal-${request.request_id}`} className="border-t align-top"><th scope="row" className="px-2 py-2 text-left">Новая запись</th>
      <td className="break-words px-2 py-2">{request.proposed.full_name}</td><td className="px-2 py-2">{relationshipTypeLabel(request.proposed.relationship_type)}</td>
      <td className="px-2 py-2">{request.proposed.birth_date ? formatPersonnelDayDateForDisplay(request.proposed.birth_date, "birth") : "—"}</td>
      <td className="break-words px-2 py-2">{request.proposed.organization_name || "—"}</td><td className="break-words px-2 py-2">{request.proposed.residence_address || "—"}</td>
      <td className="break-words px-2 py-2">{request.proposed.notes || "—"}</td><td className="px-2 py-2">{request.status === "pending" ? "На проверке у кадровика" : "Возвращено на доработку"}
        {request.status === "returned" && request.reason && <p>Комментарий кадровика: {request.reason}</p>}</td>
      <td className="px-2 py-2"><div className="flex flex-wrap gap-2">{request.status === "pending" ? <button type="button" onClick={() => void withdrawRequest(request)}>Отозвать заявку</button> : <>
        <button type="button" onClick={() => add(request)}>Изменить</button><button type="button" onClick={() => void withdrawRequest(request)}>Удалить заявку</button></>}</div></td></tr>)}
    {!records.length && !additions.length && <tr><td colSpan={9} className="px-2 py-3 text-zinc-500">Записей о родственниках пока нет.</td></tr>}
    </tbody></table></div>
    {deletionRetry && <div className="rounded border p-3"><h3 className="font-semibold">Редактирование заявки</h3><p>Комментарий кадровика: {deletionRetry.reason}</p><p>Удаление будет повторно отправлено только после подтверждения.</p>
      <div className="mt-2 flex flex-wrap gap-2"><button type="button" className={buttonClass} onClick={() => void resendDeletion()}>Сохранить и отправить кадровику</button><button type="button" className={buttonClass} onClick={() => setDeletionRetry(null)}>Отмена</button></div></div>}
    {error && !open && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {open && <ChangeModal title={mode === "addition" ? "Добавление родственника" : "Исправление записи о родственнике"} onClose={() => setOpen(false)}>
      <p className="mt-3 text-sm text-zinc-600">{mode === "addition" ? "Новая запись появится в карточке после одобрения кадровиком." : "Исправление уйдёт кадровику; текущие данные сохранятся до одобрения."}</p>
      {mode === "correction" && <label className="mt-4 block text-sm">Запись
        <select className={fieldClass} value={selected?.record_id ?? ""} onChange={(event) => {
          const record = editableRecords.find((item) => item.record_id === Number(event.target.value));
          if (record) edit(record, latestFor(record)?.status === "returned" ? latestFor(record) : undefined);
          else { setSelected(null); setReturned(null); setDraft(null); }
        }}><option value="">Выберите родственника</option>{editableRecords.map((record) => <option key={record.record_id} value={record.record_id}>{record.full_name}</option>)}</select>
      </label>}
      {draft && <div className="mt-3 space-y-3">
        <label className="block text-sm">ФИО<input autoFocus className={fieldClass} value={draft.full_name ?? ""} onChange={(event) => update("full_name", event.target.value)} /></label>
        <label className="block text-sm">Степень родства<select className={fieldClass} value={draft.relationship_type ?? ""} onChange={(event) => relationship(event.target.value)}><option value="">Выберите степень родства</option>{relationshipTypeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
        <PersonnelDayDateField label="Дата рождения" fieldName="birth_date" mode="birth" value={draft.birth_date ?? ""}
          onChange={(value) => update("birth_date", value || null)} inputClassName={fieldClass} />
        {child && <fieldset className="text-sm"><legend className="font-medium">Место проживания ребёнка</legend><div className="mt-2 flex flex-wrap gap-4">
          <label><input type="radio" name="child-residence" checked={sameAddress} onChange={() => { setSameAddress(true); update("residence_address", sameAddressValue); }} /> Проживает со мной</label>
          <label><input type="radio" name="child-residence" checked={!sameAddress} onChange={() => { setSameAddress(false); update("residence_address", null); setDetailsOpen(true); }} /> Другой адрес</label>
        </div></fieldset>}
        <details open={detailsOpen} onToggle={(event) => setDetailsOpen(event.currentTarget.open)} className="rounded border p-3"><summary className="cursor-pointer font-medium">Дополнительные сведения</summary><div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="text-sm">Место рождения<input className={fieldClass} value={draft.birth_place ?? ""} onChange={(event) => update("birth_place", event.target.value || null)} /></label>
          <label className="text-sm">Организация<input className={fieldClass} value={draft.organization_name ?? ""} onChange={(event) => update("organization_name", event.target.value || null)} /></label>
          {(!child || !sameAddress) && <label className="text-sm">Адрес проживания<input className={fieldClass} value={draft.residence_address ?? ""} onChange={(event) => update("residence_address", event.target.value || null)} /></label>}
          <label className="text-sm">Примечание<input className={fieldClass} value={draft.notes ?? ""} onChange={(event) => update("notes", event.target.value || null)} /></label>
        </div></details>
      </div>}
      {error && <p role="alert" className="mt-3 text-sm text-red-700">{error}</p>}
      <button type="button" disabled={(mode === "correction" && !selected) || !draft?.full_name.trim() || !draft?.relationship_type || busy}
        className="mt-4 rounded-md bg-blue-600 px-4 py-2 text-sm text-white disabled:opacity-50" onClick={() => void send()}>{busy ? "Отправляем…" : "Сохранить и отправить кадровику"}</button>
    </ChangeModal>}
  </div>;
}
