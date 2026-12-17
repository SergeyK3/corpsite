"use client";

import * as React from "react";

import OrgScopeFilter from "@/components/OrgScopeFilter";
import OrgUnitScopeFilter from "@/components/OrgUnitScopeFilter";
import { findOrgGroupIdForUnit } from "@/lib/userCreateOrgScope";
import { useOrgUnitScopeOptions } from "@/lib/useOrgUnitScopeOptions";
import { usePersonnelOrderPositionOptions } from "@/lib/usePersonnelOrderPositionOptions";
import { getOrgUnitsTree } from "../../org-units/_lib/api.client";
import type { EmployeeDetails } from "../../employees/_lib/types";
import { getPositionTypes, type PositionTypeOption } from "../../employees/_lib/api.client";

const CORRECTION_BASE_PATH = "/directory/personnel/employees/correction";

export type EmployeeAssignmentCorrectionFormValues = {
  full_name?: string;
  org_unit_id?: number;
  position_id?: number | null;
  employment_rate?: number;
  date_from?: string | null;
  date_to?: string | null;
  status?: "active" | "inactive";
  effective_date: string;
  reason: string;
  comment: string;
};

type Props = {
  open: boolean;
  details: EmployeeDetails | null;
  saving?: boolean;
  error?: string | null;
  onClose: () => void;
  onSubmit: (values: EmployeeAssignmentCorrectionFormValues) => Promise<void> | void;
  onSaveType?: (manualTypeCode: number | null) => Promise<void> | void;
  onSavePosition?: (values: { expected_assignment_id: number; expected_position_id: number; position_id: number; reason: string }) => Promise<void> | void;
};

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

function isoDateOrNull(value: string | null | undefined): string | null {
  const raw = String(value ?? "").trim();
  return raw || null;
}

function toInputDate(value: string | null | undefined): string {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  return raw.slice(0, 10);
}
function currentStatus(details: EmployeeDetails): "active" | "inactive" {
  return details.status === "inactive" ? "inactive" : "active";
}
function currentFullName(details: EmployeeDetails): string {
  const record = details as Record<string, unknown>;
  return String(record.fio ?? record.full_name ?? record.fullName ?? "").trim();
}

