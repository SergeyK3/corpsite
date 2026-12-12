"use client";

import { useEffect, useState } from "react";
import { apiFetchJson } from "@/lib/api";

type Person = { employee_id: number; employee_name: string; position_id: number;
  position_name: string; org_unit_id: number; unit_name: string };
type Traveler = Person & { period_start: string; period_end: string };
type Feed = { items: Traveler[]; candidates: Person[]; can_edit: boolean };

export default function TravelersSection({ workspaceId }: { workspaceId: number }) {
  const [feed, setFeed] = useState<Feed | null>(null);
  const [employeeId, setEmployeeId] = useState<number | null>(null);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const load = async () => setFeed(await apiFetchJson<Feed>(`/api/operational-orders/draft-workspaces/${workspaceId}/travelers`));
  useEffect(() => { void load().catch(reason => setError(reason?.details?.detail || reason?.message || String(reason))); }, [workspaceId]);
  const person = feed?.candidates.find(item => item.employee_id === employeeId);
  async function save() {
    if (!person || !start || !end) return;
    setSaving(true); setError("");
    try {
      await apiFetchJson(`/api/operational-orders/draft-workspaces/${workspaceId}/travelers/${person.employee_id}`, {
        method: "PUT", body: { ...person, period_start: start, period_end: end },
      });
      await load(); setEmployeeId(null); setStart(""); setEnd("");
    } catch (reason: unknown) {
      const value = reason as { details?: { detail?: string }; message?: string };
      setError(value?.details?.detail || value?.message || String(reason));
    } finally { setSaving(false); }
  }
  async function remove(id: number) {
    setSaving(true); setError("");
    try {
      await apiFetchJson(`/api/operational-orders/draft-workspaces/${workspaceId}/travelers/${id}`, { method: "DELETE" });
      await load();
    } catch (reason: unknown) {
      const value = reason as { details?: { detail?: string }; message?: string };
      setError(value?.details?.detail || value?.message || String(reason));
    } finally { setSaving(false); }
  }
  return <section className="space-y-3 rounded-lg border p-4" aria-label="Командируемые">
    <h3 className="font-semibold">Командируемые</h3>
    <p className="text-sm">Укажите каждого сотрудника и период. После сохранения табельщик увидит уведомление; часы табеля не меняются.</p>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {feed?.items.length ? <ul className="space-y-1 text-sm">{feed.items.map(item =>
      <li key={item.employee_id} className="flex flex-wrap items-center gap-2">
        <span>{item.employee_name} — {item.position_name}, {item.unit_name}: {item.period_start} — {item.period_end}</span>
        {feed.can_edit && <button type="button" disabled={saving} onClick={() => void remove(item.employee_id)} className="text-red-700 underline">Удалить</button>}
      </li>)}</ul> : <p className="text-sm">Командируемые ещё не указаны.</p>}
    {feed?.can_edit && <div className="flex flex-wrap items-end gap-2 text-sm">
      <label>Сотрудник<select aria-label="Командируемый" value={employeeId ?? ""} onChange={event => setEmployeeId(event.target.value ? Number(event.target.value) : null)}
        className="mt-1 block max-w-96 rounded border p-2"><option value="">Выберите сотрудника</option>
        {feed.candidates.map(item => <option key={item.employee_id} value={item.employee_id}>{item.employee_name} — {item.position_name}, {item.unit_name}</option>)}
      </select></label>
      <label>Дата с<input aria-label="Дата с командировки" type="date" value={start} onChange={event => setStart(event.target.value)} className="mt-1 block rounded border p-2" /></label>
      <label>Дата по<input aria-label="Дата по командировке" type="date" value={end} onChange={event => setEnd(event.target.value)} className="mt-1 block rounded border p-2" /></label>
      <button type="button" disabled={saving || !person || !start || !end || end < start} onClick={() => void save()}
        className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50">Сохранить командируемого</button>
    </div>}
  </section>;
}
