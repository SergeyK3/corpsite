// FILE: corpsite-ui/lib/types.ts

export type MeInfo = {
  is_documentation_viewer?: boolean;
  is_sysadmin_assistant?: boolean;
  assistant_permissions?: Record<string, boolean>;
  has_working_contacts_read?: boolean;
  ppr_stage_permissions?: Record<string, boolean>;
  must_change_password?: boolean;
  user_id?: number;
  role_id?: number;
  role_code?: string;
  role_name_ru?: string;
  role_name?: string;
  /** Linked employee HR position (`public.positions.name`), read-only display. */
  position_id?: number;
  position_name?: string;
  full_name?: string;
  login?: string;
  /** Linked Employee used solely to display self-service actions; backend rechecks ownership. */
  employee_id?: number | null;
  is_active?: boolean;
  unit_id?: number;
  telegram_bound?: boolean;
  telegram_username?: string | null;
  /** From GET /auth/me — backend is_privileged() (role_id=2 or env allowlist). */
  is_privileged?: boolean;
  is_system_admin?: boolean;
  /** GET /auth/me — mirrors DELETE /directory/employees/{id} guard. */
  can_hard_delete_employee?: boolean;
  /** WP-TD-003A — exact primary-role + permission projections; no execute capability. */
  can_request_test_personnel_deletion?: boolean;
  can_technical_personnel_order_cleanup?: boolean;
  can_approve_test_personnel_deletion?: boolean;
  can_read_test_personnel_deletion_audit?: boolean;
  can_execute_test_personnel_deletion?: boolean;
  /** WP-TD-006B — exact permission for read-only system User/Role search and preview. */
  can_request_test_system_identity_deletion?: boolean;
  /** Sysadmin cabinet API (/admin/users, /admin/access/*, …) — not directory privileged roles. */
  has_sysadmin_api?: boolean;
  /** ADR-043 C4.2 — personnel lifecycle admin (ADMIN or HR_ENROLLMENT_MANAGER). */
  has_personnel_admin?: boolean;
  /** Narrow read-only access to the personnel event journal. */
  has_personnel_events_read?: boolean;
  /** WP-ACCESS-002: exact effective permission for read-only employee access state. */
  has_user_access_admin?: boolean;
  /** ADR-043 C4.2 — override approve/reject (ADMIN or HR_ENROLLMENT_MANAGER). */
  has_hr_governance?: boolean;
  /** Exact effective permission used by manual assignment change. */
  has_hr_enrollment_manager?: boolean;
  /** GET /auth/me — permission to review personnel files (subject scope remains server-enforced). */
  has_personnel_files_review?: boolean;
  /** WP-CL-004 — exact effective permission for the control-list XLSX export. */
  has_control_list_export?: boolean;
  /** WP-PPR-MIG-005D — exact read grant for the migration-status report. */
  has_ppr_migration_status_read?: boolean;
  /** WP-PO-LC-DEL-005 — archive archived personnel orders. */
  has_personnel_orders_archive?: boolean;
  /** WP-PO-LC-DEL-005 — restore archived personnel orders. */
  has_personnel_orders_restore?: boolean;
  /** ADR-042 E1 — personnel directory / org sidebar visibility. */
  has_personnel_visibility?: boolean;
  /** Role-level card read; each Person is checked against the user's scope by the API. */
  has_personnel_card_read?: boolean;
  has_personnel_card_edit?: boolean;
  show_org_sidebar?: boolean;
  personnel_visibility?: PersonnelVisibilityInfo;
  /** GET /auth/me — backend can_view_team_tasks(); controls «Все задачи» tab visibility. */
  can_view_all_tasks?: boolean;
  /** OO-UI-001 — operational orders read access projection. */
  has_operational_orders_read?: boolean;
  /** Legacy projection; archive access is determined by operational_orders_permissions. */
  has_operational_order_archive_review?: boolean;
  operational_orders_permissions?: {
    intake_create?: boolean;
    intake_read?: boolean;
    intake_operate?: boolean;
    translation_assign?: boolean;
    translation_work?: boolean;
    content_confirm?: boolean;
    reconcile?: boolean;
    editorial_ready?: boolean;
    promote?: boolean;
    signature_readiness_read?: boolean;
    assign_signing_authority?: boolean;
    mark_ready_for_signature?: boolean;
    return_from_signature?: boolean;
    sign_document?: boolean;
    archive_review?: boolean;
  };
  /** WP-II — aggregate read projection used for navigation and direct-route access. */
  has_incoming_information_read?: boolean;
  incoming_information_permissions?: {
    register?: boolean;
    read?: boolean;
    resolve?: boolean;
    execute?: boolean;
    control?: boolean;
    restricted_bypass?: boolean;
  };
};

