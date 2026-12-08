export type PartyReference = {
  reference_type: "PERSON" | "POSITION_ROLE" | "ORG_UNIT";
  reference: string;
  display_name?: string | null;
};

export type ValidationIssue = {
  code: string;
  severity: string;
  message: string;
  field_path?: string | null;
  metadata?: Record<string, unknown> | null;
};

export type ValidationResult = {
  is_valid: boolean;
  has_errors: boolean;
  has_warnings: boolean;
  issues: ValidationIssue[];
};

export type WorkspaceSummary = {
  workspace_id: number;
  organization_id: number;
  drafting_path: string;
  stage: string;
  submitting_org_unit_id: number;
  record_creator_user_id: number;
  creation_actor_user_id?: number | null;
  content_author_reference: string;
  content_author_type: string;
  initiator_type?: string | null;
  initiator_reference?: string | null;
  initiator_display_name?: string | null;
  content_author_display_name?: string | null;
  submitting_org_unit_name?: string | null;
  content_author_position?: string | null;
  initiator_position?: string | null;
  record_creator_display_name?: string | null;
  record_creator_position?: string | null;
  proposed_title: string | null;
  submitted_at: string;
  accepted_at: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  ru_present?: boolean | null;
  kk_present?: boolean | null;
  document_id?: number | null;
  open_clarification_count?: number | null;
  has_active_translation?: boolean | null;
};

export type DraftBlock = {
  block_id: number;
  workspace_id: number;
  locale: string;
  block_type: string;
  submitted_text: string;
  workspace_effective_text: string | null;
  sequence: number;
  source_type: string;
  review_state: string;
  version: number;
  created_at: string;
  updated_at: string;
};

export type Clarification = {
  clarification_id: number;
  workspace_id: number;
  code: string;
  severity: string;
  category: string;
  message: string;
  field_path: string | null;
  status: string;
  requested_by: number | null;
  resolved_by: number | null;
  resolution_note: string | null;
  created_at: string;
  resolved_at: string | null;
};

export type AuditSummary = {
  audit_id: number;
  action: string;
  actor_user_id: number | null;
  created_at: string;
};

export type ProvenanceSummary = {
  provenance_id: number;
  draft_block_id: number;
  locale: string;
  source_type: string;
  action: string;
  content_fingerprint: string | null;
  created_at: string;
};

export type TranslationAssignment = {
  id: number;
  workspace_id: number;
  source_locale: string;
  target_locale: string;
  assigned_to_type: string;
  assigned_to_reference: string;
  assigned_to_display_name: string | null;
  assigned_by_user_id: number;
  status: string;
  requested_at: string;
  accepted_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  due_at: string | null;
  source_block_version: number;
  target_block_version: number | null;
  source_content_fingerprint: string;
  produced_content_fingerprint: string | null;
  notes: string | null;
  version: number;
  created_at: string;
  updated_at: string;
};

export type ContentConfirmation = {
  id: number;
  workspace_id: number;
  locale: string;
  block_id: number;
  block_version: number;
  content_fingerprint: string;
  confirmer_party_type: string;
  confirmer_party_reference: string;
  confirmer_display_name: string | null;
  confirmer_user_id: number | null;
  confirmation_role: string;
  status: string;
  confirmed_at: string | null;
  revoked_at: string | null;
  revocation_reason: string | null;
  version: number;
  created_at: string;
};

export type BilingualReconciliation = {
  id: number;
  workspace_id: number;
  ru_block_id: number;
  kk_block_id: number;
  ru_block_version: number;
  kk_block_version: number;
  ru_content_fingerprint: string;
  kk_content_fingerprint: string;
  status: string;
  reconciled_by_user_id: number | null;
  reconciled_at: string | null;
  invalidation_reason: string | null;
  invalidated_at: string | null;
  version: number;
  notes: string | null;
  created_at: string;
};

export type WorkspaceDetail = {
  workspace: WorkspaceSummary;
  can_edit?: boolean;
  blocks: DraftBlock[];
  provenance: ProvenanceSummary[];
  clarifications: Clarification[];
  audit: AuditSummary[];
  validation: ValidationResult;
  locale_completeness: { ru_present: boolean; kk_present: boolean; locales_present: string[] };
  readiness_for_editorial: boolean;
  readiness_for_editorial_package: boolean;
  translation_assignments: TranslationAssignment[];
  content_confirmations: ContentConfirmation[];
  bilingual_reconciliations: BilingualReconciliation[];
};

