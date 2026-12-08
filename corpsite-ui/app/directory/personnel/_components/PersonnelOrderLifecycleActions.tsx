"use client";

import * as React from "react";

import { apiAuthMe } from "@/lib/api";
import type { MeInfo } from "@/lib/types";

import {
  applyPersonnelOrder,
  canApplyPersonnelOrderAction,
  canArchivePersonnelOrder,
  canRegisterPersonnelOrder,
  canRestorePersonnelOrder,
  canVoidPersonnelOrder,
  isEditablePersonnelOrderStatus,
  getPersonnelOrderRegistrationNumberSuggestion,
  mapPersonnelOrdersApiError,
  markPersonnelOrderReadyForSignature,
  registerPersonnelOrder,
  restorePersonnelOrder,
  type PersonnelOrderDetailResponse,
  type PersonnelOrderHeader,
  type PersonnelOrderRegistrationNumberSuggestion,
} from "../_lib/personnelOrdersApi.client";
import PersonnelOrderArchiveDialog from "./PersonnelOrderArchiveDialog";
import PersonnelOrderVoidDialog from "./PersonnelOrderVoidDialog";

type Props = {
  order: PersonnelOrderHeader;
  unmatchedPosition?: boolean;
  itemCount: number;
  linkedEventCount: number;
  onChanged: (detail: PersonnelOrderDetailResponse) => void;
  onToast?: (message: string, kind?: "success" | "error") => void;
};

