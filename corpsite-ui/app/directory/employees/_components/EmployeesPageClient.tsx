// FILE: corpsite-ui/app/directory/employees/_components/EmployeesPageClient.tsx
"use client";

import * as React from "react";
import { EXCEL_BUTTON_CLASS } from "@/lib/tableExport";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import OrgScopeFilter from "@/components/OrgScopeFilter";
import { ORG_GROUP_ID_PARAM, readOrgScopeFromSearchParams } from "@/lib/orgScope";
import EmployeesTable from "./EmployeesTable";
import EmployeeDrawer from "./EmployeeDrawer";
import StaffEmployeeViewDrawer from "../../staff/_components/StaffEmployeeViewDrawer";
import EmployeeCreateDrawer from "./EmployeeCreateDrawer";
import ControlListEntryDialog from "./ControlListEntryDialog";
import EmployeeStatusCorrectionDrawer, {
  type EmployeeStatusCorrectionFormValues,
} from "../../personnel/_components/EmployeeStatusCorrectionDrawer";
import TestEmployeeCleanupDialog from "../../personnel/_components/TestEmployeeCleanupDialog";
import TestEmployeeCleanupResultDialog from "../../personnel/_components/TestEmployeeCleanupResultDialog";
import { type TestEmployeeCleanupResult } from "../../personnel/_lib/personnelLkApi.client";
import type { EmployeeCreateFormValues } from "./EmployeeCreateForm";

import {
  getEmployees,
  getEmployee,
  exportStaffExcel,
  exportStaffReconciliationExcel,
  getPositions,
  getDepartments,
  mapApiErrorToMessage,
  createEmployee,
  correctEmployeeStatus,
  correctEmployeePosition,
} from "../_lib/api.client";
import { useCurrentUser } from "@/lib/currentUser";
import { getOrgUnitsTree, type TreeNode } from "../../org-units/_lib/api.client";
import type {
  EmployeeDTO,
  EmployeeListItem,
  Position,
  Department,
  EmployeesResponse,
} from "../_lib/types";
import type { EmployeesFilters } from "../_lib/query";

type Dept = Department;
type Pos = Position;
type SearchStatus = { query: string; phase: "loading" | "found" | "empty" | "error"; count?: number };

type Props = {
  pageTitle?: string;
  /** Read-only management view: no create/edit/transfer actions. */
  readOnly?: boolean;
  /** Simplified table columns for management-facing «Персонал». */
  managementView?: boolean;
  initialFilters: EmployeesFilters;
  initialDepartments: Dept[];
  initialPositions: Pos[];
  initialEmployees: EmployeesResponse;
  initialError?: string | null;
  refreshResetsOrgUnitFilter?: boolean;
  /** Render only the workspace body when an owning page supplies the outer card and heading. */
  embedded?: boolean;
};

const ORG_FILTER_PARAM_KEYS = [
  ORG_GROUP_ID_PARAM,
  "org_unit_id",
  "unit_id",
  "orgUnitId",
  "selected_org_unit_id",
  "ou",
  "unit",
  "org_unit_name",
] as const;

function normalizeItems<T>(v: any): T[] {
  if (Array.isArray(v)) return v as T[];
  if (v && Array.isArray(v.items)) return v.items as T[];
  return [];
}

// API /directory/positions отдаёт position_id; UI ожидает id (как в PositionsPageClient).
function positionIdOf(p: { id?: number | null; position_id?: number | null }): number {
  return Number(p.position_id ?? p.id ?? 0);
}

function normalizePosition(p: any): Pos {
  const id = positionIdOf(p);
  return {
    id: Number.isFinite(id) && id > 0 ? id : null,
    name: p?.name ?? null,
  };
}

function toInt(v: string | null, def: number): number {
  const n = Number(String(v ?? "").trim());
  return Number.isFinite(n) && n >= 0 ? Math.floor(n) : def;
}

function buildUrlWithoutOrgFilter(basePath: string, sp: ReturnType<typeof useSearchParams>): string {
  const nextParams = new URLSearchParams(sp.toString());

  for (const key of ORG_FILTER_PARAM_KEYS) {
    nextParams.delete(key);
  }

  nextParams.set("offset", "0");
  if (!nextParams.get("limit")) nextParams.set("limit", "50");
  if (!nextParams.get("status")) nextParams.set("status", "all");

  const query = nextParams.toString();
  return query ? `${basePath}?${query}` : basePath;
}

function todayIsoDate(): string {
  return new Date().toISOString().slice(0, 10);
}

function buildDefaultCreateValues(orgUnitId: string): EmployeeCreateFormValues {
  return {
    full_name: "",
    org_unit_id: orgUnitId,
    position_id: "",
    date_from: todayIsoDate(),
    employment_rate: "1",
  };
}

function flattenOrgUnits(nodes: TreeNode[], depth = 0): Array<{ id: number; label: string }> {
  const out: Array<{ id: number; label: string }> = [];
  for (const node of nodes) {
    const unitId = Number(node.unit_id ?? node.id);
    if (Number.isFinite(unitId) && unitId > 0) {
      const name = String(node.name ?? node.name_ru ?? `#${unitId}`).trim();
      out.push({ id: unitId, label: `${"— ".repeat(depth)}${name}` });
    }
    if (Array.isArray(node.children) && node.children.length > 0) {
      out.push(...flattenOrgUnits(node.children, depth + 1));
    }
  }
  return out;
}

