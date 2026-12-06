"use client";

import * as React from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import OrgScopeFilter from "@/components/OrgScopeFilter";
import { loadOrgUnitSelectOptions } from "@/lib/orgUnitsSelect";
import { getArchiveReviewFilterOptions, type ArchiveReviewFilterOptions } from "../_lib/api";

const BASE_PATH = "/directory/operational-orders";
const selectClass = "h-9 w-full min-w-0 rounded-lg border border-zinc-200 bg-zinc-100 px-3 text-[13px] text-zinc-900 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-50";

export function readArchiveLinkedFilters(params: { get(key: string): string | null }) {
  const parse = (key: string) => {
    const value = Number(params.get(key));
    return Number.isSafeInteger(value) && value > 0 ? value : undefined;
  };
  return { org_group_id: parse("archive_org_group_id"), org_unit_id: parse("archive_org_unit_id"), position_id: parse("archive_position_id") };
}

export default function ArchiveReviewLinkedFilters() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const selected = readArchiveLinkedFilters(searchParams);
  const [units, setUnits] = React.useState<Array<{ unit_id: number; name: string; group_id: number | null }>>([]);
  const [options, setOptions] = React.useState<ArchiveReviewFilterOptions | null>(null);
  const [globalPositions, setGlobalPositions] = React.useState<number | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const sequence = React.useRef(0);

  React.useEffect(() => {
    void loadOrgUnitSelectOptions().then(setUnits).catch(() => setError("Не удалось загрузить отделения."));
    void getArchiveReviewFilterOptions().then((value) => setGlobalPositions(value.positions.length)).catch(() => setError("Не удалось загрузить связи архива."));
  }, []);

  function replace(groupId?: number, unitId?: number, positionId?: number) {
    const params = new URLSearchParams(searchParams.toString());
    for (const [key, value] of [["archive_org_group_id", groupId], ["archive_org_unit_id", unitId], ["archive_position_id", positionId]] as const) {
      if (value == null) params.delete(key);
      else params.set(key, String(value));
    }
    router.replace(`${pathname || BASE_PATH}?${params.toString()}`);
  }

  React.useEffect(() => {
    const request = ++sequence.current;
    void (async () => {
      try {
        const groupOptions = await getArchiveReviewFilterOptions({ org_group_id: selected.org_group_id });
        if (request !== sequence.current) return;
        const unitId = selected.org_unit_id && groupOptions.unit_ids.includes(selected.org_unit_id) ? selected.org_unit_id : undefined;
        const scoped = unitId ? await getArchiveReviewFilterOptions({ org_group_id: selected.org_group_id, org_unit_id: unitId }) : groupOptions;
        if (request !== sequence.current) return;
        setOptions(scoped);
        setError(null);
        const positionId = selected.position_id && scoped.positions.some((item) => item.id === selected.position_id) ? selected.position_id : undefined;
        if (unitId !== selected.org_unit_id || positionId !== selected.position_id) replace(selected.org_group_id, unitId, positionId);
      } catch {
        if (request === sequence.current) setError("Не удалось загрузить связи архива.");
      }
    })();
    return () => { sequence.current++; };
  }, [selected.org_group_id, selected.org_unit_id, selected.position_id]);

  async function change(groupId?: number, unitId?: number) {
    const request = ++sequence.current;
    try {
      const groupOptions = await getArchiveReviewFilterOptions({ org_group_id: groupId });
      if (request !== sequence.current) return;
      const compatibleUnit = unitId && groupOptions.unit_ids.includes(unitId) ? unitId : undefined;
      const scoped = compatibleUnit ? await getArchiveReviewFilterOptions({ org_group_id: groupId, org_unit_id: compatibleUnit }) : groupOptions;
      if (request !== sequence.current) return;
      const compatiblePosition = selected.position_id && scoped.positions.some((item) => item.id === selected.position_id) ? selected.position_id : undefined;
      setOptions(scoped);
      replace(groupId, compatibleUnit, compatiblePosition);
    } catch {
      if (request === sequence.current) setError("Не удалось загрузить связи архива.");
    }
  }

  const visibleUnits = units.filter((unit) => options?.unit_ids.includes(unit.unit_id));
  return (
    <div data-testid="archive-linked-filters" className="space-y-1">
      <div className="flex flex-wrap items-start gap-3">
        <OrgScopeFilter basePath={BASE_PATH} value={selected.org_group_id ?? null}
          onChange={(value) => void change(value ?? undefined, selected.org_unit_id)}
          className="w-[240px] max-w-full [&_select]:h-9" />
        <div className="w-[240px] max-w-full">
          <label className="mb-1 block text-sm font-medium">Отделение</label>
          <select data-testid="archive-filter-unit" className={selectClass} value={selected.org_unit_id ?? ""}
            onChange={(event) => void change(selected.org_group_id, Number(event.target.value) || undefined)}>
            <option value="">Все</option>
            {visibleUnits.map((unit) => <option key={unit.unit_id} value={unit.unit_id}>{unit.name}</option>)}
          </select>
        </div>
        <div className="w-[240px] max-w-full">
          <label className="mb-1 block text-sm font-medium">Должность</label>
          <select data-testid="archive-filter-position" className={selectClass} value={selected.position_id ?? ""}
            disabled={globalPositions === 0}
            onChange={(event) => replace(selected.org_group_id, selected.org_unit_id, Number(event.target.value) || undefined)}>
            <option value="">Все</option>
            {options?.positions.map((position) => <option key={position.id} value={position.id}>{position.label}</option>)}
          </select>
        </div>
      </div>
      <p className="text-xs text-zinc-500">Отделение — сохранённая связь архивной записи. Должность — точное совпадение сохранённого названия участника ознакомления или контролёра со справочником. При выборе «Все» записи без привязки остаются в списке.</p>
      {globalPositions === 0 ? <p className="text-xs text-amber-700">В архиве нет должностей, однозначно связанных со справочником.</p> : null}
      {error ? <p role="alert" className="text-xs text-red-600">{error}</p> : null}
    </div>
  );
}
