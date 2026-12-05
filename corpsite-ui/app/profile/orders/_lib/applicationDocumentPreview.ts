import { calculateKazakhPersonForm } from "@/app/directory/personnel/_lib/kazakhDocumentForms";
import { russianEmployeeDativeForOrder, russianEmployeeGenitiveForOrder, russianReferenceCase } from "@/app/directory/personnel/_lib/personnelOrderRussianWording";
import type { ApplicationLocale, ApplicationSnapshot, PublishedApplicationTemplate, TransferDetails, ConcurrentDetails } from "./myApplicationsApi.client";

const titleCase = (value: string) => value ? value[0].toLocaleUpperCase("ru-RU") + value.slice(1) : "";
const dateText = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value.slice(8)}.${value.slice(5, 7)}.${value.slice(0, 4)}` : "";
const rateText = (value?: string) => value ? (value.includes(".") ? value.replace(".", ",") : `${value},0`) : "";
export function inclusiveCalendarDays(start: string, end: string): number | null {
  const first = Date.parse(`${start}T00:00:00Z`);
  const last = Date.parse(`${end}T00:00:00Z`);
  return Number.isFinite(first) && Number.isFinite(last) && last >= first ? Math.round((last - first) / 86400000) + 1 : null;
}

export function renderApplicationDocument(template: PublishedApplicationTemplate, snapshot: ApplicationSnapshot,
  locale: ApplicationLocale, start: string, end: string, transfer?: TransferDetails | null, concurrent?: ConcurrentDetails | null) {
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
  };
  const replacement = template.type_code === "CONCURRENT_DUTY.REQUEST" && /\{\{\s*replacement_/.test(template.body_ru + template.body_kk);
  const payReplacement = replacement && /\{\{\s*allowance_percent\s*\}\}/.test(template.body_ru + template.body_kk);
  const ownSalary = payReplacement && /\{\{\s*own_salary_basis\s*\}\}/.test(template.body_ru + template.body_kk);
  const cessation = template.type_code === "CONCURRENT_DUTY.REQUEST" && /\{\{\s*cessation_date\s*\}\}/.test(template.body_ru + template.body_kk);
  const required = cessation
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "cessation_date", "source_order_number", "source_order_date", "cessation_position", "cessation_org_unit", "cessation_rate", "remaining_rate"]
    : replacement
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "replacement_start_date", "replacement_end_date", "replacement_employee", "replacement_org_unit", "replacement_position", ...(payReplacement ? ["allowance_percent", ownSalary ? "own_salary_basis" : "allowance_basis"] : ["additional_rate", "total_rate"])]
    : template.type_code === "CONCURRENT_DUTY.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "concurrent_start_date", "concurrent_org_unit", "concurrent_position", "additional_rate", "total_rate"]
    : template.type_code === "TRANSFER.REQUEST"
    ? ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "transfer_date", "target_org_unit", "target_position", "transfer_rate"]
    : ["recipient_position", "organization_name", "recipient_full_name", "employee_full_name", "employee_position", "employee_department", "leave_start_date", "leave_end_date"];
  const missing = required.filter(key => !values[key]);
  const replace = (source: string) => source.replace(/\{\{\s*([a-z_]+)\s*\}\}/g, (_match, key: string) => values[key] || `{{${key}}}`);
  return {
    header: replace(template[`header_${locale}`]),
    title: replace(template[`title_${locale}`]),
    body: replace(template[`body_${locale}`]),
    signature: replace(template[`signature_${locale}`]),
    missing,
  };
}
