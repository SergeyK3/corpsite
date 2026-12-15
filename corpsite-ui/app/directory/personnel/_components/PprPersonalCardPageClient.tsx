"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { russianTransferAccusative } from "../_lib/personnelOrderTransferAccusative";
import PersonalCardSectionTabs from "@/components/PersonalCardSectionTabs";
import { apiFetchJson } from "@/lib/api";

import { PERSONAL_CARD_TITLE } from "@/lib/personnelCardTerminology";
import { useCurrentUser } from "@/lib/currentUser";
import { parseReturnToFromSearchParams } from "@/lib/taskNav";
import {
  isPersonnelApplicationsJournalReturnHref,
  resolvePersonalCardBackHref,
  resolvePersonnelApplicationsJournalBackLabel,
} from "../_lib/personnelApplicationsJournalNav";
import {
  canCreateHireOrderFromApplicantCard,
} from "../_lib/personnelApplicantWorkflow";
import {
  getPersonApplicationsHistory,
  createHireOrderDraft,
  type PersonnelApplicationDetail,
} from "../_lib/personnelApplicationsApi.client";
import {
  PPR_CARD_DEFAULT_SECTION,
  PPR_CARD_SECTIONS,
  PERSONAL_CARD_SECTIONS,
  parsePprCardSection,
  type PprCardSectionId,
} from "@/lib/pprCardSections";
import { getApprovedCardRecords, getPprByEmployeeId, getPprByPersonId, type ApprovedCardRecord } from "../_lib/pprQueryApi.client";
import {
  PPR_HR_RELATIONSHIP_CANDIDATE,
  PPR_LIFECYCLE_NOT_MATERIALIZED,
  PPR_SECTION_CODE_EDUCATION,
  PPR_SECTION_CODE_EMPLOYMENT_BIOGRAPHY,
  PPR_SECTION_CODE_FAMILY,
  PPR_SECTION_CODE_MILITARY,
  PPR_SECTION_CODE_TRAINING,
  type PprCompositeReadResponse,
  type PprEducationRecordResponse,
  type PprExternalEmploymentRecordResponse,
  type PprMilitaryRecordResponse,
  type PprRelativeRecordResponse,
  type PprSectionRecordResponse,
  type PprTrainingRecordResponse,
} from "../_lib/pprQueryTypes";
import { mapPprCardError, lifecycleStatusLabel, hrRelationshipLabel } from "../_lib/pprCardPresentation";
import type { PprEmploymentBiographyRoute, PprMilitaryServiceRoute } from "../_lib/pprCommandApi.client";
import { PprCardSection, ReviewCardSectionContext } from "./PprCardSection";
import { PprCardSectionNav } from "./PprCardSectionNav";
import PprCardGeneralSection from "./PprCardGeneralSection";
import EmployeePersonnelNumberField from "./EmployeePersonnelNumberField";
import LinkedEmployeeIinConfirmation from "./LinkedEmployeeIinConfirmation";
import PprGeneralQuickEdit, { type GeneralEditField } from "./PprGeneralQuickEdit";
import PprCardContactsSection from "./PprCardContactsSection";
import PprCardEducationSection from "./PprCardEducationSection";
import PprCardTrainingSection from "./PprCardTrainingSection";
import PprCardFamilySection from "./PprCardFamilySection";
import PprCardVersionedSectionEditor from "./PprCardVersionedSectionEditor";
import PprCardMilitarySection from "./PprCardMilitarySection";
import PprCardEmploymentBiographySection from "./PprCardEmploymentBiographySection";
import PprCardAdditionalSection from "./PprCardAdditionalSection";
import type { CardCertificate } from "./PprCardCertificatesSection";
import PprForeignLanguagesEditor from "./PprForeignLanguagesEditor";
import PprQualificationCategoryEditor from "./PprQualificationCategoryEditor";
import PprCardEventHistorySection from "./PprCardEventHistorySection";
import PprCardApplicationsSection from "./PprCardApplicationsSection";
import PprPersonPhoto from "./PprPersonPhoto";
import ControlListCardPreviewDialog from "./ControlListCardPreviewDialog";
import EmployeeOperationalAssignmentSection from "./EmployeeOperationalAssignmentSection";
import EmployeeCardOrdersSection from "./EmployeeCardOrdersSection";
import EmployeeOnboardingSection from "./EmployeeOnboardingSection";
import EmployeeAccountSections from "../../employees/_components/EmployeeAccountSections";
import CurrentAssignmentsTable from "@/app/components/CurrentAssignmentsTable";
import { getEmployees } from "../../employees/_lib/api.client";
import { getPersonMigrationStatus, listMigrationStatusUniverses, type MigrationCell, type MigrationSection, type MigrationUniverse } from "../_lib/migrationStatusApi.client";
import MigrationStatusBlock from "./MigrationStatusBlock";
import {
  getMyContacts,
  getMyOperationalAssignment,
  getMyPersonalCard,
  type SelfCurrentAssignment,
  type SelfOperationalAssignment,
  type SelfPersonalCard,
  type SelfPersonalCardResponse,
} from "@/app/profile/personal-card/_lib/selfPersonalCardApi.client";
import { downloadMyPersonalCardPdf } from "@/app/profile/personal-card/_lib/selfPersonCardPdfOpen.client";

type Props = {
  employeeId?: string;
  personId?: string;
  /** When false, PPR section mutations stay hidden while records remain visible. */
  canEditPprSections?: boolean;
  /** ID-free employee-owned read, served only by /api/ppr/me routes. */
  selfMode?: boolean;
  review?: {
    pendingSections: PprCardSectionId[];
    activeSection: PprCardSectionId;
    onSelectSection: (section: PprCardSectionId) => void;
    generalPanel?: React.ReactNode;
    familyPanel?: React.ReactNode;
    sectionPanels?: Partial<Record<PprCardSectionId, React.ReactNode>>;
    footer?: React.ReactNode;
    onBack: () => void;
  };
};

type SelfContacts = Awaited<ReturnType<typeof getMyContacts>>;

