"use client";

import * as React from "react";
import Link from "next/link";
import { getEmployee, getFirstPrimaryAssignmentEligibility, mapApiErrorToMessage,
  type FirstPrimaryAssignmentEligibility } from "../../employees/_lib/api.client";
import type { EmployeeDetails } from "../../employees/_lib/types";
import { retryTransientRead } from "../../employees/_lib/retryTransientRead";
import FirstPrimaryAssignmentAction from "../../employees/_components/FirstPrimaryAssignmentAction";
import { markTestEmployee, previewTestEmployeeCleanup, unmarkTestEmployee,
  type TestEmployeeCleanupPreview } from "../../personnel/_lib/personnelLkApi.client";
import { buildPersonalCardHref } from "@/lib/employeeCardNav";

type Props = {
  employeeId: string | null;
  returnToHref: string;
  canCorrect: boolean;
  canCreateFirstAssignment?: boolean;
  canCheckTestCleanup?: boolean;
  onClose: () => void;
  onCorrect: (item: EmployeeDetails) => void;
  onFirstAssignmentChanged?: () => void;
  onOpenTestCleanup?: (item: EmployeeDetails) => Promise<void> | void;
};

function shown(value: unknown): string {
  const text = value == null ? "" : String(value).trim();
  return text || "Не указан";
}

