"use client";

import * as React from "react";
import { formatThrownError } from "@/lib/i18n";
import { getMyMedicalSpecialties, type SelfMedicalSpecialty } from "../_lib/selfPersonalCardApi.client";

export default function SelfMedicalSpecialtyPicker({ value, selectedId, onChange, legacy }: {
  value: string; selectedId: number | null; legacy: boolean;
  onChange: (value: string, id: number | null) => void;
}) {
  const [open, setOpen] = React.useState(false);
  const [rows, setRows] = React.useState<SelfMedicalSpecialty[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState("");
  React.useEffect(() => {
    if (!open) return;
    let alive = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      void getMyMedicalSpecialties(value).then((page) => {
        if (alive) { setRows(page.items); setError(""); }
      }).catch((caught: unknown) => {
        if (alive) setError(formatThrownError(caught, { fallback: "Не удалось загрузить справочник специальностей." }));
      }).finally(() => { if (alive) setLoading(false); });
    }, 180);
    return () => { alive = false; window.clearTimeout(timer); };
  }, [open, value]);
  return <div className="relative" data-testid="self-medical-specialty-picker">
    <input role="combobox" aria-expanded={open} aria-controls="self-medical-specialty-list" autoComplete="off"
      className="mt-1 w-full rounded border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
      value={value} onFocus={() => setOpen(true)} onChange={(event) => { onChange(event.target.value, null); setOpen(true); }}
      onKeyDown={(event) => { if (event.key === "Escape") setOpen(false); }} />
    {selectedId ? <p className="mt-1 text-xs text-green-700">Выбрано из справочника</p>
      : legacy ? <p className="mt-1 text-xs text-amber-700">Текст старой записи сохранён. Выберите соответствие из списка при исправлении специальности.</p>
      : <p className="mt-1 text-xs text-zinc-600">Выберите специальность из списка.</p>}
    {open && <div id="self-medical-specialty-list" role="listbox" className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded border bg-white shadow-lg dark:bg-zinc-950">
      {loading && <p className="p-2 text-xs">Поиск…</p>}
      {error && <p role="alert" className="p-2 text-xs text-red-700">{error}</p>}
      {!loading && !error && rows.length === 0 && <p className="p-2 text-xs">Совпадений нет.</p>}
      {rows.map((row) => <button key={row.medical_specialty_id} type="button" role="option"
        aria-selected={selectedId === row.medical_specialty_id}
        className="block w-full px-3 py-2 text-left text-sm hover:bg-blue-50 dark:hover:bg-zinc-800"
        onClick={() => { onChange(row.name, row.medical_specialty_id); setOpen(false); }}>
        {row.name}{row.name_kk ? <span className="ml-2 text-xs text-zinc-500">{row.name_kk}</span> : null}
      </button>)}
    </div>}
  </div>;
}