const SELF_SECTION_ORDER = [
  "general", "contacts", "education", "training", "category", "family",
  "languages", "employment_biography", "assignment", "additional",
];

function toSelfDisplayCard(card: SelfPersonalCard): PprCompositeReadResponse {
  // The full card view expects HR identity/metadata fields. These local
  // placeholders are never used to build a request or shown in self mode.
  return {
    identity: {
      requested_person_id: null, requested_employee_id: null, resolved_person_id: 0,
      merge_redirected: false, merge_chain: [], employee_context_id: null,
      person_status: "", match_key: "", iin: null,
    },
    materialization: card.materialization,
    general: card.general,
    sections: card.sections,
    additional: card.additional,
    events: null,
    intended_employment: null,
    metadata: {
      read_mode: "ppr_self", source: "self_personal_card", generated_at: "",
      warnings: [], transitional: false, merge_redirected: false,
      source_person_id: 0, requested_input_kind: null, requested_input_id: null,
    },
  };
}

function SelfField({ label, value }: { label: string; value: string | null | undefined }) {
  return <div><dt className="text-xs text-zinc-500">{label}</dt><dd className="mt-0.5 text-sm font-medium text-zinc-900 dark:text-zinc-50">{value || "—"}</dd></div>;
}

function selfContactValue(record: Record<string, unknown> | null, key: string): string | null {
  const value = record?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

function isEducationRecord(record: PprSectionRecordResponse): record is PprEducationRecordResponse {
  return "education_kind" in record;
}

function isRelativeRecord(record: PprSectionRecordResponse): record is PprRelativeRecordResponse {
  return "relationship_type" in record;
}

function isExternalEmploymentRecord(
  record: PprSectionRecordResponse,
): record is PprExternalEmploymentRecordResponse {
  return "source_system" in record && "record_kind" in record;
}

function isMilitaryRecord(record: PprSectionRecordResponse): record is PprMilitaryRecordResponse {
  return "source_type" in record && !("source_system" in record);
}


export default function PprPersonalCardPageClient({
  employeeId,
  personId,
  canEditPprSections = true,
  selfMode = false,
  review,
}: Props) {
  const router = useRouter();
  const currentUser = useCurrentUser();
  const searchParams = useSearchParams();
  const initialSection = parsePprCardSection(searchParams.get("section"));
  const editCategory = initialSection === "category" && searchParams.get("edit") === "1";
  const returnToHref = React.useMemo(
    () => resolvePersonalCardBackHref(parseReturnToFromSearchParams(searchParams)),
    [searchParams],
  );
  const backToJournal = isPersonnelApplicationsJournalReturnHref(returnToHref);
  const backButtonLabel = backToJournal
    ? resolvePersonnelApplicationsJournalBackLabel(returnToHref)
    : "Назад к персоналу";

  const [loading, setLoading] = React.useState(true);
  const [errorView, setErrorView] = React.useState<ReturnType<typeof mapPprCardError> | null>(null);
  const [ppr, setPpr] = React.useState<PprCompositeReadResponse | null>(null);
  const [selfStatus, setSelfStatus] = React.useState<SelfPersonalCardResponse["status"] | null>(null);
  const [selfAssignment, setSelfAssignment] = React.useState<SelfOperationalAssignment | null>(null);
  const [selfAssignments, setSelfAssignments] = React.useState<SelfCurrentAssignment[]>([]);
  const [selfAssignmentError, setSelfAssignmentError] = React.useState(false);
  const [selfContacts, setSelfContacts] = React.useState<SelfContacts | null>(null);
  const [pdfError, setPdfError] = React.useState<string | null>(null);
  const [activeApplication, setActiveApplication] = React.useState<PersonnelApplicationDetail | null>(null);
  const [hireOrderBusy, setHireOrderBusy] = React.useState(false);
  const [hireOrderError, setHireOrderError] = React.useState<string | null>(null);
  const [hireNameFormOpen, setHireNameFormOpen] = React.useState(false);
  const [hireNameAccusativeRu, setHireNameAccusativeRu] = React.useState("");
  const [fallbackEmployeeId, setFallbackEmployeeId] = React.useState<string | null>(null);
  const [migrationCells, setMigrationCells] = React.useState<Partial<Record<MigrationSection, MigrationCell>>>({});
  const [migrationUniverses, setMigrationUniverses] = React.useState<MigrationUniverse[]>([]);
  const [correctionMode, setCorrectionMode] = React.useState(false);
  const [educationEditTarget, setEducationEditTarget] = React.useState<{ record: PprEducationRecordResponse; requestId: number } | null>(null);
  const [generalEditField, setGeneralEditField] = React.useState<GeneralEditField | null>(searchParams.get("edit_name") === "1" ? "name" : null);
  const [controlListPreviewOpen, setControlListPreviewOpen] = React.useState(false);
  const [trainingReviewTarget, setTrainingReviewTarget] = React.useState<{ batchId: number; rowNumber: number } | null>(null);
  const [approvedCardRecords, setApprovedCardRecords] = React.useState<ApprovedCardRecord[]>([]);
  const [certificates, setCertificates] = React.useState<CardCertificate[]>([]);
  const [certificatesError, setCertificatesError] = React.useState<string | null>(null);
  const scrolledSectionRef = React.useRef<PprCardSectionId | null>(null);

  const resolvedPersonId = selfMode ? null : ppr?.identity.resolved_person_id ?? (personId ? Number(personId) : null);
  const pprEmployeeId =
    !selfMode && ppr?.identity.employee_context_id != null
      ? String(ppr.identity.employee_context_id)
      : selfMode ? null : employeeId ?? null;
  const resolvedEmployeeId = pprEmployeeId ?? fallbackEmployeeId;
  const migrationUniverseId = Number(searchParams.get("migration_universe_id"));
  const canReadMigration = !selfMode && ppr?.metadata.read_mode !== "ppr_manager" && currentUser?.has_ppr_migration_status_read === true;
  const canReadEmployeeAccess = !selfMode && (currentUser?.has_user_access_admin === true || (currentUser?.is_documentation_viewer === true || currentUser?.is_sysadmin_assistant === true));
  const provisionAccount = searchParams.get("provisionAccount") === "1";

  const loadCard = React.useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setErrorView(null);
      try {
        if (selfMode) {
          const response = await getMyPersonalCard({ signal });
          if (signal?.aborted) return;
          setSelfStatus(response.status);
          setSelfAssignment(null);
          setSelfAssignments([]);
          setSelfAssignmentError(false);
          if (response.status !== "READY") {
            setPpr(null);
            return;
          }
          setPpr(toSelfDisplayCard(response.card));
          const [assignment, contacts] = await Promise.allSettled([
            getMyOperationalAssignment({ signal }),
            getMyContacts({ signal }),
          ]);
          if (signal?.aborted) return;
          if (assignment.status === "fulfilled" && assignment.value.status === "READY") {
            setSelfAssignment(assignment.value.operational_assignment);
            setSelfAssignments(assignment.value.assignments ?? []);
          } else {
            setSelfAssignmentError(true);
          }
          setSelfContacts(contacts.status === "fulfilled" ? contacts.value : null);
          return;
        }
        const data =
          personId != null
            ? await getPprByPersonId(personId, { signal })
            : await getPprByEmployeeId(String(employeeId), { signal });
        setPpr(data);
      } catch (e) {
        if (signal?.aborted) return;
        setPpr(null);
        setErrorView(mapPprCardError(e));
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [employeeId, personId, selfMode],
  );

  React.useEffect(() => {
    const controller = new AbortController();
    void loadCard(controller.signal);
    return () => controller.abort();
  }, [loadCard]);

  React.useEffect(() => {
    if (!ppr || (!selfMode && resolvedPersonId == null)) { setCertificates([]); return; }
    let live = true;
    const path = selfMode ? "/api/ppr/me/certificates" : `/api/ppr/persons/${resolvedPersonId}/certificates`;
    void apiFetchJson<{ items: CardCertificate[] }>(path)
      .then((response) => { if (live) { setCertificates(response.items); setCertificatesError(null); } })
      .catch(() => { if (live) { setCertificates([]); setCertificatesError("Не удалось загрузить сертификаты."); } });
    return () => { live = false; };
  }, [ppr, resolvedPersonId, selfMode]);

  React.useEffect(() => {
    if (!canReadMigration || !resolvedPersonId) { setMigrationCells({}); return; }
    let active = true;
    const load = async () => {
      let universe = Number.isInteger(migrationUniverseId) && migrationUniverseId > 0 ? migrationUniverseId : 0;
      if (!universe) {
        const available = (await listMigrationStatusUniverses()).items; setMigrationUniverses(available);
        if (available.length !== 1) return;
        universe = available[0].universe_id;
        const next = new URLSearchParams(searchParams.toString()); next.set("migration_universe_id", String(universe)); router.replace(`?${next.toString()}`);
      }
      const result = await getPersonMigrationStatus(resolvedPersonId, universe);
      if (active) setMigrationCells(result.cells);
    };
    void load().catch(() => active && setMigrationCells({})); return () => { active = false; };
  }, [canReadMigration, resolvedPersonId, migrationUniverseId, router, searchParams]);

  function selectMigrationUniverse(value: string) {
    const id = Number(value); if (!Number.isInteger(id) || id <= 0) return;
    const next = new URLSearchParams(searchParams.toString()); next.set("migration_universe_id", String(id)); router.replace(`?${next.toString()}`);
  }

  React.useEffect(() => {
    if (selfMode || resolvedPersonId == null || !ppr || ppr.metadata.read_mode === "ppr_manager") {
      setActiveApplication(null);
      return;
    }
    let cancelled = false;
    void getPersonApplicationsHistory(resolvedPersonId)
      .then((body) => {
        if (cancelled) return;
        const items = Array.isArray(body.items) ? body.items : [];
        const active =
          items.find((item) => !item.is_read_only && item.status !== "completed") ?? items[0] ?? null;
        setActiveApplication(active);
      })
      .catch(() => {
        if (!cancelled) setActiveApplication(null);
      });
    return () => {
      cancelled = true;
    };
  }, [resolvedPersonId, ppr?.metadata.read_mode, selfMode]);

  React.useEffect(() => {
    if (selfMode || pprEmployeeId != null) {
      setFallbackEmployeeId(null);
      return;
    }
    if (resolvedPersonId == null || !ppr?.general.full_name || ppr?.metadata.read_mode === "ppr_manager") {
      setFallbackEmployeeId(null);
      return;
    }

    let cancelled = false;
    void getEmployees({
      status: "all",
      q: ppr.general.full_name,
      limit: 50,
      offset: 0,
    })
      .then((response) => {
        if (cancelled) return;
        const matches = (response.items ?? []).filter(
          (item) => Number(item.person_id) === Number(resolvedPersonId) && item.id != null,
        );
        setFallbackEmployeeId(matches.length === 1 ? String(matches[0].id) : null);
      })
      .catch(() => {
        if (!cancelled) setFallbackEmployeeId(null);
      });

    return () => {
      cancelled = true;
    };
  }, [pprEmployeeId, ppr?.general.full_name, resolvedPersonId, selfMode]);

  React.useEffect(() => {
    if (loading || errorView || !ppr) return;
    if (scrolledSectionRef.current === initialSection) return;
    scrolledSectionRef.current = initialSection;
    const targetId = initialSection === PPR_CARD_DEFAULT_SECTION ? "general" : initialSection;
    const timer = window.setTimeout(() => {
      document.getElementById(targetId)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [loading, errorView, ppr, initialSection]);

  const educationSection = ppr?.sections[PPR_SECTION_CODE_EDUCATION];
  const trainingSection = ppr?.sections[PPR_SECTION_CODE_TRAINING];
  const familySection = ppr?.sections[PPR_SECTION_CODE_FAMILY];
  const militarySection = ppr?.sections[PPR_SECTION_CODE_MILITARY];
  const employmentBiographySection = ppr?.sections[PPR_SECTION_CODE_EMPLOYMENT_BIOGRAPHY];
  const educationActive = (educationSection?.active ?? []).filter(isEducationRecord);
  const educationSuperseded = (educationSection?.superseded ?? []).filter(isEducationRecord);
  const educationVoided = (educationSection?.voided ?? []).filter(isEducationRecord);
  const trainingActive = (trainingSection?.active ?? []).filter(
    (r): r is PprTrainingRecordResponse =>
      !isEducationRecord(r) && !isRelativeRecord(r) && !isExternalEmploymentRecord(r) && !isMilitaryRecord(r),
  );
  const trainingSuperseded = (trainingSection?.superseded ?? []).filter(
    (r): r is PprTrainingRecordResponse =>
      !isEducationRecord(r) && !isRelativeRecord(r) && !isExternalEmploymentRecord(r) && !isMilitaryRecord(r),
  );
  const trainingVoided = (trainingSection?.voided ?? []).filter(
    (r): r is PprTrainingRecordResponse =>
      !isEducationRecord(r) && !isRelativeRecord(r) && !isExternalEmploymentRecord(r) && !isMilitaryRecord(r),
  );
  const familyActive = (familySection?.active ?? []).filter(isRelativeRecord);
  const familySuperseded = (familySection?.superseded ?? []).filter(isRelativeRecord);
  const familyVoided = (familySection?.voided ?? []).filter(isRelativeRecord);
  const militaryActive = (militarySection?.active ?? []).filter(isMilitaryRecord);
  const militarySuperseded = (militarySection?.superseded ?? []).filter(isMilitaryRecord);
  const militaryVoided = (militarySection?.voided ?? []).filter(isMilitaryRecord);
  const employmentBiographyActive = (employmentBiographySection?.active ?? []).filter(isExternalEmploymentRecord);
  const employmentBiographySuperseded = (employmentBiographySection?.superseded ?? []).filter(isExternalEmploymentRecord);
  const employmentBiographyVoided = (employmentBiographySection?.voided ?? []).filter(isExternalEmploymentRecord);

  const displayName =
    ppr?.general.full_name ||
    (selfMode ? "" : personId ? `Заявитель #${personId}` : `Сотрудник #${employeeId}`);
  const isApplicant = !selfMode && ppr?.materialization.hr_relationship_context === PPR_HR_RELATIONSHIP_CANDIDATE;
  const managerView = selfMode || ppr?.metadata.read_mode === "ppr_manager";
  const canCreateHireOrder =
    !managerView && isApplicant &&
    resolvedPersonId != null &&
    activeApplication != null &&
    canCreateHireOrderFromApplicantCard(activeApplication.status);
  const visibleCardSections = React.useMemo(
    () => {
      if (review) return PERSONAL_CARD_SECTIONS;
      if (selfMode) return SELF_SECTION_ORDER.flatMap((id) => {
        const section = PPR_CARD_SECTIONS.find((item) => item.id === id);
        return section ? [{ ...section, title: id === "additional" ? "Другие сведения" : section.title }] : [];
      });
      return PPR_CARD_SECTIONS.filter((section) => {
        if (managerView && ["military", "additional", "assignment", "access", "orders", "applications", "onboarding", "changes", "intended_employment"].includes(section.id)) return false;
        if (section.id === "onboarding") return !isApplicant && resolvedEmployeeId != null;
        if (section.id === "intended_employment") return isApplicant;
        if (section.id === "assignment" || section.id === "access" || section.id === "orders") {
          return !isApplicant && resolvedEmployeeId != null;
        }
        return true;
      });
    },
    [isApplicant, resolvedEmployeeId, managerView, selfMode, review],
  );
  const notMaterialized =
    ppr != null &&
    (!ppr.materialization.materialized ||
      ppr.materialization.lifecycle_state === PPR_LIFECYCLE_NOT_MATERIALIZED);
  const canCorrectCard = !review && !selfMode && !managerView && (currentUser?.has_personnel_card_edit === true || currentUser?.is_documentation_viewer === true || currentUser?.is_sysadmin_assistant === true);
  const directUploadRole = ["HR_REG", "HR_HEAD"].includes(String(currentUser?.role_code || "").toUpperCase()) || currentUser?.is_system_admin === true;
  const directUpload = canCorrectCard && directUploadRole && resolvedPersonId != null ? {
    personId: resolvedPersonId,
    onSaved: async () => {
      const records = await getApprovedCardRecords(resolvedPersonId);
      setApprovedCardRecords(records);
      await loadCard();
    },
  } : undefined;
  const canEditGeneral = !review && !selfMode && !managerView && (currentUser?.has_personnel_card_edit === true || currentUser?.is_system_admin === true);
  const reviewMode = Boolean(review);
  React.useEffect(() => {
    if (!resolvedPersonId || selfMode || managerView || (!reviewMode && currentUser?.has_personnel_card_edit !== true)) {
      setApprovedCardRecords([]);
      return;
    }
    const controller = new AbortController();
    void getApprovedCardRecords(resolvedPersonId, controller.signal)
      .then(setApprovedCardRecords)
      .catch(() => { if (!controller.signal.aborted) setApprovedCardRecords([]); });
    return () => controller.abort();
  }, [resolvedPersonId, selfMode, managerView, reviewMode, currentUser?.has_personnel_card_edit]);
  const employmentBiographyEditable = !notMaterialized && canEditPprSections && canCorrectCard && correctionMode;
  const militaryEditable = !notMaterialized && canEditPprSections && canCorrectCard && correctionMode;
  const canManagePhoto = Boolean(!review && canCorrectCard && correctionMode);

  React.useEffect(() => {
    if (editCategory && canCorrectCard) setCorrectionMode(true);
  }, [canCorrectCard, editCategory]);

  const employmentBiographyRoute: PprEmploymentBiographyRoute | null =
    selfMode ? null : personId != null
      ? { kind: "person", id: Number(personId) }
      : resolvedEmployeeId != null
        ? { kind: "employee", id: resolvedEmployeeId }
        : null;

  const militaryRoute: PprMilitaryServiceRoute | null =
    selfMode ? null : personId != null
      ? { kind: "person", id: Number(personId) }
      : resolvedEmployeeId != null
        ? { kind: "employee", id: resolvedEmployeeId }
        : null;

  async function downloadSelfPdf() {
    setPdfError(null);
    const result = await downloadMyPersonalCardPdf();
    if (!result.ok) setPdfError(result.error);
  }

  function closeGeneralEdit() {
    setGeneralEditField(null);
    if (searchParams.get("edit_name") === "1") {
      const params = new URLSearchParams(searchParams.toString());
      params.delete("edit_name");
      router.replace(`${window.location.pathname}${params.size ? `?${params}` : ""}`);
    }
  }

  async function openHireOrderFromCard(nameAccusativeRu?: string) {
    if (!activeApplication || resolvedPersonId == null || hireOrderBusy) return;
    setHireOrderError(null);
    setHireOrderBusy(true);
    try {
      const orderId = activeApplication.personnel_order_id
        ?? (await createHireOrderDraft(activeApplication.application_id)).personnel_order_id;
      const returnTo = `/directory/personnel/persons/${resolvedPersonId}/card`;
      router.push(`/directory/personnel/orders?order_id=${orderId}&tab=data&hire_person_id=${resolvedPersonId}&edit_hire_item=1&return_to=${encodeURIComponent(returnTo)}`);
    } catch (error) {
      setHireOrderError(error instanceof Error ? error.message : "Не удалось открыть черновик приказа о приёме.");
    } finally {
      setHireOrderBusy(false);
    }
  }

  return (
    <div className="w-full">
      <div
        className={`shrink-0 border-b px-4 py-3 sm:px-6 ${
          isApplicant
            ? "border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/40"
            : "border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-950"
        }`}
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <PprPersonPhoto
              personId={resolvedPersonId}
              fullName={displayName}
              canManagePhoto={canManagePhoto}
            />
            <div className="min-w-0">
              {isApplicant ? (
                <p
                  className="text-xs font-bold uppercase tracking-[0.14em] text-amber-900 dark:text-amber-100"
                  data-testid="ppr-applicant-status-banner"
                >
                  Заявитель
                </p>
              ) : null}
              <h1 className="text-xl font-semibold text-zinc-900 dark:text-zinc-50">{review ? displayName : PERSONAL_CARD_TITLE}</h1>
              <p className="mt-0.5 break-words text-sm text-zinc-700 dark:text-zinc-300">{review ? "Личная карточка · проверка изменений" : displayName}</p>
              {ppr ? (
                <p className="mt-1 text-xs text-zinc-500">
                  Статус: {hrRelationshipLabel(ppr.materialization.hr_relationship_context)}
                  {" · "}
                  {lifecycleStatusLabel(ppr.materialization.materialized, ppr.materialization.lifecycle_state)}
                </p>
              ) : null}
            </div>
          </div>
          {!selfMode ? <button
            type="button"
            onClick={() => review ? review.onBack() : router.push(returnToHref)}
            className="rounded border border-zinc-300 px-4 py-2 text-sm dark:border-zinc-700"
            data-testid="ppr-card-back-button"
          >
            {review ? "К очереди сотрудников" : backButtonLabel}
          </button> : null}
          {selfMode && ppr ? <button type="button" onClick={() => void downloadSelfPdf()} className="rounded border border-zinc-300 px-4 py-2 text-sm dark:border-zinc-700" data-testid="self-personal-card-download-pdf">PDF</button> : null}
          {canCorrectCard && !review ? (
            <button type="button" onClick={() => setCorrectionMode((value) => !value)}
              className="rounded border border-blue-500 bg-blue-50 px-4 py-2 text-sm font-medium text-blue-800 dark:bg-blue-950/40 dark:text-blue-100"
              data-testid="ppr-card-edit-mode-button">
              {correctionMode ? "Завершить редактирование" : "Редактировать"}
            </button>
          ) : null}
          {canCorrectCard && !review && (currentUser?.has_personnel_admin || currentUser?.is_privileged) && resolvedPersonId != null ? <button type="button"
            onClick={() => { setTrainingReviewTarget(null); setControlListPreviewOpen(true); }}
            className="rounded border border-violet-500 bg-violet-50 px-4 py-2 text-sm font-medium text-violet-900 dark:bg-violet-950/40 dark:text-violet-100"
            data-testid="ppr-control-list-preview-button">Дополнить из контрольного списка</button> : null}
          {canCreateHireOrder ? (
            <button
              type="button"
              onClick={() => {
                if (activeApplication?.personnel_order_id) { void openHireOrderFromCard(); return; }
                setHireNameAccusativeRu(russianTransferAccusative({fio:displayName}));
                setHireNameFormOpen(true);
              }}
              disabled={hireOrderBusy}
              className="rounded border border-amber-400 bg-amber-100 px-4 py-2 text-sm font-medium text-amber-950 dark:border-amber-700 dark:bg-amber-900/40 dark:text-amber-50"
              data-testid="ppr-applicant-create-hire-order"
            >
              Создать приказ о приёме
            </button>
          ) : null}
        </div>
        {hireNameFormOpen && !activeApplication?.personnel_order_id ? <form className="mt-3 flex flex-wrap items-end gap-2 rounded border border-amber-300 p-3" onSubmit={event=>{
          event.preventDefault();
          if (!hireNameAccusativeRu.trim()) {setHireOrderError("Укажите ФИО в винительном падеже RU.");return;}
          void openHireOrderFromCard(hireNameAccusativeRu.trim());
        }}>
          <label className="min-w-64 flex-1 text-sm">ФИО в винительном падеже (RU)
            <input data-testid="hire-name-accusative-ru" required maxLength={300} value={hireNameAccusativeRu} onChange={event=>setHireNameAccusativeRu(event.target.value)} className="mt-1 block w-full rounded border bg-transparent p-2"/>
          </label>
          <button type="submit" disabled={hireOrderBusy} className="rounded border border-amber-500 px-3 py-2 text-sm" data-testid="confirm-hire-order-draft">Проверено — создать черновик</button>
          <button type="button" onClick={()=>setHireNameFormOpen(false)} className="rounded border px-3 py-2 text-sm">Отмена</button>
        </form> : null}
        {hireOrderError ? <p role="alert" className="mt-2 text-sm text-red-700">{hireOrderError}</p> : null}
        {selfMode && pdfError ? <p role="alert" className="mt-3 text-sm text-red-700">{pdfError}</p> : null}
        {isApplicant ? (
          <p className="mt-2 text-sm text-amber-900 dark:text-amber-100">
            {canCreateHireOrder
              ? "Личная карточка заполнена. Можно перейти к оформлению приказа о приёме."
              : "Трудовые отношения ещё не оформлены. Приказ о приёме станет доступен после отправки анкеты претендентом."}
          </p>
        ) : null}
        {correctionMode ? <p className="mt-2 text-sm text-blue-800 dark:text-blue-200">Режим корректировки: доступны только персональные разделы. Назначения, приказы и обращения не изменяются из карточки.</p> : null}
      </div>

      <div className="px-4 py-5 sm:px-6">
        {selfMode && !loading && selfStatus === "PERSON_NOT_LINKED" ? <div data-testid="self-personal-card-person-not-linked" className="rounded-lg border border-zinc-200 p-4 text-sm dark:border-zinc-800">Личная карточка ещё не создана. Обратитесь в отдел кадров, чтобы связать её с вашей учётной записью.</div> : null}
        {selfMode && !loading && selfStatus && selfStatus !== "READY" && selfStatus !== "PERSON_NOT_LINKED" ? <div data-testid="self-personal-card-unavailable" className="rounded-lg border border-zinc-200 p-4 text-sm dark:border-zinc-800">Карточка пока недоступна. Обратитесь в отдел кадров.</div> : null}
        {errorView ? (
          <div
            className={`mb-4 rounded-lg border px-3 py-2 text-sm ${
              errorView.kind === "access_denied" || errorView.kind === "not_found"
                ? "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-100"
                : "border-red-200 bg-red-50 text-red-700 dark:border-red-900/55 dark:bg-red-950/35 dark:text-red-200"
            }`}
          >
            <p>{errorView.message}</p>
            {errorView.retryable ? (
              <button
                type="button"
                className="mt-2 rounded border border-zinc-300 px-3 py-1 text-xs dark:border-zinc-700"
                onClick={() => void loadCard()}
              >
                Повторить
              </button>
            ) : null}
          </div>
        ) : null}

        {loading ? (
          <div className="py-16 text-center text-sm text-zinc-500">Загрузка личной карточки…</div>
        ) : null}

        {ppr && !loading ? (
          <>
            {ppr.metadata.merge_redirected ? (
              <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900 dark:border-blue-900/50 dark:bg-blue-950/30 dark:text-blue-100">
                Отображаются сведения канонической записи после объединения персональных данных.
              </div>
            ) : null}

            {notMaterialized ? (
              <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900 dark:border-blue-900/50 dark:bg-blue-950/30 dark:text-blue-100">
                Данные сотрудника доступны. Формирование служебной части личной карточки ещё не завершено.
              </div>
            ) : null}

            {review ? <PersonalCardSectionTabs sections={visibleCardSections} active={review.activeSection}
              onSelect={review.onSelectSection} pending={review.pendingSections} />
              : <PprCardSectionNav sections={visibleCardSections} />}
            {review?.sectionPanels?.[review.activeSection]}

            {canReadMigration && migrationUniverses.length > 1 ? (
              <label className="block text-sm" data-testid="ppr-migration-universe-selector">
                Набор миграции
                <select aria-label="Набор миграции" className="ml-2 rounded border p-1" value={migrationUniverseId || ""} onChange={(event) => selectMigrationUniverse(event.target.value)}>
                  <option value="">Выберите набор</option>
                  {migrationUniverses.map((universe) => <option key={universe.universe_id} value={universe.universe_id}>BASE {universe.base_cohort_run_id}</option>)}
                </select>
              </label>
            ) : null}

            <ReviewCardSectionContext.Provider value={review ? review.activeSection : null}>
            <div className="space-y-5" data-testid={selfMode ? "self-personal-card-ready" : undefined}>
              {!(selfMode || review) && ppr.additional.status_facts.length > 0 ? (
                <section className="hidden print:block" data-testid="ppr-print-note-section">
                  <h2 className="mb-2 text-base font-semibold">Примечание</h2>
                  <PprCardAdditionalSection additional={ppr.additional} mode="notes" />
                </section>
              ) : null}
              <PprCardSection
                id="general"
                title="Общие сведения"
                description="Основные персональные и кадровые сведения."
              >
                <MigrationStatusBlock cell={migrationCells.general} />
                <PprCardGeneralSection ppr={selfMode ? { ...ppr, general: { ...ppr.general, iin: selfAssignment?.iin ?? ppr.general.iin } } : ppr}
                  onEdit={canEditGeneral ? setGeneralEditField : undefined} />
                {!selfMode ? <EmployeePersonnelNumberField employeeId={resolvedEmployeeId} canEdit={currentUser?.is_privileged === true} /> : null}
                {!selfMode && resolvedPersonId != null && !ppr.general.iin &&
                  (currentUser?.has_hr_enrollment_manager === true || currentUser?.is_privileged === true) &&
                  Number(resolvedEmployeeId) > 0 ?
                  <LinkedEmployeeIinConfirmation employeeId={Number(resolvedEmployeeId)} onSaved={() => void loadCard()} /> : null}
                {canEditGeneral && resolvedPersonId != null ? <PprGeneralQuickEdit personId={resolvedPersonId}
                  general={ppr.general} editing={generalEditField} onClose={closeGeneralEdit}
                  onSaved={() => { void loadCard(); }} /> : null}
                {review?.generalPanel}
              </PprCardSection>

              {selfMode || resolvedPersonId != null ? <PprCardSection id="contacts" title="Контакты" description="Канонические контактные сведения сотрудника.">
                {selfMode ? selfContacts === null ? <p role="alert" className="text-sm text-red-700">Контактные сведения не удалось загрузить.</p> : <>
                  {selfContacts.fallback && !selfContacts.canonical ? <p className="mb-3 text-xs text-amber-700">Показаны неподтверждённые контактные сведения.</p> : null}
                  <dl className="grid gap-4 sm:grid-cols-2" data-testid="self-contacts">
                    <SelfField label="Мобильный телефон" value={selfContactValue(selfContacts.canonical ?? selfContacts.fallback, "mobile_phone")} />
                    <SelfField label="Email" value={selfContactValue(selfContacts.canonical ?? selfContacts.fallback, "email")} />
                    <SelfField label="Адрес регистрации" value={selfContactValue(selfContacts.canonical ?? selfContacts.fallback, "registration_address")} />
                    <SelfField label="Адрес проживания" value={selfContactValue(selfContacts.canonical ?? selfContacts.fallback, "residence_address")} />
                  </dl>
                </> : resolvedPersonId != null ? <PprCardContactsSection personId={resolvedPersonId} editable={canEditGeneral} onSaved={() => void loadCard()} /> : null}
              </PprCardSection> : null}

              <PprCardSection
                id="education"
                title="Образование"
                description="Сведения об образовании из личной карточки."
              >
                <MigrationStatusBlock cell={migrationCells.education} />
                <PprCardEducationSection
                  active={educationActive}
                  superseded={educationSuperseded}
                  voided={educationVoided}
                  approvedRecords={approvedCardRecords.filter((item) => item.section === "education")}
                  directUpload={directUpload}
                  onEditRecord={resolvedPersonId != null && canCorrectCard ? (record) => setEducationEditTarget((current) => ({ record, requestId: (current?.requestId ?? 0) + 1 })) : undefined}
                />
                {resolvedPersonId != null && canCorrectCard && (correctionMode || educationEditTarget) ? <PprCardVersionedSectionEditor key={educationEditTarget?.requestId ?? "new"} personId={resolvedPersonId} section="education" active={educationActive} initialEditRecord={educationEditTarget?.record} onCancelEdit={() => setEducationEditTarget(null)} onSaved={() => { setEducationEditTarget(null); void loadCard(); }} /> : null}
              </PprCardSection>

              <PprCardSection
                id="training"
                title="Обучение и повышение квалификации"
                description="Сведения о профессиональном обучении."
              >
                <MigrationStatusBlock cell={migrationCells.training} />
                <PprCardTrainingSection
                  active={trainingActive}
                  superseded={trainingSuperseded}
                  voided={trainingVoided}
                  approvedRecords={approvedCardRecords.filter((item) => item.section === "training")}
                  directUpload={directUpload}
                  certificates={certificates}
                  certificatesError={certificatesError}
                   employeeId={managerView ? null : resolvedEmployeeId}
                  onReviewCourses={(batchId, rowNumber) => { setTrainingReviewTarget({ batchId, rowNumber }); setControlListPreviewOpen(true); }}
                />
                {resolvedPersonId != null && correctionMode && canCorrectCard ? <PprCardVersionedSectionEditor personId={resolvedPersonId} section="training" active={trainingActive} onSaved={() => void loadCard()} /> : null}
              </PprCardSection>

              <PprCardSection
                id="category"
                title="Квалификационные категории"
                description="Присвоенные квалификационные категории и документы-основания."
              >
                <MigrationStatusBlock cell={migrationCells.category} />
                {editCategory && correctionMode && canCorrectCard && resolvedPersonId ? <PprQualificationCategoryEditor personId={resolvedPersonId} items={ppr.additional.qualification_categories ?? []} version={ppr.additional.qualification_categories_version ?? ""} onSaved={() => { void loadCard(); router.replace("?section=category"); }} /> : <><PprCardAdditionalSection additional={ppr.additional} mode="category" approvedCategoryRecords={approvedCardRecords.filter((item) => item.section === "category")} certificates={certificates} certificatesError={certificatesError} directUpload={directUpload} />{correctionMode && canCorrectCard ? <button type="button" className="mt-3 rounded border px-3 py-1 text-sm" onClick={() => router.replace("?section=category&edit=1")}>Редактировать</button> : null}</>}
              </PprCardSection>

              <PprCardSection
                id="family"
                title="Родственники"
                description="Сведения о близких родственниках."
              >
                {resolvedPersonId != null && correctionMode && canCorrectCard ? <PprCardVersionedSectionEditor personId={resolvedPersonId} section="relatives" active={familyActive} onSaved={() => void loadCard()} /> : null}
                <PprCardFamilySection
                  active={familyActive}
                  superseded={familySuperseded}
                  voided={familyVoided}
                  showActive={!(resolvedPersonId != null && correctionMode && canCorrectCard)}
                />
                {review?.familyPanel}
              </PprCardSection>

               {!managerView && militaryRoute ? (
                <PprCardSection
                  id="military"
                  title="Воинский учёт"
                  description="Сведения о воинской обязанности и воинском учёте."
                >
                  <PprCardMilitarySection
                    active={militaryActive}
                    superseded={militarySuperseded}
                    voided={militaryVoided}
                    route={militaryRoute}
                    editable={militaryEditable}
                    onMutated={() => loadCard()}
                  />
                </PprCardSection>
              ) : null}

              <PprCardSection
                id="languages"
                title="Знание иностранных языков"
                description="Сведения о владении иностранными языками."
              >
                <MigrationStatusBlock cell={migrationCells.foreign_languages} />
                {resolvedPersonId != null && correctionMode && canCorrectCard ? <PprForeignLanguagesEditor personId={resolvedPersonId} items={ppr.additional.foreign_languages ?? []} version={ppr.additional.qualification_categories_version ?? ""} onSaved={() => void loadCard()} /> : null}
                <PprCardAdditionalSection additional={ppr.additional} mode="languages" />
              </PprCardSection>

               {!managerView ? <PprCardSection
                id="additional"
                title="Примечание"
                description="Структурированные сведения об инвалидности и пенсионном статусе."
              >
                <MigrationStatusBlock cell={migrationCells.additional} />
                <PprCardAdditionalSection
                  additional={ppr.additional}
                  personId={resolvedPersonId ?? undefined}
                  editableStatusFacts={Boolean(canEditPprSections && (currentUser?.has_personnel_admin || currentUser?.is_documentation_viewer || currentUser?.is_sysadmin_assistant))}
                  onStatusFactsSaved={() => { void loadCard(); }}
                />
               </PprCardSection> : null}

              <PprCardSection id="awards" title="Награды" description="Сведения о наградах сотрудника.">
                <PprCardAdditionalSection additional={ppr.additional} mode="awards" />
              </PprCardSection>

              {selfMode || employmentBiographyRoute ? (
                <PprCardSection
                  id="employment_biography"
                  title="Трудовая биография"
                  description="Сведения о трудовой деятельности до поступления в организацию."
                >
                  <PprCardEmploymentBiographySection
                    active={employmentBiographyActive}
                    superseded={employmentBiographySuperseded}
                    voided={employmentBiographyVoided}
                    route={employmentBiographyRoute ?? undefined}
                    editable={employmentBiographyEditable}
                    onMutated={() => loadCard()}
                  />
                </PprCardSection>
              ) : null}

              {selfMode ? <PprCardSection
                id="assignment"
                title="Работа в текущей организации"
                description="Текущие сведения о работе."
              >
                {selfAssignmentError ? <p role="alert" className="text-sm text-red-700">Не удалось загрузить назначения.</p>
                  : <CurrentAssignmentsTable role="employee" rows={selfAssignments} testId="self-operational-assignment" />}
              </PprCardSection> : null}

              {selfMode ? <PprCardSection
                id="additional"
                title="Другие сведения"
                description="Награды, учёные степени и звания."
              >
                <PprCardAdditionalSection additional={ppr.additional} showStatusFacts={false} />
              </PprCardSection> : null}

              {isApplicant && resolvedPersonId != null ? (
                <PprCardSection
                  id="intended_employment"
                  title="Работа в текущей организации"
                  description="Кадровые назначения и события внутри текущей организации."
                >
                  <p className="text-sm text-zinc-500">Работа в текущей организации ещё не начата.</p>
                </PprCardSection>
              ) : null}

               {(!managerView || review) && !isApplicant && (resolvedEmployeeId || review) ? (
                <PprCardSection
                  id="assignment"
                  title="Работа в текущей организации"
                  description="Назначения и кадровые события внутри текущей организации."
                >
                  {resolvedEmployeeId ? <EmployeeOperationalAssignmentSection
                    employeeId={resolvedEmployeeId}
                    batchId={null}
                    rowId={null}
                  /> : <p className="text-sm text-zinc-500">Кадровые данные о текущей работе пока недоступны.</p>}
                </PprCardSection>
              ) : null}

               {(!managerView || review) && !isApplicant && (resolvedEmployeeId || review) ? (
                <PprCardSection
                  id="access"
                  title="Доступ"
                  description={canReadEmployeeAccess
                    ? "Учётная запись Corpsite и управление ролью."
                    : "Только чтение: состояние учётной записи Corpsite."}
                >
                  {resolvedEmployeeId ? <EmployeeAccountSections
                    employeeId={resolvedEmployeeId}
                    initialUserCreateOpen={canReadEmployeeAccess && provisionAccount}
                    readOnly={!!review || !canReadEmployeeAccess}
                    allowRoleEdit={!review && canReadEmployeeAccess}
                    embedded
                    showEvents={false}
                  /> : <p className="text-sm text-zinc-500">Сведения об учётной записи пока недоступны.</p>}
                </PprCardSection>
              ) : null}

               {(!managerView || review) && !isApplicant && (resolvedEmployeeId || review) ? (
                <PprCardSection
                  id="orders"
                  title="Кадровые приказы"
                  description="Юридически значимые кадровые действия."
                >
                  {resolvedEmployeeId ? <EmployeeCardOrdersSection employeeId={resolvedEmployeeId} />
                    : <p className="text-sm text-zinc-500">Сведения о приказах пока недоступны.</p>}
                </PprCardSection>
              ) : null}

               {(!managerView || review) && !isApplicant && (resolvedEmployeeId || review) ? (
                <PprCardSection
                  id="onboarding"
                  title="Адаптация"
                  description="Чек-лист адаптации нового сотрудника."
                >
                  {resolvedEmployeeId ? <EmployeeOnboardingSection employeeId={resolvedEmployeeId} />
                    : <p className="text-sm text-zinc-500">Сведения об адаптации пока недоступны.</p>}
                </PprCardSection>
              ) : null}

               {!managerView && resolvedPersonId != null ? (
                <PprCardSection
                  id="applications"
                  title="Кадровые обращения"
                  description="История кадровых обращений по бумажным заявлениям."
                >
                  <PprCardApplicationsSection personId={resolvedPersonId} />
                </PprCardSection>
              ) : null}

               {!managerView ? <PprCardSection
                id="changes"
                title="История изменений"
                description="Краткая хронология событий личной карточки."
              >
                <PprCardEventHistorySection events={ppr.events} />
               </PprCardSection> : null}

               {!managerView && ppr.identity.employee_context_id != null ? (
                <p className="text-xs text-zinc-500">
                  Кадровый контекст: сотрудник #{ppr.identity.employee_context_id}
                  {ppr.identity.resolved_person_id
                    ? ` · person #${ppr.identity.resolved_person_id}`
                    : ""}
                </p>
               ) : !managerView && resolvedPersonId != null ? (
                <p className="text-xs text-zinc-500">Кадровый контекст: person #{resolvedPersonId}</p>
              ) : null}

              <p className="text-xs text-zinc-500">
                <button
                  type="button"
                  className="underline-offset-2 hover:underline"
                  onClick={() => void loadCard()}
                >
                  Обновить данные
                </button>
              </p>
            </div>
            </ReviewCardSectionContext.Provider>
            {review?.footer}
          </>
        ) : null}
      {controlListPreviewOpen && resolvedPersonId != null ? <ControlListCardPreviewDialog personId={resolvedPersonId} initialBatchId={trainingReviewTarget?.batchId} initialRowNumber={trainingReviewTarget?.rowNumber} onClose={() => { setControlListPreviewOpen(false); setTrainingReviewTarget(null); }} onSaved={() => void loadCard()} /> : null}
      </div>
    </div>
  );
}
