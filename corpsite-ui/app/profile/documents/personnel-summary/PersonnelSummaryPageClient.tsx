"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { personnelOrderStateText } from "@/lib/personnelOrderState";
import { terminationPlanningText } from "@/lib/personnelTerminationPlanning";
import { getPersonnelSummary, type PersonnelSummary, type SummaryAction } from "../_lib/personnelSummaryApi.client";

const currentMonth = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
};

const dateText = (value: string | null) => value ? value.split("-").reverse().join(".") : "—";
const periodText = (action: SummaryAction) => action.period_start
  ? `${dateText(action.period_start)}–${dateText(action.period_end)}`
  : dateText(action.effective_date);

function previousCalendarDay(value: string): string {
  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  date.setUTCDate(date.getUTCDate() - 1);
  return dateText(date.toISOString().slice(0, 10));
}

function tabulationUnitTitle(unitName: string): string {
  if (/^Хирургия(?=\s|$)/u.test(unitName)) {
    return `«${unitName.replace(/^Хирургия/u, "Хирургии")}»`;
  }
  return `отделения «${unitName}»`;
}

function tabulationText(action: SummaryAction, unitName: string): string {
  if (action.event_type === "HIRE") return `Включить в график с ${dateText(action.effective_date)}.`;
  if (action.event_type === "TERMINATION") return terminationPlanningText(action.last_working_day ?? action.effective_date);
  if (action.event_type === "TRANSFER") {
    if (!action.direction && action.from_unit_name === action.to_unit_name
        && action.from_position_name === action.to_position_name
        && action.from_rate != null && action.to_rate != null && action.from_rate !== action.to_rate) {
      return `Учитывать изменение ставки с ${dateText(action.effective_date)}. Фактические часы проверяются отдельно.`;
    }
    if (action.direction === "выбыл") {
      return `Учитывать в табеле ${tabulationUnitTitle(unitName)} по ${previousCalendarDay(action.effective_date)} включительно. С ${dateText(action.effective_date)} переведён в другое отделение`;
    }
    if (action.direction === "прибыл") return `Учитывать в табеле с ${dateText(action.effective_date)}`;
    return `${action.direction || "Перевод"}: учитывать в отделении с ${dateText(action.effective_date)}.`;
  }
  if (action.event_type === "ANNUAL_LEAVE" || (action.event_type.includes("LEAVE") && action.period_start)) {
    return `Период отсутствия: ${periodText(action)}.`;
  }
  if (action.event_type === "BUSINESS_TRIP") return `Учесть командировку за период ${periodText(action)}.`;
  return `Учитывать изменение с ${periodText(action)}.`;
}

function rateText(action: SummaryAction): string {
  if (action.event_type === "HIRE" && action.to_rate != null) return `${action.to_rate}`;
  if (action.from_rate == null && action.to_rate == null) return "не указана";
  if (action.from_rate == null) return `${action.to_rate}`;
  if (action.to_rate == null) return `${action.from_rate}`;
  return action.from_rate === action.to_rate
    ? `${action.to_rate} (без изменения)`
    : `${action.from_rate} → ${action.to_rate}`;
}

function cabinetRateText(action: SummaryAction): string | null {
  if (action.event_type === "HIRE" && action.to_rate != null) return `Ставка: ${action.to_rate}`;
  if (action.from_rate != null && action.to_rate != null && action.from_rate !== action.to_rate) {
    return `Ставка: ${action.from_rate} → ${action.to_rate}`;
  }
  return null;
}

function cabinetPositionText(action: SummaryAction): string {
  if (action.from_position_name && action.to_position_name && action.from_position_name !== action.to_position_name) {
    return `${action.from_position_name} → ${action.to_position_name}`;
  }
  return action.to_position_name || action.from_position_name || "—";
}

function cabinetEventText(action: SummaryAction): string {
  if (action.event_type === "TRANSFER" && action.from_unit_name && action.to_unit_name
      && action.from_unit_name !== action.to_unit_name) {
    return `${action.event_label}: ${action.from_unit_name} → ${action.to_unit_name}`;
  }
  return action.event_label + (action.direction ? ` — ${action.direction}` : "");
}

function cabinetTabulationText(action: SummaryAction, unitName: string): string {
  if (action.event_type === "LEAVE.UNPAID.GRANT") return `Отметить отпуск без сохранения зарплаты за ${periodText(action)}.`;
  if (action.event_type === "CONCURRENT_DUTY_START") {
    const percent = action.supplement_percent?.trim();
    return `Учесть доплату${percent ? ` ${percent}%` : ""} за ${periodText(action)}.`;
  }
  if (action.event_type === "CORRECTION") return "Сверить изменённые данные с табелем.";
  return tabulationText(action, unitName);
}

function Supplement({ action }: { action: SummaryAction }) {
  const percent = action.supplement_percent?.trim();
  return <>
    {percent ? <p>Доплата: {percent}%{action.allowance_basis ? ` от ${action.allowance_basis}` : ""}</p> : null}
    {action.replacement_employee_name ? <p>Замещает: {action.replacement_employee_name}</p> : null}
    {action.basis_summary ? <p>Основание: {action.basis_summary}</p> : null}
  </>;
}

