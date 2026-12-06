import { calculateKazakhPersonForm } from "@/app/directory/personnel/_lib/kazakhDocumentForms";
import { russianEmployeeDativeForOrder, russianEmployeeGenitiveForOrder, russianReferenceCase } from "@/app/directory/personnel/_lib/personnelOrderRussianWording";
import type { ApplicationLocale, ApplicationSnapshot, PublishedApplicationTemplate, TransferDetails, ConcurrentDetails, SpecialApplicationDetails } from "./myApplicationsApi.client";
import { applicationVariantTokens } from "./applicationVariantDetails";

const titleCase = (value: string) => value ? value[0].toLocaleUpperCase("ru-RU") + value.slice(1) : "";
const dateText = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value.slice(8)}.${value.slice(5, 7)}.${value.slice(0, 4)}` : "";
const rateText = (value?: string) => value ? (value.includes(".") ? value.replace(".", ",") : `${value},0`) : "";
const recordFields = (details?: SpecialApplicationDetails | null): Record<string, string> => ({
  education_level_ru: details?.education_level_ru || "", education_level_kk: details?.education_level_kk || "",
  education_specialty_ru: details?.education_specialty_ru || "", education_specialty_kk: details?.education_specialty_kk || "",
  education_document_kind_ru: details?.education_document_kind_ru || "", education_document_kind_kk: details?.education_document_kind_kk || "",
  education_document_number: details?.education_document_number || "", education_document_date: dateText(details?.education_document_date || ""),
  medical_specialty_ru: details?.medical_specialty_ru || "", medical_specialty_kk: details?.medical_specialty_kk || "",
  category_level_ru: details?.category_level_ru || "", category_level_kk: details?.category_level_kk || "",
  category_valid_until: dateText(details?.category_valid_until || ""), certificate_number: details?.certificate_number || "",
  certificate_date: dateText(details?.certificate_date || ""),
  service_length_ru: details?.service_length_ru || "", service_length_kk: details?.service_length_kk || "",
  basis_ru: details?.basis_ru || "", basis_kk: details?.basis_kk || "",
});
export function inclusiveCalendarDays(start: string, end: string): number | null {
  const first = Date.parse(`${start}T00:00:00Z`);
  const last = Date.parse(`${end}T00:00:00Z`);
  return Number.isFinite(first) && Number.isFinite(last) && last >= first ? Math.round((last - first) / 86400000) + 1 : null;
}

export function renderApplicationDocument(template: PublishedApplicationTemplate, snapshot: ApplicationSnapshot,
  locale: ApplicationLocale, start: string, end: string, transfer?: TransferDetails | null, concurrent?: ConcurrentDetails | null,
  special?: SpecialApplicationDetails | null) {
  const directorKk = calculateKazakhPersonForm(snapshot.director, "dative");
  const possessiveKk = snapshot.director.position.document_possessive_kk.trim();
  const directorPositionKk = possessiveKk.endsWith("ы") ? `${possessiveKk}на`
    : possessiveKk.endsWith("і") ? `${possessiveKk}не` : "";
  const values: Record<string, string> = locale === "ru" ? {
    recipient_position: titleCase(russianReferenceCase(snapshot.director.position.name, "dative")),
    organization_name: snapshot.organization_ru,
    recipient_full_name: russianEmployeeDativeForOrder(snapshot.director),
    employee_full_name: russianEmployeeGenitiveForOrder(snapshot.employee),
    employee_position: snapshot.employee.position.name,
    employee_department: snapshot.employee.org_unit.name,
    leave_start_date: dateText(start), leave_end_date: dateText(end),
    transfer_date: dateText(start), target_org_unit: transfer?.org_unit_ru || "",
    target_position: transfer?.position_ru || "",
    transfer_rate: transfer?.rate ? (transfer.rate.includes(".") ? transfer.rate.replace(".", ",") : `${transfer.rate},0`) : "",
    concurrent_start_date: dateText(start), concurrent_org_unit: concurrent?.org_unit_ru || "",
    concurrent_position: concurrent?.position_ru || "", additional_rate: concurrent?.additional_rate?.replace(".", ",") || "",
    total_rate: concurrent?.total_rate?.replace(".", ",") || "",
    cessation_date: dateText(start),
    source_order_number: concurrent?.cessation?.source_order_number || "",
    source_order_date: dateText(concurrent?.cessation?.source_order_date || ""),
    cessation_position: concurrent?.position_ru || "",
    cessation_org_unit: concurrent?.org_unit_ru || "",
    cessation_rate: rateText(concurrent?.additional_rate),
    remaining_rate: rateText(concurrent?.cessation?.remaining_rate),
    replacement_start_date: dateText(start), replacement_end_date: dateText(end),
    replacement_employee: concurrent?.replacement?.employee_name_ru || "",
    replacement_org_unit: concurrent?.replacement?.org_unit_ru || "",
    replacement_position: concurrent?.replacement?.position_ru || "",
    allowance_percent: concurrent?.allowance?.percent?.replace(".", ",") || "",
    allowance_basis: concurrent?.allowance?.basis_ru || "",
    own_salary_basis: concurrent?.allowance?.basis_type === "RECIPIENT_BASE_SALARY" ? concurrent.allowance.basis_ru : "",
    effective_date: dateText(start), supplementary_percent: special?.percent || "",
    supplementary_basis: special?.basis_ru || "",
    birth_certificate_date: dateText(special?.birth_certificate_date || ""),
    birth_certificate_number: special?.birth_certificate_number || "",
    ...recordFields(special),
  } : {
    recipient_position: titleCase(directorPositionKk),
    organization_name: snapshot.organization_kk,
    recipient_full_name: directorKk.needsReview ? "" : directorKk.value,
    employee_full_name: snapshot.employee.fio,
    employee_position: snapshot.employee.position.name_kk,
    employee_department: snapshot.employee.org_unit.name_kk,
    leave_start_date: dateText(start), leave_end_date: dateText(end),
    transfer_date: dateText(start), target_org_unit: transfer?.org_unit_kk || "",
    target_position: transfer?.position_kk || "", transfer_rate: transfer?.rate || "",
    concurrent_start_date: dateText(start), concurrent_org_unit: concurrent?.org_unit_kk || "",
    concurrent_position: concurrent?.position_kk || "", additional_rate: concurrent?.additional_rate?.replace(".", ",") || "",
    total_rate: concurrent?.total_rate?.replace(".", ",") || "",
    cessation_date: dateText(start),
    source_order_number: concurrent?.cessation?.source_order_number || "",
    source_order_date: dateText(concurrent?.cessation?.source_order_date || ""),
    cessation_position: concurrent?.position_kk || "",
    cessation_org_unit: concurrent?.org_unit_kk || "",
    cessation_rate: rateText(concurrent?.additional_rate),
    remaining_rate: rateText(concurrent?.cessation?.remaining_rate),
    replacement_start_date: dateText(start), replacement_end_date: dateText(end),
    replacement_employee: concurrent?.replacement?.employee_name_kk || "",
    replacement_org_unit: concurrent?.replacement?.org_unit_kk || "",
    replacement_position: concurrent?.replacement?.position_kk || "",
    allowance_percent: concurrent?.allowance?.percent?.replace(".", ",") || "",
    allowance_basis: concurrent?.allowance?.basis_kk || "",
    own_salary_basis: concurrent?.allowance?.basis_type === "RECIPIENT_BASE_SALARY" ? concurrent.allowance.basis_kk : "",
    effective_date: dateText(start), supplementary_percent: special?.percent || "",
    supplementary_basis: special?.basis_kk || "",
    birth_certificate_date: dateText(special?.birth_certificate_date || ""),
    birth_certificate_number: special?.birth_certificate_number || "",
    ...recordFields(special),
  };
  Object.assign(values, applicationVariantTokens(template.type_code, special, locale));
  const replacement = template.type_code === "CONCURRENT_DUTY.REQUEST" && /\{\{\s*replacement_/.test(template.body_ru + template.body_kk);
  const payReplacement = replacement && /\{\{\s*allowance_percent\s*\}\}/.test(template.body_ru + template.body_kk);
  const ownSalary = payReplacement && /\{\{\s*own_salary_basis\s*\}\}/.test(template.body_ru + template.body_kk);
  const cessation = template.type_code === "CONCURRENT_DUTY.REQUEST" && /\{\{\s*cessation_date\s*\}\}/.test(template.body_ru + template.body_kk);
  const required = cessation
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "cessation_date", "source_order_number", "source_order_date", "cessation_position", "cessation_org_unit", "cessation_rate", "remaining_rate"]
    : replacement
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "replacement_start_date", "replacement_end_date", "replacement_employee", "replacement_org_unit", "replacement_position", ...(payReplacement ? ["allowance_percent", ownSalary ? "own_salary_basis" : "allowance_basis"] : ["additional_rate", "total_rate"])]
    : template.type_code === "SUPPLEMENTARY_PAY.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", "supplementary_percent", "supplementary_basis"]
    : template.type_code === "LEAVE.CHILDCARE.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "leave_start_date", "leave_end_date", "birth_certificate_date", "birth_certificate_number"]
    : template.type_code === "EDUCATION_INFORMATION_CHANGE.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", `education_level_${locale}`, `education_specialty_${locale}`, `education_document_kind_${locale}`, "education_document_number", "education_document_date"]
    : template.type_code === "QUALIFICATION_CATEGORY.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", `medical_specialty_${locale}`, `category_level_${locale}`, "category_valid_until", "certificate_number", "certificate_date"]
    : template.type_code === "SERVICE_LENGTH_CHANGE.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", `service_length_${locale}`, `basis_${locale}`]
    : template.type_code === "LEAVE.ANNUAL.RECALL.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", "original_leave_start", "original_leave_end", `recall_statement_${locale}`]
    : template.type_code === "TERMINATION.EMPLOYEE_INITIATIVE.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date"]
    : template.type_code === "LEAVE.CHILDCARE.RETURN.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", `return_statement_${locale}`]
    : template.type_code === "PERSONAL_NAME_CHANGE.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "effective_date", `name_change_subject_${locale}`, `name_change_details_${locale}`, `identity_document_kind_${locale}`, "identity_document_number", "identity_document_date"]
    : template.type_code === "CONCURRENT_DUTY.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "concurrent_start_date", "concurrent_org_unit", "concurrent_position", "additional_rate", "total_rate"]
    : template.type_code === "TRANSFER.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "transfer_date", "target_org_unit", "target_position", "transfer_rate"]
    : ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "leave_start_date", "leave_end_date"];
  const missing = required.filter(key => !values[key]);
  const replace = (source: string) => source.replace(/\{\{\s*([a-z_]+)\s*\}\}/g,
    (_match, key: string) => Object.prototype.hasOwnProperty.call(values, key) ? values[key] : `{{${key}}}`);
  return {
    header: replace(template[`header_${locale}`]),
    title: replace(template[`title_${locale}`]),
    body: template.type_code === "LEAVE.CHILDCARE.RETURN.REQUEST"
      ? replace(template[`body_${locale}`]).trimEnd()
      : replace(template[`body_${locale}`]),
    signature: replace(template[`signature_${locale}`]),
    missing,
  };
}
