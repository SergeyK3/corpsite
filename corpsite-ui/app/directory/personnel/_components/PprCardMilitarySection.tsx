"use client";

import * as React from "react";
import PersonnelCardTable from "./PersonnelCardTable";

import IntakeMilitaryCombobox from "@/app/intake/_components/IntakeMilitaryCombobox";
import {
  applyPprMilitaryCompositionChange,
  getIntakeMilitaryRankOptions,
  inferIntakeMilitaryCompositionFromRank,
  INTAKE_MILITARY_COMPOSITION_CATALOG,
  normalizeIntakeMilitaryComposition,
} from "@/lib/militaryDictionary";
import {
  createMilitaryService,
  newPprCommandId,
  supersedeMilitaryService,
  voidMilitaryService,
  type PprMilitaryServiceRoute,
} from "../_lib/pprCommandApi.client";
import {
  formatPprDate,
  isPprDisplayValue,
  mapPprMutationError,
  militaryRecordKindLabel,
  obligationStatusLabel,
  personnelCompositionLabel,
  registrationStatusLabel,
} from "../_lib/pprCardPresentation";
import {
  buildMilitaryServiceRecordPayload,
  isStaleMutationError,
  militaryRecordToFormState,
  MILITARY_CREATE_BLOCKED_WHEN_ACTIVE_MESSAGE,
  validateMilitaryServiceFormForSubmit,
  type MilitaryServiceFormState,
} from "../_lib/pprMilitaryServiceForm";
import { sanitizeMilitarySpecialtyCodeInput } from "@/lib/militarySpecialtyCode";
import type {
  PprMilitaryRecordDetailsResponse,
  PprMilitaryRecordResponse,
} from "../_lib/pprQueryTypes";
import {
  PPR_MILITARY_RECORD_KIND_NOT_APPLICABLE,
  PPR_MILITARY_RECORD_KIND_REGISTRATION,
} from "../_lib/pprQueryTypes";

type Props = {
  active: PprMilitaryRecordResponse[];
  superseded: PprMilitaryRecordResponse[];
  voided: PprMilitaryRecordResponse[];
  route: PprMilitaryServiceRoute;
  editable?: boolean;
  onMutated?: () => void | Promise<void>;
};

type RecordFormState = MilitaryServiceFormState;

export const EMPTY_MILITARY_FORM: RecordFormState = {
  record_kind: PPR_MILITARY_RECORD_KIND_REGISTRATION,
  obligation_status: "",
  registration_category: "",
  military_rank: "",
  military_specialty_code: "",
  personnel_composition: "",
  fitness_category: "",
  registration_status: "",
  commissariat_name: "",
  registered_at: "",
  deregistered_at: "",
  military_id_book_series: "",
  military_id_book_number: "",
  registration_certificate_series: "",
  registration_certificate_number: "",
  notes: "",
};

const RESTRICTED_FIELD_SPECS = [
  { key: "military_id_book_series", label: "Серия военного билета" },
  { key: "military_id_book_number", label: "Номер военного билета" },
  { key: "registration_certificate_series", label: "Серия справки" },
  { key: "registration_certificate_number", label: "Номер справки" },
] as const;

function StaleRefreshAction({
  testId,
  onRefresh,
}: {
  testId: string;
  onRefresh?: () => void | Promise<void>;
}) {
  if (!onRefresh) return null;
  return (
    <button
      type="button"
      className="mt-2 text-sm underline-offset-2 hover:underline"
      onClick={() => void onRefresh()}
      data-testid={testId}
    >
      Обновить данные
    </button>
  );
}

function restrictedFieldValue(
  record: PprMilitaryRecordResponse,
  key: (typeof RESTRICTED_FIELD_SPECS)[number]["key"],
): string | null | undefined {
  if (!(key in record)) return undefined;
  return (record as PprMilitaryRecordDetailsResponse)[key];
}

