"use client";

import * as React from "react";

import { downloadArchiveReviewAttachment, getArchiveReviewCommentAuthor, getArchiveReviewRow, listArchiveControlPeriodicities, listArchiveControllerCandidates, listArchiveUnitCandidates, mapOoApiError, returnArchiveReviewRow, saveArchiveReviewCard } from "../_lib/api";
import type {
  ArchiveControllerCandidate,
  ArchiveInitialReviewState,
  ArchiveReviewDetail,
  ArchiveReviewOutcome,
} from "../_lib/types";

const OUTCOMES: Array<{ value: ArchiveReviewOutcome; label: string }> = [
  { value: "CONFIRMED", label: "Приказ нашей организации подтверждён" },
  { value: "NEEDS_CLARIFICATION", label: "Требуется дополнительное уточнение" },
  { value: "DRAFT_ORDER", label: "Проект или предварительная версия приказа" },
  { value: "ORDER_ANNEX", label: "Приложение к приказу" },
  { value: "SUPPORTING_DOCUMENT", label: "Внешний приказ, основание или сопроводительный документ" },
  { value: "DUPLICATE", label: "Дубль" },
  { value: "NOT_AN_ORDER", label: "Документ не относится к приказам" },
];

const OUTCOME_HINTS: Partial<Record<ArchiveReviewOutcome, string>> = {
  CONFIRMED: "Подтверждайте только приказ, изданный нашей организацией. Приказ или распоряжение вышестоящей организации выберите как сопроводительный документ.",
  DRAFT_ORDER: "Укажите, почему файл признан проектом или предварительной версией.",
  ORDER_ANNEX: "По возможности укажите приказ, к которому относится приложение.",
  SUPPORTING_DOCUMENT: "Укажите вид основания или сопроводительного документа.",
  DUPLICATE: "Укажите дублирующую запись.",
  NOT_AN_ORDER: "Объясните, почему документ не относится к приказам.",
};

const MIN_ORDER_DATE = "1900-01-01";
const MAX_ORDER_DATE = "2100-12-31";

function validConfirmedOrderDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value < MIN_ORDER_DATE || value > MAX_ORDER_DATE) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

const INITIAL_REVIEW_STATE_LABELS: Record<ArchiveInitialReviewState, string> = {
  NEEDS_REQUISITES: "Требуется уточнить номер или дату",
  REQUISITES_PRECONFIRMED: "Реквизиты предварительно подтверждены",
  NEEDS_DOCUMENT_TYPE: "Требуется проверить тип документа",
  POSSIBLE_NON_ORDER: "Возможно, не является приказом",
};

type FormState = {
  outcome: "" | ArchiveReviewOutcome;
  documentType: string;
  orderNumber: string;
  orderDate: string;
  clarifiedNumber: string;
  clarifiedDate: string;
  subject: string;
  comment: string;
};