export default function StaffEmployeeViewDrawer({ employeeId, returnToHref, canCorrect,
  canCreateFirstAssignment = false, canCheckTestCleanup = false, onClose, onCorrect,
  onFirstAssignmentChanged, onOpenTestCleanup }: Props) {
  const [details, setDetails] = React.useState<EmployeeDetails | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [eligibility, setEligibility] = React.useState<FirstPrimaryAssignmentEligibility | null>(null);
  const [eligibilityError, setEligibilityError] = React.useState<string | null>(null);
  const [cleanupPreview, setCleanupPreview] = React.useState<TestEmployeeCleanupPreview | null>(null);
  const [cleanupError, setCleanupError] = React.useState<string | null>(null);
  const [cleanupLoading, setCleanupLoading] = React.useState(false);
  const [markAction, setMarkAction] = React.useState<"mark" | "unmark" | null>(null);
  const [markReason, setMarkReason] = React.useState("");
  const [markName, setMarkName] = React.useState("");
  const [markConfirmed, setMarkConfirmed] = React.useState(false);
  const [markBusy, setMarkBusy] = React.useState(false);

  React.useEffect(() => {
    if (!employeeId) return;
    let active = true;
    setDetails(null);
    setError(null);
    setEligibility(null);
    setCleanupPreview(null);
    setCleanupError(null);
    setMarkAction(null);
    setMarkReason("");
    setMarkName("");
    setMarkConfirmed(false);
    void retryTransientRead(() => getEmployee(employeeId, true)).then((item) => {
      if (active) setDetails(item);
    }).catch((cause) => {
      if (active) setError(mapApiErrorToMessage(cause));
    });
    return () => { active = false; };
  }, [employeeId]);

  React.useEffect(() => {
    if (!employeeId || !details || !canCreateFirstAssignment) return;
    let active = true;
    setEligibility(null);
    setEligibilityError(null);
    void retryTransientRead(() => getFirstPrimaryAssignmentEligibility(employeeId)).then((result) => {
      if (active) setEligibility(result);
    }).catch((cause) => {
      if (active) setEligibilityError(mapApiErrorToMessage(cause));
    });
    return () => { active = false; };
  }, [employeeId, details, canCreateFirstAssignment]);

  React.useEffect(() => {
    if (!employeeId || !details || !canCheckTestCleanup) return;
    let active = true;
    setCleanupLoading(true);
    void retryTransientRead(() => previewTestEmployeeCleanup(Number(employeeId)))
      .then((preview) => { if (active) setCleanupPreview(preview); })
      .catch((cause) => { if (active) setCleanupError(mapApiErrorToMessage(cause)); })
      .finally(() => { if (active) setCleanupLoading(false); });
    return () => { active = false; };
  }, [employeeId, details, canCheckTestCleanup]);

  async function checkTestCleanup() {
    if (!employeeId || cleanupLoading) return;
    setCleanupLoading(true);
    setCleanupError(null);
    setCleanupPreview(null);
    try {
      setCleanupPreview(await retryTransientRead(() => previewTestEmployeeCleanup(Number(employeeId))));
    } catch (cause) {
      setCleanupError(mapApiErrorToMessage(cause));
    } finally {
      setCleanupLoading(false);
    }
  }

  async function changeTestMark() {
    if (!employeeId || !details || !markAction || markBusy || !markConfirmed ||
        markName !== details.fio || markReason.trim().length < 20) return;
    setMarkBusy(true);
    setCleanupError(null);
    try {
      if (markAction === "mark") {
        await markTestEmployee(Number(employeeId), markReason.trim(), markName);
      } else {
        if (!cleanupPreview?.marker_id) throw new Error("Отметка изменилась. Обновите карточку.");
        await unmarkTestEmployee(Number(employeeId), cleanupPreview.marker_id, markReason.trim(), markName);
      }
      setMarkAction(null);
      setMarkReason("");
      setMarkName("");
      setMarkConfirmed(false);
      await checkTestCleanup();
    } catch (cause) {
      setCleanupError(mapApiErrorToMessage(cause));
    } finally {
      setMarkBusy(false);
    }
  }

  if (!employeeId) return null;
  const values: Array<[string, unknown]> = details ? [
    ["ФИО", details.fio],
    ["Подразделение", details.org_unit?.name ?? details.department?.name],
    ["Должность", details.position?.name],
    ["Статус", details.status === "active" ? "Работает" : details.status === "inactive" ? "Не работает" : details.status],
    ["Табельный номер", details.personnel_number],
    ["ИИН", details.iin],
  ] : [];

  return <div className="fixed inset-0 z-[60] flex" role="dialog" aria-modal="true" aria-label="Просмотр сотрудника">
    <div className="absolute inset-0 bg-black/40" onClick={onClose} />
    <div className="relative ml-auto flex h-full w-full max-w-xl flex-col overflow-y-auto border-l border-zinc-200 bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-950">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Просмотр сотрудника</h2>
        <button type="button" onClick={onClose} className="rounded border border-zinc-300 px-3 py-1.5 dark:border-zinc-700">Закрыть</button>
      </div>
      {error ? <p role="alert" className="mt-5 text-red-700">{error}</p> : null}
      {!details && !error ? <p role="status" className="mt-5">Загрузка…</p> : null}
      {details ? <>
        <dl className="mt-5 grid gap-3 sm:grid-cols-2">
          {values.map(([label, value]) => <div key={label} className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
            <dt className="text-xs text-zinc-500">{label}</dt>
            <dd className="mt-1 break-words text-sm">{shown(value)}</dd>
          </div>)}
        </dl>
        <div className="mt-5 flex flex-wrap gap-2">
          {canCorrect ? <button type="button" onClick={() => onCorrect(details)} className="rounded bg-blue-600 px-3 py-2 text-sm text-white">Исправить</button> : null}
          {details.person_id ? <Link href={buildPersonalCardHref({ personId: details.person_id }, { returnTo: returnToHref })}
            className="rounded border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700">Личная карточка</Link> : null}
        </div>
        {(canCreateFirstAssignment || canCheckTestCleanup) ? <section className="mt-6 rounded-lg border border-zinc-200 p-4 dark:border-zinc-800"
          data-testid="staff-administrative-operations">
          <h3 className="font-semibold">Административные операции</h3>
          {canCreateFirstAssignment ? <div className="mt-3">
            {eligibility?.eligible ? <FirstPrimaryAssignmentAction item={{ ...details, id: employeeId }} onChanged={() => {
              setEligibility(null);
              onFirstAssignmentChanged?.();
              void retryTransientRead(() => getEmployee(employeeId, true)).then(setDetails).catch((cause) => setError(mapApiErrorToMessage(cause)));
            }} /> : null}
            {eligibilityError ? <p role="alert" className="text-sm text-red-700">{eligibilityError}</p> : null}
          </div> : null}
          {canCheckTestCleanup ? <div className="mt-3 space-y-2">
            <p data-testid="staff-test-mark-status" className="text-sm font-medium">
              {cleanupPreview ? (cleanupPreview.is_test_marked ? "Тестовая запись" : "Не отмечена как тестовая")
                : cleanupLoading ? "Проверка признака записи…" : "Признак записи недоступен"}
            </p>
            <button type="button" onClick={() => void checkTestCleanup()} disabled={cleanupLoading}
              data-testid="staff-check-test-cleanup"
              className="rounded border border-zinc-300 px-3 py-2 text-sm disabled:opacity-50 dark:border-zinc-700">
              {cleanupLoading ? "Проверка…" : "Проверить возможность удаления тестовых данных"}
            </button>
            {cleanupError ? <p role="alert" className="text-sm text-red-700">{cleanupError}</p> : null}
            {cleanupPreview ? <div className="text-sm" data-testid="staff-test-cleanup-check-result">
              <button type="button" onClick={() => {
                setMarkAction(cleanupPreview.is_test_marked ? "unmark" : "mark");
                setMarkReason(""); setMarkName(""); setMarkConfirmed(false);
              }} className="rounded border border-zinc-300 px-3 py-2 dark:border-zinc-700"
                data-testid="staff-change-test-mark">
                {cleanupPreview.is_test_marked ? "Снять отметку" : "Отметить как тестовую запись"}
              </button>
              <button type="button"
                disabled={cleanupLoading}
                onClick={() => {
                  setCleanupError(null);
                  void Promise.resolve(onOpenTestCleanup?.(details)).catch((cause) => {
                    setCleanupPreview(null);
                    setCleanupError(mapApiErrorToMessage(cause));
                  });
                }}
                data-testid="staff-open-test-cleanup"
                className="ml-2 rounded border border-red-700 px-3 py-2 text-red-700 disabled:border-zinc-400 disabled:text-zinc-700 dark:disabled:border-zinc-500 dark:disabled:text-zinc-300">
                Удалить тестовые данные
              </button>
              {markAction ? <div className="mt-3 space-y-2 rounded border border-amber-400 p-3"
                data-testid="staff-test-mark-form">
                <p>{markAction === "mark" ? "Подтвердите тестовое происхождение записи." : "Укажите причину снятия ошибочной отметки."}</p>
                <label className="block">Основание (не менее 20 символов)
                  <textarea value={markReason} onChange={(event) => setMarkReason(event.target.value)}
                    maxLength={1000} className="mt-1 w-full rounded border p-2" data-testid="staff-test-mark-reason" />
                </label>
                <label className="block">Введите ФИО сотрудника точно как в карточке
                  <input value={markName} onChange={(event) => setMarkName(event.target.value)}
                    className="mt-1 w-full rounded border p-2" data-testid="staff-test-mark-name" />
                </label>
                <label className="flex items-start gap-2">
                  <input type="checkbox" checked={markConfirmed}
                    onChange={(event) => setMarkConfirmed(event.target.checked)} />
                  <span>Подтверждаю {markAction === "mark" ? "тестовое происхождение записи" : "снятие отметки"}</span>
                </label>
                <div className="flex gap-2">
                  <button type="button" onClick={() => void changeTestMark()}
                    disabled={markBusy || !markConfirmed || markName !== details.fio || markReason.trim().length < 20}
                    className="rounded bg-amber-700 px-3 py-2 text-white disabled:opacity-50"
                    data-testid="staff-save-test-mark">
                    {markBusy ? "Сохранение…" : markAction === "mark" ? "Подтвердить отметку" : "Подтвердить снятие"}
                  </button>
                  <button type="button" onClick={() => setMarkAction(null)} className="rounded border px-3 py-2">Отмена</button>
                </div>
              </div> : null}
              {!cleanupPreview.is_test_marked ? <div className="mt-2 text-amber-800"
                data-testid="staff-test-cleanup-blocked">
                <p>Удаление недоступно:</p>
                <ul className="mt-1 list-disc pl-5">{cleanupPreview.blockers.map((blocker, index) =>
                  <li key={`${index}-${blocker}`}>{blocker}</li>)}</ul>
              </div> : null}
              {cleanupPreview.is_test_marked ? <>
                {cleanupPreview.can_delete ? <p className="mt-2 text-emerald-700">Препятствий удалению не найдено.</p>
                  : <div className="mt-2 text-amber-800" data-testid="staff-test-cleanup-blocked">
                    <p>Удаление заблокировано:</p>
                    <ul className="mt-1 list-disc pl-5">{cleanupPreview.blockers.map((blocker, index) =>
                      <li key={`${index}-${blocker}`}>{blocker}</li>)}</ul>
                  </div>}
              </> : null}
            </div> : null}
          </div> : null}
        </section> : null}
      </> : null}
    </div>
  </div>;
}
