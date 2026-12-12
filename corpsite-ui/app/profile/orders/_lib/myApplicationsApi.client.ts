"use client";

import { apiFetchJson } from "@/lib/api";

export type ApplicationLocale = "ru" | "kk";
export type ApplicationPerson = {
  fio: string; first_name: string; middle_name: string; last_name: string;
  document_forms_ru: Record<string, string>; document_forms_kk: Record<string, string>;
  position: { name: string; name_kk: string; document_possessive_kk: string };
  org_unit: { unit_id: number | null; name: string; name_kk: string };
};
export type ApplicationSnapshot = {
  employee_id: number;
  employee: ApplicationPerson;
  director: ApplicationPerson;
  director_assignment_id: number;
  organization_ru: string;
  organization_kk: string;
  organization_unit_id: number;
};
export type ApplicationContext = {
  status: "READY" | "NO_EMPLOYEE_LINK" | "IDENTITY_AMBIGUOUS" | "CONTEXT_INCOMPLETE";
  reason: string | null;
  snapshot: ApplicationSnapshot | null;
};
export type TransferDetails = { org_unit_id: number; position_id: number; org_unit_ru: string; org_unit_kk: string;
  position_ru: string; position_kk: string; rate: string };
export type ConcurrentDetails = Omit<TransferDetails, "rate"> & {
  base_assignment_id: number; base_rate: string; additional_rate?: string; total_rate?: string;
  allowance?: {percent: string; basis_ru: string; basis_kk: string; basis_type: string};
  cessation?: {source_order_item_id: number; source_order_id: number; source_order_number: string;
    source_order_date: string; source_start_date: string; cessation_date: string; remaining_rate: string};
  replacement?: { employee_id: number; employee_name_ru: string; employee_name_kk: string; end_date: string;
    org_unit_id: number; position_id: number; org_unit_ru: string; org_unit_kk: string;
    position_ru: string; position_kk: string } };
export type SpecialApplicationDetails = { percent?: string; basis_ru?: string; basis_kk?: string;
  birth_certificate_date?: string; birth_certificate_number?: string;
  [field: string]: string | undefined };
export type TransferOptions = { units: Array<{ unit_id: number; name_ru: string; name_kk: string }>;
  positions: Array<{ position_id: number; name_ru: string; name_kk: string }> };
export type ConcurrentOptions = TransferOptions & { assignments: Array<{ assignment_id: number; rate: string;
  is_primary: boolean; position_ru: string; position_kk: string; org_unit_ru: string; org_unit_kk: string }> };
export type CessationSource = {source_order_item_id: number; source_order_id: number;
  source_order_number: string; source_order_date: string; source_start_date: string;
  position_ru: string; position_kk: string; org_unit_ru: string; org_unit_kk: string; rate: string};
export type PublishedApplicationTemplate = {
  type_code: string; name_ru: string; name_kk: string;
  version_id: number; version_number: number;
  header_ru: string; header_kk: string; title_ru: string; title_kk: string;
  body_ru: string; body_kk: string; signature_ru: string; signature_kk: string;
};
export type MyApplicationSummary = {
  application_id: number; type_code: string; name_ru: string; name_kk: string;
  language: ApplicationLocale; leave_start_date: string; leave_end_date: string;
  transfer_details?: TransferDetails | null;
  concurrent_details?: ConcurrentDetails | null;
  application_details?: SpecialApplicationDetails | null;
  template_version_id: number; version_number: number; revision: number; created_at: string; updated_at: string;
  status: "DRAFT" | "ON_VISA" | "VISA_APPROVED" | "RETURNED" | "SUBSTITUTE_PENDING" | "REJECTED" | "WITHDRAWN";
  submitted_at: string | null; visa_decided_at: string | null;
  return_reason?: string | null; substitute_consent_status?: "PENDING" | "APPROVED" | "DECLINED" | null;
  substitute_employee_id?: number | null;
  personnel_order_id?: number | null;
};
export type ApplicationEvent = { event_id: number; event_code: string; actor_user_id: number; actor_name: string | null; comment: string | null; submitted_snapshot: SubmittedApplication | null; created_at: string };
export type MyApplicationDetail = MyApplicationSummary & PublishedApplicationTemplate & {
  context_snapshot: ApplicationSnapshot;
  submitted_snapshot: SubmittedApplication | null;
  explanation: string | null; substitute_comment: string | null; history: ApplicationEvent[];
  can_prepare_personnel_order?: boolean; personnel_order_id?: number | null;
};
export type ApplicationRoute = { ok: boolean; code: string; reason: string | null; reviewer: { user_id: number; employee_id: number; fio: string; position: string } | null };
export type SubmittedApplication = Pick<PublishedApplicationTemplate, "type_code" | "header_ru" | "header_kk" | "title_ru" | "title_kk" | "body_ru" | "body_kk" | "signature_ru" | "signature_kk"> & { application_id: number; language: ApplicationLocale; leave_start_date: string; leave_end_date: string; transfer_details?: TransferDetails | null; concurrent_details?: ConcurrentDetails | null; application_details?: SpecialApplicationDetails | null; template_version_id: number; revision: number; context_snapshot: ApplicationSnapshot; org_unit_id: number; org_group_id: number; reviewer: NonNullable<ApplicationRoute["reviewer"]>; route_code: string; explanation: string | null; substitute: { employee_id: number; user_id: number; full_name: string } | null };
export type VisaInboxItem = { application_id: number; status: "ON_VISA" | "VISA_APPROVED"; submitted_snapshot: SubmittedApplication; submitted_at: string; visa_decided_at: string | null; visa_decided_by_user_id: number | null; can_visa: boolean; history?: ApplicationEvent[]; can_prepare_personnel_order?: boolean; personnel_order_id?: number | null };
export type SubstituteCandidate = { employee_id: number; full_name: string; position_name: string;
  position_name_kk?: string; position_id?: number; unit_name?: string; unit_name_kk?: string; org_unit_id?: number };
