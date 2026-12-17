"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { apiFetchJson } from "@/lib/api";
import { fetchDepartmentGroups, type DepartmentGroupRow } from "@/lib/orgScope";

type Role = "hr" | "economist";
type Reviewer = { user_id: number; login: string | null; full_name: string | null };
type Unit = { unit_id: number; name: string; group_id: number | null;
  group_name: string | null; reviewers: Partial<Record<"head" | Role, Reviewer[]>> };
type History = { assignment_id: number; reviewer_role: Role; reviewer_user_id: number;
  login: string | null; full_name: string | null; date_from: string | null; date_to: string | null;
  assigned_at: string; assigned_by_name: string | null; ended_by_name: string | null };
type HeadHistory = { manager_id: number; user_id: number; login: string | null;
  full_name: string | null; date_from: string | null; date_to: string | null; is_active: boolean };
type Detail = { unit: Unit; current: Array<Reviewer & { reviewer_role: "head" | Role }>;
  history: History[]; head_history: HeadHistory[] };
type Task = { task_id: number; version_id: number; status: string; month_start: string;
  version_number: number };
type Preview = { unit: Unit; role: Role; operation: "assign" | "end";
  target: Reviewer | null; current: (Reviewer & { assignment_id: number }) | null;
  pending_tasks: Task[]; reassign_available: boolean; blocked_reason: string | null; fingerprint: string };

const ROLE_LABEL: Record<"head" | Role, string> = {
  head: "Руководитель", hr: "Кадровик", economist: "Экономист",
};
const today = () => new Date().toLocaleDateString("en-CA");
const name = (reviewer?: Reviewer | null) => reviewer
  ? `${reviewer.full_name || "Без ФИО"} (${reviewer.login || `№${reviewer.user_id}`})`
  : "Не назначен";
const message = (reason: unknown) => {
  if (reason && typeof reason === "object" && "message" in reason) return String(reason.message);
  return reason instanceof Error ? reason.message : "Не удалось выполнить действие.";
};

