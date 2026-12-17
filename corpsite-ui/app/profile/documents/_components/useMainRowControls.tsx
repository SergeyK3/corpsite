"use client";

import { useEffect, useState, type ReactNode } from "react";
import type { GridDisplayRow, MonthGrid } from "./cabinetGridApi.client";
import { gridErrorMessage } from "./cabinetGridApi.client";
import RowDetailsFields, { type ReplacementSearchItem, type RowDetails } from "./RowDetailsFields";
import { moveMainRow, searchMainRowOrders, updateMainRow, type MainKind, type MainOrder } from "./mainRowApi.client";
import { searchExtraCandidates } from "./extraScheduleApi.client";
import GridRowRemovalControl from "./GridRowRemovalControl";

export default function useMainRowControls({ grid, month, kind, refresh, busy, setBusy,
  setError, setNotice, hasDrafts }: {
  grid: MonthGrid | null; month: string; kind: MainKind; refresh: () => Promise<void>;
  busy: boolean; setBusy: (value: boolean) => void; setError: (value: string) => void;
  setNotice: (value: string) => void; hasDrafts: boolean;
}): { actions: (row: GridDisplayRow) => ReactNode;
  employeeActions: (row: GridDisplayRow) => ReactNode; dialog: ReactNode } {
  const [editing, setEditing] = useState<GridDisplayRow | null>(null);
  const [value, setValue] = useState<RowDetails>({ position_name: "", rate_display: "",
    replacement_employee_id: null, replacement_row_key: null });
  const [formError, setFormError] = useState("");
  const [replacementQuery, setReplacementQuery] = useState("");
  const [organizationMatches, setOrganizationMatches] = useState<ReplacementSearchItem[]>([]);
  const [selectedOrganization, setSelectedOrganization] = useState<ReplacementSearchItem | null>(null);
  const [replacementLoading, setReplacementLoading] = useState(false);
  const [replacementError, setReplacementError] = useState("");
  const [orderQuery, setOrderQuery] = useState("");
  const [orderMatches, setOrderMatches] = useState<MainOrder[]>([]);
  const [selectedOrder, setSelectedOrder] = useState<MainOrder | null>(null);
  const [orderLoading, setOrderLoading] = useState(false);
  const [orderError, setOrderError] = useState("");
  const [basisMode, setBasisMode] = useState<"journal" | "external">("journal");
  const [basisOrderId, setBasisOrderId] = useState<number | null>(null);
  const [basisExternalNumber, setBasisExternalNumber] = useState("");
  const [basisExternalDate, setBasisExternalDate] = useState("");
  const rows = (grid?.display_rows ?? []).filter((row) =>
    (kind === "timesheet" ? row.block === "Основной" || row.block === "Дополнительный"
      : row.block !== "Дополнительный" && row.block !== "Дополнительный график") &&
    !!row.row_key && !!row.employee_order_key);
  const open = (row: GridDisplayRow) => {
    setEditing(row); setFormError("");
    setReplacementQuery(""); setOrganizationMatches([]); setSelectedOrganization(null); setReplacementError("");
    setOrderQuery(""); setOrderMatches([]); setOrderError("");
    setBasisMode(row.basis_external_number ? "external" : "journal");
    setBasisOrderId(row.basis_order_id ?? null);
    setSelectedOrder(row.basis_order_id && row.basis_order_number && row.basis_order_date ? {
      order_id: row.basis_order_id, order_number: row.basis_order_number,
      order_date: row.basis_order_date, source_title: null } : null);
    setBasisExternalNumber(row.basis_external_number ?? "");
    setBasisExternalDate(row.basis_external_date ?? "");
    setValue({ position_name: row.position_name ?? "", rate_display: String(row.rate_raw ?? row.rate_display ?? ""),
      replacement_employee_id: row.replacement_employee_id ?? null,
      replacement_row_key: row.replacement_row_key ?? null });
  };
  useEffect(() => {
    const query = replacementQuery.trim();
    if (!editing || query.length < 2) { setOrganizationMatches([]); setReplacementLoading(false); return; }
    let active = true;
    const timer = window.setTimeout(() => {
      setReplacementLoading(true); setReplacementError("");
      searchExtraCandidates(month, query).then((result) => {
        if (!active) return;
        const byEmployee = new Map<number, ReplacementSearchItem>();
        for (const item of result.matches) if (item.employee_name.toLocaleLowerCase().startsWith(query.toLocaleLowerCase()) &&
          item.employee_id !== editing.employee_id && !byEmployee.has(item.employee_id))
          byEmployee.set(item.employee_id, { value: String(item.employee_id),
            employee_name: item.employee_name, position_name: item.position_name, unit_name: item.unit_name });
        setOrganizationMatches(Array.from(byEmployee.values())); setReplacementError("");
      }).catch((reason) => { if (active) setReplacementError(gridErrorMessage(reason)); })
        .finally(() => { if (active) setReplacementLoading(false); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [editing, month, replacementQuery]);
  useEffect(() => {
    const query = orderQuery.trim();
    if (!editing || query.length < 2) { setOrderMatches([]); setOrderLoading(false); return; }
    let active = true;
    const timer = window.setTimeout(() => {
      setOrderLoading(true); setOrderError("");
      searchMainRowOrders(month, query).then((items) => {
        if (active) { setOrderMatches(items); setOrderError(""); }
      }).catch((reason) => { if (active) setOrderError(gridErrorMessage(reason)); })
        .finally(() => { if (active) setOrderLoading(false); });
    }, 180);
    return () => { active = false; window.clearTimeout(timer); };
  }, [editing, month, orderQuery]);
  const guard = () => {
    if (!hasDrafts) return true;
    setError("Сначала сохраните изменённые дневные отметки.");
    return false;
  };
  const move = async (row: GridDisplayRow, scope: "employee" | "line", direction: -1 | 1) => {
    if (!grid || busy || !guard() || !row.row_key) return;
    setBusy(true); setError("");
    try {
      const result = await moveMainRow({ month, kind, scope, employee_id: row.employee_id,
        row_key: row.row_key, direction, expected_revision: grid.revision });
      await refresh();
      if (result.changed) setNotice("Порядок сохранён.");
      else setError("Перемещение не выполнено: в этом направлении нет соседней строки или сотрудника.");
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const save = async () => {
    if (!grid || !editing?.row_key || busy || !guard()) return;
    if (!value.position_name.trim()) { setFormError("Укажите должность или основание."); return; }
    if (!value.rate_display.trim() && !(editing.is_reference &&
        !String(editing.rate_raw ?? editing.rate_display ?? "").trim())) {
      setFormError("Укажите ставку, процент или «Факт»."); return;
    }
    if (basisMode === "external" && (!basisExternalNumber.trim() || !basisExternalDate)) {
      setFormError("Для внешнего приказа укажите номер и дату."); return;
    }
    setBusy(true); setFormError("");
    try {
      await updateMainRow({ month, kind, row_key: editing.row_key,
        ...value, basis_order_id: basisMode === "journal" ? basisOrderId : null,
        basis_external_number: basisMode === "external" ? basisExternalNumber.trim() : null,
        basis_external_date: basisMode === "external" ? basisExternalDate : null,
        expected_revision: grid.revision });
      await refresh(); setEditing(null); setNotice("Строка изменена; дневные отметки сохранены.");
    } catch (reason) { setFormError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };
  const actions = (row: GridDisplayRow) => {
    if (!row.row_key) return null;
    if (kind === "timesheet") {
      if (row.block !== "Основной" && row.block !== "Дополнительный") return null;
      return <div className="mt-1 flex flex-wrap gap-1 text-xs">
        {row.block === "Основной" && <button type="button" className="rounded border px-1.5 py-0.5"
          disabled={busy} onClick={() => open(row)}>Изменить строку</button>}
        <button type="button" className="rounded border px-1.5 py-0.5"
          aria-label={`${row.employee_name}, ${row.position_name}: строку выше`}
          disabled={busy || !row.can_move_line_up} onClick={() => void move(row, "line", -1)}>Выше</button>
        <button type="button" className="rounded border px-1.5 py-0.5"
          aria-label={`${row.employee_name}, ${row.position_name}: строку ниже`}
          disabled={busy || !row.can_move_line_down} onClick={() => void move(row, "line", 1)}>Ниже</button>
      </div>;
    }
    if (!row.employee_order_key) return <button type="button" className="mt-1 rounded border px-1.5 py-0.5 text-xs"
      disabled={busy} onClick={() => open(row)}>Изменить строку</button>;
    const own = rows.filter((item) => item.employee_order_key === row.employee_order_key);
    const lineIndex = own.findIndex((item) => item.row_key === row.row_key);
    const groupIds = Array.from(new Set(rows.filter((item) => item.position_group === row.position_group)
      .map((item) => item.employee_order_key)));
    const blockIndex = groupIds.indexOf(row.employee_order_key);
    return <div className="mt-1 flex flex-wrap gap-1 text-xs" aria-label={`Действия со строкой ${row.employee_name} ${row.position_name ?? ""}`}>
      <button type="button" className="rounded border px-1.5 py-0.5" disabled={busy}
        onClick={() => open(row)}>Изменить строку</button>
      {lineIndex === 0 && <>
        <button type="button" className="rounded border px-1.5 py-0.5" disabled={busy || blockIndex <= 0}
          onClick={() => void move(row, "employee", -1)}>Выше</button>
        <button type="button" className="rounded border px-1.5 py-0.5" disabled={busy || blockIndex < 0 || blockIndex >= groupIds.length - 1}
          onClick={() => void move(row, "employee", 1)}>Ниже</button>
      </>}
      {own.length > 1 && <>
        <button type="button" className="rounded border px-1.5 py-0.5" disabled={busy || lineIndex <= 0}
          onClick={() => void move(row, "line", -1)}>Строку выше</button>
        <button type="button" className="rounded border px-1.5 py-0.5" disabled={busy || lineIndex >= own.length - 1}
          onClick={() => void move(row, "line", 1)}>Строку ниже</button>
      </>}
    </div>;
  };
  const employeeActions = (row: GridDisplayRow) => kind === "timesheet" && row.row_key &&
    row.show_employee_move && (row.block === "Основной" || row.block === "Дополнительный")
    ? <span className="ml-2 inline-flex gap-1 text-xs">
      <button type="button" className="rounded border px-1.5 py-0.5"
        aria-label={`${row.employee_name}: блок выше`} disabled={busy || !row.can_move_employee_up}
        onClick={() => void move(row, "employee", -1)}>Выше</button>
      <button type="button" className="rounded border px-1.5 py-0.5"
        aria-label={`${row.employee_name}: блок ниже`} disabled={busy || !row.can_move_employee_down}
        onClick={() => void move(row, "employee", 1)}>Ниже</button>
    </span> : null;
  const replacementEmployees = new Map<number, { employee_id: number; employee_name: string;
    position_name?: string | null; unit_name?: string }>();
  for (const item of rows) if (item.employee_id != null &&
      item.employee_order_key !== editing?.employee_order_key && !replacementEmployees.has(item.employee_id))
    replacementEmployees.set(item.employee_id, { employee_id: item.employee_id,
      employee_name: item.employee_name, position_name: item.position_name, unit_name: grid?.unit_name });
  for (const item of grid?.employees ?? []) if (item.employee_id !== editing?.employee_id &&
      !replacementEmployees.has(item.employee_id)) replacementEmployees.set(item.employee_id,
        { ...item, unit_name: grid?.unit_name });
  if (editing?.replacement_employee_id && editing.replacement_employee_name &&
      !replacementEmployees.has(editing.replacement_employee_id))
    replacementEmployees.set(editing.replacement_employee_id, {
      employee_id: editing.replacement_employee_id, employee_name: editing.replacement_employee_name,
      position_name: editing.replacement_position_name, unit_name: editing.replacement_unit_name ?? undefined });
  for (const item of organizationMatches) {
    const employeeId = Number(item.value);
    if (!replacementEmployees.has(employeeId)) replacementEmployees.set(employeeId, {
      employee_id: employeeId, employee_name: item.employee_name,
      position_name: item.position_name, unit_name: item.unit_name });
  }
  if (selectedOrganization && !selectedOrganization.value.startsWith("s:")) {
    const employeeId = Number(selectedOrganization.value);
    replacementEmployees.set(employeeId, { employee_id: employeeId,
      employee_name: selectedOrganization.employee_name,
      position_name: selectedOrganization.position_name, unit_name: selectedOrganization.unit_name });
  }
  const replacements = Array.from(replacementEmployees.values());
  const referenceReplacements = rows.filter((item) => item.is_reference && item.employee_id == null &&
    item.row_key && item.employee_order_key !== editing?.employee_order_key).map((item) => ({
      row_key: item.row_key!, employee_name: item.employee_name,
      position_name: item.position_name, unit_name: grid?.unit_name, source_row: item.source_row,
    }));
  const prefix = replacementQuery.trim().toLocaleLowerCase();
  const referenceMatches: ReplacementSearchItem[] = prefix.length < 2 ? [] : referenceReplacements
    .filter((item) => item.employee_name.toLocaleLowerCase().startsWith(prefix))
    .map((item) => ({ value: item.row_key, employee_name: item.employee_name,
      position_name: item.position_name, unit_name: item.unit_name ?? "",
      source_row: item.source_row }));
  const visibleEmployeeMatches: ReplacementSearchItem[] = prefix.length < 2 ? [] : rows
    .filter((item) => item.employee_id != null &&
      item.employee_order_key !== editing?.employee_order_key &&
      item.employee_name.toLocaleLowerCase().startsWith(prefix))
    .map((item) => ({ value: String(item.employee_id), employee_name: item.employee_name,
      position_name: item.position_name, unit_name: grid?.unit_name ?? "" }));
  const searchItems = Array.from(new Map([...referenceMatches, ...visibleEmployeeMatches, ...organizationMatches]
    .map((item) => [item.value, item])).values())
    .sort((a, b) => a.employee_name.localeCompare(b.employee_name, "ru") ||
      a.unit_name.localeCompare(b.unit_name, "ru") || a.value.localeCompare(b.value));
  const dialog = editing && <div role="dialog" aria-modal="true" aria-label="Изменить строку основного графика или табеля"
    className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
    <div className="max-h-[90vh] w-full max-w-3xl space-y-3 overflow-auto rounded-xl bg-white p-5 text-zinc-900 dark:bg-zinc-900 dark:text-white">
      <h3 className="text-xl font-semibold">Изменить строку · {kind === "schedule" ? "Основной график" : "Основной табель"}</h3>
      <p>{editing.employee_name} · {month}</p>
      <p className="text-sm">Дневные отметки и ключ строки сохраняются.</p>
      {formError && <p role="alert" className="rounded border border-red-400 bg-red-50 p-2 text-red-800">{formError}</p>}
      <>
        <RowDetailsFields month={month} value={value} onChange={(change) => { setValue((old) => ({ ...old, ...change })); setFormError(""); }}
          replacements={replacements} referenceReplacements={referenceReplacements}
          replacementSearch={{ query: replacementQuery, onQuery: (query) => {
            setReplacementQuery(query); setReplacementLoading(query.trim().length >= 2); setReplacementError(""); },
            onSelect: setSelectedOrganization, items: searchItems,
            loading: replacementLoading, error: replacementError }} />
        <div className="space-y-2 rounded border p-3">
          <p className="font-medium">Приказ-основание</p>
          <div className="flex flex-wrap gap-4 text-sm">
            <label><input type="radio" checked={basisMode === "journal"}
              onChange={() => { setBasisMode("journal"); setBasisExternalNumber(""); setBasisExternalDate(""); }} /> Приказ из журнала</label>
            <label><input type="radio" checked={basisMode === "external"}
              onChange={() => { setBasisMode("external"); setBasisOrderId(null); setSelectedOrder(null); }} /> Внешний документ</label>
          </div>
          {basisMode === "journal" ? <>
            <input type="search" aria-label="Поиск приказа по номеру или дате" value={orderQuery}
              onChange={(event) => setOrderQuery(event.target.value)} placeholder="Номер или дата приказа"
              className="w-full rounded border p-2 dark:bg-zinc-900" />
            {basisOrderId && selectedOrder && <p data-field="basis-selected" className="text-sm">
              Выбран приказ № {selectedOrder.order_number} от {selectedOrder.order_date}
              <button type="button" className="ml-2 underline" onClick={() => {
                setBasisOrderId(null); setSelectedOrder(null); }}>Очистить</button></p>}
            {orderQuery.trim().length >= 2 && <div role="listbox" aria-label="Приказы из журнала"
              className="max-h-40 overflow-auto rounded border">
              {orderMatches.map((order) => <button key={order.order_id} type="button" role="option"
                aria-selected={basisOrderId === order.order_id} className="block w-full px-2 py-1 text-left hover:bg-indigo-100 dark:hover:bg-indigo-950"
                onClick={() => { setBasisOrderId(order.order_id); setSelectedOrder(order); setOrderQuery(""); }}>
                № {order.order_number} от {order.order_date}{order.source_title ? ` · ${order.source_title}` : ""}
              </button>)}
              {!orderMatches.length && !orderLoading && !orderError && <p className="px-2 py-1 text-sm">Приказы не найдены.</p>}
              {orderLoading && <p className="px-2 py-1 text-sm">Поиск…</p>}
              {orderError && <p role="alert" className="px-2 py-1 text-sm text-red-600">{orderError}</p>}
            </div>}
          </> : <div className="grid gap-2 sm:grid-cols-2">
            <label>Номер внешнего приказа<input value={basisExternalNumber} maxLength={200}
              onChange={(event) => setBasisExternalNumber(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
            <label>Дата внешнего приказа<input type="date" value={basisExternalDate}
              onChange={(event) => setBasisExternalDate(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
          </div>}
        </div>
        <div data-testid="grid-row-edit-actions" className="flex flex-nowrap items-start gap-2 overflow-x-auto"><button type="button" disabled={busy} onClick={() => void save()}
          className="shrink-0 rounded bg-indigo-700 px-4 py-2 text-white disabled:opacity-50">Сохранить строку</button>
        {grid && editing.row_key && <GridRowRemovalControl month={month} kind={kind}
          rowKey={editing.row_key} revision={grid.revision}
          blockedReason={hasDrafts ? "Сначала сохраните изменённые дневные отметки." : ""}
          onRemoved={async () => { await refresh(); setEditing(null);
            setNotice(`Строка убрана из ${kind === "schedule" ? "графика" : "табеля"} выбранного месяца.`); }} />}
          <button type="button" className="shrink-0 rounded border px-4 py-2" onClick={() => setEditing(null)}>Отмена</button></div>
      </>
    </div>
  </div>;
  return { actions, employeeActions, dialog };
}