function MilitaryRecordCard({ record }: { record: PprMilitaryRecordResponse }) {
  const title =
    record.record_kind === PPR_MILITARY_RECORD_KIND_REGISTRATION
      ? record.military_rank || militaryRecordKindLabel(record.record_kind)
      : militaryRecordKindLabel(record.record_kind);

  const fieldRows: Array<{ label: string; value: string }> = [];

  const pushField = (label: string, value: string | null | undefined, formatter?: (v: string) => string) => {
    if (!isPprDisplayValue(value)) return;
    fieldRows.push({ label, value: formatter ? formatter(value as string) : (value as string) });
  };

  pushField("Вид", record.record_kind, militaryRecordKindLabel);
  pushField("Воинская обязанность", record.obligation_status, obligationStatusLabel);
  pushField("Категория учёта", record.registration_category);
  pushField(
    "Состав",
    record.personnel_composition ||
      (record.military_rank ? inferIntakeMilitaryCompositionFromRank(record.military_rank) : null),
    personnelCompositionLabel,
  );
  pushField("Воинское звание", record.military_rank);
  pushField("Статус учёта", record.registration_status, registrationStatusLabel);
  pushField("Категория годности", record.fitness_category);
  pushField("Номер ВУС", record.military_specialty_code);
  pushField("Военкомат", record.commissariat_name);
  pushField("Дата постановки на учёт", record.registered_at, (value) => formatPprDate(value, "day"));
  pushField("Дата снятия с учёта", record.deregistered_at, (value) => formatPprDate(value, "day"));

  for (const spec of RESTRICTED_FIELD_SPECS) {
    pushField(spec.label, restrictedFieldValue(record, spec.key));
  }

  pushField("Примечание", record.notes);
  pushField("Статус", record.lifecycle_status);

  return (
    <div
      className="rounded-lg border border-zinc-200 px-3 py-2 text-sm dark:border-zinc-800"
      data-testid={`military-record-${record.record_id ?? "unknown"}`}
    >
      <div className="font-medium text-zinc-900 dark:text-zinc-50">{title}</div>
      {fieldRows.length > 0 ? (
        <dl className="mt-2 grid gap-1 text-xs text-zinc-600 dark:text-zinc-400 sm:grid-cols-2">
          {fieldRows.map((row) => (
            <div key={`${record.record_id ?? "unknown"}-${row.label}`}>
              <dt className="inline">{row.label}: </dt>
              <dd className="inline">{row.value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

function MilitaryRecordsTable({ records, actions }: { records: PprMilitaryRecordResponse[];
  actions?: (record: PprMilitaryRecordResponse) => React.ReactNode }) {
  return <PersonnelCardTable columns={["Вид", "Воинская обязанность", "Категория учёта", "Состав", "Звание", "Статус учёта", "Годность", "ВУС", "Военкомат", "Постановка", "Снятие", "Документы и примечание", "Статус"]}
    rows={records.map((record, index) => ({ key: record.record_id ?? index, testId: `military-record-${record.record_id ?? "unknown"}`,
      cells: [militaryRecordKindLabel(record.record_kind), obligationStatusLabel(record.obligation_status),
        record.registration_category || "—", personnelCompositionLabel(record.personnel_composition ||
          (record.military_rank ? inferIntakeMilitaryCompositionFromRank(record.military_rank) : "")),
        record.military_rank || "—", registrationStatusLabel(record.registration_status), record.fitness_category || "—",
        record.military_specialty_code || "—", record.commissariat_name || "—",
        record.registered_at ? formatPprDate(record.registered_at, "day") : "—",
        record.deregistered_at ? formatPprDate(record.deregistered_at, "day") : "—",
        <div key="details">{RESTRICTED_FIELD_SPECS.map((spec) => {
          const value = restrictedFieldValue(record, spec.key); return isPprDisplayValue(value) ? <p key={spec.key}>{spec.label}: {value}</p> : null;
        })}{record.notes && <p>{record.notes}</p>}</div>, record.lifecycle_status],
      actions: actions?.(record) }))} empty="Нет действующей записи." actionColumn={Boolean(actions)} testId="ppr-military-records-table" />;
}

function CollapsibleGroup({
  title,
  records,
  defaultOpen = false,
}: {
  title: string;
  records: PprMilitaryRecordResponse[];
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = React.useState(defaultOpen);
  if (records.length === 0) return null;
  return (
    <div className="space-y-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="text-sm font-medium text-zinc-700 underline-offset-2 hover:underline dark:text-zinc-300"
        aria-expanded={open}
      >
        {title} ({records.length})
      </button>
      {open ? (
        <MilitaryRecordsTable records={records} />
      ) : null}
    </div>
  );
}

export function MilitaryRecordFormFields({
  form,
  onChange,
}: {
  form: RecordFormState;
  onChange: (next: RecordFormState) => void;
}) {
  const composition = normalizeIntakeMilitaryComposition(form.personnel_composition);
  const rankOptions = React.useMemo(
    () => getIntakeMilitaryRankOptions(composition),
    [composition],
  );

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="block text-sm sm:col-span-2">
        <span className="mb-1 block text-zinc-700 dark:text-zinc-300">Вид записи</span>
        <select
          className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          value={form.record_kind}
          onChange={(e) => onChange({ ...form, record_kind: e.target.value })}
          data-testid="military-form-kind"
        >
          <option value={PPR_MILITARY_RECORD_KIND_REGISTRATION}>Сведения о воинском учёте</option>
          <option value={PPR_MILITARY_RECORD_KIND_NOT_APPLICABLE}>Не подлежит воинскому учёту</option>
        </select>
      </label>

      {form.record_kind === PPR_MILITARY_RECORD_KIND_REGISTRATION ? (
        <>
          <label className="block text-sm">
            <span className="mb-1 block">Воинская обязанность</span>
            <select
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.obligation_status}
              onChange={(e) => onChange({ ...form, obligation_status: e.target.value })}
              data-testid="military-form-obligation"
            >
              <option value="">—</option>
              <option value="liable">Военнообязанный</option>
              <option value="not_liable">Не военнообязанный</option>
              <option value="exempt">Освобождён</option>
              <option value="unknown">Не определено</option>
            </select>
          </label>
          <label className="block text-sm">
            <span className="mb-1 block">Категория учёта</span>
            <select
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.registration_category}
              onChange={(e) => onChange({ ...form, registration_category: e.target.value })}
              data-testid="military-form-category"
            >
              <option value="">—</option>
              <option value="I">I</option>
              <option value="II">II</option>
              <option value="III">III</option>
              <option value="IV">IV</option>
              <option value="V">V</option>
              <option value="other">Иная</option>
            </select>
          </label>
          <div className="block text-sm">
            <IntakeMilitaryCombobox
              label="Состав"
              value={composition}
              onChange={(nextComposition) =>
                onChange({
                  ...form,
                  ...applyPprMilitaryCompositionChange(nextComposition, form.military_rank),
                })
              }
              options={INTAKE_MILITARY_COMPOSITION_CATALOG}
              testId="military-form-composition"
            />
          </div>
          <div className="block text-sm">
            <IntakeMilitaryCombobox
              label="Воинское звание"
              value={form.military_rank}
              onChange={(nextRank) => onChange({ ...form, military_rank: nextRank })}
              options={rankOptions}
              disabled={!composition}
              allowFreeText={composition === "other"}
              emptyHint="Сначала выберите состав"
              testId="military-form-rank"
            />
          </div>
          <label className="block text-sm">
            <span className="mb-1 block">Статус учёта</span>
            <select
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.registration_status}
              onChange={(e) => onChange({ ...form, registration_status: e.target.value })}
              data-testid="military-form-status"
            >
              <option value="">—</option>
              <option value="registered">Состоит на учёте</option>
              <option value="deregistered">Снят с учёта</option>
              <option value="reserved">В запасе</option>
              <option value="deferment">Отсрочка</option>
              <option value="unknown">Не определено</option>
            </select>
          </label>
          <label className="block text-sm">
            <span className="mb-1 block">Категория годности</span>
            <input
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.fitness_category}
              onChange={(e) => onChange({ ...form, fitness_category: e.target.value })}
              data-testid="military-form-fitness"
            />
          </label>
          <label className="block text-sm">
            <span className="mb-1 block">Номер ВУС</span>
            <input
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.military_specialty_code}
              onChange={(e) =>
                onChange({
                  ...form,
                  military_specialty_code: sanitizeMilitarySpecialtyCodeInput(e.target.value),
                })
              }
              inputMode="numeric"
              autoComplete="off"
              maxLength={7}
              data-testid="military-form-specialty-code"
            />
          </label>
          <label className="block text-sm sm:col-span-2">
            <span className="mb-1 block">Военкомат</span>
            <input
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.commissariat_name}
              onChange={(e) => onChange({ ...form, commissariat_name: e.target.value })}
              data-testid="military-form-commissariat"
            />
          </label>
          <label className="block text-sm">
            <span className="mb-1 block">Дата постановки на учёт</span>
            <input
              type="date"
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.registered_at}
              onChange={(e) => onChange({ ...form, registered_at: e.target.value })}
              data-testid="military-form-registered"
            />
          </label>
          <label className="block text-sm">
            <span className="mb-1 block">Дата снятия с учёта</span>
            <input
              type="date"
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.deregistered_at}
              onChange={(e) => onChange({ ...form, deregistered_at: e.target.value })}
              data-testid="military-form-deregistered"
            />
          </label>
          <label className="block text-sm sm:col-span-2">
            <span className="mb-1 block">Примечание</span>
            <textarea
              className="min-h-16 w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={form.notes}
              onChange={(e) => onChange({ ...form, notes: e.target.value })}
              data-testid="military-form-notes"
            />
          </label>
        </>
      ) : (
        <label className="block text-sm sm:col-span-2">
          <span className="mb-1 block">Примечание (необязательно)</span>
          <textarea
            className="min-h-16 w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            value={form.notes}
            onChange={(e) => onChange({ ...form, notes: e.target.value })}
            data-testid="military-form-notes"
          />
        </label>
      )}
    </div>
  );
}

