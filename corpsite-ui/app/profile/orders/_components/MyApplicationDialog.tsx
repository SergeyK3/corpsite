"use client";

import { useEffect, useRef, useState } from "react";
import { createMyApplication, getMyApplication, getMyApplicationContext, getMyApplicationRoute, getPublishedApplicationTemplates, getTransferApplicationOptions, getConcurrentApplicationOptions, getCessationApplicationOptions, getCessationApplicationPreview, listSubstituteCandidates,
  submitMyApplication, updateMyApplication, type ApplicationContext, type ApplicationLocale, type ApplicationRoute, type MyApplicationDetail,
  type PublishedApplicationTemplate, type SubstituteCandidate, type TransferDetails, type TransferOptions, type ConcurrentDetails, type ConcurrentOptions, type CessationSource } from "../_lib/myApplicationsApi.client";
import { inclusiveCalendarDays, renderApplicationDocument } from "../_lib/applicationDocumentPreview";
import ApplicationLanguageSwitch from "./ApplicationLanguageSwitch";
import ApplicationHistory from "./ApplicationHistory";
import PersonnelOrderFromApplicationAction from "./PersonnelOrderFromApplicationAction";

type Props = { applicationId: number | null; initialLocale: ApplicationLocale; onClose: () => void; onSaved: () => void };
const INPUT = "mt-1 w-full rounded border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100";
type RecordField = {key: string; label: string; date?: boolean; multiline?: boolean; optional?: boolean;
  options?: Array<{value: string; label: string}>};
