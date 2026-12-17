"use client";

import { useEffect, useState } from "react";
import { gridErrorMessage } from "./cabinetGridApi.client";
import { searchExtraPositions, type ExtraPosition } from "./extraScheduleApi.client";

export type RowDetails = { position_name: string; rate_display: string; replacement_employee_id: number | null;
  replacement_row_key?: string | null };
export type ReplacementSearchItem = { value: string; employee_name: string;
  position_name?: string | null; unit_name: string; source_row?: number | null };

export default function RowDetailsFields({ month, value, onChange, replacements,
  referenceReplacements, replacementSearch, errors = {} }: {
  month: string;
  value: RowDetails;
  onChange: (change: Partial<RowDetails>) => void;
  replacements: Array<{ employee_id: number; employee_name: string; position_name?: string | null }>;
  referenceReplacements?: Array<{ row_key: string; employee_name: string; position_name?: string | null;
    unit_name?: string; source_row?: number | null }>;
  replacementSearch?: { query: string; onQuery: (query: string) => void;
    onSelect: (item: ReplacementSearchItem) => void;
    items: ReplacementSearchItem[]; loading: boolean; error: string };
  errors?: Partial<Record<keyof RowDetails, string>>;
}) {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<ExtraPosition[]>([]);
  const [error, setError] = useState("");
  const chosenReference = referenceReplacements?.find((item) => item.row_key === value.replacement_row_key);
  const chosenEmployee = replacements.find((item) => item.employee_id === value.replacement_employee_id);
  const chosen = chosenReference || chosenEmployee;
  useEffect(() => {
    if (query.trim().length < 2) return;
    let active = true;
    const timer = window.setTimeout(() => {
      searchExtraPositions(month, query).then((result) => {
        if (active) { setOptions(result.items); setError(""); }
      }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [month, query]);
  return <>
    <label className="block">Должность или основание
      <input data-field="position_name" aria-invalid={!!errors.position_name}
        value={value.position_name} onChange={(event) => onChange({ position_name: event.target.value })}
        maxLength={200} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
    <div className="space-y-1"><label className="block">Поиск должности в справочнике
      <input type="search" aria-label="Поиск должности в справочнике" value={query}
        onChange={(event) => { setQuery(event.target.value); setOptions([]); setError(""); }}
        placeholder="Первые буквы, например сан" className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" />
    </label>
      {query.trim().length >= 2 && <div role="listbox" aria-label="Должности из справочника"
        className="max-h-40 overflow-auto rounded border">
        {options.map((position) => <button key={position.position_id} type="button" role="option"
          aria-selected={false} className="block w-full px-2 py-1 text-left hover:bg-indigo-100 dark:hover:bg-indigo-950"
          onClick={() => { onChange({ position_name: position.name }); setQuery(""); setOptions([]); }}>
          {position.name}{position.name_kk && position.name_kk !== position.name ? ` · ${position.name_kk}` : ""}
        </button>)}
        {!options.length && !error && <p className="px-2 py-1 text-sm text-zinc-500">Должности не найдены.</p>}
      </div>}
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    </div>
    {errors.position_name && <p role="alert" className="text-sm text-red-600">{errors.position_name}</p>}
    <div className="grid gap-2 sm:grid-cols-2">
      <label className="block">Ставка или процент
        <input data-field="rate_display" aria-invalid={!!errors.rate_display}
          value={value.rate_display} onChange={(event) => onChange({ rate_display: event.target.value })}
          placeholder="1,0 / 0,25 / 25% / Факт" className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" />
        {errors.rate_display && <p role="alert" className="text-sm text-red-600">{errors.rate_display}</p>}</label>
      {replacementSearch ? <div className="sm:col-span-2 space-y-2">
        <label className="block">Замещает сотрудника
          <input type="search" aria-label="Поиск замещаемого сотрудника" value={replacementSearch.query}
            onChange={(event) => replacementSearch.onQuery(event.target.value)}
            placeholder="Первые буквы фамилии" className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" />
        </label>
        <p data-field="replacement-selected" className="text-sm">
          {chosen ? `${chosen.employee_name} — ${chosen.position_name || "Должность не указана"}${
            "unit_name" in chosen && chosen.unit_name ? ` · ${chosen.unit_name}` : ""}` : "Сотрудник не выбран"}
        </p>
        {replacementSearch.query.trim() && <div role="listbox" aria-label="Замещаемые сотрудники"
          className="max-h-44 overflow-auto rounded border">
          {replacementSearch.items.map((item) => <button key={item.value} type="button" role="option"
            aria-selected={value.replacement_row_key === item.value || String(value.replacement_employee_id) === item.value}
            className="block w-full px-2 py-1 text-left hover:bg-indigo-100 dark:hover:bg-indigo-950"
            onClick={() => { const source = item.value.startsWith("s:");
              replacementSearch.onSelect(item);
              onChange({ replacement_employee_id: source ? null : Number(item.value),
                replacement_row_key: source ? item.value : null });
              replacementSearch.onQuery(""); }}>
            {item.employee_name} — {item.position_name || "Должность не указана"} · {item.unit_name}
            {item.source_row != null ? ` · строка ${item.source_row}` : ""}
          </button>)}
          {!replacementSearch.items.length && !replacementSearch.loading && !replacementSearch.error &&
            <p className="px-2 py-1 text-sm text-zinc-500">За выбранный месяц сотрудники с такой фамилией не найдены.</p>}
          {replacementSearch.loading && <p className="px-2 py-1 text-sm">Поиск…</p>}
          {replacementSearch.error && <p role="alert" className="px-2 py-1 text-sm text-red-600">{replacementSearch.error}</p>}
        </div>}
        {(value.replacement_employee_id || value.replacement_row_key) &&
          <button type="button" className="text-sm underline" onClick={() => onChange({
            replacement_employee_id: null, replacement_row_key: null })}>Очистить выбор</button>}
      </div> : <label className={referenceReplacements ? "block sm:col-span-2" : "block"}>Замещает сотрудника
        <select data-field="replacement_employee_id" aria-invalid={!!errors.replacement_employee_id}
          value={value.replacement_row_key || value.replacement_employee_id || ""}
          onChange={(event) => {
            const selected = event.target.value;
            const source = selected.startsWith("s:");
            onChange({ replacement_employee_id: selected && !source ? Number(selected) : null,
              ...(referenceReplacements ? { replacement_row_key: source ? selected : null } : {}) });
          }} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
          <option value="">Не замещает</option>
          {replacements.map((item) => <option key={item.employee_id} value={item.employee_id}>
            {item.employee_name}{item.position_name ? ` — ${item.position_name}` : ""}</option>)}
          {referenceReplacements?.map((item) => <option key={item.row_key} value={item.row_key}>
            {item.employee_name}{item.position_name ? ` — ${item.position_name}` : ""}
            {item.source_row != null ? ` · строка ${item.source_row}` : ""}</option>)}
        </select>
        {chosen && <span className="mt-1 block text-sm text-zinc-600 dark:text-zinc-300">
          {chosen.employee_name}{chosen.position_name ? ` — ${chosen.position_name}` : ""}
        </span>}
        {errors.replacement_employee_id && <p role="alert" className="text-sm text-red-600">{errors.replacement_employee_id}</p>}</label>}
    </div>
  </>;
}