export default function TimesheetReviewersTab() {
  const router = useRouter();
  const params = useSearchParams();
  const [groups, setGroups] = useState<DepartmentGroupRow[]>([]);
  const [allUnits, setAllUnits] = useState<Unit[]>([]);
  const [rows, setRows] = useState<Unit[]>([]);
  const [groupId, setGroupId] = useState(params.get("review_group") || "");
  const [unitId, setUnitId] = useState(params.get("review_unit") || "");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [candidateQuery, setCandidateQuery] = useState("");
  const [candidates, setCandidates] = useState<Reviewer[]>([]);
  const [role, setRole] = useState<Role>("hr");
  const [operation, setOperation] = useState<"assign" | "end">("assign");
  const [userId, setUserId] = useState("");
  const [dateFrom, setDateFrom] = useState(today);
  const [dateTo, setDateTo] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [reassign, setReassign] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const updateUrl = (group: string, unit: string) => {
    const next = new URLSearchParams(params.toString());
    next.set("section", "timesheet-reviewers");
    if (group) next.set("review_group", group); else next.delete("review_group");
    if (unit) next.set("review_unit", unit); else next.delete("review_unit");
    router.replace(`/admin/system?${next.toString()}`);
  };

  const refresh = useCallback(async () => {
    const query = { group_id: groupId ? Number(groupId) : undefined,
      unit_id: unitId ? Number(unitId) : undefined };
    const result = await apiFetchJson<{ items: Unit[] }>("/admin/timesheet-reviewers", { query });
    setRows(result.items);
    if (selectedId) {
      const next = await apiFetchJson<Detail>(`/admin/timesheet-reviewers/${selectedId}`);
      setDetail(next);
    }
  }, [groupId, unitId, selectedId]);

  useEffect(() => {
    void Promise.all([fetchDepartmentGroups(), apiFetchJson<{ items: Unit[] }>("/admin/timesheet-reviewers")])
      .then(([groupRows, unitRows]) => { setGroups(groupRows); setAllUnits(unitRows.items); })
      .catch((reason) => setError(message(reason)));
  }, []);
  useEffect(() => { void refresh().catch((reason) => setError(message(reason))); }, [refresh]);
  useEffect(() => {
    let active = true;
    const timer = window.setTimeout(() => {
      void apiFetchJson<{ items: Reviewer[] }>("/admin/timesheet-reviewers/candidates",
        { query: { q: candidateQuery } })
        .then((result) => { if (active) setCandidates(result.items); })
        .catch((reason) => { if (active) setError(message(reason)); });
    }, 200);
    return () => { active = false; window.clearTimeout(timer); };
  }, [candidateQuery]);

  const unitsForGroup = useMemo(() => allUnits.filter((unit) =>
    !groupId || String(unit.group_id) === groupId), [allUnits, groupId]);
  const resetPreview = () => { setPreview(null); setConfirmed(false); setReassign(false); setError(null); };
  const chooseUnit = async (id: number) => {
    setSelectedId(id); resetPreview(); setNotice(null);
    try { setDetail(await apiFetchJson<Detail>(`/admin/timesheet-reviewers/${id}`)); }
    catch (reason) { setError(message(reason)); }
  };
  const current = (which: "head" | Role) => detail?.current.filter((row) => row.reviewer_role === which) ?? [];
  const loadPreview = async () => {
    if (!selectedId) return;
    setBusy(true); resetPreview();
    try {
      const result = await apiFetchJson<Preview>(`/admin/timesheet-reviewers/${selectedId}/preview`,
        { query: { role, operation, user_id: operation === "assign" && userId ? Number(userId) : undefined,
          date_from: operation === "assign" ? dateFrom : undefined,
          date_to: dateTo || undefined } });
      setPreview(result);
    } catch (reason) { setError(message(reason)); }
    finally { setBusy(false); }
  };
  const save = async () => {
    if (!selectedId || !preview || !confirmed) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = await apiFetchJson<{ reassigned_task_ids: number[] }>(
        `/admin/timesheet-reviewers/${selectedId}`, { method: "PUT", body: {
          operation, role, user_id: operation === "assign" ? Number(userId) : null,
          date_from: operation === "assign" ? dateFrom : null, date_to: dateTo || null,
          fingerprint: preview.fingerprint, reassign_pending: reassign,
        } });
      setNotice(`Изменение сохранено. Переназначено задач: ${result.reassigned_task_ids.length}.`);
      resetPreview(); await refresh();
    } catch (reason) { setError(message(reason)); resetPreview(); }
    finally { setBusy(false); }
  };

  return <div className="space-y-5" data-testid="timesheet-reviewers-tab">
    <div>
      <h2 className="text-xl font-semibold">Согласование табелей</h2>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">Руководитель берётся из штатного назначения подразделения. Кадровик и экономист назначаются на указанный период.</p>
    </div>
    {error && <p role="alert" className="rounded border border-red-300 bg-red-50 p-2 text-sm text-red-800">{error}</p>}
    {notice && <p role="status" className="rounded border border-green-300 bg-green-50 p-2 text-sm text-green-800">{notice}</p>}
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm">Группа отделений
        <select aria-label="Группа отделений" value={groupId} onChange={(event) => {
          const next = event.target.value; setGroupId(next); setUnitId(""); updateUrl(next, "");
        }} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
          <option value="">Все группы</option>
          {groups.map((group) => <option key={group.group_id} value={group.group_id}>{group.group_name}</option>)}
        </select>
      </label>
      <label className="text-sm">Подразделение
        <select aria-label="Подразделение" value={unitId} onChange={(event) => {
          setUnitId(event.target.value); updateUrl(groupId, event.target.value);
        }} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
          <option value="">Все подразделения</option>
          {unitsForGroup.map((unit) => <option key={unit.unit_id} value={unit.unit_id}>{unit.name} (№{unit.unit_id})</option>)}
        </select>
      </label>
    </div>
    <div className="overflow-x-auto"><table className="min-w-full text-left text-sm">
      <thead><tr className="border-b"><th className="p-2">Подразделение</th><th className="p-2">Руководитель</th><th className="p-2">Кадровик</th><th className="p-2">Экономист</th><th className="p-2" /></tr></thead>
      <tbody>{rows.map((unit) => <tr key={unit.unit_id} className="border-b align-top">
        <td className="p-2">{unit.name} (№{unit.unit_id})</td>
        {(["head", "hr", "economist"] as const).map((kind) => <td key={kind} className="p-2">
          {(unit.reviewers[kind] || []).map(name).join("; ") || "Не назначен"}
        </td>)}
        <td className="p-2"><button type="button" onClick={() => void chooseUnit(unit.unit_id)}
          className="rounded border px-2 py-1 text-blue-700" data-testid={`review-unit-${unit.unit_id}`}>Управлять</button></td>
      </tr>)}</tbody>
    </table></div>
    {detail && selectedId && <section className="space-y-4 rounded-xl border p-4" data-testid="review-detail">
      <h3 className="text-lg font-semibold">{detail.unit.name} (№{selectedId})</h3>
      <div className="grid gap-2 text-sm sm:grid-cols-3">{(["head", "hr", "economist"] as const).map((kind) =>
        <div key={kind}><b>{ROLE_LABEL[kind]}:</b> {current(kind).map(name).join("; ") || "Не назначен"}</div>)}</div>
      <p className="text-sm">Руководитель управляется в разделе <Link className="text-blue-700 underline" href={`/directory/org-units?org_unit_id=${selectedId}`}>«Отделения»</Link>.</p>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-sm">Роль
          <select value={role} onChange={(event) => { setRole(event.target.value as Role); resetPreview(); }}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
            <option value="hr">Кадровик</option><option value="economist">Экономист</option>
          </select>
        </label>
        <label className="text-sm">Действие
          <select value={operation} onChange={(event) => { setOperation(event.target.value as "assign" | "end"); resetPreview(); }}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
            <option value="assign">Назначить или заменить</option><option value="end">Прекратить полномочия</option>
          </select>
        </label>
        {operation === "assign" && <>
          <label className="text-sm">Поиск активного аккаунта
            <input value={candidateQuery} onChange={(event) => setCandidateQuery(event.target.value)}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" placeholder="Логин или ФИО" />
          </label>
          <label className="text-sm">Согласующий
            <select value={userId} onChange={(event) => { setUserId(event.target.value); resetPreview(); }}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" data-testid="review-candidate">
              <option value="">Выберите аккаунт</option>
              {candidates.map((person) => <option key={person.user_id} value={person.user_id}>{name(person)}</option>)}
            </select>
          </label>
          <label className="text-sm">Дата начала
            <input type="date" value={dateFrom} onChange={(event) => { setDateFrom(event.target.value); resetPreview(); }}
              className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" />
          </label>
        </>}
        <label className="text-sm">Дата окончания {operation === "assign" ? "(необязательно)" : "(сегодня — прекратить сразу)"}
          <input type="date" value={dateTo} onChange={(event) => { setDateTo(event.target.value); resetPreview(); }}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" />
        </label>
      </div>
      <button type="button" onClick={() => void loadPreview()} disabled={busy || (operation === "assign" && (!userId || !dateFrom)) || (operation === "end" && !dateTo)}
        className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50" data-testid="review-preview">Показать изменения и задачи</button>
      {preview && <div className="space-y-3 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-zinc-900" data-testid="review-preview-result">
        <p><b>{ROLE_LABEL[role]}:</b> {name(preview.current)} → {operation === "assign" ? name(preview.target) : "Полномочия прекращаются"}.</p>
        <p>Незавершённых задач: {preview.pending_tasks.length}.</p>
        {preview.pending_tasks.length > 0 && <ul className="list-disc pl-5">{preview.pending_tasks.map((task) =>
          <li key={task.task_id}>Задача №{task.task_id}, табель №{task.version_id}, {task.month_start.slice(0, 7)}, статус {task.status}</li>)}</ul>}
        {preview.pending_tasks.length > 0 && preview.reassign_available && <label className="flex gap-2">
          <input type="checkbox" checked={reassign} onChange={(event) => setReassign(event.target.checked)} />
          Переназначить перечисленные незавершённые задачи новому согласующему
        </label>}
        {preview.pending_tasks.length > 0 && !preview.reassign_available && <p>Задачи сохранят назначенного исполнителя. При немедленном прекращении без замены операция блокируется.</p>}
        {preview.blocked_reason && <p role="alert" className="font-semibold text-red-700">{preview.blocked_reason}</p>}
        <label className="flex gap-2"><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
          Подтверждаю изменение полномочий и выбранное решение по незавершённым задачам.
        </label>
        <button type="button" onClick={() => void save()} disabled={!confirmed || busy || Boolean(preview.blocked_reason)
          || (preview.pending_tasks.length > 0 && preview.reassign_available && !reassign)}
          className="rounded bg-blue-700 px-3 py-2 text-white disabled:opacity-50" data-testid="review-save">Сохранить назначение</button>
      </div>}
      <h4 className="font-semibold">История назначений</h4>
      <div className="overflow-x-auto"><table className="min-w-full text-left text-sm"><thead><tr className="border-b">
        <th className="p-2">Роль</th><th className="p-2">Аккаунт</th><th className="p-2">Начало</th><th className="p-2">Окончание</th><th className="p-2">Назначил</th><th className="p-2">Завершил</th>
      </tr></thead><tbody>{detail.history.map((row) => <tr key={row.assignment_id} className="border-b">
        <td className="p-2">{ROLE_LABEL[row.reviewer_role]}</td><td className="p-2">{name({ ...row, user_id: row.reviewer_user_id })}</td>
        <td className="p-2">{row.date_from || "До ведения дат"}</td><td className="p-2">{row.date_to || "Бессрочно"}</td>
        <td className="p-2">{row.assigned_by_name || "До ведения истории"}</td><td className="p-2">{row.ended_by_name || "—"}</td>
      </tr>)}</tbody></table></div>
      <h4 className="font-semibold">История руководителей</h4>
      <ul className="list-disc pl-5 text-sm">{detail.head_history.map((row) => <li key={row.manager_id}>
        {name(row)}: {row.date_from || "начало не указано"} — {row.date_to || "по настоящее время"}
      </li>)}</ul>
    </section>}
  </div>;
}