export type PersonnelVisibilityInfo = {
  organization_wide?: boolean;
  scope_unit_ids?: number[] | null;
  can_view_personnel?: boolean;
  can_view_tasks?: boolean;
  source?: string;
  matched_assignment_ids?: number[];
  implicit_from_access_level?: boolean;
};

export type TelegramBindCodeResponse = {
  code: string;
  expires_at: string;
};

export type TaskScope = "mine" | "team";

// UI actions we show as buttons
export type AllowedAction = "report" | "approve" | "reject" | "archive";

// Backend may return allowed_actions as:
// - object: { "archive": true }
// - list:   ["archive"]
// - empty object / empty list / null
export type AllowedActionsRaw = Record<string, any> | string[] | null | undefined;

export type TaskListItem = {
  task_id: number;
  period_id?: number;
  regular_task_id?: number | null;
  title: string;
  description?: string | null;

  initiator_user_id?: number;
  created_by_user_id?: number | null;
  approver_user_id?: number | null;

  executor_role_id?: number;
  executor_user_id?: number | null;
  executor_name?: string | null;

  assignment_scope?: string;

  status_id?: number;
  status_code?: string;
  status_name_ru?: string;

  task_kind?: string | null;
  schedule_type?: string | null;
  requires_report?: boolean;
  requires_approval?: boolean;
  source_kind?: string | null;
  source_note?: string | null;

  due_date?: string | null;

  report_link?: string | null;
  report_submitted_at?: string | null;
  report_submitted_by?: number | null;
  report_submitted_by_role_name?: string | null;
  report_submitted_by_role_code?: string | null;

  report_approved_at?: string | null;
  report_approved_by?: number | null;
  report_current_comment?: string | null;

  // legacy/optional
  status?: string;
  deadline?: string | null;

  // accept backend shapes
  allowed_actions?: AllowedActionsRaw;
};

export type TaskDetails = {
  task_id: number;
  period_id?: number;
  regular_task_id?: number | null;
  title: string;
  description?: string | null;

  initiator_user_id?: number;
  created_by_user_id?: number | null;
  approver_user_id?: number | null;

  executor_role_id?: number;
  executor_user_id?: number | null;
  executor_name?: string | null;

  assignment_scope?: string;

  status_id?: number;
  status_code?: string;
  status_name_ru?: string;

  task_kind?: string | null;
  schedule_type?: string | null;
  requires_report?: boolean;
  requires_approval?: boolean;
  source_kind?: string | null;
  source_note?: string | null;

  due_date?: string | null;

  report_link?: string | null;
  report_submitted_at?: string | null;
  report_submitted_by?: number | null;
  report_submitted_by_role_name?: string | null;
  report_submitted_by_role_code?: string | null;

  report_approved_at?: string | null;
  report_approved_by?: number | null;
  report_current_comment?: string | null;

  // legacy/optional
  status?: string;
  deadline?: string | null;

  // accept backend shapes
  allowed_actions?: AllowedActionsRaw;
};

export type TasksListResponse = {
  scope?: TaskScope;
  total?: number;
  limit?: number;
  offset?: number;
  items?: TaskListItem[];
};

export type TaskAction = AllowedAction;

export type TaskActionPayload = {
  report_link?: string;
  current_comment?: string;

  // approve/reject/archive
  reason?: string;
};

export type RegularTaskStatus = "active" | "inactive" | "all";

export type RegularTask = {
  regular_task_id: number;

  code?: string | null;
  title: string;
  description?: string | null;

  is_active?: boolean;

  schedule_type?: string | null;
  schedule_params?: any;

  create_offset_days?: number;
  due_offset_days?: number;

  executor_role_id?: number | null;
  assignment_scope?: string | null;

  created_by_user_id?: number | null;
  updated_at?: string | null;
};

export type RegularTasksListResponse = {
  total?: number;
  limit?: number;
  offset?: number;
  items?: RegularTask[];
};

export type APIError = {
  status: number;
  code?: string;
  message?: string;
  details?: any;
};
