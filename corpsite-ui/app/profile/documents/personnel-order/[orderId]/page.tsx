"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetchJson } from "@/lib/api";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";

type Order = { order_id: number; order_number: string; order_date: string | null; status: string;
  basis_summary: string | null; application_id: number; leave_start_date: string;
  leave_end_date: string; employee_name: string; application_type: string };

export default function CabinetPersonnelOrderPage() {
  const params = useParams<{ orderId: string }>();
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    void apiFetchJson<Order>(`/directory/cabinet-personnel-orders/${params.orderId}`)
      .then(setOrder).catch(reason => setError(reason?.details?.detail || reason?.message || String(reason)));
  }, [params.orderId]);
  return <PositionCabinetSectionShell title="Кадровый приказ">
    <div className="space-y-3 text-sm"><Link href="/profile/documents/personnel-applications" className="text-blue-700 underline">← К кадровым заявкам</Link>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {order && <>
        <h2 className="text-lg font-semibold">Приказ № {order.order_number}</h2>
        <p>Дата: {order.order_date || "—"}. Статус: {order.status === "VOIDED" ? "Аннулирован" : "Зарегистрирован"}.</p>
        <p>Сотрудник: {order.employee_name}. {order.application_type}.</p>
        <p>Период: {order.leave_start_date} — {order.leave_end_date}.</p>
        {order.basis_summary && <p>Основание: {order.basis_summary}</p>}
      </>}
    </div>
  </PositionCabinetSectionShell>;
}
