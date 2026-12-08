"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  buildPersonnelOrdersHref,
  formatPersonnelOrderDate,
  listPersonnelOrders,
  mapPersonnelOrdersApiError,
  personnelOrderStatusLabel,
  type PersonnelOrderListItem,
} from "../_lib/personnelOrdersApi.client";
import { PERSONNEL_ORDER_TYPE_LABELS } from "../_lib/personnelOrderLabels";

type Props = {
  employeeId: string;
};

function orderTypeLabel(code: string | null | undefined): string {
  const key = String(code || "").trim().toUpperCase();
  return PERSONNEL_ORDER_TYPE_LABELS[key as keyof typeof PERSONNEL_ORDER_TYPE_LABELS] || "Тип приказа не определён";
}

export default function EmployeeCardOrdersSection({ employeeId }: Props) {
  const [items, setItems] = useState<PersonnelOrderListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const employeeNumericId = Number(employeeId);
  const ordersHref = buildPersonnelOrdersHref(
    Number.isFinite(employeeNumericId) && employeeNumericId > 0
      ? { employee_id: employeeNumericId, record_quality: "ALL" }
      : {},
  );
  const createOrderHref = `${ordersHref}${ordersHref.includes("?") ? "&" : "?"}create=1`;

  useEffect(() => {
    if (!Number.isFinite(employeeNumericId) || employeeNumericId <= 0) {
      setItems([]);
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    void listPersonnelOrders({ employee_id: employeeNumericId, record_quality: "ALL", limit: 10, offset: 0 })
      .then((body) => {
        if (cancelled) return;
        setItems(Array.isArray(body.items) ? body.items : []);
      })
      .catch((e) => {
        if (cancelled) return;
        setItems([]);
        setError(mapPersonnelOrdersApiError(e, "Не удалось загрузить приказы сотрудника"));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [employeeId, employeeNumericId]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link
          href={ordersHref}
          className="rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white transition hover:bg-blue-500"
        >
          Журнал приказов сотрудника
        </Link>
        <Link
          href={createOrderHref}
          className="rounded-lg border border-zinc-300 px-3 py-1.5 text-sm text-zinc-800 transition hover:bg-zinc-50 dark:border-zinc-700 dark:text-zinc-200 dark:hover:bg-zinc-900"
        >
          Создать приказ
        </Link>
      </div>

      {error ? (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900/55 dark:bg-red-950/35 dark:text-red-200">
          {error}
        </div>
      ) : null}

      {loading ? (
        <div className="text-sm text-zinc-500">Загрузка приказов…</div>
      ) : (
        <div className="overflow-x-auto"><table className="w-full min-w-[700px] text-left text-sm"><thead className="bg-zinc-50 dark:bg-zinc-900"><tr>
          <th className="px-3 py-2">Номер</th><th className="px-3 py-2">Дата</th><th className="px-3 py-2">Вид приказа</th>
          <th className="px-3 py-2">Статус</th><th className="px-3 py-2">Действия</th></tr></thead><tbody>
          {items.map((row) => {
            const href = buildPersonnelOrdersHref({
              order_id: row.order_id,
              employee_id: employeeNumericId,
              record_quality: "ALL",
            });
            return (
              <tr key={row.order_id} className="border-t dark:border-zinc-800">
                <td className="break-words px-3 py-2">{row.order_number ? `№ ${row.order_number}` : `Приказ #${row.order_id}`}</td>
                <td className="px-3 py-2">{row.order_date ? formatPersonnelOrderDate(row.order_date) : "—"}</td>
                <td className="break-words px-3 py-2">{orderTypeLabel(row.order_type_code)}</td>
                <td className="px-3 py-2">{personnelOrderStatusLabel(row.status)}</td>
                <td className="px-3 py-2"><Link href={href} className="whitespace-nowrap text-blue-700 underline">Открыть приказ</Link></td>
              </tr>
            );
          })}
          {items.length === 0 && <tr><td colSpan={5} className="px-3 py-3 text-zinc-500">Приказов по этому сотруднику пока нет.</td></tr>}
        </tbody></table></div>
      )}

      <p className="text-xs text-zinc-500">
        Кадровые действия (перевод, увольнение, совмещение) выполняются через приказ и не изменяют данные
        сотрудника напрямую из этого досье.
      </p>
    </div>
  );
}