const RECORD_FIELDS: Record<string, RecordField[]> = {
  "EDUCATION_INFORMATION_CHANGE.REQUEST": [
    {key:"education_level_ru",label:"Уровень образования RU"},{key:"education_level_kk",label:"Білім деңгейі KK"},
    {key:"education_specialty_ru",label:"Специальность RU"},{key:"education_specialty_kk",label:"Мамандық KK"},
    {key:"education_document_kind_ru",label:"Вид документа RU"},{key:"education_document_kind_kk",label:"Құжат түрі KK"},
    {key:"education_document_number",label:"Номер документа"},{key:"education_document_date",label:"Дата выдачи документа",date:true},
  ],
  "QUALIFICATION_CATEGORY.REQUEST": [
    {key:"medical_specialty_ru",label:"Медицинская специальность RU"},{key:"medical_specialty_kk",label:"Медициналық мамандық KK"},
    {key:"category_level_ru",label:"Квалификационная категория RU"},{key:"category_level_kk",label:"Біліктілік санаты KK"},
    {key:"category_valid_until",label:"Действует до",date:true},{key:"certificate_number",label:"Номер сертификата"},
    {key:"certificate_date",label:"Дата выдачи сертификата",date:true},
  ],
  "SERVICE_LENGTH_CHANGE.REQUEST": [
    {key:"service_length_ru",label:"Уточнённый трудовой стаж RU"},{key:"service_length_kk",label:"Нақтыланған еңбек өтілі KK"},
    {key:"basis_ru",label:"Подтверждающие документы RU",multiline:true},{key:"basis_kk",label:"Растаушы құжаттар KK",multiline:true},
  ],
  "LEAVE.ANNUAL.RECALL.REQUEST": [
    {key:"recall_initiator",label:"Инициатор отзыва",options:[{value:"EMPLOYER",label:"Работодатель — согласие работника"},{value:"EMPLOYEE",label:"Работник — просьба прервать отпуск"}]},
    {key:"original_leave_start",label:"Начало исходного отпуска",date:true},
    {key:"original_leave_end",label:"Конец исходного отпуска",date:true},
    {key:"original_leave_order_number",label:"Номер приказа о предоставлении отпуска (необязательно)",optional:true},
    {key:"original_leave_order_date",label:"Дата приказа о предоставлении отпуска (необязательно)",date:true,optional:true},
  ],
  "TERMINATION.EMPLOYEE_INITIATIVE.REQUEST": [
    {key:"termination_reason_ru",label:"Дополнительная причина RU (необязательно)",optional:true,multiline:true},
    {key:"termination_reason_kk",label:"Қосымша себеп KK (міндетті емес)",optional:true,multiline:true},
  ],
  "LEAVE.CHILDCARE.RETURN.REQUEST": [
    {key:"return_mode",label:"Порядок выхода",options:[{value:"EARLY",label:"Досрочный выход"}]},
    {key:"source_order_number",label:"Номер приказа о предоставлении отпуска (необязательно)",optional:true},
    {key:"source_order_date",label:"Дата приказа о предоставлении отпуска (необязательно)",date:true,optional:true},
  ],
  "PERSONAL_NAME_CHANGE.REQUEST": [
    {key:"old_surname",label:"Прежняя фамилия (если меняется)",optional:true},
    {key:"new_surname",label:"Новая фамилия (если меняется)",optional:true},
    {key:"old_patronymic",label:"Прежнее отчество (если меняется)",optional:true},
    {key:"new_patronymic",label:"Новое отчество (если меняется)",optional:true},
    {key:"identity_document_kind_ru",label:"Вид подтверждающего документа RU"},
    {key:"identity_document_kind_kk",label:"Растайтын құжат түрі KK"},
    {key:"identity_document_number",label:"Номер подтверждающего документа"},
    {key:"identity_document_date",label:"Дата подтверждающего документа",date:true},
    {key:"identity_document_issuer_ru",label:"Выдавший орган RU (необязательно)",optional:true},
    {key:"identity_document_issuer_kk",label:"Құжатты берген орган KK (міндетті емес)",optional:true},
  ],
};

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
  const [selectedVersionId, setSelectedVersionId] = useState<number | null>(null);
  const [locale, setLocale] = useState<ApplicationLocale>(initialLocale);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [explanation, setExplanation] = useState("");
  const [substituteEmployeeId, setSubstituteEmployeeId] = useState<number | null>(null);
  const [substitutes, setSubstitutes] = useState<SubstituteCandidate[]>([]);
  const [transferOptions, setTransferOptions] = useState<TransferOptions | null>(null);
  const [concurrentOptions, setConcurrentOptions] = useState<ConcurrentOptions | null>(null);
  const [cessationSources, setCessationSources] = useState<CessationSource[]>([]);
  const [sourceOrderItemId, setSourceOrderItemId] = useState<number | null>(null);
  const [previewCessation, setPreviewCessation] = useState<ConcurrentDetails | null>(null);
  const [targetUnitId, setTargetUnitId] = useState<number | null>(null);
  const [targetPositionId, setTargetPositionId] = useState<number | null>(null);
  const [transferRate, setTransferRate] = useState("");
  const [baseAssignmentId, setBaseAssignmentId] = useState<number | null>(null);
  const [additionalRate, setAdditionalRate] = useState("");
  const [allowancePercent, setAllowancePercent] = useState("");
  const [allowanceBasisRu, setAllowanceBasisRu] = useState("");
  const [allowanceBasisKk, setAllowanceBasisKk] = useState("");
  const [supplementaryPercent, setSupplementaryPercent] = useState("");
  const [supplementaryBasisRu, setSupplementaryBasisRu] = useState("");
  const [supplementaryBasisKk, setSupplementaryBasisKk] = useState("");
  const [certificateDate, setCertificateDate] = useState("");
  const [certificateNumber, setCertificateNumber] = useState("");
  const [recordFields, setRecordFields] = useState<Record<string, string>>({});
  const [replacementEmployeeId, setReplacementEmployeeId] = useState<number | null>(null);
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
          setSelectedVersionId(nextDetail.template_version_id);
          setStart(nextDetail.leave_start_date); setEnd(nextDetail.leave_end_date);
          setTargetUnitId(nextDetail.transfer_details?.org_unit_id ?? null);
          setTargetPositionId(nextDetail.transfer_details?.position_id ?? null);
          setTransferRate(nextDetail.transfer_details?.rate ?? "");
          setBaseAssignmentId(nextDetail.concurrent_details?.base_assignment_id ?? null);
          setAdditionalRate(nextDetail.concurrent_details?.additional_rate ?? "");
          setAllowancePercent(nextDetail.concurrent_details?.allowance?.percent ?? "");
          setAllowanceBasisRu(nextDetail.concurrent_details?.allowance?.basis_type === "MANUAL" ? nextDetail.concurrent_details.allowance.basis_ru : "");
          setAllowanceBasisKk(nextDetail.concurrent_details?.allowance?.basis_type === "MANUAL" ? nextDetail.concurrent_details.allowance.basis_kk : "");
          setSupplementaryPercent(nextDetail.application_details?.percent ?? "");
          setSupplementaryBasisRu(nextDetail.application_details?.basis_ru ?? "");
          setSupplementaryBasisKk(nextDetail.application_details?.basis_kk ?? "");
          setCertificateDate(nextDetail.application_details?.birth_certificate_date ?? "");
          setCertificateNumber(nextDetail.application_details?.birth_certificate_number ?? "");
          setRecordFields(Object.fromEntries(Object.entries(nextDetail.application_details ?? {}).filter((entry): entry is [string, string] => typeof entry[1] === "string")));
          setReplacementEmployeeId(nextDetail.concurrent_details?.replacement?.employee_id ?? null);
          setSourceOrderItemId(nextDetail.concurrent_details?.cessation?.source_order_item_id ?? null);
          if (nextDetail.concurrent_details) {
            setTargetUnitId(nextDetail.concurrent_details.org_unit_id);
            setTargetPositionId(nextDetail.concurrent_details.position_id);
          }
          setExplanation(nextDetail.explanation ?? "");
          setSubstituteEmployeeId(nextDetail.substitute_employee_id ?? null);
          void getMyApplicationRoute(nextDetail.application_id).then(value => { if (active) setRoute(value); })
            .catch(cause => { if (active) setError(errorText(cause)); });
          if ((nextDetail.type_code !== "TRANSFER.REQUEST" && nextDetail.type_code !== "CONCURRENT_DUTY.REQUEST" || nextDetail.concurrent_details?.replacement) && (nextDetail.status === "DRAFT" || nextDetail.status === "RETURNED")) {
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
          setSelectedVersionId(nextTemplates[0]?.version_id ?? null);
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
  const isSupplementary = typeCode === "SUPPLEMENTARY_PAY.REQUEST";
  const isMaterialAssistance = typeCode === "MATERIAL_ASSISTANCE.REQUEST";
  const isChildcare = typeCode === "LEAVE.CHILDCARE.REQUEST";
  const recordSpecs = RECORD_FIELDS[typeCode] ?? [];
  const isRecordChange = recordSpecs.length > 0;
  const recordValues = Object.fromEntries(recordSpecs.map(({key}) => [key, (recordFields[key] ?? "").trim()]));
  const pairFilled = (left: string, right: string) => Boolean(recordValues[left]) === Boolean(recordValues[right]);
  const variantValid = typeCode === "LEAVE.ANNUAL.RECALL.REQUEST"
    ? pairFilled("original_leave_order_number", "original_leave_order_date") &&
      recordValues.original_leave_start <= start && start <= recordValues.original_leave_end &&
      recordValues.original_leave_start <= recordValues.original_leave_end
    : typeCode === "TERMINATION.EMPLOYEE_INITIATIVE.REQUEST"
    ? pairFilled("termination_reason_ru", "termination_reason_kk")
    : typeCode === "LEAVE.CHILDCARE.RETURN.REQUEST"
    ? pairFilled("source_order_number", "source_order_date")
    : typeCode === "PERSONAL_NAME_CHANGE.REQUEST"
    ? pairFilled("old_surname", "new_surname") && pairFilled("old_patronymic", "new_patronymic") &&
      pairFilled("identity_document_issuer_ru", "identity_document_issuer_kk") &&
      Boolean(recordValues.old_surname || recordValues.old_patronymic)
    : true;
  const recordValid = recordSpecs.every(({key,date,optional}) => (optional || recordValues[key]) &&
    (!date || !recordValues[key] || /^\d{4}-\d{2}-\d{2}$/.test(recordValues[key]))) && variantValid;
  const isSingleDate = isTransfer || isConcurrent || isSupplementary || isRecordChange || isMaterialAssistance;
  const editable = !detail || detail.status === "DRAFT" || detail.status === "RETURNED";
  const sentVersion = !editable ? detail?.submitted_snapshot : null;
  const template = sentVersion && detail ? { ...detail, ...sentVersion } : detail ?? templates.find(item => item.version_id === selectedVersionId) ?? null;
  const isReplacement = isConcurrent && Boolean(template && /\{\{\s*replacement_/.test(template.body_ru + template.body_kk));
  const isCessation = isConcurrent && Boolean(template && /\{\{\s*cessation_date\s*\}\}/.test(template.body_ru + template.body_kk));
  useEffect(() => {
    if (!isCessation) return;
    let active = true;
    void getCessationApplicationOptions().then(items => { if (active) setCessationSources(items); })
      .catch(cause => { if (active) setError(errorText(cause)); });
    return () => { active = false; };
  }, [isCessation]);
  const isPayReplacement = isReplacement && Boolean(template && /\{\{\s*allowance_percent\s*\}\}/.test(template.body_ru + template.body_kk));
  const isOwnSalary = isPayReplacement && Boolean(template && /\{\{\s*own_salary_basis\s*\}\}/.test(template.body_ru + template.body_kk));
  const snapshot = sentVersion?.context_snapshot ?? detail?.context_snapshot ?? context?.snapshot ?? null;
  const previewStart = sentVersion?.leave_start_date ?? start;
  const previewEnd = sentVersion?.leave_end_date ?? end;
  const days = inclusiveCalendarDays(start, end);
  const savedTransfer = detail?.transfer_details ?? null;
  const transferFieldsUnchanged = Boolean(savedTransfer && targetUnitId === savedTransfer.org_unit_id &&
    targetPositionId === savedTransfer.position_id && Number(transferRate) === Number(savedTransfer.rate));
  const options = isConcurrent ? concurrentOptions : transferOptions;
  const savedConcurrent = detail?.concurrent_details ?? null;
  const chosenSource = cessationSources.find(item => item.source_order_item_id === sourceOrderItemId);
  const sourceStart = chosenSource?.source_start_date ?? savedConcurrent?.cessation?.source_start_date ?? "";
  const cessationValid = Boolean(sourceOrderItemId && start && sourceStart && start >= sourceStart);
  useEffect(() => {
    if (!isCessation || !cessationValid || !sourceOrderItemId) {
      setPreviewCessation(null);
      return;
    }
    let active = true;
    void getCessationApplicationPreview(sourceOrderItemId, start)
      .then(details => { if (active) setPreviewCessation(details); })
      .catch(cause => { if (active) { setPreviewCessation(null); setError(errorText(cause)); } });
    return () => { active = false; };
  }, [isCessation, cessationValid, sourceOrderItemId, start]);
  const cessationFieldsUnchanged = Boolean(savedConcurrent?.cessation &&
    sourceOrderItemId === savedConcurrent.cessation.source_order_item_id && start === savedConcurrent.cessation.cessation_date);
  const chosenUnit = options?.units.find(item => item.unit_id === targetUnitId);
  const chosenPosition = options?.positions.find(item => item.position_id === targetPositionId);
  const chosenReplacement = substitutes.find(item => item.employee_id === replacementEmployeeId);
  const effectiveUnitId = isReplacement ? chosenReplacement?.org_unit_id ?? savedConcurrent?.replacement?.org_unit_id ?? null : targetUnitId;
  const effectivePositionId = isReplacement ? chosenReplacement?.position_id ?? savedConcurrent?.replacement?.position_id ?? null : targetPositionId;
  const previewTransfer: TransferDetails | null = sentVersion?.transfer_details ?? (transferFieldsUnchanged ? savedTransfer :
    chosenUnit && chosenPosition ? {org_unit_id: chosenUnit.unit_id, position_id: chosenPosition.position_id,
      org_unit_ru: chosenUnit.name_ru, org_unit_kk: chosenUnit.name_kk,
      position_ru: chosenPosition.name_ru, position_kk: chosenPosition.name_kk, rate: transferRate} : null);
  const concurrentFieldsUnchanged = isCessation ? cessationFieldsUnchanged : Boolean(savedConcurrent && baseAssignmentId === savedConcurrent.base_assignment_id &&
    effectiveUnitId === savedConcurrent.org_unit_id && effectivePositionId === savedConcurrent.position_id &&
    (isPayReplacement ? Number(allowancePercent) === Number(savedConcurrent.allowance?.percent) &&
      (isOwnSalary || allowanceBasisRu.trim() === savedConcurrent.allowance?.basis_ru && allowanceBasisKk.trim() === savedConcurrent.allowance?.basis_kk)
      : Number(additionalRate) === Number(savedConcurrent.additional_rate)) &&
    (!isReplacement || end === detail?.leave_end_date && replacementEmployeeId === savedConcurrent.replacement?.employee_id));
  const chosenAssignment = concurrentOptions?.assignments.find(item => item.assignment_id === baseAssignmentId);
  const totalRate = chosenAssignment && Number(additionalRate) > 0
    ? String(Math.round((Number(chosenAssignment.rate) + Number(additionalRate)) * 100) / 100) : "";
  const previewConcurrent: ConcurrentDetails | null = sentVersion?.concurrent_details ?? (isCessation ?
    cessationFieldsUnchanged ? savedConcurrent :
      previewCessation?.cessation?.source_order_item_id === sourceOrderItemId &&
      previewCessation.cessation.cessation_date === start ? previewCessation : chosenSource ? {
      base_assignment_id: 0, base_rate: "", org_unit_id: 0, position_id: 0,
      org_unit_ru: chosenSource.org_unit_ru, org_unit_kk: chosenSource.org_unit_kk,
      position_ru: chosenSource.position_ru, position_kk: chosenSource.position_kk,
      additional_rate: chosenSource.rate,
      cessation: {source_order_item_id: chosenSource.source_order_item_id,
        source_order_id: chosenSource.source_order_id, source_order_number: chosenSource.source_order_number,
        source_order_date: chosenSource.source_order_date, source_start_date: chosenSource.source_start_date,
        cessation_date: start, remaining_rate: ""},
    } : null : concurrentFieldsUnchanged ? savedConcurrent :
    chosenAssignment && (isReplacement ? chosenReplacement : chosenUnit && chosenPosition) && (isPayReplacement ? Number(allowancePercent) > 0 : totalRate) ? {
      base_assignment_id: chosenAssignment.assignment_id, base_rate: chosenAssignment.rate,
      org_unit_id: effectiveUnitId!, position_id: effectivePositionId!,
      org_unit_ru: isReplacement ? chosenReplacement?.unit_name || "" : chosenUnit?.name_ru || "",
      org_unit_kk: isReplacement ? chosenReplacement?.unit_name_kk || "" : chosenUnit?.name_kk || "",
      position_ru: isReplacement ? chosenReplacement?.position_name || "" : chosenPosition?.name_ru || "",
      position_kk: isReplacement ? chosenReplacement?.position_name_kk || "" : chosenPosition?.name_kk || "",
      ...(isPayReplacement ? {allowance: {percent: allowancePercent,
        basis_ru: isOwnSalary ? "собственного должностного оклада" : allowanceBasisRu,
        basis_kk: isOwnSalary ? "өз лауазымдық айлықақымнан" : allowanceBasisKk,
        basis_type: isOwnSalary ? "RECIPIENT_BASE_SALARY" : "MANUAL"}}
        : {additional_rate: additionalRate, total_rate: totalRate}),
      ...(isReplacement ? {replacement: {employee_id: replacementEmployeeId!, employee_name_ru: chosenReplacement?.full_name || "",
        employee_name_kk: chosenReplacement?.full_name || "", end_date: end, org_unit_id: effectiveUnitId!, position_id: effectivePositionId!,
        org_unit_ru: chosenReplacement?.unit_name || "", org_unit_kk: chosenReplacement?.unit_name_kk || "",
        position_ru: chosenReplacement?.position_name || "", position_kk: chosenReplacement?.position_name_kk || ""}} : {}),
    } : null);
  const previewSpecial = sentVersion?.application_details ?? (isSupplementary
    ? {percent: supplementaryPercent, basis_ru: supplementaryBasisRu, basis_kk: supplementaryBasisKk}
    : isChildcare ? {birth_certificate_date: certificateDate, birth_certificate_number: certificateNumber}
    : isRecordChange ? recordValues : null);
  const document = template && snapshot ? renderApplicationDocument(template, snapshot, locale, previewStart, previewEnd, previewTransfer, previewConcurrent, previewSpecial) : null;
  const recordDateLabel = typeCode === "LEAVE.ANNUAL.RECALL.REQUEST" ? "Дата выхода после отзыва"
    : typeCode === "TERMINATION.EMPLOYEE_INITIATIVE.REQUEST" ? "Дата расторжения трудового договора"
    : typeCode === "LEAVE.CHILDCARE.RETURN.REQUEST" ? "Дата выхода на работу"
    : typeCode === "PERSONAL_NAME_CHANGE.REQUEST" ? "Дата изменения персональных данных" : "Дата начала действия";
  const dateHint = isCessation ? locale === "kk" ? "Қоса атқаруды тоқтататын күнді көрсетіңіз" : "Укажите первый день без совмещения"
    : isConcurrent ? locale === "kk" ? "Қоса атқарудың басталу күнін көрсетіңіз" : "Укажите дату начала совмещения"
    : isTransfer ? locale === "kk" ? "Ауыстыру күнін көрсетіңіз" : "Укажите дату перевода"
    : isSupplementary ? locale === "kk" ? "Қосымша ақы басталатын күнді көрсетіңіз" : "Укажите дату начала доплаты"
    : isMaterialAssistance ? locale === "kk" ? "Өтініш күнін көрсетіңіз" : "Укажите дату заявления"
    : isRecordChange ? locale === "kk" ? "Күшіне енетін күнді көрсетіңіз" : `Укажите: ${recordDateLabel.toLocaleLowerCase("ru-RU")}`
    : locale === "kk" ? "Демалыс күндерін көрсетіңіз" : "Укажите даты отпуска";
  const missingRequisites = document?.missing.filter(name => name !== "leave_start_date" && name !== "leave_end_date") ?? [];
  const savedFieldsUnchanged = Boolean(detail && locale === detail.language && start === detail.leave_start_date &&
    (isTransfer ? transferFieldsUnchanged : isConcurrent ? concurrentFieldsUnchanged :
      isSupplementary ? supplementaryPercent === detail.application_details?.percent &&
        supplementaryBasisRu.trim() === detail.application_details?.basis_ru && supplementaryBasisKk.trim() === detail.application_details?.basis_kk :
      isRecordChange ? recordSpecs.every(({key}) => recordValues[key] === (detail.application_details?.[key] ?? "")) :
      end === detail.leave_end_date && substituteEmployeeId === (detail.substitute_employee_id ?? null) &&
        (!isChildcare || certificateDate === detail.application_details?.birth_certificate_date && certificateNumber.trim() === detail.application_details?.birth_certificate_number)) &&
    explanation.trim() === (detail.explanation ?? ""));
  const canSave = editable && !loading && !busy && Boolean(detail || context?.status === "READY") && Boolean(template && snapshot &&
    (isTransfer ? start && targetUnitId && targetPositionId && Number(transferRate) > 0 :
      isSupplementary ? start && [25, 50].includes(Number(supplementaryPercent)) && supplementaryBasisRu.trim() && supplementaryBasisKk.trim() :
      isMaterialAssistance ? start :
      isRecordChange ? start && recordValid :
      isChildcare ? days && certificateDate && certificateNumber.trim() :
      isCessation ? cessationValid : isConcurrent ? start && baseAssignmentId && effectiveUnitId && effectivePositionId && (!isReplacement || replacementEmployeeId && end && end >= start) &&
        (isPayReplacement ? Number(allowancePercent) > 0 && (!isOwnSalary || [25, 50].includes(Number(allowancePercent))) &&
          (isOwnSalary || Boolean(allowanceBasisRu.trim() && allowanceBasisKk.trim())) : Number(additionalRate) > 0) : days));
  const canSubmit = (detail?.status === "DRAFT" || detail?.status === "RETURNED") && route?.ok && !busy && Boolean(document && !document.missing.length) &&
    savedFieldsUnchanged;
  const needsSubstituteConsent = Boolean(detail?.substitute_employee_id && detail.substitute_consent_status !== "APPROVED");

  async function save() {
    if (!canSave || !template) return;
    setBusy(true); setError("");
    let created = false;
    try {
      const fields = isCessation ? {language: locale, source_order_item_id: sourceOrderItemId!, cessation_date: start}
        : isSupplementary ? {language: locale, effective_date: start, supplementary_percent: supplementaryPercent,
          supplementary_basis_ru: supplementaryBasisRu.trim(), supplementary_basis_kk: supplementaryBasisKk.trim()}
        : isRecordChange ? {language: locale, effective_date: start, application_fields: recordValues}
        : isMaterialAssistance ? {language: locale, leave_start_date: start, leave_end_date: start}
        : isTransfer ? {language: locale, transfer_date: start,
        target_org_unit_id: targetUnitId!, target_position_id: targetPositionId!, transfer_rate: transferRate}
        : isConcurrent ? {language: locale, concurrent_start_date: start, base_assignment_id: baseAssignmentId!,
          target_org_unit_id: effectiveUnitId!, target_position_id: effectivePositionId!,
          ...(isPayReplacement ? {allowance_percent: allowancePercent,
            ...(!isOwnSalary ? {allowance_basis_ru: allowanceBasisRu.trim(), allowance_basis_kk: allowanceBasisKk.trim()} : {})}
            : {additional_rate: additionalRate}),
          ...(isReplacement ? {replacement_employee_id: replacementEmployeeId!, replacement_end_date: end} : {})}
        : { language: locale, leave_start_date: start, leave_end_date: end,
          ...(isChildcare ? {birth_certificate_date: certificateDate, birth_certificate_number: certificateNumber.trim()} : {}) };
      let current = detail;
      if (!current) {
        current = await createMyApplication({ ...fields, type_code: template.type_code, template_version_id: template.version_id });
        setDetail(current);
        created = true;
      }
      const changed = current.language !== locale || current.leave_start_date !== start ||
        (isCessation ? current.concurrent_details?.cessation?.source_order_item_id !== sourceOrderItemId ||
          current.leave_start_date !== start
          : isTransfer ? current.transfer_details?.org_unit_id !== targetUnitId ||
          current.transfer_details?.position_id !== targetPositionId || Number(current.transfer_details?.rate) !== Number(transferRate)
          : isConcurrent ? current.concurrent_details?.base_assignment_id !== baseAssignmentId ||
            current.concurrent_details?.org_unit_id !== effectiveUnitId || current.concurrent_details?.position_id !== effectivePositionId ||
            (isPayReplacement ? Number(current.concurrent_details?.allowance?.percent) !== Number(allowancePercent) ||
              !isOwnSalary && (current.concurrent_details?.allowance?.basis_ru !== allowanceBasisRu.trim() || current.concurrent_details?.allowance?.basis_kk !== allowanceBasisKk.trim())
              : Number(current.concurrent_details?.additional_rate) !== Number(additionalRate)) ||
            isReplacement && (current.concurrent_details?.replacement?.employee_id !== replacementEmployeeId || current.leave_end_date !== end)
          : isSupplementary ? current.application_details?.percent !== supplementaryPercent ||
            current.application_details?.basis_ru !== supplementaryBasisRu.trim() ||
            current.application_details?.basis_kk !== supplementaryBasisKk.trim() :
          isRecordChange ? recordSpecs.some(({key}) => (current!.application_details?.[key] ?? "") !== recordValues[key]) :
            current.leave_end_date !== end || (current.substitute_employee_id ?? null) !== substituteEmployeeId ||
            isChildcare && (current.application_details?.birth_certificate_date !== certificateDate ||
              current.application_details?.birth_certificate_number !== certificateNumber.trim())) ||
        (current.explanation ?? "") !== explanation.trim();
      if (changed) current = await updateMyApplication(current.application_id, { ...fields, expected_revision: current.revision,
        explanation: explanation.trim() || null, substitute_employee_id: isSingleDate ? null : substituteEmployeeId });
      setDetail(current);
      if (isTransfer && current.transfer_details) setTransferRate(current.transfer_details.rate);
      if (isConcurrent && current.concurrent_details) {
        setAdditionalRate(current.concurrent_details.additional_rate ?? "");
        setAllowancePercent(current.concurrent_details.allowance?.percent ?? "");
      }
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
      const fields = isCessation ? {language: detail.language,
        cessation_date: detail.leave_start_date,
        source_order_item_id: detail.concurrent_details?.cessation?.source_order_item_id}
        : isTransfer ? {language: detail.language, transfer_date: detail.leave_start_date,
        target_org_unit_id: detail.transfer_details?.org_unit_id,
        target_position_id: detail.transfer_details?.position_id, transfer_rate: detail.transfer_details?.rate}
        : isConcurrent ? {language: detail.language, concurrent_start_date: detail.leave_start_date,
          base_assignment_id: detail.concurrent_details?.base_assignment_id,
          target_org_unit_id: detail.concurrent_details?.org_unit_id,
          target_position_id: detail.concurrent_details?.position_id,
          ...(isPayReplacement ? {allowance_percent: detail.concurrent_details?.allowance?.percent,
            ...(!isOwnSalary ? {allowance_basis_ru: detail.concurrent_details?.allowance?.basis_ru,
              allowance_basis_kk: detail.concurrent_details?.allowance?.basis_kk} : {})}
            : {additional_rate: detail.concurrent_details?.additional_rate}),
          ...(isReplacement ? {replacement_employee_id: detail.concurrent_details?.replacement?.employee_id,
            replacement_end_date: detail.leave_end_date} : {})}
        : isSupplementary ? {language: detail.language, effective_date: detail.leave_start_date,
          supplementary_percent: detail.application_details?.percent,
          supplementary_basis_ru: detail.application_details?.basis_ru,
          supplementary_basis_kk: detail.application_details?.basis_kk}
        : isRecordChange ? {language: detail.language, effective_date: detail.leave_start_date,
          application_fields: recordValues}
        : {language: detail.language, leave_start_date: detail.leave_start_date, leave_end_date: detail.leave_end_date,
          ...(isChildcare ? {birth_certificate_date: detail.application_details?.birth_certificate_date,
            birth_certificate_number: detail.application_details?.birth_certificate_number} : {})};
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
      <h2 id="my-application-dialog-title" className="text-xl font-semibold">{detail ? detail.status === "DRAFT" ? "Черновик заявления" : detail.status === "RETURNED" ? "Возвращено на доработку" : detail.status === "REJECTED" ? "Отклонённое заявление" : detail.status === "WITHDRAWN" ? "Отозванное заявление" : detail.status === "SUBSTITUTE_PENDING" ? "Ожидает согласия замещающего" : detail.status === "ON_VISA" ? "На визировании" : "Завизированное заявление" : "Новое заявление"}</h2>
      <button type="button" onClick={onClose} disabled={busy} className="rounded border px-3 py-1 text-sm">Закрыть</button>
    </div>
    {loading ? <p className="mt-4">Загрузка данных сотрудника и шаблонов…</p> : <div className="mt-5 grid gap-6 lg:grid-cols-[minmax(16rem,21rem)_1fr]">
      <form onSubmit={event => { event.preventDefault(); void save(); }} className="space-y-4" data-testid="my-application-form">
        <fieldset disabled={!editable || busy} className="space-y-4">
        <label className="block text-sm font-medium">Вид заявления
          {detail ? <p className="mt-1 rounded border p-2">{locale === "kk" ? detail.name_kk : detail.name_ru}</p>
            : <select className={INPUT} value={selectedVersionId ?? ""} onChange={event => { const selected = templates.find(item => item.version_id === Number(event.target.value)); setSelectedVersionId(selected?.version_id ?? null); setTypeCode(selected?.type_code ?? ""); setTargetUnitId(null); setTargetPositionId(null); setReplacementEmployeeId(null); setSourceOrderItemId(null); setRecordFields({}); setSavedFeedback(false); }} data-testid="my-application-type">
              {templates.map(item => <option key={item.version_id} value={item.version_id}>{locale === "kk" ? item.name_kk : item.name_ru}</option>)}
            </select>}
        </label>
        {isMaterialAssistance ? <label className="block text-sm font-medium">Дата заявления
          <input type="date" className={INPUT} value={start} onChange={event => {setStart(event.target.value); setEnd(event.target.value); setSavedFeedback(false);}} data-testid="material-assistance-application-date" />
        </label> : isSupplementary ? <>
          <label className="block text-sm font-medium">Дата начала доплаты<input type="date" className={INPUT} value={start}
            onChange={event => {setStart(event.target.value); setEnd(event.target.value); setSavedFeedback(false);}} data-testid="supplementary-effective-date" /></label>
          <label className="block text-sm font-medium">Размер доплаты<select className={INPUT} value={supplementaryPercent}
            onChange={event => {setSupplementaryPercent(event.target.value); setSavedFeedback(false);}} data-testid="supplementary-percent">
            <option value="">Выберите процент</option><option value="25">25%</option><option value="50">50%</option></select></label>
          <label className="block text-sm font-medium">Основание RU<input className={INPUT} maxLength={500} value={supplementaryBasisRu}
            onChange={event => {setSupplementaryBasisRu(event.target.value); setSavedFeedback(false);}} data-testid="supplementary-basis-ru" /></label>
          <label className="block text-sm font-medium">Негіз KK<input className={INPUT} maxLength={500} value={supplementaryBasisKk}
            onChange={event => {setSupplementaryBasisKk(event.target.value); setSavedFeedback(false);}} data-testid="supplementary-basis-kk" /></label>
        </> : isRecordChange ? <>
          <label className="block text-sm font-medium">{recordDateLabel}<input type="date" className={INPUT} value={start}
            onChange={event => {setStart(event.target.value); setEnd(event.target.value); setSavedFeedback(false);}} data-testid="record-change-effective-date" /></label>
          {recordSpecs.map(field => <label key={field.key} className="block text-sm font-medium">{field.label}
            {field.options ? <select className={INPUT} value={recordFields[field.key] ?? ""}
              onChange={event => {setRecordFields(current => ({...current,[field.key]:event.target.value})); setSavedFeedback(false);}} data-testid={`record-change-${field.key}`}>
                <option value="">Выберите</option>{field.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select> : field.multiline ? <textarea className={INPUT} maxLength={2000} value={recordFields[field.key] ?? ""}
              onChange={event => {setRecordFields(current => ({...current,[field.key]:event.target.value})); setSavedFeedback(false);}} data-testid={`record-change-${field.key}`} />
              : <input type={field.date ? "date" : "text"} className={INPUT} maxLength={field.date ? undefined : 2000} value={recordFields[field.key] ?? ""}
                onChange={event => {setRecordFields(current => ({...current,[field.key]:event.target.value})); setSavedFeedback(false);}} data-testid={`record-change-${field.key}`} />}
          </label>)}
        </> : isCessation ? <>
          <label className="block text-sm font-medium">Какое совмещение прекратить
            <select className={INPUT} value={sourceOrderItemId ?? ""} onChange={event => { setSourceOrderItemId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="cessation-source-order-item">
              <option value="">Выберите совмещение</option>
              {cessationSources.map(item => <option key={item.source_order_item_id} value={item.source_order_item_id}>
                №{item.source_order_number} от {item.source_order_date} · {locale === "kk" ? item.position_kk : item.position_ru} · {locale === "kk" ? item.org_unit_kk : item.org_unit_ru} · {item.rate.replace(".", ",")} ставки · с {item.source_start_date}
              </option>)}
            </select>
          </label>
          <label className="block text-sm font-medium">Первый день без совмещения
            <input type="date" className={INPUT} value={start} min={sourceStart || undefined} onChange={event => { setStart(event.target.value); setEnd(event.target.value); setSavedFeedback(false); }} data-testid="cessation-effective-date" />
          </label>
          {start && sourceStart && start < sourceStart ? <p role="alert" className="text-sm text-red-700" data-testid="cessation-date-error">Дата прекращения не может быть раньше начала выбранного совмещения ({sourceStart}).</p> : null}
          <p className="text-sm" data-testid="cessation-remaining-rate">Оставшаяся ставка на эту дату: {previewConcurrent?.cessation?.remaining_rate?.replace(".", ",") || "после сохранения"}</p>
        </> : isTransfer ? <>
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
          <label className="block text-sm font-medium">{isReplacement ? "Дата начала замещения" : "Дата начала совмещения"}<input type="date" className={INPUT} value={start} onChange={event => { setStart(event.target.value); if (!isReplacement) setEnd(event.target.value); setSavedFeedback(false); }} data-testid="concurrent-application-date" /></label>
          {isReplacement ? <><label className="block text-sm font-medium">Дата окончания замещения (включительно)<input type="date" className={INPUT} value={end} min={start} onChange={event => {setEnd(event.target.value); setSavedFeedback(false);}} data-testid="replacement-application-end-date" /></label>
            <label className="block text-sm font-medium">Замещаемый сотрудник<select className={INPUT} value={replacementEmployeeId ?? ""} onChange={event => { setReplacementEmployeeId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="replacement-application-employee"><option value="">Выберите сотрудника</option>{substitutes.filter(item => item.org_unit_id && item.position_id).map(item => <option key={item.employee_id} value={item.employee_id}>{item.full_name} — {locale === "kk" ? item.position_name_kk : item.position_name}</option>)}</select></label></> : null}
          <label className="block text-sm font-medium">Основное назначение
            <select className={INPUT} value={baseAssignmentId ?? ""} onChange={event => { setBaseAssignmentId(event.target.value ? Number(event.target.value) : null); setSavedFeedback(false); }} data-testid="concurrent-application-assignment">
              <option value="">Выберите действующее назначение</option>
              {concurrentOptions?.assignments.map(item => <option key={item.assignment_id} value={item.assignment_id}>
                {locale === "kk" ? item.position_kk : item.position_ru} — {locale === "kk" ? item.org_unit_kk : item.org_unit_ru} · {item.rate.replace(".", ",")} ставки
              </option>)}
            </select>
          </label>
          {!isReplacement ? <><label className="block text-sm font-medium">Подразделение по совмещению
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
          </label></> : <p className="text-sm">{chosenReplacement ? `${locale === "kk" ? chosenReplacement.unit_name_kk : chosenReplacement.unit_name} · ${locale === "kk" ? chosenReplacement.position_name_kk : chosenReplacement.position_name}` : "Подразделение и должность заполнятся из назначения замещаемого."}</p>}
          {isPayReplacement ? <>
            <label className="block text-sm font-medium">Процент доплаты{isOwnSalary ? " (25% или 50%)" : ""}
              {isOwnSalary ? <select className={INPUT} value={allowancePercent} onChange={event => {setAllowancePercent(event.target.value); setSavedFeedback(false);}} data-testid="replacement-allowance-percent"><option value="">Выберите процент</option><option value="25">25%</option><option value="50">50%</option></select>
                : <input type="number" min="0.01" step="0.01" className={INPUT} value={allowancePercent} onChange={event => {setAllowancePercent(event.target.value); setSavedFeedback(false);}} data-testid="replacement-allowance-percent" />}
            </label>
            {isOwnSalary ? <p className="text-sm">База доплаты — собственный должностной оклад по выбранному назначению.</p> : <>
              <label className="block text-sm font-medium">База доплаты RU<input className={INPUT} maxLength={500} value={allowanceBasisRu} onChange={event => {setAllowanceBasisRu(event.target.value); setSavedFeedback(false);}} data-testid="replacement-allowance-basis-ru" /></label>
              <label className="block text-sm font-medium">Қосымша ақы базасы KK<input className={INPUT} maxLength={500} value={allowanceBasisKk} onChange={event => {setAllowanceBasisKk(event.target.value); setSavedFeedback(false);}} data-testid="replacement-allowance-basis-kk" /></label>
            </>}
          </> : <>
            <label className="block text-sm font-medium">Дополнительная ставка<input type="number" min="0.01" step="0.01" className={INPUT} value={additionalRate} onChange={event => { setAdditionalRate(event.target.value); setSavedFeedback(false); }} data-testid="concurrent-application-additional-rate" /></label>
            <p className="text-sm" data-testid="concurrent-application-total-rate">Общая ставка: {previewConcurrent?.total_rate?.replace(".", ",") || "—"}</p>
          </>}
        </> : <>
          <label className="block text-sm font-medium">Дата начала<input type="date" className={INPUT} value={start} onChange={event => { setStart(event.target.value); setSavedFeedback(false); }} /></label>
          <label className="block text-sm font-medium">Дата окончания (включительно)<input type="date" className={INPUT} value={end} onChange={event => { setEnd(event.target.value); setSavedFeedback(false); }} /></label>
          {isChildcare ? <>
            <label className="block text-sm font-medium">Дата свидетельства о рождении<input type="date" className={INPUT} value={certificateDate}
              onChange={event => {setCertificateDate(event.target.value); setSavedFeedback(false);}} data-testid="childcare-certificate-date" /></label>
            <label className="block text-sm font-medium">Номер свидетельства о рождении<input className={INPUT} maxLength={100} value={certificateNumber}
              onChange={event => {setCertificateNumber(event.target.value); setSavedFeedback(false);}} data-testid="childcare-certificate-number" /></label>
          </> : null}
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
          typeCode={detail.type_code}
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
