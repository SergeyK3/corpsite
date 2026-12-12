"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { apiFetchJson } from "@/lib/api";

type Option = { id: number; name: string };
type Application = {
  key: string; start_date: string; end_date: string; employee_name: string;
  position_name: string | null; unit_name: string | null;
  from_unit_name: string | null; to_unit_name: string | null;
  event: string; application_type: string; status: string;
  reason: string | null; order_number: string | null; order_url: string | null;
  reconciliation_required: boolean;
};
type Feed = {
  items: Application[];
  filters: { groups: Option[]; units: (Option & { group_id?: number | null })[]; positions: Option[]; employees: Option[] };
  assigned_unit?: Option | null;
};

const statusLabels: Record<string, string> = {
  DRAFT: "Черновик", ON_VISA: "На согласовании", SUBSTITUTE_PENDING: "Ожидает согласия замещающего",
  VISA_APPROVED: "Согласовано", RETURNED: "Возвращено", REJECTED: "Отклонено",
  WITHDRAWN: "Отозвано", VOIDED: "Аннулирован", REGISTERED: "Зарегистрирован",
};
const monthNow = () => {
  const today = new Date();
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}`;
};
const dateText = (value: string) => value.split("-").reverse().join(".");
const positiveId = (value: string | null) => value && /^\d+$/.test(value) && Number(value) > 0 ? Number(value) : null;
const validMonth = (value: string | null) => value && /^\d{4}-(0[1-9]|1[0-2])$/.test(value) ? value : monthNow();
const cabinetEvent = (item: Application) =>
  item.from_unit_name && item.to_unit_name && /перевод/i.test(item.event)
    ? `${item.event.split(":")[0]}: ${item.from_unit_name} → ${item.to_unit_name}`
    : item.event;

export default function PersonnelApplicationsTable({ cabinet = false }: { cabinet?: boolean }) {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const month = validMonth(searchParams.get("month"));
  const groupId = cabinet ? null : positiveId(searchParams.get("group_id") ?? searchParams.get("org_group_id"));
  const unitId = cabinet ? null : positiveId(searchParams.get("unit_id") ?? searchParams.get("org_unit_id"));
  const positionId = cabinet ? null : positiveId(searchParams.get("position_id"));
  const employeeId = cabinet ? null : positiveId(searchParams.get("employee_id"));
  const [feed, setFeed] = useState<Feed | null>(null);
  const [catalog, setCatalog] = useState<{ filters: Feed["filters"]; groupId: number | null; unitId: number | null } | null>(null);
  const [feedKey, setFeedKey] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const requestKey = JSON.stringify([month, groupId, unitId, positionId, employeeId, cabinet]);
  const availableGroups = catalog?.filters.groups ?? [];
  const unitsReady = catalog?.groupId === groupId;
  const availableUnits = useMemo(() => unitsReady
    ? (catalog?.filters.units ?? []).map(unit => ({ unit_id: unit.id, name: unit.name, group_id: unit.group_id ?? null }))
    : [], [catalog, unitsReady]);
  const departmentOptions = useMemo(() => availableUnits.filter(unit => groupId == null || unit.group_id === groupId), [availableUnits, groupId]);
  const positionsReady = unitsReady && catalog?.unitId === unitId;
  const availablePositions = positionsReady ? catalog?.filters.positions ?? [] : [];

  function replaceFilters(changes: Record<string, string | null>) {
    const params = new URLSearchParams(searchParams.toString());
    if (cabinet) for (const key of ["group_id", "org_group_id", "unit_id", "org_unit_id", "position_id", "employee_id"]) params.delete(key);
    for (const [key, value] of Object.entries(changes)) {
      if (value == null || value === "") params.delete(key);
      else params.set(key, value);
    }
    // Journal links use both spellings; keep one canonical value for this tab.
    if ("group_id" in changes) params.delete("org_group_id");
    if ("unit_id" in changes) params.delete("org_unit_id");
    const query = params.toString();
    router.replace(`${pathname}${query ? `?${query}` : ""}`);
  }

  useEffect(() => {
    let active = true;
    const query = cabinet ? { month } : {
      month, group_id: groupId ?? undefined, unit_id: unitId ?? undefined,
      position_id: positionId ?? undefined, employee_id: employeeId ?? undefined,
    };
    setLoading(true);
    apiFetchJson<Feed>(cabinet ? "/directory/cabinet-personnel-applications" : "/directory/personnel-applications", { query })
      .then(data => { if (active) { setFeed(data); setCatalog({ filters: data.filters, groupId, unitId }); setFeedKey(requestKey); setError(""); } })
      .catch(reason => { if (active) { setFeed(null); setFeedKey(requestKey); setError(reason?.details?.detail || reason?.message || String(reason)); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [requestKey]);

  useEffect(() => {
    if (cabinet || !catalog) return;
    if (groupId != null && !availableGroups.some(item => item.id === groupId)) {
      replaceFilters({ group_id: null, unit_id: null, position_id: null, employee_id: null }); return;
    }
    if (unitId != null && unitsReady && !departmentOptions.some(item => item.unit_id === unitId)) {
      replaceFilters({ unit_id: null, position_id: null, employee_id: null }); return;
    }
    if (positionId != null && (unitId == null || positionsReady) && !availablePositions.some(item => item.id === positionId)) {
      replaceFilters({ position_id: null, employee_id: null }); return;
    }
    if (employeeId != null && feedKey === requestKey && feed && !feed.filters.employees.some(item => item.id === employeeId)) {
      replaceFilters({ employee_id: null });
    }
  }, [catalog, availableGroups, unitsReady, departmentOptions, availablePositions, positionsReady, groupId, unitId, positionId, employeeId, feed, feedKey, requestKey]);

  function select(label: string, options: Option[], value: number | null, update: (next: number | null) => void) {
    return <label className="text-sm">{label}<select aria-label={label} value={value ?? ""}
      onChange={event => update(event.target.value ? Number(event.target.value) : null)}
      className="mt-1 block min-w-40 rounded border border-zinc-300 bg-white px-2 py-2 dark:bg-zinc-900">
      <option value="">Все</option>{options.map(option => <option key={option.id} value={option.id}>{option.name}</option>)}
    </select></label>;
  }

  return <section className="space-y-4">
    <div className="flex flex-wrap gap-3">
      <label className="text-sm">Календарный месяц<input aria-label="Календарный месяц заявок" type="month" value={month}
        onChange={event => replaceFilters({ month: event.target.value })}
        className="mt-1 block rounded border border-zinc-300 bg-white px-2 py-2 dark:bg-zinc-900" /></label>
      {cabinet && feed?.assigned_unit && <p className="self-end pb-2 text-sm">Отделение: <strong>{feed.assigned_unit.name}</strong></p>}
      {!cabinet && <>
        {select("Группа отделений", availableGroups, groupId, next => {
          const keepUnit = unitId != null && availableUnits.some(unit => unit.unit_id === unitId && (next == null || unit.group_id === next));
          replaceFilters({ group_id: next == null ? null : String(next), ...(!keepUnit ? { unit_id: null, position_id: null, employee_id: null } : {}) });
        })}
        {select("Отделение", departmentOptions.map(unit => ({ id: unit.unit_id, name: unit.name })), unitId, next => {
          replaceFilters({ unit_id: next == null ? null : String(next), ...(next == null ? { position_id: null, employee_id: null } : {}) });
        })}
        {select("Должность", unitId != null && positionsReady ? availablePositions : [], positionId, next => {
          replaceFilters({ position_id: next == null ? null : String(next), employee_id: null });
        })}
        {select("Сотрудник", feedKey === requestKey ? feed?.filters.employees ?? [] : [], employeeId, next => {
          replaceFilters({ employee_id: next == null ? null : String(next) });
        })}
      </>}
    </div>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {loading && <p role="status">Загрузка заявок…</p>}
    {!loading && feed && feed.items.length === 0 && <p>Заявок за выбранный месяц нет.</p>}
    {!loading && feed && feed.items.length > 0 && <div className="overflow-x-auto rounded-lg border border-zinc-200 dark:border-zinc-700">
      <table className="w-full text-left text-sm" aria-label="Кадровые заявки">
        <thead className="bg-zinc-50 dark:bg-zinc-900"><tr>
          {["Дата с", "Дата по", "Сотрудник", "Должность", ...(!cabinet ? ["Отделение", "Из отделения", "В отделение"] : []), "Событие", "Тип заявления", "Статус", "Причина", "Приказ"].map(title =>
            <th key={title} scope="col" className="whitespace-nowrap border-b px-3 py-2">{title}</th>)}
        </tr></thead>
        <tbody>{feed.items.map(item => <tr key={item.key} className="border-b align-top">
          <td className="whitespace-nowrap px-3 py-2">{dateText(item.start_date)}</td>
          <td className="whitespace-nowrap px-3 py-2">{dateText(item.end_date)}</td>
          <td className="px-3 py-2">{item.employee_name}</td><td className="px-3 py-2">{item.position_name || ""}</td>
          {!cabinet && <><td className="px-3 py-2">{item.unit_name || ""}</td><td className="px-3 py-2">{item.from_unit_name || ""}</td>
          <td className="px-3 py-2">{item.to_unit_name || ""}</td></>}
          <td className="px-3 py-2">{cabinet ? cabinetEvent(item) : item.event}</td>
          <td className="px-3 py-2">{item.application_type}</td>
          <td className="px-3 py-2">{statusLabels[item.status] || item.status}{item.reconciliation_required &&
            <span className="block font-semibold text-amber-700">Требуется сверка табеля</span>}</td>
          <td className="px-3 py-2">{item.reason || ""}</td>
          <td className="px-3 py-2">{item.order_url && item.order_number &&
            <Link href={item.order_url} className="text-blue-700 underline">{item.order_number}</Link>}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}