export default function EmployeesPageClient(props: Props) {
  const router = useRouter();
  const pathname = usePathname();
  const sp = useSearchParams();

  const routeBase = React.useMemo(() => {
    if (pathname?.startsWith("/directory/staff")) return "/directory/staff";
    if (pathname?.startsWith("/directory/personnel")) return "/directory/personnel";
    return "/directory/employees";
  }, [pathname]);

  const readOnly = props.readOnly === true;
  const managementView = props.managementView === true;
  const isStaffRoute = routeBase === "/directory/staff";
  const showStaffExport = pathname === "/directory/staff" || pathname === "/directory/staff/";

  const pageTitle =
    props.pageTitle ??
    (routeBase === "/directory/staff"
      ? "Персонал"
      : routeBase === "/directory/personnel"
        ? "Кадровые процессы"
        : "Сотрудники");

  const orgScope = React.useMemo(() => readOrgScopeFromSearchParams(sp), [sp]);
  const orgGroupId = orgScope.org_group_id;

  const departmentId = sp.get("department_id") ?? "";
  const positionId = sp.get("position_id") ?? "";
  const status = sp.get("status") ?? "all";
  const qText = sp.get("q") ?? "";
  const hasLogin = sp.get("has_login") === "true";
  const orgUnitId = sp.get("org_unit_id") ?? "";
  const limitStr = sp.get("limit") ?? "50";
  const offsetStr = sp.get("offset") ?? "0";
  const deepLinkEmployeeId = (sp.get("employeeId") ?? "").trim();

  const limitNum = React.useMemo(() => Math.max(1, toInt(limitStr, 50)), [limitStr]);
  const offsetNum = React.useMemo(() => Math.max(0, toInt(offsetStr, 0)), [offsetStr]);

  const [departments, setDepartments] = React.useState<Dept[]>(
    Array.isArray(props.initialDepartments) ? props.initialDepartments : []
  );
  const [positions, setPositions] = React.useState<Pos[]>(
    Array.isArray(props.initialPositions) ? props.initialPositions : []
  );

  const staffPositionUnit = isStaffRoute ? Number(orgUnitId || departmentId) : 0;
  const [catalogUnit, setCatalogUnit] = React.useState<number | null>(null);
  const [staffPositionOptions, setStaffPositionOptions] = React.useState<{
    key: string;
    items: Pos[];
    error?: string;
  } | null>(null);
  const showPositionCatalog = staffPositionUnit > 0 && catalogUnit === staffPositionUnit;
  const positionOptionsKey = showPositionCatalog ? "catalog" : String(staffPositionUnit);

  React.useEffect(() => {
    if (!isStaffRoute) return;
    let cancelled = false;
    async function loadStaffPositionOptions() {
      try {
        const items: Pos[] = [];
        const limit = 1000;
        for (let offset = 0; ; offset += limit) {
          const result = await getPositions({
            limit,
            offset,
            selectable_only: false,
            ...(staffPositionUnit > 0 && !showPositionCatalog
              ? { org_unit_id: staffPositionUnit, scope: "allowed" as const }
              : {}),
          });
          if (cancelled) return;
          const page = normalizeItems<{ id?: number; position_id?: number; name?: string }>(result);
          items.push(...page.map(normalizePosition).filter(position => position.id != null));
          if (page.length < limit || offset + page.length >= Number(result?.total)) break;
        }
        setStaffPositionOptions({ key: positionOptionsKey, items });
      } catch (error) {
        if (!cancelled) {
          setStaffPositionOptions({ key: positionOptionsKey, items: [], error: mapApiErrorToMessage(error) });
        }
      }
    }
    void loadStaffPositionOptions();
    return () => {
      cancelled = true;
    };
  }, [isStaffRoute, staffPositionUnit, showPositionCatalog, positionOptionsKey]);

  const [data, setData] = React.useState<EmployeesResponse>(
    props.initialEmployees && Array.isArray(props.initialEmployees.items)
      ? props.initialEmployees
      : { items: [], total: 0 }
  );
  const [loading, setLoading] = React.useState(false);
  const [exporting, setExporting] = React.useState(false);
  const [reconciliationExporting, setReconciliationExporting] = React.useState(false);
  const [exportMessage, setExportMessage] = React.useState<string | null>(null);
  const [search, setSearch] = React.useState(qText);
  const [searchStatus, setSearchStatus] = React.useState<SearchStatus | null>(null);
  const [error, setError] = React.useState<string | null>(
    props.initialError ? String(props.initialError) : null
  );

  const [drawerOpen, setDrawerOpen] = React.useState(false);
  const [drawerEmployeeId, setDrawerEmployeeId] = React.useState<string | null>(null);
  const [controlListDialogOpen, setControlListDialogOpen] = React.useState(false);

  const [createDrawerOpen, setCreateDrawerOpen] = React.useState(false);
  const [createSaving, setCreateSaving] = React.useState(false);
  const [createError, setCreateError] = React.useState<string | null>(null);
  const [orgUnitOptions, setOrgUnitOptions] = React.useState<Array<{ id: number; label: string }>>([]);
  const [createInitialValues, setCreateInitialValues] = React.useState<EmployeeCreateFormValues>(
    buildDefaultCreateValues(orgUnitId)
  );

  const [employeeRefreshToken, setEmployeeRefreshToken] = React.useState(0);
  const me = useCurrentUser();
  const canManualCreate = !readOnly || (
    isStaffRoute && me?.is_privileged === true && me?.is_sysadmin_assistant !== true
  );
  const [testCleanupDialog, setTestCleanupDialog] = React.useState<{
    employeeId: number; fullName: string; mode: "delete";
  } | null>(null);
  const [cleanupMessage, setCleanupMessage] = React.useState<string | null>(null);
  const [cleanupResult, setCleanupResult] = React.useState<TestEmployeeCleanupResult | null>(null);
  const [statusCorrectionEmployee, setStatusCorrectionEmployee] = React.useState<EmployeeListItem | null>(null);
  const [correctionAssignments, setCorrectionAssignments] = React.useState<NonNullable<EmployeeDTO["assignments"]>>([]);
  const [selectedCorrectionAssignmentId, setSelectedCorrectionAssignmentId] = React.useState<number | null>(null);
  const [correctionAssignmentsLoading, setCorrectionAssignmentsLoading] = React.useState(false);
  const [correctionAssignmentsError, setCorrectionAssignmentsError] = React.useState<string | null>(null);
  const correctionAssignmentLoadRef = React.useRef(0);
  const selectedCorrectionAssignment = correctionAssignments.find(
    (assignment) => assignment.assignment_id === selectedCorrectionAssignmentId,
  );
  const correctionAssignmentId = correctionAssignments.length > 0
    ? selectedCorrectionAssignment?.assignment_id ?? null
    : selectedCorrectionAssignmentId;
  const correctionRate = selectedCorrectionAssignment
    ? (selectedCorrectionAssignment.rate == null ? null : Number(String(selectedCorrectionAssignment.rate).replace(",", ".")))
    : correctionAssignmentId == null || statusCorrectionEmployee?.rate == null
      ? null : Number(String(statusCorrectionEmployee.rate).replace(",", "."));
  const [statusCorrectionSaving, setStatusCorrectionSaving] = React.useState(false);
  const [statusCorrectionError, setStatusCorrectionError] = React.useState<string | null>(null);

  const showStaffAdminDelete = isStaffRoute && Number(me?.role_id) === 2 && me?.is_sysadmin_assistant !== true;
  const roleCode = String(me?.role_code ?? "").trim().toUpperCase();
  const canCorrectStaffStatus = isStaffRoute && (
    me?.has_hr_enrollment_manager === true || me?.is_privileged === true
    || roleCode === "ADMIN" || roleCode === "HR_HEAD"
  );

  const prevOrgUnitRef = React.useRef<string>(orgUnitId);
  const prevOrgGroupRef = React.useRef<number | undefined>(orgGroupId);
  const loadSeqRef = React.useRef(0);

  function updateUrl(next: Partial<Record<string, string>>, opts?: { resetOffset?: boolean }) {
    const resetOffset = opts?.resetOffset !== false;
    const nextParams = new URLSearchParams(sp.toString());

    Object.entries(next).forEach(([k, v]) => {
      const s = (v ?? "").trim();
      if (!s) nextParams.delete(k);
      else nextParams.set(k, s);
    });

    if (resetOffset) nextParams.set("offset", "0");
    if (!nextParams.get("limit")) nextParams.set("limit", "50");
    if (!nextParams.get("status")) nextParams.set("status", "all");

    router.replace(`${routeBase}?${nextParams.toString()}`);
  }

  function setPageOffset(nextOffset: number) {
    const nextParams = new URLSearchParams(sp.toString());
    nextParams.set("offset", String(Math.max(0, Math.floor(nextOffset))));
    if (!nextParams.get("limit")) nextParams.set("limit", "50");
    if (!nextParams.get("status")) nextParams.set("status", "all");
    router.replace(`${routeBase}?${nextParams.toString()}`);
  }

  function handleStatusChange(nextStatus: string) {
    if (nextStatus !== "inactive") {
      updateUrl({ status: nextStatus }, { resetOffset: true });
      return;
    }

    const nextParams = new URLSearchParams(sp.toString());
    for (const key of ORG_FILTER_PARAM_KEYS) {
      nextParams.delete(key);
    }
    nextParams.delete("department_id");
    nextParams.delete("position_id");
    nextParams.set("status", nextStatus);
    nextParams.set("offset", "0");
    if (!nextParams.get("limit")) nextParams.set("limit", "50");

    router.replace(`${routeBase}?${nextParams.toString()}`);
  }

  function handleRefresh() {
    setError(null);

    if (props.refreshResetsOrgUnitFilter) {
      const currentUrl = sp.toString() ? `${routeBase}?${sp.toString()}` : routeBase;
      const nextUrl = buildUrlWithoutOrgFilter(routeBase, sp);

      if (nextUrl !== currentUrl) {
        router.replace(nextUrl);
        return;
      }
    }

    void loadItems();
  }

  React.useEffect(() => {
    setSearch(qText);
  }, [qText]);

  React.useEffect(() => {
    if (prevOrgUnitRef.current !== orgUnitId) {
      prevOrgUnitRef.current = orgUnitId;
      if (offsetNum !== 0) setPageOffset(0);
    }
  }, [orgUnitId, offsetNum]);

  React.useEffect(() => {
    if (prevOrgGroupRef.current !== orgGroupId) {
      prevOrgGroupRef.current = orgGroupId;
      if (departmentId || orgUnitId) {
        updateUrl({ department_id: "", org_unit_id: "" }, { resetOffset: true });
        return;
      }
      if (offsetNum !== 0) setPageOffset(0);
    }
  }, [orgGroupId, offsetNum, departmentId, orgUnitId]);

  React.useEffect(() => {
    let cancelled = false;

    async function loadRefs() {
      try {
        const [dObj, pObj] = await Promise.all([
          getDepartments({ limit: 200, offset: 0 }),
          getPositions({ limit: 200, offset: 0 }),
        ]);

        if (cancelled) return;
        setDepartments(normalizeItems<Dept>(dObj));
        setPositions(normalizeItems<any>(pObj).map(normalizePosition).filter((p) => p.id != null));
      } catch {
        if (cancelled) return;
        setDepartments([]);
        setPositions([]);
      }
    }

    void loadRefs();
    return () => {
      cancelled = true;
    };
  }, []);

  React.useEffect(() => {
    let cancelled = false;

    async function loadOrgUnitsForFilter() {
      try {
        const tree = await getOrgUnitsTree({
          org_group_id: orgGroupId ?? undefined,
        });
        if (cancelled) return;
        setOrgUnitOptions(flattenOrgUnits(tree.items ?? []));
      } catch {
        if (cancelled) return;
        setOrgUnitOptions([]);
      }
    }

    void loadOrgUnitsForFilter();
    return () => {
      cancelled = true;
    };
  }, [orgGroupId]);

  React.useEffect(() => {
    setCreateInitialValues(buildDefaultCreateValues(orgUnitId));
  }, [orgUnitId]);

  const employeeFilters = React.useMemo(() => {
    const inactiveStatus = status === "inactive";
    return {
      status,
      department_id: inactiveStatus ? null : departmentId || null,
      position_id: inactiveStatus ? null : positionId || null,
      org_group_id: inactiveStatus ? null : orgGroupId ?? null,
      org_unit_id: inactiveStatus ? null : orgUnitId || null,
      include_children: !inactiveStatus && Boolean(orgUnitId),
      include_applicants: false,
      has_login: hasLogin,
      q: qText || null,
    };
  }, [status, departmentId, positionId, orgGroupId, orgUnitId, qText, hasLogin]);

  React.useEffect(() => setExportMessage(null), [employeeFilters]);

  async function handleExport() {
    if (!showStaffExport || loading || error || exporting) return;
    setExportMessage(null);
    if (data.total === 0) {
      setExportMessage("Нет записей для выгрузки по текущим фильтрам.");
      return;
    }
    setExporting(true);
    try {
      await exportStaffExcel(employeeFilters);
    } catch (e) {
      setExportMessage(e instanceof Error ? e.message : "Не удалось выгрузить список в Excel.");
    } finally {
      setExporting(false);
    }
  }

  async function handleReconciliationExport() {
    if (!showStaffExport || reconciliationExporting) return;
    setExportMessage(null);
    setReconciliationExporting(true);
    try {
      await exportStaffReconciliationExcel();
    } catch (e) {
      setExportMessage(e instanceof Error ? e.message : "Не удалось выгрузить общий список для сверки.");
    } finally {
      setReconciliationExporting(false);
    }
  }

  const loadItems = React.useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setError(null);
    const submittedQuery = qText.trim();
    if (isStaffRoute) {
      setSearchStatus(submittedQuery ? { query: submittedQuery, phase: "loading" } : null);
      if (submittedQuery) setData({ items: [], total: 0 });
    }

    try {
      const json = await getEmployees({
        ...employeeFilters,
        limit: String(limitNum),
        offset: String(offsetNum),
      });

      if (seq !== loadSeqRef.current) return;

      const items = Array.isArray(json?.items) ? (json.items as EmployeeDTO[]) : [];
      const total = Number(json?.total ?? items.length);
      setData({ items, total });
      if (isStaffRoute && submittedQuery) {
        setSearchStatus({ query: submittedQuery, phase: total > 0 ? "found" : "empty", count: total });
      }
    } catch (e) {
      if (seq !== loadSeqRef.current) return;
      setError(mapApiErrorToMessage(e));
      setData({ items: [], total: 0 });
      if (isStaffRoute && submittedQuery) setSearchStatus({ query: submittedQuery, phase: "error" });
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, [employeeFilters, limitNum, offsetNum, qText, isStaffRoute]);

  React.useEffect(() => {
    void loadItems();
  }, [loadItems]);

  React.useEffect(() => {
    if (!deepLinkEmployeeId) return;
    setDrawerEmployeeId(deepLinkEmployeeId);
    setDrawerOpen(true);
  }, [deepLinkEmployeeId]);

  function applySearch() {
    const submittedQuery = search.trim();
    if (isStaffRoute) {
      setSearchStatus(submittedQuery ? { query: submittedQuery, phase: "loading" } : null);
      if (submittedQuery) {
        setData({ items: [], total: 0 });
        setLoading(true);
      }
    }
    if (submittedQuery === qText.trim() && offsetNum === 0) {
      void loadItems();
    } else {
      ++loadSeqRef.current;
      updateUrl({ q: submittedQuery }, { resetOffset: true });
    }
  }

  function handleOpenEmployee(id: string) {
    setDrawerEmployeeId(id);
    setDrawerOpen(true);
  }

  function handleCloseDrawer() {
    setDrawerOpen(false);
    if (deepLinkEmployeeId) {
      const nextParams = new URLSearchParams(sp.toString());
      nextParams.delete("employeeId");
      const qs = nextParams.toString();
      router.replace(qs ? `${routeBase}?${qs}` : routeBase);
    }
  }

  function handleOpenCreateDrawer() {
    setCreateError(null);
    setCreateInitialValues(buildDefaultCreateValues(orgUnitId));
    setCreateDrawerOpen(true);
  }

  function handleCloseCreateDrawer() {
    if (createSaving) return;
    setCreateDrawerOpen(false);
    setCreateError(null);
  }

  async function handleDeleteEmployee(item: EmployeeDTO | EmployeeListItem) {
    const row = item as any;
    const employeeId = Number(row?.employee_id ?? row?.employeeId ?? row?.id);
    const fio = String(row?.fio ?? row?.full_name ?? row?.fullName ?? row?.name ?? "сотрудника").trim();
    if (!Number.isInteger(employeeId) || employeeId <= 0) return;
    // The kit dialog loads the authoritative preview, including blockers.
    setTestCleanupDialog({ employeeId, fullName: fio, mode: "delete" });
  }

  function handleTestEmployeeDeleted(result: TestEmployeeCleanupResult) {
    setTestCleanupDialog(null);
    setCleanupResult(result);
    setDrawerOpen(false);
    void loadItems();
  }

  function handleOpenStatusCorrection(item: EmployeeListItem) {
    setStatusCorrectionError(null);
    setStatusCorrectionEmployee(item);
    setCorrectionAssignments([]);
    setSelectedCorrectionAssignmentId(item.current_assignment_id ?? null);
    setCorrectionAssignmentsError(null);
    setCorrectionAssignmentsLoading(true);
    const sequence = ++correctionAssignmentLoadRef.current;
    const employeeId = String(item.id ?? "");
    void getEmployee(employeeId, true).then((details) => {
      if (sequence !== correctionAssignmentLoadRef.current) return;
      const assignments = details.assignments ?? [];
      const unitId = Number(item.org_unit?.unit_id ?? 0);
      const matchingUnit = assignments.filter((assignment) => assignment.org_unit_id === unitId);
      const preferred = assignments.find((assignment) => assignment.assignment_id === item.current_assignment_id)
        ?? (matchingUnit.length === 1 ? matchingUnit[0] : null)
        ?? (assignments.length === 1 ? assignments[0] : null);
      setCorrectionAssignments(assignments);
      setSelectedCorrectionAssignmentId(preferred?.assignment_id ?? null);
    }).catch((cause) => {
      if (sequence === correctionAssignmentLoadRef.current) {
        setCorrectionAssignmentsError(mapApiErrorToMessage(cause));
      }
    }).finally(() => {
      if (sequence === correctionAssignmentLoadRef.current) setCorrectionAssignmentsLoading(false);
    });
  }

  async function handleStatusCorrection(values: EmployeeStatusCorrectionFormValues) {
    const employeeId = String(statusCorrectionEmployee?.id ?? "").trim();
    if (!employeeId) return;
    setStatusCorrectionSaving(true);
    setStatusCorrectionError(null);
    try {
      const result = await correctEmployeeStatus(employeeId, values);
      setData((prev) => ({
        ...prev,
        items: prev.items.map((row) => String(row.id ?? "") === employeeId ? result.item : row),
      }));
      setStatusCorrectionEmployee(null);
      void loadItems();
    } catch (e) {
      setStatusCorrectionError(mapApiErrorToMessage(e));
    } finally {
      setStatusCorrectionSaving(false);
    }
  }

  function handleNameCorrectionSaved(fullName: string) {
    const employeeId = String(statusCorrectionEmployee?.id ?? "").trim();
    if (!employeeId) return;
    setStatusCorrectionEmployee((current) => current ? { ...current, fio: fullName } : null);
    setData((current) => ({
      ...current,
      items: current.items.map((item) => String(item.id ?? "") === employeeId
        ? { ...item, fio: fullName } : item),
    }));
    void loadItems();
  }

  async function handlePositionCorrection(values: { expected_assignment_id: number; expected_position_id: number; position_id: number; reason: string }) {
    const employeeId = String(statusCorrectionEmployee?.id ?? "").trim();
    if (!employeeId) return;
    setStatusCorrectionSaving(true);
    setStatusCorrectionError(null);
    try {
      const result = await correctEmployeePosition(employeeId, values);
      setData((prev) => ({
        ...prev,
        items: prev.items.map((row) => String(row.id ?? "") === employeeId ? result.item : row),
      }));
      setStatusCorrectionEmployee(null);
      void loadItems();
    } catch (error) {
      setStatusCorrectionError(mapApiErrorToMessage(error));
    } finally {
      setStatusCorrectionSaving(false);
    }
  }

  async function handleCreateEmployee(values: EmployeeCreateFormValues) {
    setCreateSaving(true);
    setCreateError(null);

    try {
      await createEmployee({
        full_name: values.full_name.trim(),
        org_unit_id: Number(values.org_unit_id),
        position_id: Number(values.position_id),
        date_from: values.date_from || null,
        employment_rate: values.employment_rate ? Number(values.employment_rate) : 1,
      });

      setCreateDrawerOpen(false);
      await loadItems();
    } catch (e) {
      setCreateError(mapApiErrorToMessage(e));
    } finally {
      setCreateSaving(false);
    }
  }

  const depList = Array.isArray(departments) ? departments : [];
  const posList = Array.isArray(positions) ? positions : [];

  const departmentOptions = React.useMemo(() => {
    if (orgGroupId != null) {
      const seen = new Set<number>();
      return orgUnitOptions.filter((unit) => {
        if (seen.has(unit.id)) return false;
        seen.add(unit.id);
        return true;
      });
    }
    const seen = new Set<number>();
    return depList
      .filter((d) => d.id != null)
      .map((d) => ({ id: Number(d.id), label: String(d.name ?? `#${d.id}`) }))
      .filter((d) => {
        if (seen.has(d.id)) return false;
        seen.add(d.id);
        return true;
      });
  }, [orgGroupId, orgUnitOptions, depList]);

  const departmentFilterValue = orgGroupId != null ? orgUnitId : departmentId;
  const activeStaffPositionOptions =
    staffPositionOptions?.key === positionOptionsKey ? staffPositionOptions : null;
  const positionFilterOptions = isStaffRoute ? activeStaffPositionOptions?.items ?? [] : posList;
  const selectedPositionFallback = positionId && !positionFilterOptions.some(p => String(p.id) === positionId)
    ? posList.find(p => String(p.id) === positionId)?.name ?? `#${positionId}`
    : null;
  const isPersonnelRoute = routeBase === "/directory/personnel";
  const showHrImportCardLink = isPersonnelRoute && !readOnly;

  const staffSearchForm = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        applySearch();
      }}
      className="flex flex-1 gap-2"
    >
      <input
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder={showStaffAdminDelete ? "Поиск по ФИО или ID сотрудника" : "Поиск по ФИО или табельному номеру"}
        className="h-9 min-w-0 flex-1 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 text-[13px] text-zinc-900 dark:text-zinc-50 outline-none transition placeholder:text-zinc-600 focus:border-zinc-400"
      />
      <button
        type="submit"
        className="h-9 shrink-0 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 text-[13px] text-zinc-800 dark:text-zinc-200 transition hover:bg-zinc-200 dark:hover:bg-zinc-700"
      >
        Найти
      </button>
    </form>
  );

  const pageContent = (
    <>
      <div className="border-b border-zinc-200 dark:border-zinc-800 px-4 py-2.5">
            <div className="flex flex-col gap-2 xl:flex-row xl:items-end">
              <OrgScopeFilter
                basePath={routeBase}
                className="min-w-[240px]"
                resetParamsOnChange={["offset", "department_id", "org_unit_id", ...(isStaffRoute ? ["position_id"] : [])]}
              />

              {!isStaffRoute ? staffSearchForm : null}

              <select
                value={departmentFilterValue}
                onChange={(e) => {
                  const value = e.target.value;
                  const positionReset = isStaffRoute ? { position_id: "" } : {};
                  if (isStaffRoute) setCatalogUnit(null);
                  if (orgGroupId != null) {
                    updateUrl({ org_unit_id: value, department_id: "", ...positionReset }, { resetOffset: true });
                  } else {
                    updateUrl({ department_id: value, org_unit_id: "", ...positionReset }, { resetOffset: true });
                  }
                }}
                className="h-9 min-w-[220px] rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 text-[13px] text-zinc-900 dark:text-zinc-50 outline-none transition focus:border-zinc-400"
              >
                <option value="">Все отделы</option>
                {departmentOptions.map((d) => (
                  <option
                    key={d.id}
                    value={String(d.id)}
                    className="bg-white dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50"
                  >
                    {d.label}
                  </option>
                ))}
              </select>

              <select
                value={positionId}
                aria-label="Должность"
                onChange={(e) => {
                  const value = e.target.value;
                  if (value === "other") {
                    setCatalogUnit(staffPositionUnit);
                    return;
                  }
                  if (value === "unit") setCatalogUnit(null);
                  updateUrl({ position_id: value === "unit" ? "" : value }, { resetOffset: true });
                }}
                className="h-9 min-w-[220px] rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 text-[13px] text-zinc-900 dark:text-zinc-50 outline-none transition focus:border-zinc-400"
              >
                <option value="">Все должности</option>
                {selectedPositionFallback && isStaffRoute ? (
                  <option value={positionId}>{selectedPositionFallback}</option>
                ) : null}
                {isStaffRoute && !activeStaffPositionOptions ? <option disabled>Загрузка должностей…</option> : null}
                {activeStaffPositionOptions?.error && isStaffRoute ? (
                  <option disabled>Не удалось загрузить должности</option>
                ) : null}
                {positionFilterOptions.map((p) => (
                  <option key={p.id} value={String(p.id)} className="bg-white dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
                    {p.name ?? `#${p.id}`}
                  </option>
                ))}
                {isStaffRoute && staffPositionUnit > 0 ? (
                  <option value={showPositionCatalog ? "unit" : "other"}>
                    {showPositionCatalog ? "Должности отделения" : "Другое"}
                  </option>
                ) : null}
              </select>

              <select
                value={status}
                onChange={(e) => handleStatusChange(e.target.value)}
                className="h-9 min-w-[160px] rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 text-[13px] text-zinc-900 dark:text-zinc-50 outline-none transition focus:border-zinc-400"
              >
                <option value="all" className="bg-white dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
                  Все
                </option>
                <option value="active" className="bg-white dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
                  Работает
                </option>
                <option value="inactive" className="bg-white dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
                  Не работает
                </option>
              </select>

              {isStaffRoute ? staffSearchForm : null}

              {isStaffRoute ? <label className="flex h-9 items-center gap-2 text-[13px] text-zinc-900 dark:text-zinc-50">
                <input type="checkbox" checked={hasLogin}
                  onChange={(event) => updateUrl({ has_login: event.target.checked ? "true" : "" }, { resetOffset: true })}
                  data-testid="staff-has-login-filter" />
                Логин
              </label> : null}

              <button
                type="button"
                onClick={handleRefresh}
                className="h-9 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 text-[13px] text-zinc-800 dark:text-zinc-200 transition hover:bg-zinc-200 dark:hover:bg-zinc-700"
              >
                Обновить
              </button>

              {!isStaffRoute && canManualCreate ? (
                <button
                  type="button"
                  onClick={handleOpenCreateDrawer}
                  className="h-9 rounded-lg bg-blue-600 px-4 text-[13px] font-medium text-white transition hover:bg-blue-500"
                >
                  Создать
                </button>
              ) : null}
            </div>
          </div>

          {isStaffRoute && searchStatus ? (
            <p role="status" aria-live="polite" data-testid="staff-search-status" className={`px-4 pt-3 text-sm ${searchStatus.phase === "error" ? "text-red-700 dark:text-red-300" : "text-zinc-700 dark:text-zinc-300"}`}>
              {searchStatus.phase === "loading"
                ? `Ищем сотрудников по запросу „${searchStatus.query}“…`
                : searchStatus.phase === "found"
                  ? `По запросу „${searchStatus.query}“ найдено сотрудников: ${searchStatus.count}`
                  : searchStatus.phase === "empty"
                    ? `По запросу „${searchStatus.query}“ сотрудники не найдены`
                    : "Не удалось выполнить поиск. Повторите попытку"}
            </p>
          ) : null}

          <div className="px-4 py-3">
            {!!error && !(isStaffRoute && searchStatus?.phase === "error") && (
              <div className="mb-3 rounded-xl border border-red-200 dark:border-red-900/55 bg-red-50 dark:bg-red-950/35 px-4 py-3 text-sm text-red-800 dark:text-red-200">
                {error}
              </div>
            )}

            <div className="mb-2 flex flex-wrap items-center gap-3 text-xs text-zinc-600 dark:text-zinc-400">
              <span>Всего: {data.total} · Показано: {data.items.length}</span>
              {showStaffExport ? (
                <>
                  <button
                    type="button"
                    onClick={() => void handleExport()}
                    disabled={loading || exporting || !!error}
                    className={EXCEL_BUTTON_CLASS}
                  >
                    {exporting ? "Выгрузка…" : "Выгрузить в Excel"}
                  </button>
                  <button type="button" onClick={() => void handleReconciliationExport()}
                    disabled={reconciliationExporting} className={EXCEL_BUTTON_CLASS}>
                    {reconciliationExporting ? "Выгрузка…" : "Общий список для сверки (Excel)"}
                  </button>
                  <Link href="/directory/personnel/applicants"
                    className="inline-flex items-center rounded-lg border border-sky-300 bg-sky-50 px-3 py-1 text-[13px] text-sky-900 hover:bg-sky-100 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-200"
                    data-testid="staff-open-applicants-workplace">Претенденты</Link>
                </>
              ) : null}
            </div>
            {exportMessage ? <p role="status" className="mb-3 text-sm">{exportMessage}</p> : null}
            {cleanupMessage ? <p role="status" className="mb-3 text-sm text-emerald-700">{cleanupMessage}</p> : null}

            {isStaffRoute ? <div className="mb-3 flex flex-wrap items-center gap-2">
              {canManualCreate ? <button
                type="button"
                onClick={handleOpenCreateDrawer}
                className="rounded-lg border border-lime-400 bg-lime-200 px-4 py-2 text-sm font-semibold text-lime-950 transition hover:bg-lime-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-lime-500 dark:border-lime-500 dark:bg-lime-700 dark:text-white dark:hover:bg-lime-600"
              >Добавить сотрудника</button> : null}
              <button
                type="button"
                onClick={() => setControlListDialogOpen(true)}
                className="rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium text-zinc-900 transition hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-50 dark:hover:bg-zinc-900"
              >Из контрольного списка</button>
            </div> : null}

            <EmployeesTable
              items={data.items}
              total={data.total}
              limit={limitNum}
              offset={offsetNum}
              loading={loading}
              onOpenEmployee={handleOpenEmployee}
              onChangePage={setPageOffset}
              showCard2Button={showHrImportCardLink}
              directPersonalCardNav={isStaffRoute}
              returnToHref={sp.toString() ? `${routeBase}?${sp.toString()}` : routeBase}
              managementView={managementView}
              showAdminDelete={showStaffAdminDelete}
              onCorrectEmployeeStatus={canCorrectStaffStatus ? handleOpenStatusCorrection : undefined}
              sortable={false}
            />
          </div>
    </>
  );

  return (
    <>
      {isPersonnelRoute || props.embedded ? (
        pageContent
      ) : (
        <div className="bg-zinc-50 dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-3">
            <div className="overflow-hidden rounded-2xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-950">
              <div className="border-b border-zinc-200 dark:border-zinc-800 px-4 py-3">
                <h1 className="text-xl font-semibold text-zinc-900 dark:text-zinc-50">{pageTitle}</h1>
              </div>
              {pageContent}
            </div>
          </div>
        </div>
      )}

      {isStaffRoute ? null : (
        <EmployeeDrawer
          employeeId={drawerEmployeeId}
          open={drawerOpen}
          onClose={handleCloseDrawer}
          refreshToken={employeeRefreshToken}
        />
      )}
      {isStaffRoute && drawerOpen ? <StaffEmployeeViewDrawer
        key={drawerEmployeeId}
        employeeId={drawerEmployeeId}
        returnToHref={sp.toString() ? `${routeBase}?${sp.toString()}` : routeBase}
        canCorrect={canCorrectStaffStatus}
        canCreateFirstAssignment={me?.has_hr_enrollment_manager === true || me?.is_privileged === true}
        canCheckTestCleanup={showStaffAdminDelete}
        onFirstAssignmentChanged={() => void loadItems()}
        onOpenTestCleanup={handleDeleteEmployee}
        onClose={handleCloseDrawer}
        onCorrect={(item) => {
          handleCloseDrawer();
          handleOpenStatusCorrection(item);
        }}
      /> : null}

      {testCleanupDialog ? <TestEmployeeCleanupDialog
        key={`${testCleanupDialog.mode}-${testCleanupDialog.employeeId}`}
        employeeId={testCleanupDialog.employeeId}
        fullName={testCleanupDialog.fullName}
        mode={testCleanupDialog.mode}
        allowMark={false}
        onClose={() => setTestCleanupDialog(null)}
        onMarked={() => {
          void loadItems();
        }}
        onDeleted={handleTestEmployeeDeleted}
      /> : null}
      {cleanupResult ? <TestEmployeeCleanupResultDialog result={cleanupResult} onClose={() => setCleanupResult(null)} /> : null}

      {canManualCreate ? (
        <EmployeeCreateDrawer
          open={createDrawerOpen}
          initialValues={createInitialValues}
          orgUnitOptions={orgUnitOptions}
          positionOptions={posList.map((p) => ({
            id: Number(p.id),
            label: String(p.name ?? `#${p.id}`),
          })).filter((p) => Number.isFinite(p.id) && p.id > 0)}
          saving={createSaving}
          error={createError}
          onClose={handleCloseCreateDrawer}
          onSubmit={handleCreateEmployee}
        />
      ) : null}

      {isStaffRoute ? (
        <ControlListEntryDialog
          open={controlListDialogOpen}
          onClose={() => setControlListDialogOpen(false)}
          onEnrolled={() => void loadItems()}
        />
      ) : null}
      <EmployeeStatusCorrectionDrawer
        open={statusCorrectionEmployee != null}
        employeeId={statusCorrectionEmployee?.id ?? null}
        canEditPersonnelNumber={me?.is_privileged === true || me?.has_hr_enrollment_manager === true || me?.has_personnel_admin === true}
        canConfirmIin={me?.is_privileged === true || me?.has_hr_enrollment_manager === true}
        onPersonnelNumberSaved={() => void loadItems()}
        fullName={String(statusCorrectionEmployee?.fio ?? "").trim()}
        nameCorrectionPersonId={me?.has_personnel_card_edit === true ? statusCorrectionEmployee?.person_id : null}
        onNameSaved={me?.has_personnel_card_edit === true ? handleNameCorrectionSaved : undefined}
        currentStatus={String(statusCorrectionEmployee?.status ?? "active").toLowerCase() === "inactive" ? "not_working" : "working"}
        currentAssignmentId={correctionAssignmentId}
        currentRate={correctionRate}
        currentOrderNumber={selectedCorrectionAssignment ? selectedCorrectionAssignment.appointment_order_number ?? null : statusCorrectionEmployee?.appointment_order_number ?? null}
        currentOrderDate={selectedCorrectionAssignment ? selectedCorrectionAssignment.appointment_order_date ?? null : statusCorrectionEmployee?.appointment_order_date ?? null}
        currentPositionId={selectedCorrectionAssignment?.position_id ?? (correctionAssignmentId == null ? null : statusCorrectionEmployee?.position?.id ?? null)}
        currentPositionName={selectedCorrectionAssignment?.position?.name ?? (correctionAssignmentId == null ? null : statusCorrectionEmployee?.position?.name ?? null)}
        assignmentOptions={correctionAssignments}
        assignmentsLoading={correctionAssignmentsLoading}
        assignmentsError={correctionAssignmentsError}
        onSelectAssignment={setSelectedCorrectionAssignmentId}
        saving={statusCorrectionSaving}
        error={statusCorrectionError}
        onClose={() => {
          if (!statusCorrectionSaving) {
            correctionAssignmentLoadRef.current += 1;
            setStatusCorrectionEmployee(null);
            setCorrectionAssignments([]);
            setSelectedCorrectionAssignmentId(null);
            setStatusCorrectionError(null);
          }
        }}
        onSubmit={handleStatusCorrection}
        onSavePosition={handlePositionCorrection}
      />
    </>
  );
}
