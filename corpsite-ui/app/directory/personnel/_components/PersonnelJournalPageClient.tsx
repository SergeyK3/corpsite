// FILE: corpsite-ui/app/directory/personnel/_components/PersonnelJournalPageClient.tsx
"use client";

import * as React from "react";
import ExportExcelButton from "@/components/ExportExcelButton";
import { allExportPages, type ExcelTable } from "@/lib/tableExport";
import { personnelOrderStateText } from "@/lib/personnelOrderState";
import { terminationPlanningText } from "@/lib/personnelTerminationPlanning";
import { useRouter, useSearchParams } from "next/navigation";

import { buildEmployeeCardHref } from "@/lib/employeeCardNav";
import TaskOrgFiltersBar from "@/components/TaskOrgFiltersBar";
import { readTaskOrgFiltersFromSearchParams } from "@/lib/taskOrgFilters";
import { buildPersonnelOrdersHref } from "../_lib/personnelOrdersApi.client";
import {
  listHREventRegistry,
  listPersonnelEvents,
  mapPersonnelJournalApiError,
  type HREventRegistryItem,
  type PersonnelEventRow,
} from "../_lib/personnelJournalApi.client";

const EVENT_BADGE: Record<string, string> = {
  HIRE: "bg-emerald-100 text-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-200",
  TRANSFER: "bg-blue-100 text-blue-900 dark:bg-blue-950/50 dark:text-blue-200",
  POSITION_CHANGE: "bg-violet-100 text-violet-900 dark:bg-violet-950/50 dark:text-violet-200",
  RATE_CHANGE: "bg-cyan-100 text-cyan-900 dark:bg-cyan-950/50 dark:text-cyan-200",
  CORRECTION: "bg-amber-100 text-amber-900 dark:bg-amber-950/50 dark:text-amber-200",
  TERMINATION: "bg-zinc-200 text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200",
};

const EVENT_LABEL: Record<string, string> = {
  HIRE: "Приём",
  TRANSFER: "Перевод",
  POSITION_CHANGE: "Смена должности",
  RATE_CHANGE: "Изменение ставки",
  CORRECTION: "Исправление",
  TERMINATION: "Увольнение",
};

