"use client";

import * as React from "react";
import { formatThrownError } from "@/lib/i18n";
import { loadGlobalPositionCatalogCached, type TaskOrgFilterOption } from "@/lib/taskOrgFilters";
import { getPprByPersonId } from "../_lib/pprQueryApi.client";
import type { PprCompositeReadResponse } from "../_lib/pprQueryTypes";
import PprNameCorrectionForm from "./PprNameCorrectionForm";
import EmployeePersonnelNumberField from "./EmployeePersonnelNumberField";
import LinkedEmployeeIinConfirmation from "./LinkedEmployeeIinConfirmation";
import { getEmployee } from "../../employees/_lib/api.client";
import type { EmployeeDetails } from "../../employees/_lib/types";

export type EmployeeStatusCorrectionFormValues = {
  status: "working" | "not_working";
  expected_assignment_id?: number;
  expected_assignment_rate?: number | null;
  employment_rate?: number;
  appointment_order_number?: string | null;
  appointment_order_date?: string | null;
  reason?: string;
  comment?: string;
};

type Props = {
  open: boolean;
  employeeId?: string | null;
  canEditPersonnelNumber?: boolean;
  canConfirmIin?: boolean;
  onPersonnelNumberSaved?: () => void;
  fullName: string;
  currentStatus: "working" | "not_working";
  currentAssignmentId: number | null;
  currentRate: number | null;
  currentOrderNumber?: string | null;
  currentOrderDate?: string | null;
  currentPositionId?: number | null;
  currentPositionName?: string | null;
  assignmentOptions?: NonNullable<EmployeeDetails["assignments"]>;
  assignmentsLoading?: boolean;
  assignmentsError?: string | null;
  onSelectAssignment?: (assignmentId: number | null) => void;
  saving?: boolean;
  error?: string | null;
  onClose: () => void;
  onSubmit: (values: EmployeeStatusCorrectionFormValues) => Promise<void> | void;
  onSavePosition?: (values: { expected_assignment_id: number; expected_position_id: number; position_id: number; reason: string }) => Promise<void> | void;
  nameCorrectionPersonId?: number | null;
  onNameSaved?: (fullName: string) => void;
};

