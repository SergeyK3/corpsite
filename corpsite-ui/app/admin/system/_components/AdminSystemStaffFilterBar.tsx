"use client";

import * as React from "react";

import { fetchDepartmentGroups } from "@/lib/orgScope";
import { getOrgUnitsTree, type TreeNode } from "@/app/directory/org-units/_lib/api.client";
import { getPositions } from "@/app/directory/employees/_lib/api.client";

export type AdminSystemStaffFilters = {
  org_group_id?: number;
  org_unit_id?: number;
  position_id?: number;
  fio?: string;
};

export type AdminSystemFilterCapabilities = {
  group: boolean;
  unit: boolean;
  position: boolean;
  fio: boolean;
  reason?: string;
};

type Option = { id: number; name: string };

function flattenUnits(nodes: TreeNode[], depth = 0): Option[] {
  const items: Option[] = [];
  for (const node of nodes) {
    const id = Number(node.unit_id ?? node.id);
    if (Number.isFinite(id) && id > 0) {
      items.push({ id, name: `${"— ".repeat(depth)}${node.name}` });
    }
    if (node.children?.length) items.push(...flattenUnits(node.children, depth + 1));
  }
  return items;
}

export default function AdminSystemStaffFilterBar({
  capabilities,
  onApply,
}: {
  capabilities: AdminSystemFilterCapabilities;
  onApply: (filters: AdminSystemStaffFilters) => void;
}) {
  const [groupId, setGroupId] = React.useState<number | null>(null);
  const [unitId, setUnitId] = React.useState<number | null>(null);
  const [positionId, setPositionId] = React.useState<number | null>(null);
  const [fioInput, setFioInput] = React.useState("");
  const [fio, setFio] = React.useState("");
  const [units, setUnits] = React.useState<Option[]>([]);
  const [groups, setGroups] = React.useState<Option[]>([]);
  const [groupError, setGroupError] = React.useState(false);
  const [positions, setPositions] = React.useState<Option[]>([]);
  const [positionsReady, setPositionsReady] = React.useState(false);
  const [showCatalog, setShowCatalog] = React.useState(false);
  const [unitError, setUnitError] = React.useState(false);
  const [positionError, setPositionError] = React.useState(false);

  React.useEffect(() => {
    if (!capabilities.group) return;
    let live = true;
    void fetchDepartmentGroups()
      .then(rows => { if (live) setGroups(rows.map(row => ({ id: row.group_id, name: row.group_name }))); })
      .catch(() => { if (live) setGroupError(true); });
    return () => { live = false; };
  }, [capabilities.group]);

  React.useEffect(() => {
    if (!capabilities.unit) return;
    let live = true;
    setUnitError(false);
    void getOrgUnitsTree({ org_group_id: groupId ?? undefined })
      .then(tree => { if (live) setUnits(flattenUnits(tree.items ?? [])); })
      .catch(() => { if (live) { setUnits([]); setUnitError(true); } });
    return () => { live = false; };
  }, [capabilities.unit, groupId]);

  React.useEffect(() => {
    if (!capabilities.position) return;
    let live = true;
    setPositionError(false);
    setPositionsReady(false);
    async function load() {
      const rows: Option[] = [];
      for (let offset = 0; ; offset += 1000) {
        const page = await getPositions({
          limit: 1000,
          offset,
          selectable_only: false,
          ...(unitId && !showCatalog ? { org_unit_id: unitId, scope: "allowed" as const } : {}),
        });
        const raw = Array.isArray(page?.items) ? page.items : [];
        rows.push(...raw.map((item: { position_id?: number; id?: number; name?: string }) => ({
          id: Number(item.position_id ?? item.id), name: String(item.name ?? ""),
        })).filter((item: Option) => Number.isFinite(item.id) && item.id > 0));
        if (raw.length < 1000 || offset + raw.length >= Number(page?.total)) break;
      }
      if (live) { setPositions(rows); setPositionsReady(true); }
    }
    void load().catch(() => { if (live) { setPositions([]); setPositionError(true); } });
    return () => { live = false; };
  }, [capabilities.position, unitId, showCatalog]);

  React.useEffect(() => {
    if (!positionsReady || !positionId || positions.some(row => row.id === positionId)) return;
    setPositionId(null);
    onApply({ org_group_id: groupId ?? undefined, org_unit_id: unitId ?? undefined,
      fio: fio || undefined });
  }, [positionsReady, positions, positionId, groupId, unitId, fio, onApply]);

  function emit(next: AdminSystemStaffFilters) {
    onApply(next);
  }

  function changeGroup(next: number | null) {
    setGroupId(next);
    setUnitId(null);
    setShowCatalog(false);
    setUnits([]);
    setPositions([]);
    setPositionsReady(false);
    emit({ org_group_id: next ?? undefined, position_id: positionId ?? undefined, fio: fio || undefined });
  }

  function changeUnit(value: string) {
    const next = value ? Number(value) : null;
    setUnitId(next);
    setShowCatalog(false);
    setPositions([]);
    setPositionsReady(false);
    emit({ org_group_id: groupId ?? undefined, org_unit_id: next ?? undefined,
      position_id: positionId ?? undefined, fio: fio || undefined });
  }

  function changePosition(value: string) {
    if (value === "other") { setShowCatalog(true); setPositions([]); setPositionsReady(false); return; }
    if (value === "unit") { setShowCatalog(false); setPositions([]); setPositionsReady(false); setPositionId(null); emit({ org_group_id: groupId ?? undefined, org_unit_id: unitId ?? undefined, fio: fio || undefined }); return; }
    const next = value ? Number(value) : null;
    setPositionId(next);
    emit({ org_group_id: groupId ?? undefined, org_unit_id: unitId ?? undefined, position_id: next ?? undefined, fio: fio || undefined });
  }

  const disabledReason = capabilities.reason || "Для этого списка фильтр неприменим.";
  const fieldClass = "h-9 min-w-0 w-full rounded-lg border border-zinc-300 bg-zinc-100 px-3 text-sm dark:border-zinc-700 dark:bg-zinc-900 disabled:opacity-50";

  return (
    <section className="grid gap-3 rounded-lg border border-zinc-200 p-3 dark:border-zinc-700 lg:grid-cols-[minmax(170px,1fr)_minmax(190px,1fr)_minmax(190px,1fr)_minmax(280px,1.6fr)]" aria-label="Фильтры списка" data-testid="admin-system-staff-filters">
      <div title={!capabilities.group ? disabledReason : undefined}>
        <label className="block text-sm font-medium">
          Группа отделений
          <select className={`${fieldClass} mt-1`} aria-label="Группа отделений" value={groupId ?? ""} onChange={event => changeGroup(event.target.value ? Number(event.target.value) : null)} disabled={!capabilities.group}>
            <option value="">Все группы</option>
            {groups.map(group => <option key={group.id} value={group.id}>{group.name}</option>)}
          </select>
        </label>
        {groupError ? <span className="text-xs text-red-700">Не удалось загрузить группы</span> : null}
      </div>
      <label className="block text-sm font-medium" title={!capabilities.unit ? disabledReason : undefined}>
        Отделение
        <select className={`${fieldClass} mt-1`} aria-label="Отделение" value={unitId ?? ""} onChange={event => changeUnit(event.target.value)} disabled={!capabilities.unit}>
          <option value="">Все отделения</option>
          {units.map(unit => <option key={unit.id} value={unit.id}>{unit.name}</option>)}
        </select>
        {unitError ? <span className="text-xs text-red-700">Не удалось загрузить отделения</span> : null}
      </label>
      <label className="block text-sm font-medium" title={!capabilities.position ? disabledReason : undefined}>
        Должность
        <select className={`${fieldClass} mt-1`} aria-label="Должность" value={positionId ?? ""} onChange={event => changePosition(event.target.value)} disabled={!capabilities.position}>
          <option value="">Все должности</option>
          {positions.map(position => <option key={position.id} value={position.id}>{position.name || `#${position.id}`}</option>)}
          {unitId ? <option value={showCatalog ? "unit" : "other"}>{showCatalog ? "Должности отделения" : "Другое"}</option> : null}
        </select>
        {positionError ? <span className="text-xs text-red-700">Не удалось загрузить должности</span> : null}
      </label>
      <form onSubmit={event => { event.preventDefault(); const next = fioInput.trim(); setFio(next); emit({ org_group_id: groupId ?? undefined, org_unit_id: unitId ?? undefined, position_id: positionId ?? undefined, fio: next || undefined }); }} title={!capabilities.fio ? disabledReason : undefined}>
        <label className="block text-sm font-medium" htmlFor="admin-system-fio">Поиск по ФИО</label>
        <div className="mt-1 flex gap-2">
          <input id="admin-system-fio" className={fieldClass} value={fioInput} onChange={event => setFioInput(event.target.value)} disabled={!capabilities.fio} placeholder="ФИО сотрудника" />
          <button type="submit" className="h-9 rounded-lg border border-zinc-300 px-3 text-sm dark:border-zinc-700 disabled:opacity-50" disabled={!capabilities.fio}>Найти</button>
        </div>
      </form>
      {capabilities.reason ? <p className="text-xs text-zinc-500 lg:col-span-4">{capabilities.reason}</p> : null}
    </section>
  );
}
