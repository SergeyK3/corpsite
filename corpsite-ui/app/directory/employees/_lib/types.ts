// corpsite-ui/app/directory/employees/_lib/types.ts

export type Department = {
  id: number | null;
  name: string | null;
};

export type Position = {
  translation_status?: "confirmed" | "needs_review";
  document_form_status?: "confirmed" | "needs_review";
  family_name_ru?: string | null;
  job_code?: string | null;
  job_nameru?: string | null;
  job_namekk?: string | null;
  job_namekk_doc?: string | null;
  id: number | null;
  name: string | null;
  name_kk?: string | null;
  document_possessive_kk?: string | null;
  document_nominative_ru?: string | null;
  document_genitive_ru?: string | null;
  type_code?: number | null;
};

export type OrgUnitRef = {
  unit_id: number | null;
  name: string | null;
  name_kk?: string | null;
  document_genitive_kk?: string | null;
  document_genitive_ru?: string | null;
  code: string | null;
  parent_unit_id: number | null;
  is_active: boolean | null;
};

/**
 * Р В РЎС›Р В РЎвЂў, Р РЋРІР‚РЋР РЋРІР‚С™Р В РЎвЂў Р РЋР вЂљР В Р’ВµР В Р’В°Р В Р’В»Р РЋР Р‰Р В Р вЂ¦Р В РЎвЂў Р В РЎвЂ”Р РЋР вЂљР В РЎвЂР РЋРІР‚В¦Р В РЎвЂўР В РўвЂР В РЎвЂР РЋРІР‚С™ Р РЋР С“ backend (/directory/employees Р В РЎвЂ /directory/employees/{id})
 */
export type EmployeeDTO = {
  is_test_marked?: boolean;
  current_assignment_id?: number | null;
  appointment_order_number?: string | null;
  appointment_order_date?: string | null;
  manual_type_code?: number | null;
  position_type_code?: number | null;
  type_code?: number | null;
  type_name?: string | null;
  type_source?: "position" | "manual" | null;
  document_forms_ru?: Record<string, string | null>;
  document_forms_kk?: Record<string, string | null>;
  id: string | null;
  person_id?: number | null;
  personnel_number?: string | null;
  login?: string | null;
  iin?: string | null;
    active_assignment_id?: number | null;
    assignments?: Array<{assignment_id:number;position_id:number;org_unit_id:number;rate:string|number|null;is_primary:boolean;employment_type?:string|null;start_date?:string|null;assignment_key?:string|null;appointment_order_number?:string|null;appointment_order_date?:string|null;position:Partial<Position>;org_unit:{unit_id?:number;name?:string;name_kk?:string;document_genitive_kk?:string}}>;
  additional_assignments?: Array<{ assignment_id: number; position_id: number; org_unit_id: number; rate: string | number; is_primary: boolean; position: Partial<Position>; org_unit: { name?: string; name_kk?: string; document_genitive_kk?: string } }>;

  has_current_assignment?: boolean;
  record_kind?: "employee" | "applicant" | string | null;
  fio: string | null;
  first_name?: string | null;
  middle_name?: string | null;
  last_name?: string | null;

  department: Department | null;
  position: Position | null;

  org_unit: OrgUnitRef | null;

  rate: string | number | null;
  status: "active" | "inactive" | string;

  date_from: string | null;
  date_to: string | null;
  termination?: {
    record_id: number;
    verification_status: "UNVERIFIED" | "VERIFIED";
    termination_date: string | null;
    order_number: string | null;
    order_date: string | null;
  } | null;

  user?: LinkedUserDTO | null;

  source?: { relation?: string } | null;
};

export type EmployeesResponse = {
  items: EmployeeDTO[];
  total: number;
};

export type EmployeeCreatePayload = {
  full_name: string;
  org_unit_id: number;
  position_id: number;
  date_from?: string | null;
  employment_rate?: number | null;
};

export type EmployeeUpdatePayload = {
  full_name?: string;
};

export type EmployeeTerminationVerifyPayload = {
  termination_date: string;
  order_number: string;
  order_date: string;
};

