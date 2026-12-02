import { calculateKazakhPersonForm } from "@/app/directory/personnel/_lib/kazakhDocumentForms";
import { russianEmployeeDativeForOrder, russianEmployeeGenitiveForOrder, russianReferenceCase } from "@/app/directory/personnel/_lib/personnelOrderRussianWording";
import type { ApplicationLocale, ApplicationSnapshot, PublishedApplicationTemplate, TransferDetails, ConcurrentDetails } from "./myApplicationsApi.client";

const titleCase = (value: string) => value ? value[0].toLocaleUpperCase("ru-RU") + value.slice(1) : "";
const dateText = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value.slice(8)}.${value.slice(5, 7)}.${value.slice(0, 4)}` : "";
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
  };
  const required = template.type_code === "CONCURRENT_DUTY.REQUEST"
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
