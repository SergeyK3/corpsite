"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useCurrentUser } from "@/lib/currentUser";
import { getRegistrationOptions, registerIncomingLetter, type RegistrationOptions } from "../_lib/api.client";

export default function IncomingLetterForm() {
  const router = useRouter();
  const me = useCurrentUser();
  const [options, setOptions] = useState<RegistrationOptions | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [receivedAt, setReceivedAt] = useState(new Date().toLocaleDateString("en-CA"));
  const [typeId, setTypeId] = useState("");
  const [channelId, setChannelId] = useState("");
  const [unitId, setUnitId] = useState("");
  const [sender, setSender] = useState("");
  const [addressee, setAddressee] = useState("");
  const [summary, setSummary] = useState("");

  useEffect(() => {
    if (!me?.incoming_information_permissions?.register) return;
    let live = true;
    getRegistrationOptions().then(result => {
      if (!live) return;
      setOptions(result);
      const letter = result.document_types.find(item => item.code === "LETTER");
      setTypeId(letter ? String(letter.id) : "");
      setChannelId(result.receipt_channels[0] ? String(result.receipt_channels[0].id) : "");
      setUnitId(result.org_units[0] ? String(result.org_units[0].id) : "");
    }).catch(cause => { if (live) setError(cause instanceof Error ? cause.message : "Не удалось загрузить справочники."); });
    return () => { live = false; };
  }, [me]);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!typeId || !channelId || !unitId) { setError("Выберите тип, канал и подразделение."); return; }
    setBusy(true); setError("");
    try {
      const saved = await registerIncomingLetter({
        received_at: receivedAt, document_type_id: Number(typeId), receipt_channel_id: Number(channelId),
        registration_org_unit_id: Number(unitId), sender_kind: "EXTERNAL_TEXT", sender_text: sender.trim(),
        addressee_kind: "TEXT", addressee_text: addressee.trim(), summary: summary.trim(),
      });
      router.push(`/directory/incoming-information/documents/${saved.incoming_document_id}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось зарегистрировать письмо.");
    } finally { setBusy(false); }
  }

  if (!me?.incoming_information_permissions?.register) return <p className="p-4">Нет права регистрации входящей информации.</p>;
  return <div className="max-w-2xl space-y-4 p-4">
    <Link href="/directory/incoming-information" className="text-blue-700 underline">К реестру</Link>
    <h1 className="text-xl font-semibold">Регистрация входящего письма</h1>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {!options ? <p>Загрузка справочников…</p> : <form onSubmit={event => void submit(event)} className="space-y-4">
      <label className="block text-sm">Дата поступления<input type="date" required value={receivedAt} onChange={event => setReceivedAt(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
      <label className="block text-sm">Тип документа<select required value={typeId} onChange={event => setTypeId(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
        {options.document_types.filter(item => item.code === "LETTER").map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      <label className="block text-sm">Канал поступления<select required value={channelId} onChange={event => setChannelId(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
        {options.receipt_channels.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      <label className="block text-sm">Подразделение регистрации<select required value={unitId} onChange={event => setUnitId(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
        {options.org_units.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>
      <label className="block text-sm">Отправитель<input required maxLength={2000} value={sender} onChange={event => setSender(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
      <label className="block text-sm">Адресат<input required maxLength={2000} value={addressee} onChange={event => setAddressee(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
      <label className="block text-sm">Краткое содержание<textarea required maxLength={8000} rows={5} value={summary} onChange={event => setSummary(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
      <button disabled={busy} className="rounded bg-blue-700 px-4 py-2 text-white disabled:opacity-50">Зарегистрировать</button>
    </form>}
  </div>;
}