export type EmployeeEventDTO = {
  event_id: number;
  event_type: string;
  event_label?: string | null;
  event_class?: string | null;
  lifecycle_status?: string | null;
  metadata?: Record<string, unknown> | null;
  effective_date: string;
  from_org_unit_id: number | null;
  to_org_unit_id: number | null;
  from_position_id: number | null;
  to_position_id: number | null;
  from_rate: number | null;
  to_rate: number | null;
  order_ref: string | null;
  order_id?: number | null;
  order_item_id?: number | null;
  order_number?: string | null;
  order_date?: string | null;
  order_status?: string | null;
  order_item_number?: number | null;
  comment: string | null;
  created_by: number;
  created_at: string;
};

export type EmployeeEventsResponse = {
  items: EmployeeEventDTO[];
  total: number;
};

export type EmployeeTransferPayload = {
  to_org_unit_id: number;
  to_position_id?: number;
  to_employment_rate?: number;
  effective_date: string;
  order_ref?: string;
  comment?: string;
};

export type EmployeeTransferResponse = {
  item: EmployeeDetails;
  event: EmployeeEventDTO;
};

export type EmployeeCorrectGeneralPayload = {
  domain: "general";
  full_name: string;
  effective_date: string;
  reason: string;
  comment: string;
};

export type EmployeeCorrectAssignmentPayload = {
  domain: "assignment";
  org_unit_id: number;
  position_id?: number;
  employment_rate?: number;
  date_from: string | null;
  date_to?: string | null;
  status?: "active" | "inactive";
  effective_date: string;
  reason: string;
  comment: string;
};

export type EmployeeCorrectCombinedPayload = {
  domain: "combined";
  full_name?: string;
  org_unit_id?: number;
  position_id?: number;
  employment_rate?: number;
  date_from?: string | null;
  date_to?: string | null;
  status?: "active" | "inactive";
  effective_date: string;
  reason: string;
  comment: string;
};

export type EmployeeCorrectPayload =
  | EmployeeCorrectGeneralPayload
  | EmployeeCorrectAssignmentPayload
  | EmployeeCorrectCombinedPayload;

export type EmployeeCorrectResponse = {
  item: EmployeeDetails;
  event: EmployeeEventDTO;
};

export type EmployeeStatusCorrectionPayload = {
  status: "working" | "not_working";
  expected_assignment_id?: number;
  expected_assignment_rate?: number | null;
  employment_rate?: number;
  appointment_order_number?: string | null;
  appointment_order_date?: string | null;
  reason?: string;
  comment?: string;
};

export type LinkedUserDTO = {
  user_id: number;
  login: string | null;
  role_id: number | null;
  role_name: string | null;
  is_active: boolean;
  telegram_id?: number | null;
  telegram_username?: string | null;
};

export type UserDTO = {
  user_id: number;
  employee_id: number | null;
  full_name: string | null;
  login: string | null;
  google_login: string | null;
  role_id: number | null;
  role_name: string | null;
  unit_id: number | null;
  is_active: boolean;
  created_at?: string | null;
};

export type UserCreatePayload = {
  employee_id: number;
  role_id: number;
  login: string;
  password: string;
  unit_id?: number | null;
  is_active?: boolean;
  must_change_password?: boolean;
  test_account?: boolean;
};

/**
 * Р В РЎвЂ™Р В Р’В»Р В РЎвЂР В Р’В°Р РЋР С“Р РЋРІР‚в„– Р В РўвЂР В Р’В»Р РЋР РЏ Р РЋР С“Р В РЎвЂўР В Р вЂ Р В РЎВР В Р’ВµР РЋР С“Р РЋРІР‚С™Р В РЎвЂР В РЎВР В РЎвЂўР РЋР С“Р РЋРІР‚С™Р В РЎвЂ Р РЋР С“ Р РЋРІР‚С™Р В Р’ВµР В РЎвЂќР РЋРЎвЂњР РЋРІР‚В°Р В РЎвЂР В РЎВР В РЎвЂ Р В РЎвЂќР В РЎвЂўР В РЎВР В РЎвЂ”Р В РЎвЂўР В Р вЂ¦Р В Р’ВµР В Р вЂ¦Р РЋРІР‚С™Р В Р’В°Р В РЎВР В РЎвЂ UI
 */