function Basis({ action, newTab = false }: { action: SummaryAction; newTab?: boolean }) {
  if (!action.order_number) return <>—</>;
  return <div>
    {action.order_url
      ? <Link href={action.order_url} target={newTab ? "_blank" : undefined}
              rel={newTab ? "noopener noreferrer" : undefined}
              className="text-blue-700 underline">Приказ № {action.order_number}</Link>
      : <>Приказ № {action.order_number}</>}
    {` от ${dateText(action.order_date)}`}
    {personnelOrderStateText(action.order_status, action.application_status).map(line => (
      <span key={line} className="block text-xs text-zinc-600 dark:text-zinc-400">{line}</span>
    ))}
  </div>;
}

export function PersonnelSummaryTable({ summary, selectedIds, onToggle, newTab = false, cabinetView = false }: {
  summary: PersonnelSummary;
  selectedIds?: Set<number>;
  onToggle?: (eventId: number) => void;
  newTab?: boolean;
  cabinetView?: boolean;
}) {
  const actions = summary.employees.flatMap((employee) =>
    employee.actions.map((action) => ({ employeeName: employee.employee_name, action })));
  return <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
    <table className="w-full min-w-[960px] text-left text-sm">
      <thead className="bg-zinc-50 dark:bg-zinc-900"><tr>
        {onToggle && <th scope="col" className="p-3">Выбрать</th>}
        <th scope="col" className="p-3">Сотрудник</th>
        {cabinetView && <th scope="col" className="p-3">Должность</th>}
        <th scope="col" className="p-3">Что произошло</th>
        <th scope="col" className="p-3">Дата или период действия</th>
        <th scope="col" className="p-3">Что учесть при табелировании</th>
        <th scope="col" className="p-3">Основание</th>
      </tr></thead>
      <tbody>{actions.map(({ employeeName, action }, index) => <tr key={action.event_id ?? `${employeeName}:${action.order_number}:${index}`} className="border-t border-zinc-200 align-top dark:border-zinc-700">
        {onToggle && <td className="p-3">{action.event_id == null ? "Вручную" : <input type="checkbox" aria-label={`Выбрать событие ${action.event_id}: ${employeeName}`}
          checked={selectedIds?.has(action.event_id) || false} onChange={() => onToggle(action.event_id!)} />}</td>}
        <td className="p-3 font-medium">{employeeName}</td>
        {cabinetView && <td className="p-3">{cabinetPositionText(action)}</td>}
        <td className="p-3">{cabinetView ? cabinetEventText(action) : action.event_label + (action.direction ? ` — ${action.direction}` : "")}</td>
        <td className="p-3 whitespace-nowrap">{periodText(action)}</td>
        <td className="p-3">
          <p>{cabinetView ? cabinetTabulationText(action, summary.unit_name || "отделении") : tabulationText(action, summary.unit_name || "отделении")}</p>
          {!cabinetView && action.requires_manual_accounting && <p className="font-semibold text-amber-700">Требуется учесть в табеле</p>}
          {!cabinetView && <p>Должность: {action.to_position_name || action.from_position_name || "не указана"}</p>}
          {!cabinetView && <p>Отделение: {action.to_unit_name || action.from_unit_name || summary.unit_name}</p>}
          {cabinetView ? (cabinetRateText(action) && <p>{cabinetRateText(action)}</p>) : <p>Ставка: {rateText(action)}</p>}
          {cabinetView && action.correction_details?.map(detail => <p key={detail}>{detail}</p>)}
          <Supplement action={action} />
        </td>
        <td className="p-3"><Basis action={action} newTab={newTab} /></td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export default function PersonnelSummaryPageClient() {
  const [month, setMonth] = useState(currentMonth);
  const [summary, setSummary] = useState<PersonnelSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    getPersonnelSummary(month)
      .then((result) => { if (alive) { setSummary(result); setError(""); } })
      .catch(() => { if (alive) { setSummary(null); setError("Не удалось получить сводку. Проверьте доступ к отделению и повторите попытку."); } })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [month]);

  const actions = summary?.employees.flatMap((employee) =>
    employee.actions.map((action) => ({ employeeName: employee.employee_name, action }))) || [];

  return <PositionCabinetSectionShell title="Кадровая сводка">
    <div className="space-y-5">
      <Link href="/profile/documents" className="text-blue-700 underline">← Документы</Link>
      <label className="block">Месяц
        <input aria-label="Месяц сводки" type="month" value={month}
          onChange={(event) => { setMonth(event.target.value); setLoading(true); }}
          className="ml-3 rounded-lg border border-zinc-300 bg-white px-3 py-2 dark:border-zinc-700 dark:bg-zinc-900" />
      </label>
      {summary && <p className="text-sm text-zinc-600 dark:text-zinc-300">Отделение: {summary.unit_name}</p>}
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {loading && <p>Формируем сводку…</p>}
      {!loading && !error && actions.length === 0 &&
        <p>За выбранный месяц проведённых кадровых событий по отделению нет.</p>}
      {!loading && !error && actions.length > 0 && summary && <PersonnelSummaryTable summary={summary} />}
    </div>
  </PositionCabinetSectionShell>;
}