export type WorkspaceListResponse = {
  items: WorkspaceSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type DocumentSummary = {
  registration_number?: string | null;
  registration_date?: string | null;
  signed_at?: string | null;
  registered_at?: string | null;
  published_at?: string | null;
  effective_date?: string | null;
  document_id: number;
  workspace_id: number;
  document_kind: string;
  status: string;
  created_from_workspace_version: number;
  created_from_workspace_fingerprint: string;
  promotion_id: number;
  created_at: string;
  created_by_user_id: number;
  version: number;
  submitting_org_unit_id: number | null;
  ready_for_signature_at: string | null;
  ready_for_signature_by_user_id: number | null;
};

export type OperationalOrderJournalRow = {
  source: "SYSTEM" | "ARCHIVE";
  record_id: number;
  order_number: string | null;
  order_date: string | null;
  title: string | null;
  status: string;
  submitting_org_unit_id: number | null;
};

export type OperationalOrderJournalResponse = {
  items: OperationalOrderJournalRow[];
  total: number;
  limit: number;
  offset: number;
};

export type DocumentVersion = {
  id: number;
  document_id: number;
  version_number: number;
  workspace_version: number;
  promotion_snapshot_version: number;
  snapshot_fingerprint: string;
  is_current: boolean;
  created_at: string;
  created_by_user_id: number;
};

export type SigningAuthority = {
  id: number;
  document_id: number;
  document_version_id: number;
  authority_party_type: string;
  authority_party_reference: string;
  authority_display_name: string | null;
  authority_position_id: number | null;
  authority_org_unit_id: number | null;
  authority_basis: string | null;
  assigned_by_user_id: number;
  status: string;
  assigned_at: string;
  superseded_at: string | null;
  version: number;
};

export type LifecycleAudit = {
  id: number;
  document_id: number;
  document_version_id: number | null;
  transition_from: string | null;
  transition_to: string | null;
  action: string;
  actor_user_id: number | null;
  reason: string | null;
  created_at: string;
  document_version_before: number | null;
  document_version_after: number | null;
};

export type DocumentLocalization = {
  id: number;
  document_version_id: number;
  locale: string;
  block_type: string;
  sequence: number;
  official_text: string;
  content_fingerprint: string;
  source_workspace_block_version: number;
  source_confirmation_ids: number[];
  source_reconciliation_id: number | null;
  created_at: string;
};

export type PromotionSummary = {
  id: number;
  workspace_id: number;
  document_id: number | null;
  status: string;
  workspace_version: number;
  workspace_fingerprint: string;
  snapshot_fingerprint: string | null;
  snapshot_version: number;
  promoted_by_user_id: number;
  promoted_at: string | null;
  created_at: string;
};

export type DocumentDetail = {
  can_register?: boolean;
  document: DocumentSummary;
  current_version: DocumentVersion | null;
  promotion: PromotionSummary | null;
  signing_authority: SigningAuthority | null;
  readiness_validation: ValidationResult | null;
  latest_lifecycle_transition: LifecycleAudit | null;
  org_scope_source: { submitting_org_unit_id?: number | null; workspace_id: number } | null;
  workspace_drift_detected: boolean;
  revision_recommended: boolean;
};

export type DocumentListResponse = {
  items: DocumentSummary[];
  total: number;
  limit: number;
  offset: number;
};

export type ArchiveInitialReviewState =
  | "REQUISITES_PRECONFIRMED"
  | "NEEDS_REQUISITES"
  | "NEEDS_DOCUMENT_TYPE"
  | "POSSIBLE_NON_ORDER";

export type ArchiveReviewOutcome =
  | "CONFIRMED"
  | "NEEDS_CLARIFICATION"
  | "DRAFT_ORDER"
  | "ORDER_ANNEX"
  | "SUPPORTING_DOCUMENT"
  | "DUPLICATE"
  | "NOT_AN_ORDER";

export type ArchiveReviewOutcomeFilter = "WORK_QUEUE" | "UNREVIEWED" | ArchiveReviewOutcome;

export type ArchiveReviewBatch = {
  batch_id: number;
  batch_fingerprint: string;
  source_manifest_name: string;
  imported_at: string;
  actor_user_id: number;
};

export type ArchiveReviewStats = {
  initial_quality: {
    total: number;
    preconfirmed: number;
    incomplete: number;
    state_counts: Record<string, number>;
  };
  work_queue: {
    pending_review: number;
    needs_clarification: number;
    completed_review: number;
    outcome_counts: Record<ArchiveReviewOutcome, number>;
  };
  archive_section_count: number;
  extension_counts: Record<string, number>;
  duplicate_sha_excel_rows: number[];
  repeated_298_excel_rows: number[];
};

export type ArchiveReviewRow = {
  row_id: number;
  excel_row: number;
  source_file_id?: number | null;
  source_excel_order_id?: number | null;
  archive_section: string;
  file_name: string;
  source_status: string;
  initial_review_state: ArchiveInitialReviewState;
  order_number: string | null;
  order_date: string | null;
  clarified_order_number?: string | null;
  clarified_order_date?: string | null;
  subject: string;
  source_subject?: string;
  relative_path: string;
  duplicate_sha: boolean;
  repeated_298: boolean;
  official_document_id: number | null;
  review_outcome: ArchiveReviewOutcome | null;
  reviewer_display_name: string | null;
  reviewed_at: string | null;
  version: number;
};

export type ArchiveReviewDetail = ArchiveReviewRow & {
  source_document_type: string;
  confirmed_document_type: string | null;
  confirmed_order_number: string | null;
  confirmed_order_date: string | null;
  confirmed_subject: string | null;
  clarified_subject?: string | null;
  review_comment: string | null;
  return_history: ArchiveReviewReturnHistory[];
  unit_links?: ArchiveUnitLink[];
  acknowledgements?: ArchiveAcknowledgement[];
  controls?: ArchiveControl[];
  controllers?: ArchiveController[];
  attachments?: ArchiveReviewAttachment[];
  comments?: ArchiveReviewComment[];
};

export type ArchiveUnitLink = {
  id?: number;
  archive_code: string;
  archive_name: string;
  unit_id: number | null;
  system_code: string | null;
  system_name: string | null;
  origin: string;
  comment: string | null;
  removed_at?: string | null;
};

export type ArchiveAcknowledgement = {
  source_record_id: number;
  person_name: string | null;
  position_name: string | null;
  role_name: string | null;
  fact_text: string | null;
  acknowledged_on: string | null;
  source_text: string | null;
  archive_code: string | null;
  needs_review: string | null;
  note: string | null;
};

export type ArchiveControl = {
  source_record_id: number;
  controller_position: string | null;
  controller_name: string | null;
  periodicity_text: string | null;
  periodicity_code?: string | null;
  periodicity_label?: string | null;
  next_due_on: string | null;
  reporting_form: string | null;
  last_checked_on: string | null;
  last_result: string | null;
  note: string | null;
};

export type ArchiveController = {
  id: number;
  controller_key: string;
  employee_id: number;
  person_name: string;
  position_name: string;
  acting_for_position: string | null;
  periodicity_code: string | null;
  periodicity_label: string | null;
};

export type ArchiveControllerCandidate = Omit<ArchiveController, "id" | "person_name" | "periodicity_code" | "periodicity_label"> & {
  full_name: string;
  display_name: string;
};

export type ArchiveReviewAttachment = {
  id: number;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
};

export type ArchiveReviewComment = {
  id: number;
  review_version: number;
  comment_text: string;
  author_user_id: number;
  author_name: string;
  author_position: string | null;
  created_at: string;
};

export type ArchiveReviewReturnHistory = {
  id: number;
  previous_version: number;
  previous_review_outcome: Exclude<ArchiveReviewOutcome, "NEEDS_CLARIFICATION">;
  previous_confirmed_document_type: string | null;
  previous_confirmed_order_number: string | null;
  previous_confirmed_order_date: string | null;
  previous_confirmed_subject: string | null;
  previous_review_comment: string | null;
  previous_reviewer_user_id: number | null;
  previous_reviewer_display_name: string | null;
  previous_reviewed_at: string | null;
  returned_by_user_id: number;
  returned_by_display_name: string;
  returned_at: string;
  reason: string;
};

export type ArchiveReviewUpdate = {
  expected_version: number;
  review_outcome: ArchiveReviewOutcome;
  confirmed_document_type?: string | null;
  confirmed_order_number?: string | null;
  confirmed_order_date?: string | null;
  clarified_order_number?: string | null;
  clarified_order_date?: string | null;
  confirmed_subject?: string | null;
  clarified_subject?: string | null;
  review_comment?: string | null;
};

export type ArchiveReviewCardUpdate = ArchiveReviewUpdate & {
  unit_ids_to_add: number[];
  unit_link_ids_to_remove: number[];
  control_periodicities: Array<{ source_record_id: number; periodicity_code: string | null }>;
  controllers: Array<{ controller_key: string; periodicity_code: string | null }>;
};

export type ArchiveReviewResponse = {
  batch: ArchiveReviewBatch | null;
  stats: ArchiveReviewStats | null;
  sections: string[];
  items: ArchiveReviewRow[];
  total: number;
  limit: number;
  offset: number;
};

export type PromotionResult = {
  workspace_id: number;
  document: DocumentDetail;
  validation: ValidationResult;
  idempotent_replay: boolean;
  workspace_frozen: boolean;
  workspace_drift_detected: boolean;
  revision_recommended: boolean;
  document_id: number | null;
  promotion_id: number | null;
};

export type EditorialPackageValidation = {
  workspace_id: number;
  validation: ValidationResult;
};

export type SignatureReadiness = {
  document_id: number;
  status: string;
  aggregate_version: number;
  signing_authority: SigningAuthority | null;
  readiness_validation: ValidationResult;
  workspace_drift_detected: boolean;
  revision_recommended: boolean;
};

export type ReadyForSignatureResult = {
  document: DocumentDetail;
  validation: ValidationResult;
  idempotent_replay: boolean;
};

export type ReturnToCreatedResult = {
  document: DocumentDetail;
  idempotent_replay: boolean;
};

export type SigningAuthorityResult = {
  document_id: number;
  signing_authority: SigningAuthority | null;
  document: DocumentSummary | null;
  idempotent_replay: boolean;
};

export type OperationalOrdersPermissions = {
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