export type EmployeeListResponse = EmployeesResponse;
export type EmployeeDetails = EmployeeDTO;

/**
 * Р В РЎС›Р В Р’В°Р В Р’В±Р В Р’В»Р В РЎвЂР РЋРІР‚В Р В Р’В° Р РЋР С“Р В Р’ВµР В РІвЂћвЂ“Р РЋРІР‚РЋР В Р’В°Р РЋР С“ Р РЋРЎвЂњР В РЎВР В Р’ВµР В Р’ВµР РЋРІР‚С™ Р РЋРІР‚РЋР В РЎвЂР РЋРІР‚С™Р В Р’В°Р РЋРІР‚С™Р РЋР Р‰ DTO Р В Р вЂ¦Р В Р’В°Р В РЎвЂ”Р РЋР вЂљР РЋР РЏР В РЎВР РЋРЎвЂњР РЋР вЂ№
 */
export type EmployeeListItem = EmployeeDTO;

/**
 * Р В РЎСљР В РЎвЂўР РЋР вЂљР В РЎВР В Р’В°Р В Р’В»Р В РЎвЂР В Р’В·Р В РЎвЂўР В Р вЂ Р В Р’В°Р В Р вЂ¦Р В Р вЂ¦Р РЋРІР‚в„–Р В РІвЂћвЂ“ Р РЋРІР‚С›Р В РЎвЂўР РЋР вЂљР В РЎВР В Р’В°Р РЋРІР‚С™ (Р В Р’ВµР РЋР С“Р В Р’В»Р В РЎвЂ Р В РЎвЂ”Р В РЎвЂўР В Р вЂ¦Р В Р’В°Р В РўвЂР В РЎвЂўР В Р’В±Р В РЎвЂР РЋРІР‚С™Р РЋР С“Р РЋР РЏ Р В Р’ВµР В РўвЂР В РЎвЂР В Р вЂ¦Р РЋРІР‚в„–Р В РІвЂћвЂ“ Р В Р вЂ Р В РЎвЂР В РўвЂ)
 */
export type Employee = {
  id: string;
  fio: string | null;

  departmentId: number | null;
  departmentName: string | null;

  positionId: number | null;
  positionName: string | null;

  orgUnitId: number | null;
  orgUnitName: string | null;
  orgUnitCode: string | null;

  rate: number | null;

  status: string;

  dateFrom: string | null;
  dateTo: string | null;

  isActive: boolean;
};

// ---------------------------
// Org tree (Directory / Org Structure B1+B2)
// Contract aligned with backend: /directory/org-units/tree
// ---------------------------
export type OrgTreeNode = {
  unit_id: number;
  name: string;
  code: string | null;
  parent_unit_id: number | null;
  is_active?: boolean;
  children: OrgTreeNode[];
};

export type OrgTreeResponse = {
  items: OrgTreeNode[];
};

function toNumber(v: string | number | null | undefined): number | null {
  if (v == null || v === "") return null;
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  const n = Number(String(v).replace(",", "."));
  return Number.isFinite(n) ? n : null;
}

export function mapEmployee(dto: EmployeeDTO): Employee {
  if (dto.id == null) {
    throw new Error("Cannot map applicant row without Employee id");
  }

  const dateTo = dto.date_to ?? null;
  const isActive =
    dto.status === "active"
      ? true
      : dto.status === "inactive"
        ? false
        : dateTo == null;

  return {
    id: dto.id,
    fio: dto.fio ?? null,

    departmentId: dto.department?.id ?? null,
    departmentName: dto.department?.name ?? null,

    positionId: dto.position?.id ?? null,
    positionName: dto.position?.name ?? null,

    orgUnitId: dto.org_unit?.unit_id ?? null,
    orgUnitName: dto.org_unit?.name ?? null,
    orgUnitCode: dto.org_unit?.code ?? null,

    rate: toNumber(dto.rate),
    status: dto.status,

    dateFrom: dto.date_from ?? null,
    dateTo,

    isActive,
  };
}
