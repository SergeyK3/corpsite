"use client";

import { useEffect, useState } from "react";
import { decideSubstitution, listSubstitutionInbox, type SubstitutionInboxItem } from "../_lib/myApplicationsApi.client";

export default function SubstitutionInbox() {
  const [items, setItems] = useState<SubstitutionInboxItem[]>([]);
  const [comment, setComment] = useState<Record<number, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<number | null>(null);
  const reload = () => listSubstitutionInbox().then(setItems).catch(() => setError("Не удалось загрузить запросы на замещение."));
  useEffect(() => { void reload(); }, []);
  const decide = async (id: number, agree: boolean) => {
    setBusy(id); setError("");
    try { await decideSubstitution(id, agree, comment[id]?.trim() || null); await reload(); }
    catch (cause) { setError((cause as {details?:{detail?:{message?:string}}})?.details?.detail?.message || "Не удалось сохранить решение."); }
    finally { setBusy(null); }
  };
  return <section className="mt-8 space-y-3" data-testid="substitution-inbox">
    <h2 className="text-lg font-semibold">Запросы на замещение</h2>
    {error ? <p role="alert" className="text-red-700">{error} <button type="button" onClick={() => void reload()} className="underline">Повторить</button></p> : null}
    {items.length ? items.map(item => <article key={item.application_id} className="rounded border p-4 text-sm" data-testid={`substitution-request-${item.application_id}`}>
      <p className="font-medium">Заявление №{item.application_id} · {item.submitted_snapshot.context_snapshot.employee.fio}</p>
      <p>Период замещения: {item.submitted_snapshot.leave_start_date} — {item.submitted_snapshot.leave_end_date}</p>
      {item.submitted_snapshot.explanation ? <p>Пояснение: {item.submitted_snapshot.explanation}</p> : null}
      <label className="mt-3 block">Комментарий<textarea value={comment[item.application_id] ?? ""} onChange={event => setComment({...comment,[item.application_id]:event.target.value})} maxLength={2000} className="mt-1 w-full rounded border p-2" /></label>
      <div className="mt-2 flex gap-2"><button type="button" disabled={busy === item.application_id} onClick={() => void decide(item.application_id,true)} className="rounded bg-green-700 px-3 py-2 text-white disabled:opacity-50">Согласиться</button>
        <button type="button" disabled={busy === item.application_id || !comment[item.application_id]?.trim()} onClick={() => void decide(item.application_id,false)} className="rounded border border-red-700 px-3 py-2 text-red-700 disabled:opacity-50">Отказаться</button></div>
      <p className="mt-2 text-zinc-500">Согласие фиксируется в заявлении. Назначение исполняющего обязанности оформляется отдельно.</p>
    </article>) : null}
  </section>;
}
