"use client";

import { useEffect, useRef, useState } from "react";
import { createMyApplication, getMyApplication, getMyApplicationContext, getMyApplicationRoute, getPublishedApplicationTemplates, getTransferApplicationOptions, getConcurrentApplicationOptions, listSubstituteCandidates,
  submitMyApplication, updateMyApplication, type ApplicationContext, type ApplicationLocale, type ApplicationRoute, type MyApplicationDetail,
  type PublishedApplicationTemplate, type SubstituteCandidate, type TransferDetails, type TransferOptions, type ConcurrentDetails, type ConcurrentOptions } from "../_lib/myApplicationsApi.client";
import { inclusiveCalendarDays, renderApplicationDocument } from "../_lib/applicationDocumentPreview";
import ApplicationLanguageSwitch from "./ApplicationLanguageSwitch";
import ApplicationHistory from "./ApplicationHistory";
import PersonnelOrderFromApplicationAction from "./PersonnelOrderFromApplicationAction";

type Props = { applicationId: number | null; initialLocale: ApplicationLocale; onClose: () => void; onSaved: () => void };
const INPUT = "mt-1 w-full rounded border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100";

function errorText(cause: unknown): string {
  const error = cause as { details?: { detail?: { message?: string } }; message?: string };
  return error?.details?.detail?.message || error?.message || "Не удалось сохранить черновик заявления.";
}