export default function PprCardMilitarySection({
  active,
  superseded,
  voided,
  route,
  editable = false,
  onMutated,
}: Props) {
  const [showCreate, setShowCreate] = React.useState(false);
  const [createForm, setCreateForm] = React.useState<RecordFormState>(EMPTY_MILITARY_FORM);
  const [createLoading, setCreateLoading] = React.useState(false);
  const [createError, setCreateError] = React.useState<string | null>(null);
  const [createSuccess, setCreateSuccess] = React.useState<string | null>(null);
  const [createStaleConflict, setCreateStaleConflict] = React.useState(false);

  const [voidTarget, setVoidTarget] = React.useState<PprMilitaryRecordResponse | null>(null);
  const [voidReason, setVoidReason] = React.useState("");
  const [voidLoading, setVoidLoading] = React.useState(false);
  const [voidError, setVoidError] = React.useState<string | null>(null);
  const [voidStaleConflict, setVoidStaleConflict] = React.useState(false);

  const [supersedeTarget, setSupersedeTarget] = React.useState<PprMilitaryRecordResponse | null>(null);
  const [supersedeForm, setSupersedeForm] = React.useState<RecordFormState>(EMPTY_MILITARY_FORM);
  const [supersedeLoading, setSupersedeLoading] = React.useState(false);
  const [supersedeError, setSupersedeError] = React.useState<string | null>(null);
  const [supersedeSuccess, setSupersedeSuccess] = React.useState<string | null>(null);
  const [supersedeStaleConflict, setSupersedeStaleConflict] = React.useState(false);

  const hasActiveRecord = active.length > 0;

  const createCommandIdRef = React.useRef<string | null>(null);
  const voidCommandIdRef = React.useRef<string | null>(null);
  const supersedeCommandIdRef = React.useRef<string | null>(null);

  function openSupersedeForm(record: PprMilitaryRecordResponse) {
    setSupersedeTarget(record);
    setSupersedeForm(militaryRecordToFormState(record));
    setSupersedeError(null);
    setSupersedeSuccess(null);
    setSupersedeStaleConflict(false);
    setShowCreate(false);
    setCreateError(null);
    setCreateSuccess(null);
    setVoidTarget(null);
  }

  async function handleCreateSubmit() {
    if (createLoading) return;
    if (hasActiveRecord) {
      setCreateError(MILITARY_CREATE_BLOCKED_WHEN_ACTIVE_MESSAGE);
      setCreateSuccess(null);
      return;
    }
    const validation = validateMilitaryServiceFormForSubmit(createForm);
    if (!validation.ok) {
      setCreateError(validation.message);
      setCreateSuccess(null);
      return;
    }
    setCreateLoading(true);
    setCreateError(null);
    setCreateSuccess(null);
    setCreateStaleConflict(false);
    const commandId = createCommandIdRef.current ?? newPprCommandId();
    createCommandIdRef.current = commandId;
    try {
      await createMilitaryService(route, {
        command_id: commandId,
        record: buildMilitaryServiceRecordPayload(createForm),
      });
      createCommandIdRef.current = null;
      setCreateSuccess("Запись добавлена.");
      setCreateForm(EMPTY_MILITARY_FORM);
      setShowCreate(false);
      await onMutated?.();
    } catch (e) {
      createCommandIdRef.current = null;
      setCreateStaleConflict(isStaleMutationError(e));
      setCreateError(mapPprMutationError(e));
    } finally {
      setCreateLoading(false);
    }
  }

  async function handleVoidSubmit() {
    if (voidLoading || !voidTarget?.record_id || !voidTarget.updated_at) return;
    setVoidLoading(true);
    setVoidError(null);
    setVoidStaleConflict(false);
    const commandId = voidCommandIdRef.current ?? newPprCommandId();
    voidCommandIdRef.current = commandId;
    try {
      await voidMilitaryService(route, voidTarget.record_id, {
        command_id: commandId,
        reason: voidReason.trim(),
        expected_updated_at: voidTarget.updated_at,
      });
      voidCommandIdRef.current = null;
      setVoidTarget(null);
      setVoidReason("");
      await onMutated?.();
    } catch (e) {
      voidCommandIdRef.current = null;
      setVoidStaleConflict(isStaleMutationError(e));
      setVoidError(mapPprMutationError(e));
    } finally {
      setVoidLoading(false);
    }
  }

  async function handleSupersedeSubmit() {
    if (supersedeLoading || !supersedeTarget?.record_id || !supersedeTarget.updated_at) return;
    const validation = validateMilitaryServiceFormForSubmit(supersedeForm);
    if (!validation.ok) {
      setSupersedeError(validation.message);
      return;
    }
    setSupersedeLoading(true);
    setSupersedeError(null);
    setSupersedeSuccess(null);
    setSupersedeStaleConflict(false);
    const commandId = supersedeCommandIdRef.current ?? newPprCommandId();
    supersedeCommandIdRef.current = commandId;
    try {
      await supersedeMilitaryService(route, supersedeTarget.record_id, {
        command_id: commandId,
        expected_updated_at: supersedeTarget.updated_at,
        replacement: buildMilitaryServiceRecordPayload(supersedeForm),
      });
      supersedeCommandIdRef.current = null;
      setSupersedeSuccess("Запись сохранена.");
      setSupersedeTarget(null);
      setSupersedeForm(EMPTY_MILITARY_FORM);
      await onMutated?.();
    } catch (e) {
      supersedeCommandIdRef.current = null;
      setSupersedeStaleConflict(isStaleMutationError(e));
      setSupersedeError(mapPprMutationError(e));
    } finally {
      setSupersedeLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      {editable ? (
        <div className="flex flex-wrap items-center gap-2">
          {!hasActiveRecord ? (
            <button
              type="button"
              className="rounded border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
              onClick={() => {
                setShowCreate((v) => !v);
                setCreateError(null);
                setCreateSuccess(null);
              }}
              data-testid="military-create-btn"
            >
              {showCreate ? "Скрыть форму" : "Добавить запись"}
            </button>
          ) : (
            <p className="text-sm text-zinc-500" data-testid="military-edit-hint">
              Для изменения действующей записи нажмите «Изменить».
            </p>
          )}
        </div>
      ) : null}

      {showCreate && editable ? (
        <div className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800" data-testid="military-create-form">
          <MilitaryRecordFormFields form={createForm} onChange={setCreateForm} />
          {createError ? (
            <p className="mt-2 text-sm text-red-600 dark:text-red-400" data-testid="military-create-error">
              {createError}
            </p>
          ) : null}
          {createStaleConflict ? (
            <StaleRefreshAction testId="military-create-refresh" onRefresh={onMutated} />
          ) : null}
          {createSuccess ? (
            <p className="mt-2 text-sm text-green-700 dark:text-green-400" data-testid="military-create-success">
              {createSuccess}
            </p>
          ) : null}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              className="rounded border border-zinc-900 bg-zinc-900 px-3 py-1.5 text-sm text-white disabled:opacity-50 dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-900"
              disabled={createLoading}
              onClick={() => void handleCreateSubmit()}
              data-testid="military-create-submit"
            >
              {createLoading ? "Сохранение…" : "Сохранить"}
            </button>
          </div>
        </div>
      ) : null}

      <div className="space-y-2">
        <h3 className="text-sm font-semibold text-zinc-800 dark:text-zinc-200">Действующая запись</h3>
        <MilitaryRecordsTable records={active} actions={editable ? (record) => record.record_id != null ? <>
          <button type="button" className="rounded border px-2 py-1 text-xs" data-testid={`military-edit-btn-${record.record_id}`}
            onClick={() => openSupersedeForm(record)}>Изменить</button>
          <button type="button" className="rounded border px-2 py-1 text-xs" data-testid={`military-void-btn-${record.record_id}`}
            onClick={() => { if (!window.confirm(`Аннулировать запись «${record.military_rank || record.record_id}»?`)) return;
              setVoidTarget(record); setVoidReason(""); setVoidError(null); }}>Удалить</button>
        </> : null : undefined} />
      </div>

      <CollapsibleGroup title="История замен" records={superseded} />
      <CollapsibleGroup title="Аннулированные записи" records={voided} />

      {voidTarget ? (
        <div
          className="rounded-lg border border-amber-200 bg-amber-50 p-3 dark:border-amber-900/50 dark:bg-amber-950/20"
          data-testid="military-void-form"
        >
          <p className="text-sm font-medium">Аннулирование записи #{voidTarget.record_id}</p>
          <label className="mt-2 block text-sm">
            <span className="mb-1 block">Причина</span>
            <input
              className="w-full rounded border border-zinc-300 px-2 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
              value={voidReason}
              onChange={(e) => setVoidReason(e.target.value)}
              data-testid="military-void-reason"
            />
          </label>
          {voidError ? (
            <p className="mt-2 text-sm text-red-600 dark:text-red-400" data-testid="military-void-error">
              {voidError}
            </p>
          ) : null}
          {voidStaleConflict ? (
            <StaleRefreshAction testId="military-void-refresh" onRefresh={onMutated} />
          ) : null}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              className="rounded border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
              disabled={voidLoading || !voidReason.trim()}
              onClick={() => void handleVoidSubmit()}
              data-testid="military-void-submit"
            >
              {voidLoading ? "Аннулирование…" : "Подтвердить"}
            </button>
            <button
              type="button"
              className="rounded border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
              onClick={() => setVoidTarget(null)}
            >
              Отмена
            </button>
          </div>
        </div>
      ) : null}

      {supersedeTarget ? (
        <div
          className="rounded-lg border border-blue-200 bg-blue-50 p-3 dark:border-blue-900/50 dark:bg-blue-950/20"
          data-testid="military-supersede-form"
        >
          <p className="text-sm font-medium">Изменение записи #{supersedeTarget.record_id}</p>
          <div className="mt-2">
            <MilitaryRecordFormFields form={supersedeForm} onChange={setSupersedeForm} />
          </div>
          {supersedeError ? (
            <p className="mt-2 text-sm text-red-600 dark:text-red-400" data-testid="military-supersede-error">
              {supersedeError}
            </p>
          ) : null}
          {supersedeStaleConflict ? (
            <StaleRefreshAction testId="military-supersede-refresh" onRefresh={onMutated} />
          ) : null}
          {supersedeSuccess ? (
            <p className="mt-2 text-sm text-green-700 dark:text-green-400" data-testid="military-supersede-success">
              {supersedeSuccess}
            </p>
          ) : null}
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              className="rounded border border-zinc-900 bg-zinc-900 px-3 py-1.5 text-sm text-white disabled:opacity-50 dark:border-zinc-100 dark:bg-zinc-100 dark:text-zinc-900"
              disabled={supersedeLoading}
              onClick={() => void handleSupersedeSubmit()}
              data-testid="military-supersede-submit"
            >
              {supersedeLoading ? "Сохранение…" : "Сохранить"}
            </button>
            <button
              type="button"
              className="rounded border border-zinc-300 px-3 py-1.5 text-sm dark:border-zinc-700"
              onClick={() => {
                setSupersedeTarget(null);
                setSupersedeForm(EMPTY_MILITARY_FORM);
                setSupersedeError(null);
                setSupersedeSuccess(null);
              }}
            >
              Отмена
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