export default function PersonnelOrderLifecycleActions({
  order,
  unmatchedPosition = false,
  itemCount,
  linkedEventCount,
  onChanged,
  onToast,
}: Props) {
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [voidOpen, setVoidOpen] = React.useState(false);
  const [archiveOpen, setArchiveOpen] = React.useState(false);
  const [confirmRestore, setConfirmRestore] = React.useState(false);
  const [me, setMe] = React.useState<MeInfo | null>(null);
  const [confirmApply, setConfirmApply] = React.useState(false);
  const [confirmRegister, setConfirmRegister] = React.useState(false);
  const [registrationNumber, setRegistrationNumber] = React.useState("");
  const [registrationDate, setRegistrationDate] = React.useState("");
  const [registrationSuggestion, setRegistrationSuggestion] = React.useState<PersonnelOrderRegistrationNumberSuggestion | null>(null);
  const [registrationSuggestionError, setRegistrationSuggestionError] = React.useState<string | null>(null);
  const [registrationSuggestionLoading, setRegistrationSuggestionLoading] = React.useState(false);
  const registrationNumberManualRef = React.useRef(false);
  const applyInFlightRef = React.useRef(false);

  const hasRegistrationFields = Boolean(String(order.order_number || "").trim() && order.order_date);
  const allowed = (permission: string) => !me?.is_documentation_viewer &&
    (!me?.is_sysadmin_assistant || me.assistant_permissions?.[permission] === true);
  const canReady = !unmatchedPosition && allowed("ASSISTANT_PERSONNEL_ORDERS_EDIT") && String(order.status).toUpperCase() === "DRAFT";
  const canRegister = !unmatchedPosition && allowed("ASSISTANT_PERSONNEL_ORDERS_REGISTER") && canRegisterPersonnelOrder(order.status);
  const canApply = !unmatchedPosition && allowed("ASSISTANT_PERSONNEL_ORDERS_APPLY") && canApplyPersonnelOrderAction(order.status, linkedEventCount);
  const canVoid = allowed("ASSISTANT_PERSONNEL_ORDERS_VOID") && canVoidPersonnelOrder(order.status) && !order.is_archived;
  const canArchive =
    me?.has_personnel_orders_archive === true &&
    canArchivePersonnelOrder(order.status, order.is_archived);
  const canRestore =
    me?.has_personnel_orders_restore === true && canRestorePersonnelOrder(order.is_archived);
  const editable = isEditablePersonnelOrderStatus(order.status);
  const technicalProjectNumber = /^ПРОЕКТ-ЗАЯВЛЕНИЕ-/i.test(String(order.order_number || "").trim());

  function openRegistration() {
    registrationNumberManualRef.current = !technicalProjectNumber && Boolean(String(order.order_number || "").trim());
    setRegistrationNumber(technicalProjectNumber ? "" : String(order.order_number || ""));
    setRegistrationDate(technicalProjectNumber ? "" : String(order.order_date || ""));
    setRegistrationSuggestion(null);
    setRegistrationSuggestionError(null);
    setError(null);
    setConfirmRegister(true);
  }

  React.useEffect(() => {
    if (!confirmRegister || !registrationDate) {
      setRegistrationSuggestion(null);
      setRegistrationSuggestionError(null);
      setRegistrationSuggestionLoading(false);
      return;
    }
    let cancelled = false;
    setRegistrationSuggestionLoading(true);
    void getPersonnelOrderRegistrationNumberSuggestion(order.order_id, registrationDate)
      .then((suggestion) => {
        if (cancelled) return;
        setRegistrationSuggestion(suggestion);
        setRegistrationSuggestionError(suggestion.available ? null : suggestion.message);
        if (suggestion.available && suggestion.suggested_number && !registrationNumberManualRef.current) {
          setRegistrationNumber(suggestion.suggested_number);
        }
      })
      .catch(() => {
        if (cancelled) return;
        setRegistrationSuggestion(null);
        setRegistrationSuggestionError("Не удалось получить подсказку. Проверьте номер по книге приказов.");
      })
      .finally(() => { if (!cancelled) setRegistrationSuggestionLoading(false); });
    return () => { cancelled = true; };
  }, [confirmRegister, order.order_id, registrationDate]);

  React.useEffect(() => {
    let cancelled = false;
    void apiAuthMe()
      .then((body) => {
        if (!cancelled) setMe(body);
      })
      .catch(() => {
        if (!cancelled) setMe(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    if (!canApply) setConfirmApply(false);
  }, [canApply]);

  React.useEffect(() => {
    if (!canRestore) setConfirmRestore(false);
  }, [canRestore]);

  async function runAction(key: string, action: () => Promise<PersonnelOrderDetailResponse>, successMessage: string) {
    if (key === "apply") {
      if (!canApplyPersonnelOrderAction(order.status, linkedEventCount) || applyInFlightRef.current) {
        return;
      }
      applyInFlightRef.current = true;
    }
    setBusy(key);
    setError(null);
    let succeeded = false;
    try {
      const detail = await action();
      succeeded = true;
      onChanged(detail);
      onToast?.(successMessage, "success");
    } catch (err) {
      const message = mapPersonnelOrdersApiError(err, "Операция не выполнена.");
      setError(message);
      onToast?.(message, "error");
      if (key === "register" && registrationDate) {
        void getPersonnelOrderRegistrationNumberSuggestion(order.order_id, registrationDate)
          .then((suggestion) => {
            setRegistrationSuggestion(suggestion);
            setRegistrationSuggestionError(suggestion.available ? null : suggestion.message);
          })
          .catch(() => setRegistrationSuggestionError("Не удалось обновить подсказку номера."));
      }
    } finally {
      if (key === "apply") {
        applyInFlightRef.current = false;
      }
      setBusy(null);
      setConfirmApply(false);
      if (succeeded) setConfirmRegister(false);
    }
  }

  return (
    <div className="space-y-3" data-testid="personnel-order-lifecycle-actions">
      {unmatchedPosition && <p role="status" className="rounded border-2 border-amber-500 bg-amber-50 p-3 text-sm text-amber-950">Должность требует сопоставления со справочником. Отправьте на уточнение в разделе заявления выше; после решения снова проверьте и согласуйте проект приказа.</p>}
      <div className="flex flex-wrap gap-2">
        {canReady ? (
          <button
            type="button"
            disabled={busy != null || itemCount < 1 || !hasRegistrationFields}
            title={
              !hasRegistrationFields
                ? "Сначала заполните № и дату приказа"
                : itemCount < 1
                  ? "Добавьте хотя бы один пункт"
                  : undefined
            }
            onClick={() =>
              void runAction(
                "ready",
                () => markPersonnelOrderReadyForSignature(order.order_id),
                "Приказ переведён в статус «На подписи».",
              )
            }
            className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-900 disabled:opacity-50 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100"
          >
            {busy === "ready" ? "…" : "К подписи"}
          </button>
        ) : null}

        {canRegister ? (
          <button
            type="button"
            disabled={busy != null || itemCount < 1}
            title={
              itemCount < 1
                  ? "Добавьте хотя бы один пункт"
                  : undefined
            }
            onClick={openRegistration}
            className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-900 disabled:opacity-50 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-100"
          >
            Зарегистрировать приказ
          </button>
        ) : null}

        {canApply ? (
          <button
            type="button"
            data-testid="personnel-order-apply-button"
            disabled={busy != null}
            onClick={() => setConfirmApply(true)}
            className="rounded-lg bg-zinc-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-50 dark:bg-zinc-100 dark:text-zinc-900"
          >
            Применить
          </button>
        ) : null}

        {canVoid ? (
          <button
            type="button"
            disabled={busy != null}
            onClick={() => setVoidOpen(true)}
            className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm font-medium text-red-800 disabled:opacity-50 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200"
          >
            Аннулировать
          </button>
        ) : null}

        {canArchive ? (
          <button
            type="button"
            data-testid="personnel-order-archive-button"
            disabled={busy != null}
            onClick={() => setArchiveOpen(true)}
            className="rounded-lg border border-zinc-300 bg-zinc-50 px-3 py-2 text-sm font-medium text-zinc-800 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900/40 dark:text-zinc-200"
          >
            Архивировать
          </button>
        ) : null}

        {canRestore ? (
          <button
            type="button"
            data-testid="personnel-order-restore-button"
            disabled={busy != null}
            onClick={() => setConfirmRestore(true)}
            className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm font-medium text-emerald-900 disabled:opacity-50 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-100"
          >
            Восстановить
          </button>
        ) : null}
      </div>

      {editable && !hasRegistrationFields ? (
        <p className="text-xs text-amber-800 dark:text-amber-200">
          Для регистрации заполните номер и дату приказа из бумажного журнала.
        </p>
      ) : null}

      {error ? (
        <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900/55 dark:bg-red-950/35 dark:text-red-200">
          {error}
        </div>
      ) : null}

      {confirmRegister ? (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm dark:border-emerald-900/50 dark:bg-emerald-950/30">
          <p className="text-emerald-950 dark:text-emerald-100">
            Укажите реквизиты из книги кадровых приказов для регистрации.
          </p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="block text-sm text-emerald-950 dark:text-emerald-100">
              Номер из книги кадровых приказов
              <input
                aria-label="Номер из книги кадровых приказов"
                value={registrationNumber}
                onChange={(event) => { registrationNumberManualRef.current = true; setRegistrationNumber(event.target.value); }}
                disabled={busy != null}
                className="mt-1 w-full rounded border border-emerald-300 bg-white px-3 py-2 text-zinc-900"
              />
              {registrationSuggestion?.last_used_number ? (
                <span className="mt-1 block text-xs" data-testid="registration-number-last-used">
                  Последний номер — {registrationSuggestion.last_used_number}
                </span>
              ) : null}
            </label>
            <label className="block text-sm text-emerald-950 dark:text-emerald-100">
              Дата приказа
              <input
                aria-label="Дата приказа из книги кадровых приказов"
                type="date"
                value={registrationDate}
                onChange={(event) => {
                  setRegistrationDate(event.target.value);
                  setRegistrationSuggestion(null);
                  setRegistrationSuggestionError(null);
                  if (!registrationNumberManualRef.current) setRegistrationNumber("");
                }}
                disabled={busy != null}
                className="mt-1 w-full rounded border border-emerald-300 bg-white px-3 py-2 text-zinc-900"
              />
            </label>
          </div>
          {registrationSuggestionLoading ? <p role="status" className="mt-2 text-xs">Подбираем номер…</p> : null}
          {registrationSuggestion?.available ? (
            <div className="mt-2 text-xs text-emerald-950 dark:text-emerald-100" data-testid="registration-number-suggestion">
              Следующий номер за {registrationSuggestion.year} год: {registrationSuggestion.suggestions.map((item) => (
                <button key={item.series} type="button" className="ml-2 underline" disabled={busy != null}
                  onClick={() => { registrationNumberManualRef.current = true; setRegistrationNumber(item.number); }}>
                  {item.number}
                </button>
              ))}. Сверьте номер с книгой перед регистрацией.
            </div>
          ) : null}
          {registrationSuggestionError ? <p role="alert" className="mt-2 text-xs text-amber-800">{registrationSuggestionError}</p> : null}
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              disabled={busy != null || !registrationNumber.trim() || !registrationDate || /^ПРОЕКТ-ЗАЯВЛЕНИЕ-/i.test(registrationNumber.trim())}
              onClick={() =>
                void runAction(
                  "register",
                  () => registerPersonnelOrder(order.order_id, "REGISTERED", { orderNumber: registrationNumber.trim(), orderDate: registrationDate }),
                  "Приказ зарегистрирован.",
                )
              }
              className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm text-white disabled:opacity-60"
            >
              {busy === "register" ? "…" : "Подтвердить"}
            </button>
            <button
              type="button"
              onClick={() => setConfirmRegister(false)}
              className="rounded-lg border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
            >
              Отмена
            </button>
          </div>
        </div>
      ) : null}

      {confirmApply && canApply ? (
        <div className="rounded-xl border border-zinc-200 bg-zinc-50 p-3 text-sm dark:border-zinc-800 dark:bg-zinc-900/40">
          <p>Применить приказ и создать кадровые события сотрудников?</p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              data-testid="personnel-order-apply-confirm"
              disabled={busy != null}
              onClick={() =>
                void runAction(
                  "apply",
                  () => applyPersonnelOrder(order.order_id),
                  "Приказ применён.",
                )
              }
              className="rounded-lg bg-zinc-900 px-3 py-1.5 text-sm text-white disabled:opacity-60 dark:bg-zinc-100 dark:text-zinc-900"
            >
              {busy === "apply" ? "…" : "Подтвердить"}
            </button>
            <button
              type="button"
              onClick={() => setConfirmApply(false)}
              className="rounded-lg border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
            >
              Отмена
            </button>
          </div>
        </div>
      ) : null}

      {confirmRestore && canRestore ? (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm dark:border-emerald-900/50 dark:bg-emerald-950/30">
          <p>Восстановить приказ из архива?</p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              data-testid="personnel-order-restore-confirm"
              disabled={busy != null}
              onClick={() =>
                void runAction(
                  "restore",
                  () => restorePersonnelOrder(order.order_id),
                  "Приказ восстановлен из архива.",
                )
              }
              className="rounded-lg bg-emerald-700 px-3 py-1.5 text-sm text-white disabled:opacity-60"
            >
              {busy === "restore" ? "…" : "Подтвердить"}
            </button>
            <button
              type="button"
              onClick={() => setConfirmRestore(false)}
              className="rounded-lg border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
            >
              Отмена
            </button>
          </div>
        </div>
      ) : null}

      <PersonnelOrderVoidDialog
        open={voidOpen}
        orderId={order.order_id}
        onClose={() => setVoidOpen(false)}
        onVoided={(detail) => {
          onChanged(detail);
          onToast?.("Приказ аннулирован.", "success");
        }}
      />

      <PersonnelOrderArchiveDialog
        open={archiveOpen}
        orderId={order.order_id}
        onClose={() => setArchiveOpen(false)}
        onArchived={(detail) => {
          onChanged(detail);
          onToast?.("Приказ архивирован.", "success");
        }}
      />
    </div>
  );
}
