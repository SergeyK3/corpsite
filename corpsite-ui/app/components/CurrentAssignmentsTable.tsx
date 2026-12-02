"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import PersonnelCardTable from "@/app/directory/personnel/_components/PersonnelCardTable";

export type CurrentAssignmentRow = {
  assignment_id?: number | null;
  department_group_name?: string | null;
  org_unit_name: string;
  position_name: string;
  employment_type?: string | null;
  operational_status?: string | null;
  employment_rate?: number | null;
  start_date?: string | null;
  order_id?: number | null;
};

const typeLabels: Record<string, string> = {
  primary: "Основное", part_time: "Совместительство",
  internal_combo: "Внутреннее совмещение", external: "Внешнее совместительство",
  locum: "Временное замещение",
};

function assignmentDate(value: string | null | undefined): string {
  if (!value) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  return match ? `${match[3]}.${match[2]}.${match[1]}` : value;
}

export default function CurrentAssignmentsTable({ rows, role, legacyAction, testId }: {
  rows: CurrentAssignmentRow[];
  role: "employee" | "hr";
  legacyAction?: ReactNode;
  testId?: string;
}) {
  return <PersonnelCardTable
    testId={testId}
    columns={["Группа отделений", "Подразделение", "Должность", "Тип", "Статус", "Ставка", "Дата начала"]}
    empty="Нет записей"
    rows={rows.map((row, index) => ({
      key: row.assignment_id ?? `legacy-${index}`,
      testId: `current-assignment-${row.assignment_id ?? `legacy-${index}`}`,
      cells: [
        row.department_group_name || "—", row.org_unit_name, row.position_name,
        row.employment_type ? (typeLabels[row.employment_type] || row.employment_type) : "—",
        row.operational_status === "active" ? "Работает" : (row.operational_status || "—"),
        row.employment_rate == null ? "—" : Number(row.employment_rate).toFixed(2),
        assignmentDate(row.start_date),
      ],
      actions: row.order_id ? <Link className="text-blue-700 underline" href={role === "employee"
        ? `/profile/orders?lang=ru&order_id=${row.order_id}`
        : `/directory/personnel/orders?order_id=${row.order_id}&tab=data`}>Открыть приказ</Link>
        : row.assignment_id == null ? (legacyAction ?? "—") : "—",
    }))}
  />;
}
