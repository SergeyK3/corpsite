"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { createPersonnelOrderFromApplication } from "../_lib/myApplicationsApi.client";

type Props = {
  applicationId: number;
  canPrepare: boolean;
  orderId?: number | null;
  typeCode?: string;
  onLinked?: (orderId: number) => void;
};

export default function PersonnelOrderFromApplicationAction({ applicationId, canPrepare, orderId, typeCode, onLinked }: Props) {
  const router = useRouter();
  const [linkedOrderId, setLinkedOrderId] = useState<number | null>(orderId ?? null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [amount, setAmount] = useState("");
  useEffect(() => {
    setLinkedOrderId(orderId ?? null);
    setError("");
    setAmount("");
  }, [applicationId, orderId]);
  if (!canPrepare) return null;

  const openOrder = (id: number) => {
    const returnTo = typeof window === "undefined" ? "/profile/orders" : `${window.location.pathname}${window.location.search}`;
    router.push(`/directory/personnel/orders?order_id=${id}&return_to=${encodeURIComponent(returnTo)}`);
  };
  const createOrOpen = async () => {
    if (linkedOrderId) { openOrder(linkedOrderId); return; }
    const normalizedAmount = amount.trim().replace(/\s/g, "").replace(",", ".");
    if (typeCode === "MATERIAL_ASSISTANCE.REQUEST" && (!normalizedAmount || !/^\d+(?:\.\d{1,2})?$/.test(normalizedAmount) || Number(normalizedAmount) <= 0)) {
      setError("Укажите положительную сумму в тенге."); return;
    }
    setBusy(true); setError("");
    try {
      const result = await createPersonnelOrderFromApplication(applicationId,
        typeCode === "MATERIAL_ASSISTANCE.REQUEST" ? normalizedAmount : undefined);
      setLinkedOrderId(result.order_id);
      onLinked?.(result.order_id);
      openOrder(result.order_id);
    } catch (cause) {
      const failure = cause as { details?: { detail?: { message?: string } }; message?: string };
      setError(failure?.details?.detail?.message || failure?.message || "Не удалось создать проект приказа.");
    } finally { setBusy(false); }
  };
  return <div className="space-y-2" data-testid="leave-application-order-action">
    {typeCode === "MATERIAL_ASSISTANCE.REQUEST" && !linkedOrderId ? <label className="block text-sm font-medium">Сумма, тенге
      <input type="text" inputMode="decimal" value={amount} onChange={event => {setAmount(event.target.value); setError("");}}
        className="mt-1 block w-48 rounded border p-2" data-testid="material-assistance-order-amount" />
    </label> : null}
    <button type="button" disabled={busy} onClick={() => void createOrOpen()}
      className="rounded bg-blue-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
      {busy ? "Создание…" : linkedOrderId ? "Открыть проект приказа" : "Создать проект приказа"}
    </button>
    {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
  </div>;
}