function eventRowLabel(row: PersonnelEventRow): string {
  if (String(row.event_type).toUpperCase() === "CORRECTION") {
    const changes = asRecord(row.metadata?.changes);
    if (changes?.full_name) return "Исправление ФИО";
    if (changes?.position_id) return "Исправление должности";
    if (changes?.org_unit_id) return "Исправление отделения";
    if (changes?.employment_rate) return "Исправление ставки";
  }
  if (row.is_temporary) {
    const type = row.order_item_type_code || String(row.event_type).split(":").at(-1) || "";
    const labels: Record<string, string> = {
      TRANSFER: "Перевод", SUPPLEMENTARY_PAY: "Доплата",
      CONCURRENT_DUTY_START: "Доплата за замещение",
      "LEAVE.UNPAID.GRANT": "Отпуск без сохранения зарплаты",
      "LEAVE.ANNUAL.GRANT": "Трудовой отпуск",
    };
    const label = labels[type] || row.event_label || type;
    return row.order_status === "DRAFT" ? `Черновой пункт: ${label}` : label;
  }
  const fromApi = String(row.event_label ?? "").trim();
  if (fromApi) return fromApi;
  const typeKey = String(row.event_type || "").toUpperCase();
  return EVENT_LABEL[typeKey] || typeKey || "—";
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function fmtDate(v: string | null | undefined): string {
  if (!v) return "—";
  const dt = new Date(v);
  if (Number.isNaN(dt.getTime())) return v;
  return dt.toLocaleDateString("ru-RU");
}

function eventDateText(row: PersonnelEventRow): string {
  if (row.period_start && row.period_end) return `${fmtDate(row.period_start)}–${fmtDate(row.period_end)}`;
  return fmtDate(row.effective_date);
}

function linkedOrderId(row: PersonnelEventRow): number | null {
  const value = Number(row.order_id);
  return Number.isSafeInteger(value) && value > 0 ? value : null;
}

function formatOrderNumberForPreparation(orderNumber: string): string {
  return /^(?:Приказ|Бұйрық|№)/iu.test(orderNumber)
    ? orderNumber
    : `№ ${orderNumber}`;
}

function importOrderPreparationLink(row: PersonnelEventRow): React.ReactNode {
  const preparation = row.import_order_preparation;
  const state = preparation?.state;
  const candidateOrderId = Number(preparation?.candidate_order_id);
  const candidateOrderNumber = String(preparation?.candidate_order_number ?? "").trim() || "—";
  const hasCandidate = Number.isSafeInteger(candidateOrderId) && candidateOrderId > 0;

  if (hasCandidate && (state === "DRAFT" || state === "PENDING_APPLY" || state === "APPLIED")) {
    const suffix = state === "DRAFT"
      ? "требуется регистрация"
      : state === "PENDING_APPLY"
        ? "требуется применить"
        : "приказ оформлен";
    return (
      <a
        href={`${buildPersonnelOrdersHref({ order_id: candidateOrderId })}&tab=data`}
        className="font-medium text-blue-700 underline hover:text-blue-900 dark:text-blue-300 dark:hover:text-blue-100"
      >
        {formatOrderNumberForPreparation(candidateOrderNumber)} — {suffix}
      </a>
    );
  }

  const label = state === "AMBIGUOUS" ? "Приказы сотрудника" : "Приказ не подготовлен";
  return (
    <a
      href={buildPersonnelOrdersHref({ employee_id: row.employee_id })}
      className="font-medium text-blue-700 underline hover:text-blue-900 dark:text-blue-300 dark:hover:text-blue-100"
    >
      {label}
    </a>
  );
}

function renderOrderLink(row: PersonnelEventRow): React.ReactNode {
  const orderId = linkedOrderId(row);
  const orderNumber = String(row.order_number ?? "").trim();
  if (!orderId || !orderNumber) {
    if (String(row.event_type || "").toUpperCase() === "EMPLOYEE_ENROLLED_FROM_IMPORT") {
      return importOrderPreparationLink(row);
    }
    return "Приказ не связан";
  }
  return (
    <div className="space-y-1">
      <a
        href={`${buildPersonnelOrdersHref({ order_id: orderId })}&tab=data`}
        className="font-medium text-blue-700 hover:underline dark:text-blue-300"
      >
        {orderNumber}
      </a>
      {personnelOrderStateText(row.order_status, row.application_status).map(line => (
        <span key={line} className="block text-xs text-zinc-600 dark:text-zinc-400">{line}</span>
      ))}
    </div>
  );
}

function fmtRate(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  return String(parseFloat(Number(v).toFixed(2))).replace(".", ",");
}

function leaveMetadataDays(row: PersonnelEventRow): number | null {
  const value = Number(row.metadata?.leave_days);
  return Number.isFinite(value) && value > 0 ? value : null;
}

function departmentText(row: PersonnelEventRow): string {
  const from = String(row.from_org_unit_name || "").trim();
  const to = String(row.to_org_unit_name || "").trim();
  return from && to && from !== to ? `${from} → ${to}` : to || from || "—";
}

function positionText(row: PersonnelEventRow): string {
  const from = String(row.from_position_name || "").trim();
  const to = String(row.to_position_name || "").trim();
  return from && to && from !== to ? `${from} → ${to}` : to || from || "—";
}

function supplementPercent(row: PersonnelEventRow): string | null {
  const payload = asRecord(row.order_item_payload);
  const replacement = asRecord(payload?.replacement);
  const allowance = asRecord(payload?.allowance);
  const metadataAllowance = asRecord(row.metadata?.allowance);
  const value = replacement?.allowance_percent ?? allowance?.percent ?? payload?.supplement_percent ?? metadataAllowance?.percent;
  if (value == null || !Number.isFinite(Number(value))) return null;
  return fmtRate(Number(value));
}

function correctionDetails(row: PersonnelEventRow): string[] {
  const changes = asRecord(row.metadata?.changes);
  if (!changes) return [];
  const labels: Record<string, string> = {
    full_name: "ФИО", org_unit_id: "Отделение", position_id: "Должность",
    employment_rate: "Ставка", date_from: "Дата начала", date_to: "Дата окончания", status: "Статус",
  };
  function value(key: string, raw: unknown, side: "from" | "to"): string {
    if (raw == null) return "—";
    if (key === "org_unit_id" && Number(raw) === (side === "from" ? row.from_org_unit_id : row.to_org_unit_id)) {
      return (side === "from" ? row.from_org_unit_name : row.to_org_unit_name) || String(raw);
    }
    if (key === "position_id" && Number(raw) === (side === "from" ? row.from_position_id : row.to_position_id)) {
      return (side === "from" ? row.from_position_name : row.to_position_name) || String(raw);
    }
    if (key === "employment_rate") return fmtRate(Number(raw));
    if ((key === "date_from" || key === "date_to") && typeof raw === "string") return fmtDate(raw);
    return String(raw);
  }
  return Object.entries(labels).flatMap(([key, label]) => {
    const change = asRecord(changes[key]);
    if (!change || !("from" in change) || !("to" in change) || change.from === change.to) return [];
    return [`${label}: ${value(key, change.from, "from")} → ${value(key, change.to, "to")}`];
  });
}

function formatEventDetails(row: PersonnelEventRow): string[] {
  if (String(row.event_type).toUpperCase() === "CORRECTION") return correctionDetails(row);
  const lines: string[] = [];
  if (row.event_type === "TERMINATION" || row.order_item_type_code === "TERMINATION") {
    lines.push(terminationPlanningText(row.last_working_day ?? row.effective_date));
  }
  if (row.event_type === "ANNUAL_LEAVE") {
    const days = leaveMetadataDays(row);
    if (days !== null) lines.push(`Календарных дней: ${days}`);
  }
  if (row.event_type === "HIRE" && row.to_rate != null) {
    lines.push(`Ставка: ${fmtRate(row.to_rate)}`);
  } else if (row.from_rate != null && row.to_rate != null && row.from_rate !== row.to_rate) {
    lines.push(`Ставка: ${fmtRate(row.from_rate)} → ${fmtRate(row.to_rate)}`);
  }
  const percent = supplementPercent(row);
  if (percent !== null) {
    const replacement = asRecord(asRecord(row.order_item_payload)?.replacement);
    const isReplacement = row.order_item_type_code === "CONCURRENT_DUTY_START" || replacement != null;
    lines.push(`Доплата: ${percent}%${isReplacement ? " за замещение" : ""}`);
    if (typeof replacement?.employee_name_ru === "string" && replacement.employee_name_ru.trim()) {
      lines.push(`Замещает: ${replacement.employee_name_ru}`);
    }
  }
  return lines;
}

function renderEventDetails(row: PersonnelEventRow): React.ReactNode {
  const lines = formatEventDetails(row);
  return <div className="min-w-[14rem] max-w-[22rem] space-y-0.5 text-xs leading-snug text-zinc-600 dark:text-zinc-400">
    {lines.length ? lines.map(line => <div key={line}>{line}</div>) : "—"}
  </div>;
}

export default function PersonnelJournalPageClient() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const [items, setItems] = React.useState<PersonnelEventRow[]>([]);
  const [registryItems, setRegistryItems] = React.useState<HREventRegistryItem[]>([]);
  const [registryError, setRegistryError] = React.useState<string | null>(null);
  const [total, setTotal] = React.useState(0);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);

  function openEmployee(id: number) {
    router.push(buildEmployeeCardHref(id, { section: "history" }));
  }

  const eventCategory = searchParams.get("event_category") || "";
  const eventType = searchParams.get("event_type") || "";
  const leaveKind = searchParams.get("leave_kind") || "";
  const leaveOperation = searchParams.get("leave_operation") || "";
  const isLeaveCategory = eventCategory === "LEAVE";
  const dateFrom = searchParams.get("date_from") || "";
  const dateTo = searchParams.get("date_to") || "";
  const employeeSearch = searchParams.get("q") || "";
  const orgFilters = React.useMemo(
    () => readTaskOrgFiltersFromSearchParams(searchParams),
    [searchParams],
  );

  React.useEffect(() => {
    let active = true;
    void listHREventRegistry()
      .then((body) => {
        if (!active) return;
        setRegistryItems(Array.isArray(body.items) ? body.items : []);
        setRegistryError(null);
      })
      .catch(() => {
        if (!active) return;
        setRegistryItems([]);
        setRegistryError("Не удалось загрузить классификатор кадровых событий");
      });
    return () => {
      active = false;
    };
  }, []);

  const load = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const body = await listPersonnelEvents({
        event_category: eventCategory || undefined,
        event_type: isLeaveCategory ? undefined : eventType || undefined,
        leave_kind: isLeaveCategory ? leaveKind || undefined : undefined,
        leave_operation: isLeaveCategory ? leaveOperation || undefined : undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        org_group_id: orgFilters.org_group_id,
        org_unit_id: orgFilters.org_unit_id,
        position_id: orgFilters.position_id,
        limit: 200,
        offset: 0,
      });
      setItems(Array.isArray(body.items) ? body.items : []);
      setTotal(Number(body.total) || 0);
    } catch (e) {
      setItems([]);
      setTotal(0);
      setError(mapPersonnelJournalApiError(e, "Не удалось загрузить кадровый журнал"));
    } finally {
      setLoading(false);
    }
  }, [eventCategory, eventType, leaveKind, leaveOperation, isLeaveCategory, dateFrom, dateTo, orgFilters.org_group_id, orgFilters.org_unit_id, orgFilters.position_id]);

  React.useEffect(() => {
    void load();
  }, [load]);

  const filteredItems = React.useMemo(() => {
    const q = employeeSearch.trim().toLowerCase();
    if (!q) return items;
    return items.filter((row) => {
      const name = String(row.employee_name || "").toLowerCase();
      return name.includes(q) || String(row.employee_id).includes(q);
    });
  }, [employeeSearch, items]);

  async function loadExcel(): Promise<ExcelTable> {
    const rows = await allExportPages((page) => listPersonnelEvents({
      event_category: eventCategory || undefined,
      event_type: isLeaveCategory ? undefined : eventType || undefined,
      leave_kind: isLeaveCategory ? leaveKind || undefined : undefined,
      leave_operation: isLeaveCategory ? leaveOperation || undefined : undefined,
      date_from: dateFrom || undefined, date_to: dateTo || undefined,
      org_group_id: orgFilters.org_group_id, org_unit_id: orgFilters.org_unit_id, position_id: orgFilters.position_id, ...page,
    }));
    const q = employeeSearch.trim().toLowerCase();
    const filtered = rows.filter((row) => !q || String(row.employee_name || "").toLowerCase().includes(q) || String(row.employee_id).includes(q));
    return {
      headers: ["Дата или период", "Сотрудник", "Должность", "Отделение", "Событие", "Детали", "Приказ"],
      rows: filtered.map((row) => [eventDateText(row), row.employee_name || `#${row.employee_id}`, positionText(row), departmentText(row), eventRowLabel(row), formatEventDetails(row).join("\n"), [row.order_number || row.import_order_preparation?.candidate_order_number || "Приказ не связан", ...personnelOrderStateText(row.order_status, row.application_status)].join("\n")]),
    };
  }

  const categories = React.useMemo(() => {
    const byCode = new Map<string, { code: string; label: string }>();
    registryItems.forEach((item) => {
      if (!byCode.has(item.category)) {
        byCode.set(item.category, { code: item.category, label: item.category_label_ru });
      }
    });
    return [...byCode.values()];
  }, [registryItems]);
  const categoryItems = React.useMemo(
    () => registryItems.filter((item) => !eventCategory || item.category === eventCategory),
    [eventCategory, registryItems],
  );
  const leaveItems = React.useMemo(
    () => registryItems.filter((item) => item.category === "LEAVE"),
    [registryItems],
  );
  const leaveKinds = React.useMemo(
    () => [...new Map(leaveItems.filter((item) => item.leave_kind).map((item) => [item.leave_kind!, item])).values()],
    [leaveItems],
  );
  const leaveOperations = React.useMemo(
    () => [...new Map(leaveItems.filter((item) => (
      item.operation && (!leaveKind || item.leave_kind === leaveKind)
    )).map((item) => [item.operation!, item])).values()],
    [leaveItems, leaveKind],
  );

  function updateFilters(next: {
    event_category?: string;
    event_type?: string;
    leave_kind?: string;
    leave_operation?: string;
    date_from?: string;
    date_to?: string;
    q?: string;
  }) {
    const params = new URLSearchParams(searchParams.toString());
    if (next.event_category !== undefined) {
      if (next.event_category) params.set("event_category", next.event_category);
      else params.delete("event_category");
    }
    if (next.event_type !== undefined) {
      if (next.event_type) params.set("event_type", next.event_type);
      else params.delete("event_type");
    }
    if (next.leave_kind !== undefined) {
      if (next.leave_kind) params.set("leave_kind", next.leave_kind);
      else params.delete("leave_kind");
    }
    if (next.leave_operation !== undefined) {
      if (next.leave_operation) params.set("leave_operation", next.leave_operation);
      else params.delete("leave_operation");
    }
    if (next.date_from !== undefined) {
      if (next.date_from) params.set("date_from", next.date_from);
      else params.delete("date_from");
    }
    if (next.date_to !== undefined) {
      if (next.date_to) params.set("date_to", next.date_to);
      else params.delete("date_to");
    }
    if (next.q !== undefined) {
      if (next.q.trim()) params.set("q", next.q.trim());
      else params.delete("q");
    }
    const qs = params.toString();
    router.replace(qs ? `?${qs}` : "/directory/personnel/journal");
  }

  return (
    <div className="space-y-4 px-4 py-3">
      <div>
        <h1 className="text-xl font-semibold text-zinc-900 dark:text-zinc-50">Кадровый журнал</h1>
        <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
          История кадровых событий организации
        </p>
      </div>

      <TaskOrgFiltersBar basePath="/directory/personnel/journal" className="rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-800 dark:bg-zinc-900/40" />

      <form
        className="flex flex-wrap items-end gap-3 rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-800 dark:bg-zinc-900/40"
        onSubmit={(event) => {
          event.preventDefault();
          void load();
        }}
      >
        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
            Категория события
          </label>
          <select
            aria-label="Категория события"
            value={eventCategory}
            onChange={(e) => updateFilters({
              event_category: e.target.value,
              event_type: "",
              leave_kind: "",
              leave_operation: "",
            })}
            className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          >
            <option value="">Все категории</option>
            {categories.map((category) => (
              <option key={category.code} value={category.code}>{category.label}</option>
            ))}
          </select>
        </div>
        {!isLeaveCategory ? (
          <div>
            <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
              Событие
            </label>
            <select
              aria-label="Событие"
              value={eventType}
              onChange={(e) => updateFilters({ event_type: e.target.value })}
              className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            >
              <option value="">Все события</option>
              {categoryItems.map((item) => (
                <option key={item.code} value={item.code}>
                  {item.label_ru}
                </option>
              ))}
            </select>
          </div>
        ) : null}
        {isLeaveCategory ? (
          <>
            <div>
              <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">Вид отпуска</label>
              <select
                aria-label="Вид отпуска"
                value={leaveKind}
                onChange={(e) => updateFilters({ leave_kind: e.target.value, leave_operation: "", event_type: "" })}
                className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              >
                <option value="">Все виды</option>
                {leaveKinds.map((item) => <option key={item.leave_kind} value={item.leave_kind!}>{item.leave_kind_label_ru}</option>)}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">Операция</label>
              <select
                aria-label="Операция отпуска"
                value={leaveOperation}
                onChange={(e) => updateFilters({ leave_operation: e.target.value, event_type: "" })}
                className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              >
                <option value="">Все операции</option>
                {leaveOperations.map((item) => <option key={item.operation} value={item.operation!}>{item.operation_label_ru}</option>)}
              </select>
            </div>
          </>
        ) : null}
        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
            Дата с
          </label>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => updateFilters({ date_from: e.target.value })}
            className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
            Дата по
          </label>
          <input
            type="date"
            value={dateTo}
            onChange={(e) => updateFilters({ date_to: e.target.value })}
            className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
            Поиск сотрудника
          </label>
          <input
            type="search"
            value={employeeSearch}
            onChange={(e) => updateFilters({ q: e.target.value })}
            placeholder="ФИО или таб. №"
            className="min-w-[12rem] rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>
        <div className="text-sm text-zinc-500 dark:text-zinc-400">
          {loading
            ? "Загрузка…"
            : employeeSearch.trim()
              ? `${filteredItems.length} из ${total} событий`
              : `${total} событий`}
        </div>
      </form>
      <ExportExcelButton load={loadExcel} filename="Кадровый_журнал.xlsx" disabled={loading || !!error} />

      {registryError ? (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900/55 dark:bg-amber-950/35 dark:text-amber-100">
          {registryError}
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900/55 dark:bg-red-950/35 dark:text-red-200">
          {error}
        </div>
      ) : null}

      <div className="overflow-hidden rounded-xl border border-zinc-200 dark:border-zinc-800">
        <div className="overflow-x-auto">
          <table className="min-w-full border-collapse text-sm">
            <thead>
              <tr className="bg-zinc-100 text-left dark:bg-zinc-900">
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Дата или период
                </th>
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Сотрудник
                </th>
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Должность
                </th>
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Отделение
                </th>
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Событие
                </th>
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Детали
                </th>
                <th className="px-3 py-2 text-[11px] font-medium uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
                  Приказ
                </th>
              </tr>
            </thead>
            <tbody>
              {!loading && filteredItems.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-3 py-8 text-center text-zinc-500">
                    {items.length === 0
                      ? "Кадровые события не найдены"
                      : "События не найдены по выбранным фильтрам"}
                  </td>
                </tr>
              ) : null}
              {filteredItems.map((row) => {
                const typeKey = String(row.event_type || "").toUpperCase();
                return (
                  <tr
                    key={row.event_id}
                    data-testid={`personnel-journal-row-${row.event_id}`}
                    className="border-t border-zinc-200 dark:border-zinc-800"
                  >
                    <td className="px-3 py-2 whitespace-nowrap">{eventDateText(row)}</td>
                    <td className="px-3 py-2 font-medium text-zinc-900 dark:text-zinc-50">
                      <a
                        data-testid={`personnel-journal-employee-${row.employee_id}`}
                        href={buildEmployeeCardHref(row.employee_id, { section: "history" })}
                        onClick={(event) => {
                          event.preventDefault();
                          event.stopPropagation();
                          openEmployee(row.employee_id);
                        }}
                        className="text-blue-700 hover:underline dark:text-blue-300"
                      >
                        {row.employee_name || `#${row.employee_id}`}
                      </a>
                    </td>
                    <td className="px-3 py-2">{positionText(row)}</td>
                    <td className="px-3 py-2">{departmentText(row)}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`inline-flex rounded-md px-2 py-0.5 text-xs font-medium ${
                          EVENT_BADGE[typeKey] ||
                          "bg-zinc-100 text-zinc-800 dark:bg-zinc-900 dark:text-zinc-200"
                        }`}
                      >
                        {eventRowLabel(row)}
                      </span>
                    </td>
                    <td className="px-3 py-2 align-top">{renderEventDetails(row)}</td>
                    <td className="px-3 py-2">{renderOrderLink(row)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

    </div>
  );
}