export default function EmployeeStatusCorrectionDrawer({
  open,
  employeeId = null,
  canEditPersonnelNumber = false,
  canConfirmIin = false,
  onPersonnelNumberSaved,
  fullName,
  currentStatus,
  currentAssignmentId,
  currentRate,
  currentOrderNumber = null,
  currentOrderDate = null,
  currentPositionId,
  currentPositionName,
  assignmentOptions = [],
  assignmentsLoading = false,
  assignmentsError = null,
  onSelectAssignment,
  saving = false,
  error = null,
  onClose,
  onSubmit,
  onSavePosition,
  nameCorrectionPersonId,
  onNameSaved,
}: Props) {
  const [status, setStatus] = React.useState<"working" | "not_working">(currentStatus);
  const [rateInput, setRateInput] = React.useState(currentRate == null ? "" : String(currentRate));
  const [reason, setReason] = React.useState("");
  const [comment, setComment] = React.useState("");
  const [orderNumber, setOrderNumber] = React.useState(currentOrderNumber ?? "");
  const [orderDate, setOrderDate] = React.useState(currentOrderDate?.slice(0, 10) ?? "");
  const [positionId, setPositionId] = React.useState<number | null>(currentPositionId ?? null);
  const [positionSearch, setPositionSearch] = React.useState("");
  const [positionReason, setPositionReason] = React.useState("");
  const [positionOptions, setPositionOptions] = React.useState<TaskOrgFilterOption[]>([]);
  const [positionsLoading, setPositionsLoading] = React.useState(false);
  const [positionsError, setPositionsError] = React.useState(false);
  const positionCorrectionAvailable = !!onSavePosition;
  const positionTabAvailable = positionCorrectionAvailable && currentAssignmentId != null && currentPositionId != null;
  const [activeTab, setActiveTab] = React.useState<"position" | "status" | "order">("status");
  const [nameCorrectionOpen, setNameCorrectionOpen] = React.useState(false);
  const [nameCorrectionLoading, setNameCorrectionLoading] = React.useState(false);
  const [nameCorrectionError, setNameCorrectionError] = React.useState<string | null>(null);
  const [nameGeneral, setNameGeneral] = React.useState<PprCompositeReadResponse["general"] | null>(null);
  const nameLoadSequence = React.useRef(0);
  const [iinPresent, setIinPresent] = React.useState<boolean | null>(null);

  React.useEffect(() => {
    if (!open || !employeeId || !canConfirmIin) return;
    let active = true;
    setIinPresent(null);
    void getEmployee(employeeId).then((item) => {
      if (active) setIinPresent(Boolean(item.iin));
    }).catch(() => { if (active) setIinPresent(null); });
    return () => { active = false; };
  }, [open, employeeId, canConfirmIin]);

  React.useEffect(() => {
    if (!open) return;
    setStatus(currentStatus);
    setRateInput(currentRate == null ? "" : String(currentRate));
    setReason("");
    setComment("");
    setOrderNumber(currentOrderNumber ?? "");
    setOrderDate(currentOrderDate?.slice(0, 10) ?? "");
    setPositionId(currentPositionId ?? null);
    setPositionSearch("");
    setPositionReason("");
    setActiveTab("status");
    nameLoadSequence.current += 1;
    setNameCorrectionOpen(false);
    setNameCorrectionLoading(false);
    setNameCorrectionError(null);
    setNameGeneral(null);
  }, [open, currentStatus, currentRate, currentAssignmentId, currentPositionId, positionTabAvailable, nameCorrectionPersonId, currentOrderNumber, currentOrderDate]);

  React.useEffect(() => {
    if (!open || currentAssignmentId == null || !positionCorrectionAvailable) return;
    let active = true;
    setPositionsLoading(true);
    setPositionsError(false);
    void loadGlobalPositionCatalogCached()
      .then((items) => { if (active) setPositionOptions(items); })
      .catch(() => { if (active) setPositionsError(true); })
      .finally(() => { if (active) setPositionsLoading(false); });
    return () => { active = false; };
  }, [open, currentAssignmentId, positionCorrectionAvailable]);

  const normalizedRate = rateInput.trim().replace(",", ".");
  const rateIsValid = /^\d+(?:\.\d+)?$/.test(normalizedRate)
    && Number(normalizedRate) > 0 && Number(normalizedRate) <= 1.5;
  const rateChanged = rateIsValid && (currentRate == null || Number(normalizedRate) !== currentRate);
  const orderChanged = (orderNumber.trim() || null) !== (currentOrderNumber?.trim() || null)
    || (orderDate || null) !== (currentOrderDate?.slice(0, 10) || null);
  const canSubmit = (status !== currentStatus || (currentAssignmentId != null && rateChanged))
    && (currentAssignmentId == null || rateIsValid || (currentRate == null && normalizedRate === ""));
  const positionQuery = positionSearch.trim().toLocaleLowerCase("ru");
  const visiblePositions = positionOptions.filter((option) =>
    !positionQuery || option.label.toLocaleLowerCase("ru").includes(positionQuery)
    || String(option.id).includes(positionQuery) || option.id === positionId,
  );
  const canSavePosition = !!onSavePosition && currentAssignmentId != null && currentPositionId != null
    && positionId != null && positionId !== currentPositionId && !!positionReason.trim();

  async function openNameCorrection() {
    if (!nameCorrectionPersonId || !onNameSaved || nameCorrectionLoading) return;
    const sequence = ++nameLoadSequence.current;
    setNameCorrectionOpen(true);
    setNameCorrectionLoading(true);
    setNameCorrectionError(null);
    try {
      const card = await getPprByPersonId(nameCorrectionPersonId);
      if (sequence === nameLoadSequence.current) setNameGeneral(card.general);
    } catch (cause) {
      if (sequence === nameLoadSequence.current) {
        setNameCorrectionError(formatThrownError(cause, { fallback: "Не удалось загрузить ФИО из личной карточки." }));
      }
    } finally {
      if (sequence === nameLoadSequence.current) setNameCorrectionLoading(false);
    }
  }

  function closeNameCorrection() {
    nameLoadSequence.current += 1;
    setNameCorrectionOpen(false);
    setNameCorrectionLoading(false);
    setNameCorrectionError(null);
    setNameGeneral(null);
  }

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[70] flex overflow-x-hidden" data-testid="employee-status-correction-drawer">
      <div className="absolute inset-0 bg-black/40" onClick={saving ? undefined : onClose} />
      <div className="relative ml-auto flex h-full w-full min-w-0 max-w-lg flex-col overflow-x-hidden overflow-y-auto border-l border-zinc-200 bg-white p-4 shadow-2xl sm:p-5 dark:border-zinc-800 dark:bg-zinc-950">
        <div className="flex min-w-0 items-start justify-between gap-3">
          <h2 className="min-w-0 break-words text-lg font-semibold">Исправить данные назначения</h2>
          <button
            type="button"
            disabled={saving}
            onClick={onClose}
            data-testid="employee-status-correction-close-top"
            className="shrink-0 rounded border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
          >
            Закрыть
          </button>
        </div>
        <p className="mt-1 text-sm text-zinc-500">Ручное исправление не создаёт кадровый приказ.</p>
        {error ? <p className="mt-4 rounded border border-red-200 bg-red-50 p-2 text-sm text-red-700">{error}</p> : null}
        <div className="mt-5 min-w-0 rounded border border-zinc-200 bg-zinc-50 p-3 text-sm dark:border-zinc-800 dark:bg-zinc-900/30">
          <span className="text-zinc-500">ФИО: </span><span className="break-words" data-testid="employee-status-correction-fio">{fullName || "—"}</span>
          {nameCorrectionPersonId && onNameSaved ? <button type="button" onClick={() => void openNameCorrection()}
            disabled={nameCorrectionOpen} data-testid="employee-status-correction-name-open"
            className="ml-2 inline-block text-blue-700 underline disabled:opacity-50 dark:text-blue-300">Исправить ФИО</button> : null}
        </div>
        {assignmentsLoading ? <p role="status" className="mt-3 text-sm text-zinc-500">Загрузка назначений…</p> : null}
        {assignmentsError ? <p role="alert" className="mt-3 text-sm text-red-700">Не удалось загрузить назначения: {assignmentsError}</p> : null}
        {assignmentOptions.length > 0 ? <label className="mt-4 grid min-w-0 gap-1 text-sm">
          <span>Назначение для исправления</span>
          <select data-testid="employee-correction-assignment-select" value={currentAssignmentId ?? ""}
            onChange={(event) => onSelectAssignment?.(event.target.value ? Number(event.target.value) : null)}
            disabled={saving || assignmentsLoading}
            className="w-full min-w-0 rounded border border-zinc-300 bg-white p-2 dark:border-zinc-700 dark:bg-zinc-950">
            <option value="">Выберите назначение</option>
            {assignmentOptions.map((assignment) => <option key={assignment.assignment_id} value={assignment.assignment_id}>
              {assignment.org_unit?.name || `Подразделение №${assignment.org_unit_id}`} · {assignment.position?.name || `Должность №${assignment.position_id}`} · №{assignment.assignment_id}
            </option>)}
          </select>
        </label> : null}
        {employeeId && canEditPersonnelNumber ? <EmployeePersonnelNumberField
          employeeId={employeeId} canEdit onSaved={onPersonnelNumberSaved} /> : null}
        {employeeId && canConfirmIin && iinPresent === false && currentStatus === "working" ?
          <LinkedEmployeeIinConfirmation employeeId={Number(employeeId)} onSaved={() => setIinPresent(true)} /> : null}
        {nameCorrectionOpen ? <div className="min-w-0">
          {nameCorrectionLoading ? <p role="status" className="mt-3 text-sm">Загрузка ФИО…</p> : null}
          {nameCorrectionError ? <p role="alert" className="mt-3 text-sm text-red-700">{nameCorrectionError}</p> : null}
          {nameGeneral && nameCorrectionPersonId && onNameSaved ? <PprNameCorrectionForm
            personId={nameCorrectionPersonId} general={nameGeneral}
            onCancel={closeNameCorrection}
            onSaved={(result) => { onNameSaved(result.full_name); closeNameCorrection(); }} /> : null}
        </div> : null}
        {currentAssignmentId != null ? (
          <div role="tablist" aria-label="Вид исправления" className="mt-5 grid min-w-0 grid-cols-3 gap-2">
            <button type="button" role="tab" aria-selected={activeTab === "status"} data-testid="employee-correction-status-tab"
              onClick={() => setActiveTab("status")}
              className={`min-w-0 rounded px-2 py-2 text-sm font-medium ${activeTab === "status" ? "bg-blue-600 text-white" : "border border-zinc-300 dark:border-zinc-700"}`}>Статус и ставка</button>
            <button type="button" role="tab" aria-selected={activeTab === "position"} data-testid="employee-correction-position-tab"
              onClick={() => positionTabAvailable && setActiveTab("position")}
              disabled={!positionTabAvailable}
              className={`min-w-0 rounded px-2 py-2 text-sm font-medium ${activeTab === "position" ? "bg-blue-600 text-white" : "border border-zinc-300 dark:border-zinc-700"}`}>Должность</button>
            <button type="button" role="tab" aria-selected={activeTab === "order"} data-testid="employee-correction-order-tab"
              onClick={() => setActiveTab("order")}
              className={`min-w-0 rounded px-2 py-2 text-sm font-medium ${activeTab === "order" ? "bg-blue-600 text-white" : "border border-zinc-300 dark:border-zinc-700"}`}>Приказ о назначении</button>
          </div>
        ) : null}
        {activeTab === "order" && currentAssignmentId != null ? <form className="mt-5 grid gap-4 text-sm" onSubmit={(event) => {
          event.preventDefault();
          if (!orderChanged || !reason.trim()) return;
          void onSubmit({ status: currentStatus, expected_assignment_id: currentAssignmentId,
            expected_assignment_rate: currentRate, appointment_order_number: orderNumber.trim() || null,
            appointment_order_date: orderDate || null, reason: reason.trim(), comment: comment.trim() || undefined });
        }}>
          <label className="grid gap-1"><span>Номер приказа о назначении (необязательно)</span>
            <input value={orderNumber} onChange={(event) => setOrderNumber(event.target.value)} maxLength={200}
              data-testid="employee-correction-order-number" className="rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950" /></label>
          <label className="grid gap-1"><span>Дата приказа о назначении (необязательно)</span>
            <input type="date" value={orderDate} onChange={(event) => setOrderDate(event.target.value)}
              data-testid="employee-correction-order-date" className="rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950" /></label>
          <label className="grid gap-1"><span>Причина исправления *</span>
            <input required value={reason} onChange={(event) => setReason(event.target.value)}
              data-testid="employee-correction-order-reason" className="rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950" /></label>
          <button type="submit" disabled={saving || !orderChanged || !reason.trim()}
            data-testid="employee-correction-order-save" className="rounded bg-blue-600 px-3 py-2 text-white disabled:opacity-50">Сохранить реквизиты</button>
        </form> : null}
        {activeTab === "position" && positionTabAvailable ? (
          <form className="mt-5 min-w-0 rounded-lg border border-blue-200 bg-blue-50/50 p-3 text-sm dark:border-blue-900 dark:bg-blue-950/20"
            data-testid="employee-position-correction-section"
            onSubmit={(event) => {
              event.preventDefault();
              if (!onSavePosition || !canSavePosition || currentAssignmentId == null || currentPositionId == null || positionId == null) return;
              void onSavePosition({
                expected_assignment_id: currentAssignmentId,
                expected_position_id: currentPositionId,
                position_id: positionId,
                reason: positionReason.trim(),
              });
            }}>
            <p className="mt-2 text-xs text-zinc-500">Текущая должность</p>
            <p className="break-words font-medium" data-testid="employee-position-correction-current">
              {currentPositionName || "Не указана"} · №{currentPositionId}
            </p>
            <label className="mt-3 grid min-w-0 gap-1">
              <span>Поиск по всему справочнику должностей</span>
              <input
                data-testid="employee-position-correction-search"
                value={positionSearch}
                onChange={(event) => setPositionSearch(event.target.value)}
                placeholder="Название или номер должности"
                className="w-full min-w-0 rounded border border-zinc-300 bg-white p-2 dark:border-zinc-700 dark:bg-zinc-950"
              />
            </label>
            <label className="mt-3 grid min-w-0 gap-1">
              <span>Правильная должность</span>
              <select
                data-testid="employee-position-correction-select"
                value={positionId ?? ""}
                onChange={(event) => setPositionId(event.target.value ? Number(event.target.value) : null)}
                disabled={positionsLoading || positionsError}
                className="w-full min-w-0 max-w-full rounded border border-zinc-300 bg-white p-2 dark:border-zinc-700 dark:bg-zinc-950"
              >
                <option value="">{positionsLoading ? "Загрузка…" : "Выберите должность"}</option>
                {visiblePositions.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
              </select>
            </label>
            {positionsError ? <p className="mt-2 text-xs text-red-700">Не удалось загрузить справочник должностей.</p> : null}
            <label className="mt-3 grid min-w-0 gap-1">
              <span>Причина исправления должности *</span>
              <input
                required
                data-testid="employee-position-correction-reason"
                value={positionReason}
                onChange={(event) => setPositionReason(event.target.value)}
                className="w-full min-w-0 rounded border border-zinc-300 bg-white p-2 dark:border-zinc-700 dark:bg-zinc-950"
              />
            </label>
            <button
              type="submit"
              data-testid="employee-position-correction-save"
              disabled={saving || !canSavePosition}
              className="mt-3 max-w-full rounded bg-blue-600 px-3 py-1.5 font-medium text-white disabled:opacity-50"
            >
              {saving ? "Сохранение…" : "Исправить должность"}
            </button>
            <p className="mt-2 text-xs text-zinc-500">Меняется только должность этого назначения. Кадровый приказ не создаётся.</p>
          </form>
        ) : null}
        {activeTab === "status" ? (
        <form className="mt-5 flex min-w-0 flex-col gap-4 text-sm" onSubmit={(event) => {
          event.preventDefault();
          if (!canSubmit || !reason.trim()) return;
          void onSubmit({
            status,
            ...(currentAssignmentId == null ? {} : {
              expected_assignment_id: currentAssignmentId,
              expected_assignment_rate: currentRate,
              ...(rateChanged ? { employment_rate: Number(normalizedRate) } : {}),
            }),
            reason: reason.trim(),
            comment: comment.trim() || undefined,
          });
        }}>
        <div className="grid min-w-0 gap-2 rounded border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-900/30">
          <div><span className="text-zinc-500">Текущий статус: </span><span data-testid="employee-status-correction-current">{currentStatus === "working" ? "Работает" : "Не работает"}</span></div>
          <div><span className="text-zinc-500">Текущая ставка назначения: </span><span data-testid="employee-status-correction-current-rate">{currentRate ?? "—"}</span></div>
        </div>
        <p className="text-zinc-500">Изменение ставки сохраняется в выбранном назначении.</p>
        <label className="grid min-w-0 gap-1">
          <span>Статус</span>
          <select data-testid="employee-status-correction-select" value={status} onChange={(event) => setStatus(event.target.value as "working" | "not_working")} className="w-full min-w-0 rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950">
            <option value="working">Работает</option>
            <option value="not_working">Не работает</option>
          </select>
        </label>
        <label className="grid min-w-0 gap-1">
          <span>Ставка</span>
          <input data-testid="employee-status-correction-rate" inputMode="decimal" value={rateInput}
            disabled={currentAssignmentId == null || assignmentsLoading}
            onChange={(event) => setRateInput(event.target.value)}
            className="w-full min-w-0 rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950" />
          {normalizedRate && !rateIsValid ? <span className="text-red-700">Ставка должна быть больше 0 и не больше 1,5.</span> : null}
        </label>
        <label className="grid min-w-0 gap-1">
          <span>Причина (обязательно)</span>
          <input required data-testid="employee-status-correction-reason" value={reason} onChange={(event) => setReason(event.target.value)} className="w-full min-w-0 rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950" />
        </label>
        <label className="grid min-w-0 gap-1">
          <span>Комментарий (необязательно)</span>
          <textarea data-testid="employee-status-correction-comment" value={comment} onChange={(event) => setComment(event.target.value)} rows={3} className="w-full min-w-0 rounded border border-zinc-300 p-2 dark:border-zinc-700 dark:bg-zinc-950" />
        </label>
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" disabled={saving} onClick={onClose} className="rounded border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700">Отмена</button>
          <button type="submit" disabled={saving || !canSubmit || !reason.trim()} data-testid="employee-status-correction-submit" className="max-w-full rounded bg-blue-600 px-3 py-1.5 text-sm text-white disabled:opacity-50">{saving ? "Сохранение…" : "Исправить статус и ставку"}</button>
        </div>
        {!canSubmit ? <p className="break-words text-zinc-500" data-testid="employee-status-correction-select-other-status">
          {currentAssignmentId == null ? "Выберите действующее назначение, чтобы исправить его ставку." : "Измените статус или ставку."}
        </p> : null}
        </form>
        ) : null}
      </div>
    </div>
  );
}