export default function MyApplicationDialog({ applicationId, initialLocale, onClose, onSaved }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [context, setContext] = useState<ApplicationContext | null>(null);
  const [templates, setTemplates] = useState<PublishedApplicationTemplate[]>([]);
  const [detail, setDetail] = useState<MyApplicationDetail | null>(null);
  const [typeCode, setTypeCode] = useState("");
  const [locale, setLocale] = useState<ApplicationLocale>(initialLocale);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [explanation, setExplanation] = useState("");
  const [substituteEmployeeId, setSubstituteEmployeeId] = useState<number | null>(null);
  const [substitutes, setSubstitutes] = useState<SubstituteCandidate[]>([]);
  const [transferOptions, setTransferOptions] = useState<TransferOptions | null>(null);
  const [concurrentOptions, setConcurrentOptions] = useState<ConcurrentOptions | null>(null);
  const [targetUnitId, setTargetUnitId] = useState<number | null>(null);
  const [targetPositionId, setTargetPositionId] = useState<number | null>(null);
  const [transferRate, setTransferRate] = useState("");
  const [baseAssignmentId, setBaseAssignmentId] = useState<number | null>(null);
  const [additionalRate, setAdditionalRate] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(false);
  const [error, setError] = useState("");
  const [route, setRoute] = useState<ApplicationRoute | null>(null);

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => { node?.close(); };
  }, []);
  useEffect(() => {
    let active = true;
    if (applicationId) {
      // A saved application carries its pinned template and context snapshot.
      // The current employee context is needed only for a new draft or an
      // explicit refresh of saved requisites.
      getMyApplication(applicationId)
        .then(nextDetail => {
          if (!active) return;
          setDetail(nextDetail);
          setTypeCode(nextDetail.type_code); setLocale(nextDetail.language);
          setStart(nextDetail.leave_start_date); setEnd(nextDetail.leave_end_date);
          setTargetUnitId(nextDetail.transfer_details?.org_unit_id ?? null);
          setTargetPositionId(nextDetail.transfer_details?.position_id ?? null);
          setTransferRate(nextDetail.transfer_details?.rate ?? "");
          setBaseAssignmentId(nextDetail.concurrent_details?.base_assignment_id ?? null);
          setAdditionalRate(nextDetail.concurrent_details?.additional_rate ?? "");
          if (nextDetail.concurrent_details) {
            setTargetUnitId(nextDetail.concurrent_details.org_unit_id);
            setTargetPositionId(nextDetail.concurrent_details.position_id);
          }
          setExplanation(nextDetail.explanation ?? "");
          setSubstituteEmployeeId(nextDetail.substitute_employee_id ?? null);
          void getMyApplicationRoute(nextDetail.application_id).then(value => { if (active) setRoute(value); })
            .catch(cause => { if (active) setError(errorText(cause)); });
          if (nextDetail.type_code !== "TRANSFER.REQUEST" && nextDetail.type_code !== "CONCURRENT_DUTY.REQUEST" && (nextDetail.status === "DRAFT" || nextDetail.status === "RETURNED")) {
            void listSubstituteCandidates().then(items => { if (active) setSubstitutes(items); }).catch(() => {});
          }
        })
        .catch(cause => { if (active) setError(errorText(cause)); })
        .finally(() => { if (active) setLoading(false); });
    } else {
      Promise.all([getMyApplicationContext(), getPublishedApplicationTemplates()])
        .then(([nextContext, nextTemplates]) => {
          if (!active) return;
          setContext(nextContext); setTemplates(nextTemplates);
          setTypeCode(nextTemplates[0]?.type_code ?? "");
          void listSubstituteCandidates().then(items => { if (active) setSubstitutes(items); }).catch(() => {});
        })
        .catch(cause => { if (active) setError(errorText(cause)); })
        .finally(() => { if (active) setLoading(false); });
    }
    return () => { active = false; };
  }, [applicationId]);

  useEffect(() => {
    if (typeCode !== "TRANSFER.REQUEST") return;
    let active = true;
    void getTransferApplicationOptions().then(options => { if (active) setTransferOptions(options); })
      .catch(cause => { if (active) setError(errorText(cause)); });
    return () => { active = false; };
  }, [typeCode]);

  useEffect(() => {
    if (typeCode !== "CONCURRENT_DUTY.REQUEST") return;
    let active = true;
    void getConcurrentApplicationOptions().then(options => {
      if (!active) return;
      setConcurrentOptions(options);
      if (options.assignments.length === 1) setBaseAssignmentId(current => current ?? options.assignments[0].assignment_id);
    }).catch(cause => { if (active) setError(errorText(cause)); });
    return () => { active = false; };
  }, [typeCode]);

  const isTransfer = typeCode === "TRANSFER.REQUEST";
  const isConcurrent = typeCode === "CONCURRENT_DUTY.REQUEST";
  const isSingleDate = isTransfer || isConcurrent;
  const editable = !detail || detail.status === "DRAFT" || detail.status === "RETURNED";
  const sentVersion = !editable ? detail?.submitted_snapshot : null;
  const template = sentVersion && detail ? { ...detail, ...sentVersion } : detail ?? templates.find(item => item.type_code === typeCode) ?? null;
  const snapshot = sentVersion?.context_snapshot ?? detail?.context_snapshot ?? context?.snapshot ?? null;
  const previewStart = sentVersion?.leave_start_date ?? start;
  const previewEnd = sentVersion?.leave_end_date ?? end;
  const days = inclusiveCalendarDays(start, end);
  const savedTransfer = detail?.transfer_details ?? null;
  const transferFieldsUnchanged = Boolean(savedTransfer && targetUnitId === savedTransfer.org_unit_id &&
    targetPositionId === savedTransfer.position_id && Number(transferRate) === Number(savedTransfer.rate));
  const options = isConcurrent ? concurrentOptions : transferOptions;
  const chosenUnit = options?.units.find(item => item.unit_id === targetUnitId);
  const chosenPosition = options?.positions.find(item => item.position_id === targetPositionId);
  const previewTransfer: TransferDetails | null = sentVersion?.transfer_details ?? (transferFieldsUnchanged ? savedTransfer :
    chosenUnit && chosenPosition ? {org_unit_id: chosenUnit.unit_id, position_id: chosenPosition.position_id,
      org_unit_ru: chosenUnit.name_ru, org_unit_kk: chosenUnit.name_kk,
      position_ru: chosenPosition.name_ru, position_kk: chosenPosition.name_kk, rate: transferRate} : null);
  const savedConcurrent = detail?.concurrent_details ?? null;
  const concurrentFieldsUnchanged = Boolean(savedConcurrent && baseAssignmentId === savedConcurrent.base_assignment_id &&
    targetUnitId === savedConcurrent.org_unit_id && targetPositionId === savedConcurrent.position_id &&
    Number(additionalRate) === Number(savedConcurrent.additional_rate));
  const chosenAssignment = concurrentOptions?.assignments.find(item => item.assignment_id === baseAssignmentId);
  const totalRate = chosenAssignment && Number(additionalRate) > 0
    ? String(Math.round((Number(chosenAssignment.rate) + Number(additionalRate)) * 100) / 100) : "";
  const previewConcurrent: ConcurrentDetails | null = sentVersion?.concurrent_details ?? (concurrentFieldsUnchanged ? savedConcurrent :
    chosenAssignment && chosenUnit && chosenPosition && totalRate ? {
      base_assignment_id: chosenAssignment.assignment_id, base_rate: chosenAssignment.rate,
      org_unit_id: chosenUnit.unit_id, position_id: chosenPosition.position_id,
      org_unit_ru: chosenUnit.name_ru, org_unit_kk: chosenUnit.name_kk,
      position_ru: chosenPosition.name_ru, position_kk: chosenPosition.name_kk,
      additional_rate: additionalRate, total_rate: totalRate,
    } : null);
  const document = template && snapshot ? renderApplicationDocument(template, snapshot, locale, previewStart, previewEnd, previewTransfer, previewConcurrent) : null;
  const dateHint = isConcurrent ? locale === "kk" ? "Қоса атқарудың басталу күнін көрсетіңіз" : "Укажите дату начала совмещения"
    : isTransfer ? locale === "kk" ? "Ауыстыру күнін көрсетіңіз" : "Укажите дату перевода"
    : locale === "kk" ? "Демалыс күндерін көрсетіңіз" : "Укажите даты отпуска";
  const missingRequisites = document?.missing.filter(name => name !== "leave_start_date" && name !== "leave_end_date") ?? [];
  const savedFieldsUnchanged = Boolean(detail && locale === detail.language && start === detail.leave_start_date &&
    (isTransfer ? transferFieldsUnchanged : isConcurrent ? concurrentFieldsUnchanged : end === detail.leave_end_date && substituteEmployeeId === (detail.substitute_employee_id ?? null)) &&
    explanation.trim() === (detail.explanation ?? ""));
  const canSave = editable && !loading && !busy && Boolean(detail || context?.status === "READY") && Boolean(template && snapshot &&
    (isTransfer ? start && targetUnitId && targetPositionId && Number(transferRate) > 0 :
      isConcurrent ? start && baseAssignmentId && targetUnitId && targetPositionId && Number(additionalRate) > 0 : days));
  const canSubmit = !isConcurrent && (detail?.status === "DRAFT" || detail?.status === "RETURNED") && route?.ok && !busy && Boolean(document && !document.missing.length) &&
    savedFieldsUnchanged;
  const needsSubstituteConsent = Boolean(detail?.substitute_employee_id && detail.substitute_consent_status !== "APPROVED");

  async function save() {
    if (!canSave || !template) return;
    setBusy(true); setError("");
    let created = false;
    try {
      const fields = isTransfer ? {language: locale, transfer_date: start,
        target_org_unit_id: targetUnitId!, target_position_id: targetPositionId!, transfer_rate: transferRate}
        : isConcurrent ? {language: locale, concurrent_start_date: start, base_assignment_id: baseAssignmentId!,
          target_org_unit_id: targetUnitId!, target_position_id: targetPositionId!, additional_rate: additionalRate}
        : { language: locale, leave_start_date: start, leave_end_date: end };
      let current = detail;
      if (!current) {
        current = await createMyApplication({ ...fields, type_code: template.type_code, template_version_id: template.version_id });
        setDetail(current);
        created = true;
      }
      const changed = current.language !== locale || current.leave_start_date !== start ||
        (isTransfer ? current.transfer_details?.org_unit_id !== targetUnitId ||
          current.transfer_details?.position_id !== targetPositionId || Number(current.transfer_details?.rate) !== Number(transferRate)
          : isConcurrent ? current.concurrent_details?.base_assignment_id !== baseAssignmentId ||
            current.concurrent_details?.org_unit_id !== targetUnitId || current.concurrent_details?.position_id !== targetPositionId ||
            Number(current.concurrent_details?.additional_rate) !== Number(additionalRate)
          : current.leave_end_date !== end || (current.substitute_employee_id ?? null) !== substituteEmployeeId) ||
        (current.explanation ?? "") !== explanation.trim();
      if (changed) current = await updateMyApplication(current.application_id, { ...fields, expected_revision: current.revision,
        explanation: explanation.trim() || null, substitute_employee_id: isSingleDate ? null : substituteEmployeeId });
      setDetail(current);
      if (isTransfer && current.transfer_details) setTransferRate(current.transfer_details.rate);
      if (isConcurrent && current.concurrent_details) setAdditionalRate(current.concurrent_details.additional_rate);
      setSavedFeedback(true);
      onSaved();
      try { setRoute(await getMyApplicationRoute(current.application_id)); }
      catch (cause) { setRoute(null); setError(errorText(cause)); }
    } catch (cause) { if (created) onSaved(); setError(errorText(cause)); }
    finally { setBusy(false); }
  }

  async function sendForVisa() {
    if (!detail || !canSubmit) return;
    setBusy(true); setError("");
    try { await submitMyApplication(detail.application_id, detail.revision); onSaved(); onClose(); }
    catch (cause) { setError(errorText(cause)); setRoute(await getMyApplicationRoute(detail.application_id).catch(() => null)); }
    finally { setBusy(false); }
  }

  async function refreshContext() {
    if (!detail || !editable || !savedFieldsUnchanged) return;
    setBusy(true); setError("");
    try {
      const fields = isTransfer ? {language: detail.language, transfer_date: detail.leave_start_date,
        target_org_unit_id: detail.transfer_details?.org_unit_id,
        target_position_id: detail.transfer_details?.position_id, transfer_rate: detail.transfer_details?.rate}
        : isConcurrent ? {language: detail.language, concurrent_start_date: detail.leave_start_date,
          base_assignment_id: detail.concurrent_details?.base_assignment_id,
          target_org_unit_id: detail.concurrent_details?.org_unit_id,
          target_position_id: detail.concurrent_details?.position_id,
          additional_rate: detail.concurrent_details?.additional_rate}
        : {language: detail.language, leave_start_date: detail.leave_start_date, leave_end_date: detail.leave_end_date};
      const updated = await updateMyApplication(detail.application_id, {
        ...fields, expected_revision: detail.revision,
        refresh_context: true, explanation: detail.explanation, substitute_employee_id: isSingleDate ? null : detail.substitute_employee_id,
      });
      setDetail(updated);
      setSavedFeedback(true);
      onSaved();
      setRoute(await getMyApplicationRoute(detail.application_id));
    } catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  }

  return <dialog ref={dialog} aria-labelledby="my-application-dialog-title" onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}
    className="m-auto max-h-[95vh] w-[min(96vw,78rem)] overflow-y-auto rounded-xl border border-zinc-300 bg-white p-5 text-zinc-900 shadow-xl backdrop:bg-black/50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100" data-testid="my-application-dialog">
    <div className="flex items-center justify-between gap-3">
      <h2 id="my-application-dialog-title" className="text-xl font-semibold">{detail ? detail.status === "DRAFT" ? "Черновик заявления" : detail.status === "RETURNED" ? "Возвращено на доработку" : detail.status === "SUBSTITUTE_PENDING" ? "Ожидает согласия замещающего" : detail.status === "ON_VISA" ? "На визировании" : "Завизированное заявление" : "Новое заявление"}</h2>
      <button type="button" onClick={onClose} disabled={busy} className="rounded border px-3 py-1 text-sm">Закрыть</button>
    </div>
    {loading ? <p className="mt-4">Загрузка данных сотрудника и шаблонов…</p> : <div className="mt-5 grid gap-6 lg:grid-cols-[minmax(16rem,21rem)_1fr]">
      <form onSubmit={event => { event.preventDefault(); void save(); }} className="space-y-4" data-testid="my-application-form">
        <fieldset disabled={!editable || busy} className="space-y-4">
        <label className="block text-sm font-medium">Вид заявления
          {detail ? <p className="mt-1 rounded border p-2">{locale === "kk" ? detail.name_kk : detail.name_ru}</p>
            : <select className={INPUT} value={typeCode} onChange={event => { setTypeCode(event.target.value); setSavedFeedback(false); }} data-testid="my-application-type">
              {templates.map(item => <option key={item.type_code} value={item.type_code}>{locale === "kk" ? item.name_kk : item.name_ru}</option>)}
            </select>}
        </label>
        {isTransfer ? <>
          <label className="block text-sm font-medium">Дата перевода<input type="date" className={INPUT} value={start} onChange={event => { setStart(event.target.value); setEnd(event.target.value); setSavedFeedback(false); }} data-testid="transfer-application-date" /></label>
          <label className="block text-sm font-medium">Новое подразделение
            <select className={INPUT} value={targetUnitId ?? ""} onChange={event => { setTargetUnitId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="transfer-application-unit">
              <option value="">Выберите подразделение</option>
              {transferOptions?.units.map(item => <option key={item.unit_id} value={item.unit_id}>{locale === "kk" ? item.name_kk : item.name_ru}</option>)}
            </select>
          </label>
          <label className="block text-sm font-medium">Новая должность
            <select className={INPUT} value={targetPositionId ?? ""} onChange={event => { setTargetPositionId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="transfer-application-position">
              <option value="">Выберите должность</option>
              {transferOptions?.positions.map(item => <option key={item.position_id} value={item.position_id}>{locale === "kk" ? item.name_kk : item.name_ru}</option>)}
            </select>
          </label>
          <label className="block text-sm font-medium">Ставка после перевода<input type="number" min="0.01" step="0.01" className={INPUT} value={transferRate} onChange={event => { setTransferRate(event.target.value); setSavedFeedback(false); }} data-testid="transfer-application-rate" /></label>
        </> : isConcurrent ? <>
          <label className="block text-sm font-medium">Дата начала совмещения<input type="date" className={INPUT} value={start} onChange={event => { setStart(event.target.value); setEnd(event.target.value); setSavedFeedback(false); }} data-testid="concurrent-application-date" /></label>
          <label className="block text-sm font-medium">Основное назначение
            <select className={INPUT} value={baseAssignmentId ?? ""} onChange={event => { setBaseAssignmentId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="concurrent-application-assignment">
              <option value="">Выберите действующее назначение</option>
              {concurrentOptions?.assignments.map(item => <option key={item.assignment_id} value={item.assignment_id}>
                {locale === "kk" ? item.position_kk : item.position_ru} — {locale === "kk" ? item.org_unit_kk : item.org_unit_ru} · {item.rate.replace(".", ",")} ставки
              </option>)}
            </select>
          </label>
          <label className="block text-sm font-medium">Подразделение по совмещению
            <select className={INPUT} value={targetUnitId ?? ""} onChange={event => { setTargetUnitId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="concurrent-application-unit">
              <option value="">Выберите подразделение</option>
              {concurrentOptions?.units.map(item => <option key={item.unit_id} value={item.unit_id}>{locale === "kk" ? item.name_kk : item.name_ru}</option>)}
            </select>
          </label>
          <label className="block text-sm font-medium">Должность по совмещению
            <select className={INPUT} value={targetPositionId ?? ""} onChange={event => { setTargetPositionId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="concurrent-application-position">
              <option value="">Выберите должность</option>
              {concurrentOptions?.positions.map(item => <option key={item.position_id} value={item.position_id}>{locale === "kk" ? item.name_kk : item.name_ru}</option>)}
            </select>
          </label>
          <label className="block text-sm font-medium">Дополнительная ставка<input type="number" min="0.01" step="0.01" className={INPUT} value={additionalRate} onChange={event => { setAdditionalRate(event.target.value); setSavedFeedback(false); }} data-testid="concurrent-application-additional-rate" /></label>
          <p className="text-sm" data-testid="concurrent-application-total-rate">Общая ставка: {previewConcurrent?.total_rate?.replace(".", ",") || "—"}</p>
        </> : <>
          <label className="block text-sm font-medium">Дата начала<input type="date" className={INPUT} value={start} onChange={event => { setStart(event.target.value); setSavedFeedback(false); }} /></label>
          <label className="block text-sm font-medium">Дата окончания (включительно)<input type="date" className={INPUT} value={end} onChange={event => { setEnd(event.target.value); setSavedFeedback(false); }} /></label>
        </>}
        <label className="block text-sm font-medium">Пояснение к заявлению<textarea className={INPUT} maxLength={2000} value={explanation} onChange={event => { setExplanation(event.target.value); setSavedFeedback(false); }} /></label>
        {!isSingleDate ? <label className="block text-sm font-medium">Замещающий (необязательно)
          <select className={INPUT} value={substituteEmployeeId ?? ""} onChange={event => { setSubstituteEmployeeId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="application-substitute">
            <option value="">Без замещающего</option>
            {substitutes.map(item => <option key={item.employee_id} value={item.employee_id}>{item.full_name} — {item.position_name}</option>)}
          </select>
        </label> : null}
        {!isSingleDate ? <p className="text-sm" data-testid="my-application-days">{days ? locale === "kk" ? `${days} күнтізбелік күн (соңғы күнді қоса алғанда)` : `${days} ${new Intl.PluralRules("ru").select(days) === "one" ? "день" : new Intl.PluralRules("ru").select(days) === "few" ? "дня" : "дней"} (последний день включён)` : start && end ? locale === "kk" ? "Аяқталу күні басталу күнінен ерте болмауы тиіс." : "Дата окончания должна быть не раньше даты начала." : dateHint}</p> : null}
        {template ? <p className="text-xs text-zinc-500">Шаблон: версия №{template.version_number}{sentVersion ? " · отправленная версия" : detail ? " · закреплена за черновиком" : " · опубликована"}</p> : <p className="text-sm text-amber-700">Опубликованных шаблонов пока нет.</p>}
        </fieldset>
        {detail?.status === "RETURNED" && detail.return_reason ? <p className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950" data-testid="application-return-reason">Замечание визирующего: {detail.return_reason}</p> : null}
        {detail?.substitute_consent_status === "DECLINED" ? <p className="text-sm text-amber-800">Замещающий отказался: {detail.substitute_comment}</p> : null}
        {detail?.status === "SUBSTITUTE_PENDING" ? <p className="text-sm">Запрос направлен замещающему. После согласия заявление вернётся визирующему.</p> : null}
        {detail && route ? <div className="rounded border p-3 text-sm" data-testid="my-application-route">
          {route.ok && route.reviewer ? <>Визирующий: <strong>{route.reviewer.fio}</strong>, {route.reviewer.position}</> : <span role="alert">Маршрут не определён: {route.reason}</span>}
        </div> : null}
        {editable && detail && !canSubmit && route?.ok && !savedFieldsUnchanged ? <p className="text-sm text-amber-700">Сначала сохраните изменения заявления.</p> : null}
        {context && context.status !== "READY" ? <p role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">{context.reason}</p> : null}
        {missingRequisites.length ? <p role="alert" className="text-sm text-amber-700">Не хватает реквизитов для документа: {missingRequisites.join(", ")}.</p> : null}
        {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
        <div className="flex flex-wrap gap-2">{editable ? <button type="submit" disabled={!canSave || (savedFeedback && savedFieldsUnchanged)} className="rounded bg-blue-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">{busy ? "Сохранение…" : savedFeedback && savedFieldsUnchanged ? "Запись сохранена" : "Сохранить черновик"}</button> : null}{editable && detail ? <button type="button" onClick={() => void refreshContext()} disabled={busy || !savedFieldsUnchanged} className="rounded border px-4 py-2 text-sm disabled:opacity-50" data-testid="refresh-my-application-context">Обновить реквизиты из карточек</button> : null}{editable && detail ? <button type="button" onClick={() => void sendForVisa()} disabled={!canSubmit} className="rounded bg-lime-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">{needsSubstituteConsent ? "Запросить согласие замещающего" : "Отправить на визирование"}</button> : null}<button type="button" onClick={onClose} className="rounded border px-4 py-2 text-sm">Закрыть</button></div>
        {detail?.status === "VISA_APPROVED" ? <PersonnelOrderFromApplicationAction
          applicationId={detail.application_id}
          canPrepare={detail.can_prepare_personnel_order === true}
          orderId={detail.personnel_order_id}
          onLinked={orderId => setDetail(current => current ? { ...current, personnel_order_id: orderId } : current)}
        /> : null}
        <ApplicationHistory events={detail?.history ?? []} />
      </form>
      <section aria-label="Предпросмотр заявления" className="min-w-0">
        <ApplicationLanguageSwitch locale={locale} onChange={value => { setLocale(value); setSavedFeedback(false); }} />
        <h3 className="mb-2 text-lg font-semibold">Предпросмотр · {locale.toUpperCase()}</h3>
        {document ? <article lang={locale} className="min-h-[480px] rounded border bg-white p-6 text-zinc-900 shadow-sm" data-testid="my-application-preview">
          <div className="ml-auto w-full max-w-[80%] whitespace-pre-wrap text-right text-sm leading-6" data-testid="my-application-header">{document.header}</div>
          <h4 className="my-8 text-center text-lg font-semibold">{document.title}</h4>
          <p className="whitespace-pre-wrap text-sm leading-7">{previewStart && (isSingleDate || previewEnd) ? document.body : dateHint}</p>
          <p className="mt-10 whitespace-pre-wrap text-sm leading-7">{document.signature}</p>
        </article> : <p className="rounded border p-5 text-sm">Выберите опубликованный шаблон.</p>}
      </section>
    </div>}
  </dialog>;
}