export default function ArchiveReviewDialog({
  rowId,
  canReview,
  reviewerName = "Текущий пользователь",
  onClose,
  onSaved,
  onReturned,
}: {
  rowId: number;
  canReview: boolean;
  reviewerName?: string;
  onClose: () => void;
  onSaved: (detail: ArchiveReviewDetail) => void;
  onReturned?: (detail: ArchiveReviewDetail) => void;
}) {
  const [detail, setDetail] = React.useState<ArchiveReviewDetail | null>(null);
  const [form, setForm] = React.useState<FormState | null>(null);
  const [initialForm, setInitialForm] = React.useState<FormState | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [validation, setValidation] = React.useState<string | null>(null);
  const [discardConfirmationOpen, setDiscardConfirmationOpen] = React.useState(false);
  const [returnOpen, setReturnOpen] = React.useState(false);
  const [returnReason, setReturnReason] = React.useState("");
  const [periodOptions, setPeriodOptions] = React.useState<Array<{ code: string; label_ru: string }>>([]);
  const [controllerOptions, setControllerOptions] = React.useState<ArchiveControllerCandidate[]>([]);
  const [unitOptions, setUnitOptions] = React.useState<Array<{ unit_id: number; name: string }>>([]);
  const [controllers, setControllers] = React.useState<Array<{ controller_key: string; periodicity_code: string | null }>>([]);
  const [initialControllers, setInitialControllers] = React.useState("");
  const [controlPeriods, setControlPeriods] = React.useState<Record<number, string>>({});
  const [initialControlPeriods, setInitialControlPeriods] = React.useState("");
  const [unitIdsToAdd, setUnitIdsToAdd] = React.useState<number[]>([]);
  const [linkIdsToRemove, setLinkIdsToRemove] = React.useState<number[]>([]);
  const [selectedUnit, setSelectedUnit] = React.useState("");
  const [files, setFiles] = React.useState<File[]>([]);
  const [commentAuthor, setCommentAuthor] = React.useState<{ author_name: string; author_position: string | null } | null>(null);

  React.useEffect(() => {
    let active = true;
    setDetail(null);
    setForm(null);
    setInitialForm(null);
    setLoading(true);
    setError(null);
    setValidation(null);
    setDiscardConfirmationOpen(false);
    setReturnOpen(false);
    setReturnReason("");
    setCommentAuthor(null);
    setControllers([]); setControlPeriods({}); setUnitIdsToAdd([]); setLinkIdsToRemove([]); setFiles([]);
    Promise.all([getArchiveReviewRow(rowId), canReview ? getArchiveReviewCommentAuthor() : Promise.resolve(null)])
      .then(([value, author]) => {
        if (!active) return;
        const next: FormState = {
          outcome: value.review_outcome ?? "",
          documentType: value.confirmed_document_type ?? "",
          orderNumber: value.confirmed_order_number ?? "",
          orderDate: value.confirmed_order_date ?? "",
          clarifiedNumber: value.clarified_order_number ?? "",
          clarifiedDate: value.clarified_order_date ?? "",
          subject: value.subject ?? "",
          comment: value.review_comment ?? "",
        };
        setDetail(value);
        setCommentAuthor(author);
        const savedControllers = (value.controllers ?? []).map((item) => ({ controller_key: item.controller_key, periodicity_code: item.periodicity_code }));
        setControllers(savedControllers); setInitialControllers(JSON.stringify(savedControllers));
        const periods = Object.fromEntries((value.controls ?? []).map((item) => [item.source_record_id, item.periodicity_code ?? ""]));
        setControlPeriods(periods); setInitialControlPeriods(JSON.stringify(periods));
        setForm(next);
        setInitialForm(next);
      })
      .catch((reason) => {
        if (active) setError(errorMessage(reason, "Не удалось загрузить запись архива"));
      })
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [rowId, canReview]);

  React.useEffect(() => {
    if (!canReview) return;
    Promise.all([listArchiveControlPeriodicities(), listArchiveControllerCandidates(), listArchiveUnitCandidates()])
      .then(([periods, candidates, units]) => { setPeriodOptions(periods); setControllerOptions(candidates); setUnitOptions(units); })
      .catch((reason) => setError(errorMessage(reason, "Не удалось загрузить справочники карточки")));
  }, [canReview]);

  const dirty = hasUnsavedReviewChanges(form, initialForm) || JSON.stringify(controllers) !== initialControllers
    || JSON.stringify(controlPeriods) !== initialControlPeriods || unitIdsToAdd.length > 0
    || linkIdsToRemove.length > 0 || files.length > 0;
  const returnDirty = returnOpen && Boolean(returnReason.trim());
  const completed = detail?.review_outcome != null && detail.review_outcome !== "NEEDS_CLARIFICATION";
  const editable = canReview && detail != null && !completed;
  const availableOutcomes = OUTCOMES;
  const showConfirmedFields = form?.outcome === "CONFIRMED";
  const showClarifiedFields = form?.outcome === "NEEDS_CLARIFICATION";
  const showComment = Boolean(form?.outcome);

  React.useEffect(() => {
    const beforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty && !returnDirty) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty, returnDirty]);

  function requestClose() {
    if ((editable && dirty) || returnDirty) {
      setDiscardConfirmationOpen(true);
      return;
    }
    onClose();
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!editable || !detail || !form || !form.outcome) return;
    if (
      form.outcome === "CONFIRMED" &&
      (!form.documentType.trim() || !form.orderNumber.trim() || !form.orderDate || !form.subject.trim())
    ) {
      setValidation("Для подтверждения обязательны тип документа, номер, дата и предмет.");
      return;
    }
    if (form.outcome === "CONFIRMED" && !validConfirmedOrderDate(form.orderDate)) {
      setValidation("Дата приказа должна быть корректной и находиться в пределах 1900–2100 годов.");
      return;
    }
    if (showClarifiedFields && form.clarifiedDate && !validConfirmedOrderDate(form.clarifiedDate)) {
      setValidation("Уточнённая дата должна быть корректной и находиться в пределах 1900–2100 годов.");
      return;
    }
    if (form.outcome !== "CONFIRMED" && !form.comment.trim()) {
      setValidation("Для выбранного решения обязателен комментарий проверяющего.");
      return;
    }
    if (form.subject !== initialForm?.subject && !form.subject.trim()) {
      setValidation("Уточнённое название приказа не может быть пустым.");
      return;
    }
    if (controllers.some((item) => !item.controller_key) || new Set(controllers.map((item) => item.controller_key)).size !== controllers.length) {
      setValidation("Выберите разных контролёров для всех строк контроля.");
      return;
    }
    if (files.length > 5 || files.some((file) => !file.name.toLowerCase().endsWith(".docx") || file.size > 10 * 1024 * 1024)) {
      setValidation("Можно загрузить до пяти файлов .docx размером до 10 МБ каждый.");
      return;
    }
    setValidation(null);
    setError(null);
    setSaving(true);
    try {
      const saved = await saveArchiveReviewCard(rowId, {
        expected_version: detail.version,
        review_outcome: form.outcome,
        confirmed_document_type: showConfirmedFields ? form.documentType.trim() || null : null,
        confirmed_order_number: showConfirmedFields ? form.orderNumber.trim() || null : null,
        confirmed_order_date: showConfirmedFields ? form.orderDate || null : null,
        clarified_order_number: showClarifiedFields ? form.clarifiedNumber.trim() || null : null,
        clarified_order_date: showClarifiedFields ? form.clarifiedDate || null : null,
        confirmed_subject: showConfirmedFields ? form.subject.trim() || null : null,
        clarified_subject: form.subject.trim() || null,
        review_comment: form.comment.trim() || null,
        unit_ids_to_add: unitIdsToAdd,
        unit_link_ids_to_remove: linkIdsToRemove,
        control_periodicities: (detail.controls ?? []).map((item) => ({
          source_record_id: item.source_record_id, periodicity_code: controlPeriods[item.source_record_id] || null,
        })),
        controllers,
      }, files);
      setInitialForm(form);
      onSaved(saved);
    } catch (reason) {
      setError(errorMessage(reason, "Не удалось сохранить результат проверки"));
    } finally {
      setSaving(false);
    }
  }

  async function submitReturn() {
    if (!canReview || !completed || !detail || saving) return;
    const reason = returnReason.trim();
    if (!reason) {
      setValidation("Укажите причину возврата на проверку.");
      return;
    }
    setSaving(true);
    setValidation(null);
    setError(null);
    try {
      const returned = await returnArchiveReviewRow(rowId, { expected_version: detail.version, reason });
      if (onReturned) onReturned(returned);
      else onSaved(returned);
    } catch (failure) {
      setError(errorMessage(failure, "Не удалось вернуть запись на проверку"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && requestClose()}>
      <div className="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-950" role="dialog" aria-modal="true" aria-labelledby="archive-review-dialog-title">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="archive-review-dialog-title" className="text-lg font-semibold">
              {editable ? "Проверка записи архива" : "Просмотр записи архива"}
            </h2>
            {detail ? <p className="text-sm text-zinc-500">Excel-строка {detail.excel_row} · версия {detail.version}</p> : null}
          </div>
          <button type="button" autoFocus aria-label="Закрыть карточку" className="rounded-md border px-3 py-1" onClick={requestClose}>Закрыть</button>
        </div>

        {loading ? <p className="py-8 text-center text-sm text-zinc-500">Загрузка карточки…</p> : null}
        {error ? <p className="mt-4 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800" role="alert">{error}</p> : null}
        {detail && form ? (
          <form className="mt-4 space-y-5" onSubmit={submit}>
            <fieldset className="grid min-w-0 grid-cols-1 gap-3 rounded-lg border p-4 sm:grid-cols-2">
              <legend className="px-1 font-medium">Исходные данные</legend>
              <ReadOnly label="Раздел архива" value={detail.archive_section} />
              <ReadOnly label="Имя файла" value={detail.file_name} />
              <ReadOnly label="Исходный статус" value={detail.source_status} />
              <ReadOnly label="Тип документа" value={detail.source_document_type} />
              <ReadOnly label="Номер" value={detail.order_number} />
              <ReadOnly label="Дата" value={detail.order_date} />
              <ReadOnly label="Исходное название приказа" value={detail.source_subject ?? detail.subject} />
              {editable ? <TextField label="Уточнённое название приказа" value={form.subject} maxLength={1000} onChange={(subject) => setForm({ ...form, subject })} /> : <ReadOnly label="Уточнённое название приказа" value={detail.subject} />}
              <ReadOnly label="Относительный путь" value={detail.relative_path} />
              <ReadOnly label="Исходное состояние проверки" value={initialReviewStateLabel(detail.initial_review_state)} />
              <ReadOnly label="Дубликат файла" value={detail.duplicate_sha ? "Да" : "Нет"} />
              <ReadOnly label="Официальный документ" value={detail.official_document_id ? `Документ #${detail.official_document_id}` : "—"} />
              <div className="min-w-0 space-y-2 self-end text-sm">
                {editable ? <label className="inline-flex cursor-pointer items-center rounded border px-3 py-2">Загрузить Word-файл<input type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" className="sr-only" onChange={(e) => { const chosen = Array.from(e.target.files ?? []); setFiles([...files, ...chosen]); e.target.value = ""; }} /></label> : null}
                {files.map((file, index) => <p key={`${file.name}-${index}`} className="min-w-0 break-words">Ожидает сохранения · {file.name} <button type="button" className="ml-2 underline" onClick={() => setFiles(files.filter((_, i) => i !== index))}>Убрать из списка</button></p>)}
                {(detail.attachments ?? []).map((file) => <div key={file.id} className="flex min-w-0 flex-wrap items-center gap-2"><span className="break-words">Word-файл прикреплён · {file.original_filename}</span><button type="button" className="rounded border px-2 py-1" onClick={async () => { try { const blob = await downloadArchiveReviewAttachment(rowId, file.id); const url = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = url; link.download = file.original_filename; link.click(); URL.revokeObjectURL(url); } catch (reason) { setError(errorMessage(reason, "Не удалось скачать файл")); } }}>Скачать</button></div>)}
              </div>
              {!detail.official_document_id ? <p className="text-sm text-zinc-500 sm:col-span-2">Связь с официальным документом не установлена</p> : null}
            </fieldset>

            <section className="space-y-3 rounded-lg border p-4" aria-label="Исторические сведения архива">
              <h3 className="font-medium">Исторические сведения архива</h3>
              {detail.source_file_id != null && detail.source_excel_order_id != null ? (
                <p className="text-sm text-zinc-600 dark:text-zinc-400">Источник #{detail.source_file_id} · приказ Excel #{detail.source_excel_order_id}</p>
              ) : null}
              <div className="space-y-2">
                <h4 className="text-sm font-semibold">Подразделения ({detail.unit_links?.length ?? 0})</h4>
                {(detail.unit_links ?? []).map((link) => (
                  <div key={`${link.archive_code}-${link.origin}`} className="rounded-md bg-zinc-50 p-2 text-sm dark:bg-zinc-900">
                    <span>{link.archive_code}: {link.archive_name}</span>
                    {link.system_code ? <span className="text-zinc-500"> · {link.system_code}</span> : <span className="text-amber-700"> · без привязки</span>}
                    {link.removed_at || (link.id && linkIdsToRemove.includes(link.id)) ? <span className="ml-2 text-zinc-500">Убрано из списка</span> : null}
                    {editable && link.id && !link.removed_at && !linkIdsToRemove.includes(link.id) ? <button type="button" className="ml-3 rounded border px-2 py-1" onClick={() => setLinkIdsToRemove([...linkIdsToRemove, link.id!])}>Убрать из списка</button> : null}
                    {link.comment ? <p className="text-xs text-zinc-500">{link.comment}</p> : null}
                  </div>
                ))}
                {unitIdsToAdd.map((id) => <p key={id} className="text-sm">+ {unitOptions.find((item) => item.unit_id === id)?.name || id} <button type="button" className="ml-2 underline" onClick={() => setUnitIdsToAdd(unitIdsToAdd.filter((item) => item !== id))}>Убрать из списка</button></p>)}
                {editable ? <div className="flex flex-wrap gap-2"><select aria-label="Подразделение для добавления" className="min-w-48 rounded border px-2 py-1" value={selectedUnit} onChange={(e) => setSelectedUnit(e.target.value)}><option value="">Выберите подразделение</option>{unitOptions.filter((unit) => !unitIdsToAdd.includes(unit.unit_id) && !(detail.unit_links ?? []).some((link) => link.unit_id === unit.unit_id && !link.removed_at && !linkIdsToRemove.includes(link.id ?? -1))).map((unit) => <option key={unit.unit_id} value={unit.unit_id}>{unit.name}</option>)}</select><button type="button" className="rounded border px-2 py-1" disabled={!selectedUnit} onClick={() => { setUnitIdsToAdd([...unitIdsToAdd, Number(selectedUnit)]); setSelectedUnit(""); }}>Добавить подразделение</button></div> : null}
              </div>
              <div className="space-y-2">
                <h4 className="text-sm font-semibold">Ознакомление — сведения из архива ({detail.acknowledgements?.length ?? 0})</h4>
                <p className="text-xs text-zinc-500">Архивные строки не подтверждают действующее ознакомление.</p>
                {(detail.acknowledgements ?? []).map((entry) => (
                  <div key={entry.source_record_id} className="rounded-md bg-zinc-50 p-2 text-sm dark:bg-zinc-900">
                    <p>{entry.person_name || "ФИО не указано"} · {entry.role_name || entry.position_name || "Роль не указана"}</p>
                    <p>Факт: {entry.fact_text || "нет данных"}{entry.acknowledged_on ? ` · ${entry.acknowledged_on}` : ""}</p>
                    {entry.note ? <p className="text-xs text-zinc-500">{entry.note}</p> : null}
                  </div>
                ))}
              </div>
              <div className="space-y-2">
                <h4 className="text-sm font-semibold">Контроль — сведения из архива ({detail.controls?.length ?? 0})</h4>
                <p className="text-xs text-zinc-500">Архивная запись не создаёт действующий контрольный пункт.</p>
                {(detail.controls ?? []).map((entry) => (
                  <div key={entry.source_record_id} className="rounded-md bg-zinc-50 p-2 text-sm dark:bg-zinc-900">
                    <p>{entry.controller_name || entry.controller_position || "Контролирующий не указан"}</p>
                    <p>Периодичность: {entry.periodicity_text || "нет данных"} · результат: {entry.last_result || "нет данных"}</p>
                    {editable ? <label className="mt-2 flex flex-col gap-1">Уточнённая периодичность<select className="rounded border px-2 py-1" value={controlPeriods[entry.source_record_id] ?? ""} onChange={(e) => setControlPeriods({ ...controlPeriods, [entry.source_record_id]: e.target.value })}><option value="">Не указана</option>{periodOptions.map((option) => <option key={option.code} value={option.code}>{option.label_ru}</option>)}</select></label> : entry.periodicity_label ? <p>Уточнено: {entry.periodicity_label}</p> : null}
                    {entry.note ? <p className="text-xs text-zinc-500">{entry.note}</p> : null}
                  </div>
                ))}
              </div>
            </section>

            <section className="space-y-3 rounded-lg border p-4" aria-label="Контроль">
              <h3 className="font-medium">Контроль</h3>
              {controllers.map((item, index) => {
                const selected = controllerOptions.find((option) => option.controller_key === item.controller_key);
                const saved = (detail.controllers ?? []).find((entry) => entry.controller_key === item.controller_key);
                const position = selected?.position_name ?? saved?.position_name ?? "";
                const acting = selected?.acting_for_position ?? saved?.acting_for_position;
                return <div key={index} className="grid min-w-0 gap-2 rounded-md bg-zinc-50 p-3 text-sm dark:bg-zinc-900 sm:grid-cols-[minmax(0,1fr)_220px_auto]">
                  <label className="flex min-w-0 flex-col gap-1">Контролёр<select aria-label={`Контролёр ${index + 1}`} disabled={!editable || saving} className="w-full min-w-0 max-w-full rounded border px-2 py-2 dark:bg-zinc-900" value={item.controller_key} onChange={(e) => setControllers(controllers.map((row, i) => i === index ? { ...row, controller_key: e.target.value } : row))}><option value="">Выберите контролёра</option>{controllerOptions.map((option) => <option key={option.controller_key} value={option.controller_key}>{option.display_name} — {option.position_name}{option.acting_for_position ? ` (и. о. ${option.acting_for_position})` : ""}</option>)}</select></label>
                  <label className="flex min-w-0 flex-col gap-1">Периодичность<select aria-label={`Периодичность контролёра ${index + 1}`} disabled={!editable || saving} className="w-full min-w-0 max-w-full rounded border px-2 py-2 dark:bg-zinc-900" value={item.periodicity_code ?? ""} onChange={(e) => setControllers(controllers.map((row, i) => i === index ? { ...row, periodicity_code: e.target.value || null } : row))}><option value="">Не указана</option>{periodOptions.map((option) => <option key={option.code} value={option.code}>{option.label_ru}</option>)}</select></label>
                  {editable ? <button type="button" className="w-full self-end rounded border px-2 py-2 sm:w-auto" onClick={() => setControllers(controllers.filter((_, i) => i !== index))}>Убрать из списка</button> : null}
                  {item.controller_key ? <p className="min-w-0 break-words sm:col-span-3">{selected?.display_name ?? saved?.person_name} — {position}{acting ? ` · исполняет обязанности по должности ${acting}` : ""}</p> : null}
                </div>;
              })}
              {editable ? <button type="button" className="rounded border px-3 py-2" onClick={() => setControllers([...controllers, { controller_key: "", periodicity_code: null }])}>Добавить контролёра</button> : null}
            </section>

            {(detail.comments ?? []).length ? <section className="space-y-2 rounded-lg border p-4"><h3 className="font-medium">История комментариев</h3>{(detail.comments ?? []).map((item) => <p key={item.id} className="text-sm">{item.comment_text}<br /><span className="text-zinc-500">{commentAuthorDisplay(item)} · {formatReviewedAt(item.created_at)}</span></p>)}</section> : null}

            {editable ? (
            <fieldset className="grid min-w-0 grid-cols-1 gap-3 rounded-lg border p-4 sm:grid-cols-2" disabled={saving}>
              <legend className="px-1 font-medium">Результат проверки</legend>
              <p className="sm:col-span-2 text-sm">Текущий проверяющий: {reviewerName}</p>
              <label className="flex min-w-0 flex-col gap-1 text-sm sm:col-span-2">Решение кадровика
                <select aria-label="Решение проверки" className="w-full min-w-0 rounded-md border px-2 py-2 dark:bg-zinc-900" value={form.outcome} onChange={(e) => { setForm({ ...form, outcome: e.target.value as FormState["outcome"] }); setValidation(null); }}>
                  <option value="">Выберите решение</option>
                  {availableOutcomes.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                </select>
              </label>
              {!form.outcome ? <p className="sm:col-span-2 text-sm text-zinc-500">Выберите решение, чтобы заполнить необходимые поля.</p> : null}
              {form.outcome && OUTCOME_HINTS[form.outcome] ? <p className="sm:col-span-2 text-sm text-zinc-500">{OUTCOME_HINTS[form.outcome]}</p> : null}
              {showConfirmedFields ? (
                <>
                  <p className="sm:col-span-2 text-sm text-zinc-500">Введите подтверждённые тип документа, номер, дату и название приказа.</p>
                  <p className="sm:col-span-2 text-sm text-zinc-500">Для включения в журнал тип должен быть «Приказ» или «Бұйрық».</p>
                  <TextField label="Подтверждённый тип документа" value={form.documentType} maxLength={200} onChange={(documentType) => setForm({ ...form, documentType })} />
                  <TextField label="Подтверждённый номер" value={form.orderNumber} maxLength={100} onChange={(orderNumber) => setForm({ ...form, orderNumber })} />
                  <label className="flex min-w-0 flex-col gap-1 text-sm">Подтверждённая дата
                    <input aria-label="Подтверждённая дата" type="date" min={MIN_ORDER_DATE} max={MAX_ORDER_DATE} className="w-full min-w-0 rounded-md border px-2 py-2 dark:bg-zinc-900" value={form.orderDate} onChange={(e) => { setForm({ ...form, orderDate: e.target.value }); setValidation(null); }} />
                  </label>
                </>
              ) : null}
              {showClarifiedFields ? (
                <>
                  <p className="sm:col-span-2 text-sm text-zinc-500">Можно указать только номер, только дату или оба реквизита. Исходные данные Excel сохраняются отдельно.</p>
                  <TextField label="Уточнённый номер" value={form.clarifiedNumber} maxLength={100} onChange={(clarifiedNumber) => setForm({ ...form, clarifiedNumber })} />
                  <label className="flex min-w-0 flex-col gap-1 text-sm">Уточнённая дата
                    <input aria-label="Уточнённая дата" type="date" min={MIN_ORDER_DATE} max={MAX_ORDER_DATE} className="w-full min-w-0 rounded-md border px-2 py-2 dark:bg-zinc-900" value={form.clarifiedDate} onChange={(e) => { setForm({ ...form, clarifiedDate: e.target.value }); setValidation(null); }} />
                  </label>
                </>
              ) : null}
              {showClarifiedFields ? (
                <>
                  <p className="sm:col-span-2 text-sm text-zinc-500">Можно указать только номер, только дату или оба реквизита. Исходные данные Excel сохраняются отдельно.</p>
                  <TextField label="Уточнённый номер" value={form.clarifiedNumber} maxLength={100} onChange={(clarifiedNumber) => setForm({ ...form, clarifiedNumber })} />
                  <label className="flex flex-col gap-1 text-sm">Уточнённая дата
                    <input aria-label="Уточнённая дата" type="date" min={MIN_ORDER_DATE} max={MAX_ORDER_DATE} className="rounded-md border px-2 py-2 dark:bg-zinc-900" value={form.clarifiedDate} onChange={(e) => { setForm({ ...form, clarifiedDate: e.target.value }); setValidation(null); }} />
                  </label>
                </>
              ) : null}
              {showComment ? (
                <>
                  <label className="flex min-w-0 flex-col gap-1 text-sm sm:col-span-2">Комментарий проверяющего
                    <textarea aria-label="Комментарий проверяющего" aria-required={form.outcome !== "CONFIRMED"} className="min-h-24 w-full min-w-0 rounded-md border px-2 py-2 dark:bg-zinc-900" maxLength={2000} value={form.comment} onChange={(e) => { const comment = e.target.value; setForm({ ...form, comment }); if (comment.trim()) setValidation(null); }} />
                  </label>
                  {commentAuthor ? <p data-testid="archive-review-comment-author" className="min-w-0 break-words text-sm text-zinc-600 dark:text-zinc-400 sm:col-span-2">Автор комментария: {commentAuthorDisplay(commentAuthor)}</p> : null}
                </>
              ) : null}
            </fieldset>
            ) : (
              <fieldset className="grid min-w-0 grid-cols-1 gap-3 rounded-lg border p-4 sm:grid-cols-2" disabled>
                <legend className="px-1 font-medium">Результат проверки</legend>
                <p className="sm:col-span-2 rounded-md bg-zinc-100 p-2 text-sm">
                  {canReview
                    ? "Проверка завершена. Для повторной проверки верните запись в очередь."
                    : "Просмотр без права проверки записи."}
                </p>
                <ReadOnly label="Результат проверки" value={detail.review_outcome ? outcomeLabel(detail.review_outcome) : "Не проверено"} />
                {detail.review_outcome === "CONFIRMED" ? (
                  <>
                    <ReadOnly label="Подтверждённый тип документа" value={detail.confirmed_document_type} />
                    <ReadOnly label="Подтверждённый номер" value={detail.confirmed_order_number} />
                    <ReadOnly label="Подтверждённая дата" value={detail.confirmed_order_date} />
                    <ReadOnly label="Подтверждённое название приказа" value={detail.confirmed_subject} />
                  </>
                ) : null}
                {detail.review_outcome === "NEEDS_CLARIFICATION" ? (
                  <>
                    <ReadOnly label="Уточнённый номер" value={detail.clarified_order_number ?? null} />
                    <ReadOnly label="Уточнённая дата" value={detail.clarified_order_date ?? null} />
                  </>
                ) : null}
                {detail.review_comment ? <ReadOnly label="Комментарий проверяющего" value={detail.review_comment} /> : null}
                {detail.reviewer_display_name && detail.reviewed_at ? (
                  <p className="sm:col-span-2 text-sm">Проверил: {detail.reviewer_display_name}, {formatReviewedAt(detail.reviewed_at)}</p>
                ) : null}
              </fieldset>
            )}
            {detail.return_history.length ? (
              <section className="space-y-3 rounded-lg border p-4" aria-label="История возвратов">
                <h3 className="font-medium">История возвратов</h3>
                {detail.return_history.map((item) => (
                  <div key={item.id} className="space-y-1 border-t pt-3 text-sm first:border-0 first:pt-0">
                    <p>Вернул на проверку: {item.returned_by_display_name}, {formatReviewedAt(item.returned_at)}</p>
                    <p>Причина: {item.reason}</p>
                    <p>Прежнее решение: {outcomeLabel(item.previous_review_outcome)}</p>
                    <p>Прежние реквизиты: {[
                      item.previous_confirmed_document_type,
                      item.previous_confirmed_order_number,
                      item.previous_confirmed_order_date,
                      item.previous_confirmed_subject,
                    ].filter(Boolean).join(" · ") || "—"}</p>
                    {item.previous_review_comment ? <p>Прежний комментарий: {item.previous_review_comment}</p> : null}
                    <p>Прежнюю проверку выполнил: {item.previous_reviewer_display_name || "—"}
                      {item.previous_reviewed_at ? `, ${formatReviewedAt(item.previous_reviewed_at)}` : ""}</p>
                  </div>
                ))}
              </section>
            ) : null}
            {canReview && completed ? (
              <section className="space-y-2 rounded-lg border p-4" aria-label="Возврат на проверку">
                {returnOpen ? (
                  <>
                    <label className="flex flex-col gap-1 text-sm">Причина возврата
                      <textarea aria-label="Причина возврата" className="min-h-20 rounded-md border px-2 py-2 dark:bg-zinc-900" maxLength={2000} value={returnReason} onChange={(event) => { setReturnReason(event.target.value); setValidation(null); }} />
                    </label>
                    <div className="flex gap-2">
                      <button type="button" className="rounded-md bg-amber-600 px-3 py-2 text-white disabled:opacity-50" disabled={saving} onClick={submitReturn}>{saving ? "Возврат…" : "Подтвердить возврат"}</button>
                      <button type="button" className="rounded-md border px-3 py-2" disabled={saving} onClick={() => { setReturnOpen(false); setReturnReason(""); setValidation(null); }}>Отмена</button>
                    </div>
                  </>
                ) : (
                  <button type="button" className="rounded-md border px-3 py-2" onClick={() => setReturnOpen(true)}>Вернуть на проверку</button>
                )}
              </section>
            ) : null}
            {validation ? <p className="text-sm text-red-700" role="alert">{validation}</p> : null}
            <div className="flex justify-end gap-2">
              <button type="button" className="rounded-md border px-4 py-2" onClick={requestClose}>{editable ? "Отмена" : "Закрыть"}</button>
              {editable ? (
                <button type="submit" className="rounded-md bg-blue-600 px-4 py-2 text-white disabled:opacity-50" disabled={saving || !form.outcome}>{saving ? "Сохранение…" : "Сохранить"}</button>
              ) : null}
            </div>
          </form>
        ) : null}
      </div>
      {discardConfirmationOpen ? (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4" role="presentation">
          <div className="w-full max-w-md rounded-xl bg-white p-5 shadow-xl dark:bg-zinc-950" role="alertdialog" aria-modal="true" aria-labelledby="archive-review-discard-title" aria-describedby="archive-review-discard-description">
            <h3 id="archive-review-discard-title" className="font-semibold">Несохранённые изменения</h3>
            <p id="archive-review-discard-description" className="mt-2 text-sm">Есть несохранённые изменения. Закрыть карточку без сохранения?</p>
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" autoFocus className="rounded-md border px-3 py-2" onClick={() => setDiscardConfirmationOpen(false)}>Остаться в карточке</button>
              <button type="button" className="rounded-md bg-red-600 px-3 py-2 text-white" onClick={onClose}>Закрыть без сохранения</button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function ReadOnly({ label, value }: { label: string; value: string | number | null }) {
  return <label className="flex min-w-0 flex-col gap-1 text-sm">{label}<input aria-label={label} readOnly className="w-full min-w-0 rounded-md border bg-zinc-50 px-2 py-2 disabled:opacity-100 dark:bg-zinc-900" value={value ?? "—"} /></label>;
}

function TextField({ label, value, maxLength, onChange }: { label: string; value: string; maxLength: number; onChange: (value: string) => void }) {
  return <label className="flex min-w-0 flex-col gap-1 text-sm">{label}<input aria-label={label} className="w-full min-w-0 rounded-md border px-2 py-2 dark:bg-zinc-900" maxLength={maxLength} value={value} onChange={(event) => onChange(event.target.value)} /></label>;
}

function initialReviewStateLabel(state: ArchiveInitialReviewState): string {
  return INITIAL_REVIEW_STATE_LABELS[state];
}

function outcomeLabel(outcome: ArchiveReviewOutcome): string {
  return OUTCOMES.find((item) => item.value === outcome)?.label ?? outcome;
}

function hasUnsavedReviewChanges(current: FormState | null, initial: FormState | null): boolean {
  if (!current || !initial) return false;
  return (
    current.outcome !== initial.outcome ||
    current.documentType !== initial.documentType ||
    current.orderNumber !== initial.orderNumber ||
    current.orderDate !== initial.orderDate ||
    current.clarifiedNumber !== initial.clarifiedNumber ||
    current.clarifiedDate !== initial.clarifiedDate ||
    current.subject !== initial.subject ||
    current.comment !== initial.comment
  );
}

function errorMessage(reason: unknown, fallback: string): string {
  const status = typeof reason === "object" && reason !== null && "status" in reason ? Number((reason as { status: unknown }).status) : 0;
  if (status === 403) return "Недостаточно прав для сохранения проверки.";
  if (status === 409) return "Запись уже изменена или проверка завершена. Закройте карточку и откройте её снова.";
  if (status === 422) return "Проверьте обязательные поля и допустимую длину значений.";
  return mapOoApiError(reason, fallback);
}

function formatReviewedAt(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString("ru-RU");
}

function commentAuthorDisplay(author: { author_name: string; author_position: string | null }): string {
  return author.author_position ? `${author.author_position} — ${author.author_name}` : author.author_name;
}