export type SubstitutionInboxItem = { application_id: number; status: "SUBSTITUTE_PENDING"; submitted_snapshot: SubmittedApplication; submitted_at: string };

const BASE = "/api/ppr/me/applications";
export const getMyApplicationContext = () => apiFetchJson<ApplicationContext>(`${BASE}/context`);
export const getTransferApplicationOptions = () => apiFetchJson<TransferOptions>(`${BASE}/transfer-options`);
export const getConcurrentApplicationOptions = () => apiFetchJson<ConcurrentOptions>(`${BASE}/concurrent-options`);
export const getCessationApplicationOptions = () => apiFetchJson<CessationSource[]>(`${BASE}/cessation-options`);
export const getCessationApplicationPreview = (sourceOrderItemId: number, cessationDate: string) =>
  apiFetchJson<ConcurrentDetails>(`${BASE}/cessation-preview?source_order_item_id=${sourceOrderItemId}&cessation_date=${encodeURIComponent(cessationDate)}`);
export const getPublishedApplicationTemplates = () => apiFetchJson<PublishedApplicationTemplate[]>(`${BASE}/templates`);
export const listMyApplications = () => apiFetchJson<MyApplicationSummary[]>(BASE);
export const getMyApplication = (id: number) => apiFetchJson<MyApplicationDetail>(`${BASE}/${id}`);
export type ApplicationWriteFields = { language: ApplicationLocale; leave_start_date?: string; leave_end_date?: string;
  effective_date?: string; supplementary_percent?: string; supplementary_basis_ru?: string; supplementary_basis_kk?: string;
  birth_certificate_date?: string; birth_certificate_number?: string;
  application_fields?: Record<string, string>;
  transfer_date?: string; target_org_unit_id?: number; target_position_id?: number; transfer_rate?: string;
  concurrent_start_date?: string; base_assignment_id?: number; additional_rate?: string;
  source_order_item_id?: number; cessation_date?: string;
  replacement_employee_id?: number; replacement_end_date?: string;
  allowance_percent?: string; allowance_basis_ru?: string; allowance_basis_kk?: string };
export const createMyApplication = (body: { type_code: string; template_version_id: number } & ApplicationWriteFields) =>
  apiFetchJson<MyApplicationDetail>(BASE, { method: "POST", body });
export const updateMyApplication = (id: number, body: { expected_revision: number; refresh_context?: boolean; explanation?: string | null; substitute_employee_id?: number | null } & ApplicationWriteFields) =>
  apiFetchJson<MyApplicationDetail>(`${BASE}/${id}`, { method: "PUT", body });
export const getMyApplicationRoute = (id: number) => apiFetchJson<ApplicationRoute>(`${BASE}/${id}/route`);
export const submitMyApplication = (id: number, revision: number) => apiFetchJson<MyApplicationDetail>(`${BASE}/${id}/submit`, { method: "POST", body: { expected_revision: revision } });
export const listVisaInbox = () => apiFetchJson<VisaInboxItem[]>(`${BASE}/visa/inbox`);
export const getVisaInboxItem = (id: number) => apiFetchJson<VisaInboxItem>(`${BASE}/visa/inbox/${id}`);
export const approveVisa = (id: number) => apiFetchJson<VisaInboxItem>(`${BASE}/visa/inbox/${id}/approve`, { method: "POST" });
export const returnVisa = (id: number, reason: string) => apiFetchJson<{ application_id: number; status: "RETURNED" }>(`${BASE}/visa/inbox/${id}/return`, {method:"POST",body:{reason}});
export const rejectVisa = (id: number, reason: string) => apiFetchJson<{ application_id: number; status: "REJECTED" }>(`${BASE}/visa/inbox/${id}/reject`, {method:"POST",body:{reason}});
export const withdrawMyApplication = (id: number) => apiFetchJson<{ application_id: number; status: "WITHDRAWN" }>(`${BASE}/${id}/withdraw`, {method:"POST"});
export const createPersonnelOrderFromApplication = (id: number, amountTenge?: string) => apiFetchJson<{ order_id: number; created: boolean; order_type_code: string }>(`${BASE}/visa/inbox/${id}/personnel-order`, {method:"POST", ...(amountTenge ? {body:{amount_tenge:amountTenge}} : {})});
export const listSubstituteCandidates = () => apiFetchJson<SubstituteCandidate[]>(`${BASE}/substitutes`);
export const listSubstitutionInbox = () => apiFetchJson<SubstitutionInboxItem[]>(`${BASE}/substitution/inbox`);
export const decideSubstitution = (id: number, agree: boolean, comment: string | null) => apiFetchJson<{application_id:number; status:string; decision:string}>(`${BASE}/substitution/inbox/${id}/decision`, {method:"POST",body:{agree,comment}});
