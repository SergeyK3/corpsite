"""PPR composite read API schemas (R7 — separate from R6 domain DTOs)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PprIdentityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    requested_person_id: int | None = None
    requested_employee_id: int | None = None
    resolved_person_id: int
    merge_redirected: bool
    merge_chain: list[int] = Field(default_factory=list)
    employee_context_id: int | None = None
    person_status: str
    match_key: str
    iin: str | None = None


class PprMaterializationResponse(BaseModel):
    materialized: bool
    lifecycle_state: str
    hr_relationship_context: str | None = None
    envelope_version: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PprIntendedEmploymentResponse(BaseModel):
    org_group_id: int | None = None
    org_unit_id: int | None = None
    position_id: int | None = None
    employment_rate: float | None = None
    org_group_name: str | None = None
    org_unit_name: str | None = None
    position_name: str | None = None


class PprOperationalAssignmentResponse(BaseModel):
    """Read-only operational assignment resolved from the canonical Person link."""
    has_assignment: bool
    department_group_name: str | None = None
    org_unit_name: str | None = None
    position_name: str | None = None
    status: str | None = None
    employment_rate: str | None = None


class PprIntendedEmploymentUpdateRequest(BaseModel):
    org_group_id: int | None = Field(default=None, ge=1)
    org_unit_id: int | None = Field(default=None, ge=1)
    position_id: int | None = Field(default=None, ge=1)
    employment_rate: float | None = Field(default=None, gt=0, le=2)


class PprForeignLanguageRecordResponse(BaseModel):
    language: str
    proficiency: str


class PprAwardRecordResponse(BaseModel):
    category: str = ""
    name: str = ""
    issued_by: str = ""
    awarded_at: str = ""
    document_number: str = ""


class PprAcademicDegreeRecordResponse(BaseModel):
    degree: str = ""
    degree_other: str = ""
    field_of_science: str = ""
    completed_at: str = ""
    document_number: str = ""
    label: str | None = None
    degree_type: str | None = None


class PprAcademicTitleRecordResponse(BaseModel):
    academic_title: str = ""
    academic_title_other: str = ""
    field_of_science: str = ""
    completed_at: str = ""
    document_number: str = ""
    label: str | None = None
    degree_type: str | None = None


class PprStatusFactResponse(BaseModel):
    status_fact_id: int
    fact_kind: str
    effective_date: date | None = None
    disability_group: str | None = None
    icd10_code: str | None = None
    pension_kind: str | None = None
    review_status: str
    review_reason: str | None = None
    version: int
    created_at: datetime


class PprQualificationCategoryRecordResponse(BaseModel):
    specialty: str = ""
    medical_specialty_id: int | None = None
    category: str = ""
    assigned_at: str = ""
    document_number: str = ""
    document_date: str = ""
    document_basis: str = ""
    valid_until: str = ""
    assigned_at_calculated: bool = False
    review_status: str = "REVIEW_REQUIRED"
    review_reason: str | None = None
    source_fingerprint: str | None = None
    control_list_document_checked: bool | None = None


class PprAdditionalProfileResponse(BaseModel):
    foreign_languages: list[PprForeignLanguageRecordResponse] = Field(default_factory=list)
    foreign_languages_none: bool = False
    qualification_categories: list[PprQualificationCategoryRecordResponse] = Field(default_factory=list)
    awards: list[PprAwardRecordResponse] = Field(default_factory=list)
    awards_none: bool = False
    academic_degrees: list[PprAcademicDegreeRecordResponse] = Field(default_factory=list)
    academic_degrees_none: bool = False
    academic_titles: list[PprAcademicTitleRecordResponse] = Field(default_factory=list)
    academic_titles_none: bool = False
    status_facts: list[PprStatusFactResponse] = Field(default_factory=list)
    source_note_hint: str | None = None
    qualification_categories_version: str = ""


class PprHireDefaultsResponse(BaseModel):
    person_id: int
    org_group_id: int | None = None
    org_unit_id: int | None = None
    position_id: int | None = None
    employment_rate: float | None = None
    org_group_name: str | None = None
    org_unit_name: str | None = None
    position_name: str | None = None


class PprGeneralResponse(BaseModel):
    full_name: str
    last_name: str | None = None
    first_name: str | None = None
    middle_name: str | None = None
    birth_date: date | None = None
    iin: str | None = None
    created_at: datetime
    updated_at: datetime


class PprEducationRecordResponse(BaseModel):
    record_id: int | None = None
    education_kind: str
    education_level: str | None = None
    education_document: str | None = None
    education_kind_name_ru: str | None = None
    education_kind_name_kk: str | None = None
    education_kind_active: bool | None = None
    institution_type: str | None = None
    institution_name: str | None = None
    specialty: str | None = None
    qualification: str | None = None
    started_at: date | None = None
    completed_at: date | None = None
    started_at_calculated: bool = False
    completed_at_calculated: bool = False
    graduation_year: str | None = None
    source_education_level: str | None = None
    control_list_document_checked: bool | None = None
    source_kind_unset: bool = False
    diploma_number: str | None = None
    document_date: date | None = None
    verification_status: str
    lifecycle_status: str
    updated_at: datetime | None = None


class PprTrainingRecordResponse(BaseModel):
    record_id: int | None = None
    training_kind: str
    title: str | None = None
    organization_name: str | None = None
    hours: Decimal | None = None
    started_at: date | None = None
    completed_at: date | None = None
    certificate_number: str | None = None
    document_date: date | None = None
    document_type: str | None = None
    control_list_document_checked: bool | None = None
    verification_status: str
    lifecycle_status: str
    updated_at: datetime | None = None


class PprRelativeRecordResponse(BaseModel):
    record_id: int | None = None
    relationship_type: str
    relationship_label: str | None = None
    full_name: str
    birth_date: date | None = None
    birth_place: str | None = None
    organization_name: str | None = None
    residence_address: str | None = None
    notes: str | None = None
    verification_status: str
    lifecycle_status: str
    updated_at: datetime | None = None


class PprExternalEmploymentRecordResponse(BaseModel):
    record_id: int | None = None
    record_kind: str
    employer_name: str | None = None
    department_name: str | None = None
    position_title: str | None = None
    employment_type: str | None = None
    started_at: date | None = None
    ended_at: date | None = None
    termination_reason: str | None = None
    document_reference: str | None = None
    source_system: str
    source_id: str | None = None
    provenance: dict[str, Any] | None = None
    notes: str | None = None
    employee_context_id: int | None = None
    verification_status: str
    lifecycle_status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PprMilitaryRecordResponse(BaseModel):
    record_id: int | None = None
    record_kind: str
    obligation_status: str | None = None
    registration_category: str | None = None
    military_rank: str | None = None
    military_specialty_code: str | None = None
    personnel_composition: str | None = None
    fitness_category: str | None = None
    registration_status: str | None = None
    commissariat_name: str | None = None
    registered_at: date | None = None
    deregistered_at: date | None = None
    notes: str | None = None
    source_type: str
    provenance: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    employee_context_id: int | None = None
    verification_status: str
    lifecycle_status: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PprMilitaryRecordDetailsResponse(PprMilitaryRecordResponse):
    military_id_book_series: str | None = None
    military_id_book_number: str | None = None
    registration_certificate_series: str | None = None
    registration_certificate_number: str | None = None


class PprSectionResponse(BaseModel):
    section_code: str
    active: list[
        PprEducationRecordResponse
        | PprTrainingRecordResponse
        | PprRelativeRecordResponse
        | PprExternalEmploymentRecordResponse
        | PprMilitaryRecordResponse
        | PprMilitaryRecordDetailsResponse
    ] = Field(default_factory=list)
    superseded: list[
        PprEducationRecordResponse
        | PprTrainingRecordResponse
        | PprRelativeRecordResponse
        | PprExternalEmploymentRecordResponse
        | PprMilitaryRecordResponse
        | PprMilitaryRecordDetailsResponse
    ] = Field(default_factory=list)
    voided: list[
        PprEducationRecordResponse
        | PprTrainingRecordResponse
        | PprRelativeRecordResponse
        | PprExternalEmploymentRecordResponse
        | PprMilitaryRecordResponse
        | PprMilitaryRecordDetailsResponse
    ] = Field(default_factory=list)


class PprEventSummaryItemResponse(BaseModel):
    event_id: int
    event_type: str
    category: str
    record_table_name: str
    record_id: int
    occurred_at: datetime
    section_code: str | None = None
    domain_code: str | None = None


class PprEventSummaryResponse(BaseModel):
    recent: list[PprEventSummaryItemResponse] = Field(default_factory=list)
    returned_count: int
    limit: int


class PprReadMetadataResponse(BaseModel):
    read_mode: str
    source: str
    generated_at: datetime
    warnings: list[str] = Field(default_factory=list)
    transitional: bool = False
    merge_redirected: bool = False
    source_person_id: int
    requested_input_kind: str | None = None
    requested_input_id: int | None = None


class PprCompositeReadResponse(BaseModel):
    identity: PprIdentityResponse
    materialization: PprMaterializationResponse
    general: PprGeneralResponse
    sections: dict[str, PprSectionResponse]
    events: PprEventSummaryResponse | None = None
    intended_employment: PprIntendedEmploymentResponse | None = None
    additional: PprAdditionalProfileResponse
    metadata: PprReadMetadataResponse


class PprCompositeSummaryResponse(BaseModel):
    identity: PprIdentityResponse
    materialization: PprMaterializationResponse
    full_name: str
    education_active_count: int
    training_active_count: int
    family_active_count: int
    external_employment_active_count: int
    military_active_count: int
    recent_event_count: int
    metadata: PprReadMetadataResponse


class PprPersonnelApplicationItemResponse(BaseModel):
    application_id: int
    person_id: int
    status: str
    application_received_at: date
    application_source: str
    vacancy_check_status: str
    vacancy_checked_at: datetime | None = None
    vacancy_checked_by_user_id: int | None = None
    intended_org_group_id: int | None = None
    intended_org_unit_id: int | None = None
    intended_position_id: int | None = None
    intended_employment_rate: Decimal | None = None
    intended_vacancy_text: str | None = None
    contact_mobile_phone: str | None = None
    contact_email: str | None = None
    director_resolution_status: str | None = None
    director_resolution_at: datetime | None = None
    director_resolution_by_user_id: int | None = None
    director_resolution_note: str | None = None
    personnel_order_id: int | None = None
    registered_at: datetime
    registered_by_user_id: int
    hr_note: str | None = None
    idempotency_key: str | None = None
    created_at: datetime
    updated_at: datetime


class PprPersonnelApplicationHistoryResponse(BaseModel):
    person_id: int
    items: list[PprPersonnelApplicationItemResponse]
