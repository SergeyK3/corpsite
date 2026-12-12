"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { apiFetchJson } from "@/lib/api";

type Task = { task_id: number; reviewer_role: string; status: string; version_number: number;
  month: string; unit_name: string; version_status: string };

export default function TimesheetReviewQueue() {
  const [tasks, setTasks] = useState<Task[]>([]);
  useEffect(() => {
    apiFetchJson<{ tasks: Task[] }>("/directory/timesheet-review-tasks")
      .then((data) => setTasks(data.tasks)).catch(() => setTasks([]));
  }, []);
  if (!tasks.length) return null;
  return <section className="mx-auto my-4 max-w-7xl rounded-xl border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-950"
    aria-label="Табели на согласовании">
    <h2 className="text-lg font-semibold">Табели на согласовании</h2>
    <div className="mt-2 overflow-x-auto"><table className="w-full text-left text-sm">
      <thead><tr><th className="p-2">Отделение</th><th className="p-2">Месяц</th><th className="p-2">Версия</th>
        <th className="p-2">Этап</th><th className="p-2">Действие</th></tr></thead>
      <tbody>{tasks.map((task) => <tr key={task.task_id} className="border-t">
        <td className="p-2">{task.unit_name}</td><td className="p-2">{task.month}</td>
        <td className="p-2">№{task.version_number}</td>
        <td className="p-2">{task.reviewer_role === "head" ? "Руководитель отделения" :
          task.reviewer_role === "hr" ? "Кадровик" : "Экономист"} · {task.status === "pending" ? "Ожидает решения" : "Завершено"}</td>
        <td className="p-2"><Link className="text-blue-700 underline dark:text-blue-300"
          href={`/tasks/timesheet-review/${task.task_id}`}>Открыть</Link></td>
      </tr>)}</tbody>
    </table></div>
  </section>;
}