export default function EmployeeAssignmentCorrectionDrawer({
  open,
  details,
  saving = false,
  error = null,
  onClose,
  onSubmit,
  onSaveType,
  onSavePosition,
}: Props) {
  const [orgGroupId, setOrgGroupId] = React.useState<number | null>(null);
  const [orgUnitId, setOrgUnitId] = React.useState<number | null>(null);
  const [positionId, setPositionId] = React.useState<number | null>(null);
  const [positionSearch, setPositionSearch] = React.useState("");
  const [positionReason, setPositionReason] = React.useState("");
  const [fullName, setFullName] = React.useState("");
  const [employmentRate, setEmploymentRate] = React.useState("1");
  const [dateFrom, setDateFrom] = React.useState("");
  const [dateTo, setDateTo] = React.useState("");
  const [status, setStatus] = React.useState<"active" | "inactive">("active");
  const [effectiveDate, setEffectiveDate] = React.useState(todayIsoDate());
  const [reason, setReason] = React.useState("");
  const [comment, setComment] = React.useState("");
  const [prefillDone, setPrefillDone] = React.useState(false);
  const [positionTypes, setPositionTypes] = React.useState<PositionTypeOption[]>([]);
  const [typeLoadError, setTypeLoadError] = React.useState(false);
  const [manualTypeCode, setManualTypeCode] = React.useState<number | null>(null);

  React.useEffect(() => {
    if (!open) return;
    let active = true;
    getPositionTypes()
      .then(items => { if (active) { setPositionTypes(items); setTypeLoadError(false); } })
      .catch(() => { if (active) setTypeLoadError(true); });
    return () => { active = false; };
  }, [open]);

  const {
    options: orgUnitSelectOptions,
    loading: orgUnitsLoading,
    error: orgUnitsError,
  } = useOrgUnitScopeOptions(orgGroupId);

  const { allOptions: positionOptions, loading: positionsLoading } = usePersonnelOrderPositionOptions({
    enabled: open,
    orgUnitId,
    orgGroupId,
  });

  React.useEffect(() => {
    if (!open || !details) {
      setPrefillDone(false);
      return;
    }

    let cancelled = false;

    (async () => {
      const orgUnit = Number(details.org_unit?.unit_id ?? 0);
      const position = Number(details.position?.id ?? 0);
      const rate = Number(details.rate ?? 1);
      const d = details as Record<string, unknown>;

      let groupId: number | null = null;
      if (Number.isFinite(orgUnit) && orgUnit > 0) {
        try {
          const tree = await getOrgUnitsTree({ include_inactive: false });
          groupId = findOrgGroupIdForUnit(tree.items ?? [], orgUnit);
        } catch {
          groupId = null;
        }
      }

      if (cancelled) return;

      setOrgGroupId(groupId);
      setOrgUnitId(Number.isFinite(orgUnit) && orgUnit > 0 ? orgUnit : null);
      setPositionId(Number.isFinite(position) && position > 0 ? position : null);
      setPositionSearch("");
      setPositionReason("");
      setManualTypeCode(details.manual_type_code ?? null);
      setFullName(currentFullName(details));
      setEmploymentRate(Number.isFinite(rate) && rate > 0 ? String(rate) : "1");
      setDateFrom(toInputDate((d.date_from ?? d.dateFrom) as string | null | undefined));
      setDateTo(toInputDate((d.date_to ?? d.dateTo) as string | null | undefined));
      setStatus(currentStatus(details));
      setEffectiveDate(todayIsoDate());
      setReason("");
      setComment("");
      setPrefillDone(true);
    })();

    return () => {
      cancelled = true;
    };
  }, [open, details]);

  React.useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape" && open && !saving) onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose, saving]);

  if (!open || !details) return null;

  const inheritedTypeCode = details.position_type_code ?? details.position?.type_code ?? null;
  const currentPositionId = Number(details.position?.id ?? 0);
  const currentAssignmentId = Number(details.current_assignment_id ?? details.active_assignment_id ?? 0);
  const matchingPositions = positionOptions.filter((option) => {
    const query = positionSearch.trim().toLocaleLowerCase("ru");
    return !query || option.label.toLocaleLowerCase("ru").includes(query) || String(option.id).includes(query) || option.id === positionId;
  });
  const inheritedTypeName = positionTypes.find(item => item.code === inheritedTypeCode)?.name
    ?? (details.type_source === "position" ? details.type_name : null)
    ?? "Не указан";

  return (
    <div className="fixed inset-0 z-[60] flex" data-testid="assignment-correction-drawer">
      <div
        className="absolute inset-0 bg-zinc-600/35 backdrop-blur-sm dark:bg-black/50"
        onClick={saving ? undefined : onClose}
      />
      <div className="relative ml-auto flex h-full w-full max-w-[720px] flex-col border-l border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-zinc-950">
        <div className="flex items-start justify-between border-b border-zinc-200 px-5 py-4 dark:border-zinc-800">
          <div>
            <h2 className="text-lg font-semibold text-zinc-900 dark:text-zinc-50">Исправить ошибку в назначении</h2>
            <p className="mt-1 text-sm text-zinc-500">
              Используйте для исправления неверно внесённых данных. Новое назначение не создаётся; причина исправления сохраняется в истории.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={saving}
            className="rounded border border-zinc-300 px-2 py-1 text-sm dark:border-zinc-700"
          >
            Закрыть
          </button>
        </div>

        <form
          className="flex flex-1 flex-col overflow-y-auto px-5 py-4"
          onSubmit={(e) => {
            e.preventDefault();
            const rate = Number(employmentRate);
            const currentOrgUnitId = Number(details.org_unit?.unit_id ?? 0);
            const currentRate = Number(details.rate ?? 1);
            const detailRecord = details as Record<string, unknown>;
            const currentDateFrom = toInputDate(
              (detailRecord.date_from ?? detailRecord.dateFrom) as string | null | undefined,
            );
            const currentDateTo = toInputDate(
              (detailRecord.date_to ?? detailRecord.dateTo) as string | null | undefined,
            );
            const nextDateFrom = isoDateOrNull(dateFrom);
            const nextDateTo = isoDateOrNull(dateTo);
            void onSubmit({
              ...(fullName.trim() !== currentFullName(details) ? { full_name: fullName.trim() } : {}),
              ...(orgUnitId != null && orgUnitId !== currentOrgUnitId ? { org_unit_id: orgUnitId } : {}),
              ...(Number.isFinite(rate) && rate > 0 && rate !== currentRate ? { employment_rate: rate } : {}),
              ...(nextDateFrom !== (currentDateFrom || null) ? { date_from: nextDateFrom } : {}),
              ...(nextDateTo !== (currentDateTo || null) ? { date_to: nextDateTo } : {}),
              ...(status === currentStatus(details) ? {} : { status }),
              effective_date: effectiveDate,
              reason: reason.trim(),
              comment: comment.trim(),
            });
          }}
        >
          {error ? (
            <div className="mb-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200">
              {error}
            </div>
          ) : null}

          {!prefillDone ? (
            <div className="text-sm text-zinc-500">Загрузка текущего назначения…</div>
          ) : (
            <div className="space-y-4">
              <label className="grid gap-1">
                <span className="text-xs font-medium text-zinc-500">{"ФИО *"}</span>
                <input
                  data-testid="assignment-correction-full-name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  required
                />
              </label>

              <div data-testid="assignment-correction-org-cascade">
                <OrgScopeFilter
                  basePath={CORRECTION_BASE_PATH}
                  label="Группа подразделений *"
                  value={orgGroupId}
                  onChange={(groupId) => {
                    setOrgGroupId(groupId);
                    setOrgUnitId(null);
                  }}
                />
                <div className="mt-3">
                  <OrgUnitScopeFilter
                    basePath={CORRECTION_BASE_PATH}
                    label="Подразделение *"
                    allLabel="Выберите подразделение"
                    orgGroupId={orgGroupId}
                    value={orgUnitId}
                    unitOptions={orgUnitSelectOptions}
                    unitsLoading={orgUnitsLoading}
                    unitsError={orgUnitsError}
                    onChange={(unitId) => {
                      setOrgUnitId(unitId);
                    }}
                  />
                </div>
              </div>

              <div className="rounded-lg border border-blue-200 bg-blue-50/50 p-3 dark:border-blue-900 dark:bg-blue-950/20">
                <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-50">Исправить должность текущего назначения</h3>
                <p className="mt-2 text-xs text-zinc-500">Текущая должность</p>
                <p className="text-sm font-medium text-zinc-900 dark:text-zinc-50" data-testid="assignment-correction-current-position">
                  {details.position?.name || "Не указана"}{currentPositionId > 0 ? ` · №${currentPositionId}` : ""}
                </p>
                <label className="mt-3 grid gap-1">
                  <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300">Поиск по всему справочнику должностей</span>
                  <input
                    data-testid="assignment-correction-position-search"
                    value={positionSearch}
                    onChange={(e) => setPositionSearch(e.target.value)}
                    placeholder="Название или номер должности"
                    className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  />
                </label>
                <label className="mt-3 grid gap-1">
                <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300">Правильная должность</span>
                <select
                  data-testid="assignment-correction-position"
                  value={positionId != null ? String(positionId) : ""}
                  onChange={(e) => {
                    const parsed = e.target.value ? Number(e.target.value) : null;
                    setPositionId(
                      parsed != null && Number.isFinite(parsed) && parsed > 0 ? Math.trunc(parsed) : null,
                    );
                  }}
                  disabled={positionsLoading || !currentAssignmentId || !onSavePosition}
                  className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                >
                  <option value="">{positionsLoading ? "Загрузка…" : "Выберите должность"}</option>
                  {matchingPositions.map((option) => (
                    <option key={option.id} value={String(option.id)}>
                      {option.label}
                    </option>
                  ))}
                </select>
                </label>
                <label className="mt-3 grid gap-1">
                  <span className="text-xs font-medium text-zinc-600 dark:text-zinc-300">Причина исправления должности *</span>
                  <input
                    data-testid="assignment-correction-position-reason"
                    value={positionReason}
                    onChange={(e) => setPositionReason(e.target.value)}
                    className="rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  />
                </label>
                <button
                  type="button"
                  data-testid="assignment-correction-position-save"
                  disabled={saving || !onSavePosition || !currentAssignmentId || !positionId || positionId === currentPositionId || !positionReason.trim()}
                  onClick={() => {
                    if (onSavePosition && currentAssignmentId && positionId && currentPositionId && positionReason.trim()) {
                      void onSavePosition({ expected_assignment_id: currentAssignmentId, expected_position_id: currentPositionId, position_id: positionId, reason: positionReason.trim() });
                    }
                  }}
                  className="mt-3 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {saving ? "Сохранение…" : "Исправить должность"}
                </button>
                <p className="mt-2 text-xs text-zinc-500">Изменится только должность этого назначения. Кадровый приказ не создаётся.</p>
              </div>

              <div className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
                <label className="grid gap-1">
                  <span className="text-xs font-medium text-zinc-500">Тип</span>
                  <select
                    data-testid="assignment-correction-type"
                    value={manualTypeCode ?? ""}
                    onChange={e => setManualTypeCode(e.target.value ? Number(e.target.value) : null)}
                    disabled={saving || typeLoadError}
                    className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  >
                    <option value="">Из должности: {inheritedTypeName}</option>
                    {positionTypes.map(item => <option key={item.code} value={item.code}>{item.code} — {item.name}</option>)}
                  </select>
                </label>
                <p className="mt-1 text-xs text-zinc-500" data-testid="assignment-correction-type-source">
                  {manualTypeCode == null ? "Из должности" : "Указан вручную"}
                </p>
                <p className="mt-1 text-xs text-zinc-500">Тип сохраняется отдельно кнопкой «Сохранить тип».</p>
                {typeLoadError ? <p className="mt-1 text-xs text-red-600">Не удалось загрузить справочник типов.</p> : null}
                {onSaveType ? <div className="mt-2 flex flex-wrap gap-2">
                  <button type="button" data-testid="assignment-correction-type-save"
                    disabled={saving || typeLoadError || !details.active_assignment_id || manualTypeCode === (details.manual_type_code ?? null)}
                    onClick={() => void onSaveType(manualTypeCode)}
                    className="rounded border border-blue-600 px-3 py-1.5 text-sm text-blue-700 disabled:opacity-50">
                    Сохранить тип
                  </button>
                  <button type="button" data-testid="assignment-correction-type-reset"
                    disabled={saving || manualTypeCode == null}
                    onClick={() => {
                      setManualTypeCode(null);
                      if (details.manual_type_code != null) void onSaveType(null);
                    }}
                    className="rounded border border-zinc-300 px-3 py-1.5 text-sm disabled:opacity-50">
                    Вернуть тип из должности
                  </button>
                </div> : null}
              </div>

              <label className="grid gap-1">
                <span className="text-xs font-medium text-zinc-500">Статус *</span>
                <select
                  data-testid="assignment-correction-status"
                  value={status}
                  onChange={(e) => setStatus(e.target.value === "inactive" ? "inactive" : "active")}
                  className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                >
                  <option value="active">{"\u0420\u0430\u0431\u043e\u0442\u0430\u0435\u0442"}</option>
                  <option value="inactive">{"\u041d\u0435 \u0440\u0430\u0431\u043e\u0442\u0430\u0435\u0442"}</option>
                </select>
              </label>

              <label className="grid gap-1">
                <span className="text-xs font-medium text-zinc-500">Ставка *</span>
                <input
                  data-testid="assignment-correction-rate"
                  type="number"
                  min={0.01}
                  max={2}
                  step={0.01}
                  value={employmentRate}
                  onChange={(e) => setEmploymentRate(e.target.value)}
                  className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  required
                />
              </label>

              <div className="grid gap-3 sm:grid-cols-2">
                <label className="grid gap-1">
                  <span className="text-xs font-medium text-zinc-500">{"\u0414\u0430\u0442\u0430 \u043d\u0430\u0447\u0430\u043b\u0430"}</span>
                  <input
                    data-testid="assignment-correction-date-from"
                    type="date"
                    value={dateFrom}
                    onChange={(e) => setDateFrom(e.target.value)}
                    className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  />
                  <span className="text-xs text-zinc-500">{"\u041e\u0441\u0442\u0430\u0432\u044c\u0442\u0435 \u043f\u0443\u0441\u0442\u044b\u043c \u0434\u043b\u044f NULL"}</span>
                </label>
                <label className="grid gap-1">
                  <span className="text-xs font-medium text-zinc-500">{"\u0414\u0430\u0442\u0430 \u043e\u043a\u043e\u043d\u0447\u0430\u043d\u0438\u044f"}</span>
                  <input
                    data-testid="assignment-correction-date-to"
                    type="date"
                    value={dateTo}
                    onChange={(e) => setDateTo(e.target.value)}
                    className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  />
                  <span className="text-xs text-zinc-500">{"\u041e\u0441\u0442\u0430\u0432\u044c\u0442\u0435 \u043f\u0443\u0441\u0442\u044b\u043c \u0434\u043b\u044f NULL"}</span>
                </label>
              </div>

              <label className="grid gap-1">
                <span className="text-xs font-medium text-zinc-500">{"\u0414\u0430\u0442\u0430 \u043a\u043e\u0440\u0440\u0435\u043a\u0442\u0438\u0440\u043e\u0432\u043a\u0438 *"}</span>
                <input
                  data-testid="assignment-correction-effective-date"
                  type="date"
                  value={effectiveDate}
                  onChange={(e) => setEffectiveDate(e.target.value)}
                  className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  required
                />
              </label>

              <label className="grid gap-1">
                <span className="text-xs font-medium text-zinc-500">Причина *</span>
                <input
                  data-testid="assignment-correction-reason"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  required
                />
              </label>

              <label className="grid gap-1">
                <span className="text-xs font-medium text-zinc-500">{"\u041a\u043e\u043c\u043c\u0435\u043d\u0442\u0430\u0440\u0438\u0439 *"}</span>
                <textarea
                  data-testid="assignment-correction-comment"
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  rows={3}
                  className="rounded-lg border border-zinc-300 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
                  required
                />
              </label>
            </div>
          )}

          <div className="mt-auto flex justify-end gap-2 border-t border-zinc-200 pt-4 dark:border-zinc-800">
            {positionId != null && positionId !== currentPositionId ? (
              <p className="mr-auto self-center text-xs text-zinc-500">Должность сохраняется кнопкой «Исправить должность» выше.</p>
            ) : null}
            <button
              type="button"
              onClick={onClose}
              disabled={saving}
              className="rounded-lg border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
            >
              Отмена
            </button>
            <button
              type="submit"
              disabled={saving || !prefillDone || !fullName.trim() || (positionId != null && positionId !== currentPositionId)}
              data-testid="assignment-correction-submit"
              className="rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {saving ? "Сохранение…" : "Сохранить корректировку"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
