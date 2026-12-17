"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetchJson } from "@/lib/api";

type Task = { task_id: number; reviewer_role: string; status: string; version_number: number;
  month: string; unit_id: number; group_id: number | null; group_name: string | null; unit_name: string;
  opened_at: string; version_status: string; curator_name: string;
  claimed_by_name: string | null; decided_by_name: string | null };

export default function TimesheetReviewQueue({ role, journal = false }: {
  role?: "hr" | "economist" | "head"; journal?: boolean;
}) {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [scope, setScope] = useState<"all" | "mine">("all");
  const [month, setMonth] = useState("");
  const [groupId, setGroupId] = useState("");
  const [unitId, setUnitId] = useState("");
  const [status, setStatus] = useState("");
  const [availableUnits, setAvailableUnits] = useState<Task[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const params = new URLSearchParams({ scope, journal: String(journal) });
    if (role) params.set("role", role);
    if (month) params.set("month", month);
    if (groupId) params.set("group_id", groupId);
    if (unitId) params.set("unit_id", unitId);
    if (["pending", "approved", "returned", "closed"].includes(status)) params.set("status", status);
    void apiFetchJson<{ tasks: Task[] }>(`/directory/timesheet-review-tasks?${params}`)
      .then((data) => { if (active) { setTasks(data.tasks); setError(""); } })
      .catch((e) => { if (active) setError(String(e)); });
    return () => { active = false; };
  }, [scope, journal, role, month, groupId, unitId, status]);
  useEffect(() => {
    if (!role) return;
    const params = new URLSearchParams({ scope: "all", journal: "true", role });
    void apiFetchJson<{ tasks: Task[] }>(`/directory/timesheet-review-tasks?${params}`).then((data) => {
      setAvailableUnits(data.tasks);
    }).catch((e) => setError(String(e)));
  }, [role]);
  const groups = Array.from(new Map(availableUnits
    .filter((task) => task.group_id != null)
    .map((task) => [task.group_id, { group_id: task.group_id!, group_name: task.group_name || `Группа №${task.group_id}` }])).values())
    .sort((a, b) => a.group_name.localeCompare(b.group_name, "ru"));
  const units = Array.from(new Map(availableUnits
    .filter((task) => !groupId || String(task.group_id) === groupId)
    .map((task) => [task.unit_id, task])).values())
    .sort((a, b) => a.unit_name.localeCompare(b.unit_name, "ru"));
  const visibleTasks = tasks.filter((task) => {
    if (status === "free") return task.status === "pending" && !task.claimed_by_name;
    if (status === "claimed") return task.status === "pending" && Boolean(task.claimed_by_name);
    return true;
  });
  return <section className="mx-auto my-4 max-w-7xl rounded-xl border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-950"
    aria-label={journal ? "Журнал табелей" : "Табели на согласовании"}>
    <h2 className="text-lg font-semibold">{journal ? "Журнал табелей" : "Табели на согласовании"}</h2>
    <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
    <label className="block text-sm">Область просмотра{" "}
      <select value={scope} onChange={(e) => setScope(e.target.value as "all" | "mine")}
        className="rounded border bg-white p-1 text-zinc-900">
        <option value="all">Все подразделения</option><option value="mine">Мои подразделения</option>
      </select>
    </label>
    {role && <><label className="block text-sm">Месяц
      <input type="month" value={month} onChange={(e) => setMonth(e.target.value)}
        className="mt-1 block w-full rounded border bg-white p-1 text-zinc-900" />
    </label>
    <label className="block text-sm">Группа отделений
      <select value={groupId} onChange={(e) => { setGroupId(e.target.value); setUnitId(""); }}
        className="mt-1 block w-full rounded border bg-white p-1 text-zinc-900">
        <option value="">Все группы</option>
        {groups.map((group) => <option key={group.group_id} value={group.group_id}>{group.group_name}</option>)}
      </select>
    </label>
    <label className="block text-sm">Подразделение
      <select value={unitId} onChange={(e) => setUnitId(e.target.value)}
        className="mt-1 block w-full rounded border bg-white p-1 text-zinc-900">
        <option value="">Все подразделения</option>
        {units.map((unit) => <option key={unit.unit_id} value={unit.unit_id}>{unit.unit_name}</option>)}
      </select>
    </label>
    <label className="block text-sm">Статус
      <select value={status} onChange={(e) => setStatus(e.target.value)}
        className="mt-1 block w-full rounded border bg-white p-1 text-zinc-900">
        <option value="">Все статусы</option>
        <option value="free">Свободно</option><option value="claimed">В работе</option>
        {journal && <><option value="approved">Согласовано</option><option value="returned">Возвращено</option><option value="closed">Закрыто</option></>}
      </select>
    </label></>}
    </div>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    <div className="mt-2 overflow-x-auto"><table className="w-full text-left text-sm">
      <thead><tr><th className="p-2">Подразделение</th><th className="p-2">Отчётный месяц</th>
        <th className="p-2">Версия</th><th className="p-2">{role === "economist" ? "Экономист-куратор" : "Куратор"}</th>
        <th className="p-2">Поступил</th><th className="p-2">Статус</th>
        <th className="p-2">Исполнитель</th><th className="p-2">Действие</th></tr></thead>
      <tbody>{visibleTasks.map((task) => <tr key={task.task_id} className="border-t">
        <td className="p-2">{task.unit_name}</td><td className="p-2">{task.month}</td>
        <td className="p-2">№{task.version_number}</td>
        <td className="p-2">{task.curator_name}</td>
        <td className="p-2">{new Date(task.opened_at).toLocaleString("ru-RU")}</td>
        <td className="p-2">{task.status === "pending" ? task.claimed_by_name ? "В работе" : "Свободно" : task.status === "approved" ? "Согласовано" : task.status === "returned" ? "Возвращено" : "Закрыто"}</td>
        <td className="p-2">{task.decided_by_name || task.claimed_by_name || "—"}</td>
        <td className="p-2"><Link className="text-blue-700 underline dark:text-blue-300"
          href={`/tasks/timesheet-review/${task.task_id}`}>Открыть</Link></td>
      </tr>)}</tbody>
    </table>{!visibleTasks.length && <p className="p-3 text-sm">Задач нет.</p>}</div>
  </section>;
}
