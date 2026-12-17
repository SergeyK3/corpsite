"use client";

import { useEffect, useState } from "react";
import { buildHeaders } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import { selectedWorkingUnit, setWorkingUnit } from "@/lib/workingUnit";

type Unit = { unit_id: number; name: string };
type WorkUnits = { units: Unit[]; default_unit_id: number | null };

export default function WorkingUnitSwitch() {
  const [units, setUnits] = useState<Unit[]>([]);
  const [selected, setSelected] = useState<number | null>(null);

  useEffect(() => {
    let live = true;
    fetch(resolveApiUrl("/directory/cabinet-work-units"), {
      cache: "no-store", headers: buildHeaders({ Accept: "application/json" }),
    }).then(async (response) => {
      if (!response.ok) throw new Error(String(response.status));
      return response.json() as Promise<WorkUnits>;
    }).then((data) => {
      if (!live) return;
      const old = selectedWorkingUnit();
      const current = data.units.some((unit) => unit.unit_id === old) ? old : data.default_unit_id;
      setWorkingUnit(current);
      if (old !== null && old !== current) {
        window.location.reload();
        return;
      }
      setUnits(data.units);
      setSelected(current);
    }).catch(() => { if (live) { setUnits([]); setSelected(null); } });
    return () => { live = false; };
  }, []);

  if (units.length < 2 || selected === null) return null;
  return <label className="flex items-center gap-2 text-sm text-zinc-800 dark:text-zinc-200">
    Рабочее подразделение
    <select aria-label="Рабочее подразделение" value={selected}
      className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-zinc-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-50"
      onChange={(event) => {
        const next = Number(event.target.value);
        if (!units.some((unit) => unit.unit_id === next)) return;
        setWorkingUnit(next);
        window.location.reload();
      }}>
      {units.map((unit) => <option value={unit.unit_id} key={unit.unit_id}>{unit.name}</option>)}
    </select>
  </label>;
}
