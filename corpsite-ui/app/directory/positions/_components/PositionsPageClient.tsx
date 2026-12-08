// FILE: corpsite-ui/app/directory/positions/_components/PositionsPageClient.tsx
"use client";

import * as React from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import OrgScopeFilter from "@/components/OrgScopeFilter";
import ExportExcelButton from "@/components/ExportExcelButton";
import { allExportPages, normalizeExportPage, type ExcelTable } from "@/lib/tableExport";
import OrgUnitScopeFilter from "@/components/OrgUnitScopeFilter";
import { isSystemAdminRole } from "@/lib/adminNav";
import { useCurrentUser } from "@/lib/currentUser";
import type { PositionListScope } from "@/lib/taskOrgFilters";
import { apiFetchJson } from "../../../../lib/api";
import { formatThrownError } from "@/lib/i18n";
import { readOrgScopeFromSearchParams } from "@/lib/orgScope";
import PositionDrawer from "./PositionDrawer";
import type { PositionFormValues } from "./PositionForm";
import {normalizePositionName,verifyPositionSaved,positionSaveError,type SavedPosition,type PositionSaveResult} from "./positionSaveState";

type PositionCategory = "all" | "leaders" | "medical" | "admin" | "technical" | "other";
type PositionDeleteStatus = "deletable" | "blocked";

type AllowedPositionDependencyLink = {
  org_unit_allowed_position_id: number;
  org_unit_id: number;
  org_unit_name: string;
  is_active: boolean;
};

type PositionDependency = {
  key: string;
  label: string;
  count: number;
  allowed_position_links?: AllowedPositionDependencyLink[];
};

type PositionDeleteAssessment = {
  position_id: number;
  can_delete: boolean;
  total_dependencies: number;
  dependencies: PositionDependency[];
};

type PositionItem = {
  type_code?: number|null;
  type_name?: string|null;
  revision?: number;
  position_id?: number;
  id?: number;
  name: string;
  name_kk?: string|null;
  job_code?: string|null;
  family_name_ru?: string|null;
  family_name_kk?: string|null;
  record_kind?: "standalone"|"variant"|"search_synonym"|null;
  aliases?: string[]|null;
  document_nominative_ru?: string|null;
  translation_status?: "confirmed"|"needs_review";
  document_possessive_kk?: string|null;
  document_form_status?: "confirmed"|"needs_review";
  category?: string | null;
  category_name?: string | null;
  delete_assessment?: PositionDeleteAssessment;
};

type PositionsResponse =
  | PositionItem[]
  | {
      items?: PositionItem[];
      data?: PositionItem[];
      total?: number;
      filter_org_unit_id?: number | null;
      filter_org_unit_name?: string | null;
    };

const API_BASE = "/directory/positions";
const PAGE_SIZE = 50;
const CATALOG_PAGE_SIZE = 1000;
const POSITION_SCOPE_PARAM = "position_scope";

type SearchParamsReader = Pick<URLSearchParams, "get">;

const POSITION_SCOPE_OPTIONS: Array<{ value: PositionListScope; label: string }> = [
  { value: "allowed", label: "Разрешённые" },
  { value: "used", label: "Используемые" },
];

const CATEGORY_OPTIONS: Array<{ value: PositionCategory; label: string }> = [
  { value: "all", label: "Все" },
  { value: "leaders", label: "Руководители" },
  { value: "medical", label: "Медицинские" },
  { value: "admin", label: "Административные" },
  { value: "technical", label: "Технические" },
  { value: "other", label: "Прочие" },
];

function positionIdOf(item: PositionItem): number {
  return Number(item.position_id ?? item.id ?? 0);
}

function normalizeCategoryValue(item: PositionItem): string {
  return String(item.category ?? "").trim().toLowerCase();
}

function getCategoryLabel(item: PositionItem): string {
  const explicit = String(item.category_name ?? "").trim();
  if (explicit) return explicit;

  const raw = normalizeCategoryValue(item);
  const found = CATEGORY_OPTIONS.find((x) => x.value !== "all" && x.value === raw);
  return found?.label ?? "—";
}

function extractErrorMessage(error: unknown): string {
  return formatThrownError(error, { fallback: "Не удалось выполнить операцию." });
}

function allowedPositionManagementHref(link: AllowedPositionDependencyLink): string {
  const params = new URLSearchParams({
    org_unit_id: String(link.org_unit_id),
    org_unit_name: link.org_unit_name,
    position_scope: "allowed",
  });
  return `/directory/positions?${params.toString()}`;
}

function formatBlockedDeleteMessage(assessment: PositionDeleteAssessment): string {
  return `Используется в ${assessment.total_dependencies} связанных записях. Удаление недоступно.`;
}

function deleteAssessmentFromError(error: unknown): PositionDeleteAssessment | null {
  const details = (error as { details?: unknown } | null)?.details;
  if (!details || typeof details !== "object") return null;
  const detail = (details as { detail?: unknown }).detail;
  if (!detail || typeof detail !== "object") return null;
  const candidate = detail as Partial<PositionDeleteAssessment> & { error_code?: string };
  if (candidate.error_code !== "POSITION_HAS_DEPENDENCIES") return null;
  if (!Array.isArray(candidate.dependencies)) return null;
  return {
    position_id: Number(candidate.position_id ?? 0),
    can_delete: false,
    total_dependencies: Number(candidate.total_dependencies ?? 0),
    dependencies: candidate.dependencies as PositionDependency[],
  };
}

function parsePositiveInt(value: string | null): number | null {
  const n = Number(String(value ?? "").trim());
  if (!Number.isFinite(n) || n <= 0) return null;
  return Math.trunc(n);
}

function readPositionListScope(
  sp: SearchParamsReader,
  orgUnitId: number | null,
): PositionListScope | null {
  if (orgUnitId == null) return null;
  const raw = String(sp.get(POSITION_SCOPE_PARAM) ?? "").trim().toLowerCase();
  if (raw === "used" || raw === "allowed") return raw;
  return "allowed";
}

export function buildPositionsListQuery(args: {
  search?: string;
  category?: PositionCategory;
  orgGroupId?: number | null;
  orgUnitId?: number | null;
  positionScope?: PositionListScope | null;
  deleteStatus?: PositionDeleteStatus | null;
  page?: number;
  pageSize?: number;
}): Record<string, string | number | undefined> {
  const pageSize = args.pageSize ?? PAGE_SIZE;
  const page = args.page ?? 0;
  const query: Record<string, string | number | undefined> = {
    limit: pageSize,
    offset: page * pageSize,
  };

  const search = String(args.search ?? "").trim();
  if (search) query.q = search;

  if (args.category && args.category !== "all") {
    query.category = args.category;
  }

  if (args.orgGroupId != null && args.orgUnitId == null) {
    query.org_group_id = args.orgGroupId;
  }

  if (args.orgUnitId != null) {
    query.org_unit_id = args.orgUnitId;
    query.scope = args.positionScope ?? "allowed";
  }

  if (args.deleteStatus) {
    query.delete_status = args.deleteStatus;
  }

  return query;
}

function positionScopeLabel(scope: PositionListScope | null): string | null {
  if (scope == null) return null;
  return POSITION_SCOPE_OPTIONS.find((opt) => opt.value === scope)?.label ?? null;
}

function readSelectedOrgUnitId(sp: SearchParamsReader): number | null {
  return (
    parsePositiveInt(sp.get("org_unit_id")) ??
    parsePositiveInt(sp.get("unit_id")) ??
    parsePositiveInt(sp.get("orgUnitId")) ??
    parsePositiveInt(sp.get("selected_org_unit_id")) ??
    parsePositiveInt(sp.get("ou")) ??
    parsePositiveInt(sp.get("unit"))
  );
}

function normalizeItems(payload: PositionsResponse): {
  items: PositionItem[];
  total: number;
  filterOrgUnitId: number | null;
  filterOrgUnitName: string | null;
} {
  if (Array.isArray(payload)) {
    return {
      items: payload,
      total: payload.length,
      filterOrgUnitId: null,
      filterOrgUnitName: null,
    };
  }

  const items = Array.isArray(payload.items)
    ? payload.items
    : Array.isArray(payload.data)
      ? payload.data
      : [];

  const total = Number(payload.total ?? items.length ?? 0);
  const rawFilterOrgUnitId = payload.filter_org_unit_id;
  const filterOrgUnitId = rawFilterOrgUnitId == null ? null : Number(rawFilterOrgUnitId);
  const rawFilterOrgUnitName = payload.filter_org_unit_name;
  const filterOrgUnitName =
    rawFilterOrgUnitName == null ? null : String(rawFilterOrgUnitName).trim();

  return {
    items,
    total: Number.isFinite(total) ? total : items.length,
    filterOrgUnitId: Number.isFinite(filterOrgUnitId ?? NaN) ? filterOrgUnitId : null,
    filterOrgUnitName: filterOrgUnitName || null,
  };
}

export default function PositionsPageClient() {
  const me = useCurrentUser();
  const canDeletePositions = isSystemAdminRole(me);
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const searchParamsKey = sp.toString();
  const parsedSearchParams = React.useMemo(
    () => new URLSearchParams(searchParamsKey),
    [searchParamsKey],
  );

  const orgScope = React.useMemo(
    () => readOrgScopeFromSearchParams(parsedSearchParams),
    [parsedSearchParams],
  );
  const orgGroupId = orgScope.org_group_id;
  const orgUnitId = React.useMemo(
    () => readSelectedOrgUnitId(parsedSearchParams),
    [parsedSearchParams],
  );
  const hasOrgUnitFilter = orgUnitId != null;
  const urlPositionScope = React.useMemo(
    () => readPositionListScope(parsedSearchParams, orgUnitId),
    [parsedSearchParams, orgUnitId],
  );

  const [localPositionScope, setLocalPositionScope] = React.useState<PositionListScope | null>(null);
  const pendingScopeTransitionRef = React.useRef<PositionListScope | null>(null);
  const prevOrgUnitIdRef = React.useRef<number | null | undefined>(orgUnitId);

  const positionScope = React.useMemo(() => {
    if (!hasOrgUnitFilter) return null;
    if (localPositionScope != null) return localPositionScope;
    return urlPositionScope;
  }, [hasOrgUnitFilter, localPositionScope, urlPositionScope]);

  const positionScopeCaption = positionScopeLabel(positionScope);
  const orgUnitNameFromUrl = React.useMemo(() => {
    const v = String(parsedSearchParams.get("org_unit_name") ?? "").trim();
    return v || null;
  }, [parsedSearchParams]);

  const loadSeqRef = React.useRef(0);

  const [items, setItems] = React.useState<PositionItem[]>([]);
  const [total, setTotal] = React.useState(0);
  const [filterOrgUnitId, setFilterOrgUnitId] = React.useState<number | null>(null);
  const [filterOrgUnitName, setFilterOrgUnitName] = React.useState<string | null>(null);

  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [allowedPositionMutationId, setAllowedPositionMutationId] = React.useState<number | null>(null);
  const [allowedPositionCatalogOpen, setAllowedPositionCatalogOpen] = React.useState(false);
  const [allowedPositionCatalogLoading, setAllowedPositionCatalogLoading] = React.useState(false);
  const [allowedPositionCatalog, setAllowedPositionCatalog] = React.useState<PositionItem[]>([]);
  const [allowedPositionCatalogError, setAllowedPositionCatalogError] = React.useState<string | null>(null);
  const [allowedPositionAddingId, setAllowedPositionAddingId] = React.useState<number | null>(null);
  const [allowedPositionIds, setAllowedPositionIds] = React.useState<Set<number>>(new Set());
  const [pageSuccess, setPageSuccess] = React.useState<string | null>(null);

  const [searchInput, setSearchInput] = React.useState("");
  const [search, setSearch] = React.useState("");

  const [category, setCategory] = React.useState<PositionCategory>("all");
  const [deleteStatus, setDeleteStatus] = React.useState<PositionDeleteStatus | null>(null);
  const [page, setPage] = React.useState(0);

  const [pageError, setPageError] = React.useState<string | null>(null);
  const saveInFlight=React.useRef(false);
  const saveTargetId=React.useRef<number|null>(null);
  const pendingCreatedAllowedLink=React.useRef<{positionId:number;orgUnitId:number}|null>(null);
  const editorRequest=React.useRef(0);
  const [drawerError, setDrawerError] = React.useState<string | null>(null);

  const [drawerOpen, setDrawerOpen] = React.useState(false);
  const [drawerMode, setDrawerMode] = React.useState<"create" | "edit">("create");
  const [selectedItem, setSelectedItem] = React.useState<PositionItem | null>(null);

  React.useEffect(() => {
    const timer = window.setTimeout(() => {
      const next = searchInput.trim();
      setPage(0);
      setSearch(next);
    }, 250);

    return () => window.clearTimeout(timer);
  }, [searchInput]);

  React.useEffect(() => {
    setPage(0);
  }, [orgGroupId, orgUnitId, positionScope, deleteStatus]);

  React.useEffect(() => {
    if (prevOrgUnitIdRef.current !== orgUnitId) {
      prevOrgUnitIdRef.current = orgUnitId;
      pendingScopeTransitionRef.current = null;
      setLocalPositionScope(orgUnitId == null ? null : urlPositionScope);
      return;
    }

    if (orgUnitId == null) {
      pendingScopeTransitionRef.current = null;
      setLocalPositionScope(null);
      return;
    }

    const pendingScope = pendingScopeTransitionRef.current;
    if (pendingScope != null) {
      if (urlPositionScope === pendingScope) {
        pendingScopeTransitionRef.current = null;
      }
      return;
    }

    setLocalPositionScope(urlPositionScope);
  }, [orgUnitId, urlPositionScope, searchParamsKey]);

  React.useEffect(() => {
    if (orgUnitId == null) return;
    if (pendingScopeTransitionRef.current != null) return;
    const raw = String(parsedSearchParams.get(POSITION_SCOPE_PARAM) ?? "").trim().toLowerCase();
    if (raw === "used" || raw === "allowed") return;

    const params = new URLSearchParams(searchParamsKey);
    params.set(POSITION_SCOPE_PARAM, "allowed");
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname);
    pendingScopeTransitionRef.current = "allowed";
    setLocalPositionScope("allowed");
  }, [orgUnitId, pathname, parsedSearchParams, router, searchParamsKey]);

  const loadItems = React.useCallback(async () => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setPageError(null);

    try {
      const payload = await apiFetchJson<PositionsResponse>(API_BASE, {
        query: buildPositionsListQuery({
          search,
          category,
          orgGroupId,
          orgUnitId,
          positionScope,
          deleteStatus: canDeletePositions ? deleteStatus : null,
          page,
        }),
      });

      const normalized = normalizeItems(payload);
      let activeAllowedPositionIds = new Set<number>();
      if (orgUnitId != null && positionScope === "used") {
        try {
          const allowedPayload = await apiFetchJson<PositionsResponse>(API_BASE, {
            query: {
              org_unit_id: orgUnitId,
              scope: "allowed",
              limit: CATALOG_PAGE_SIZE,
              offset: 0,
            },
          });
          activeAllowedPositionIds = new Set(
            normalizeItems(allowedPayload).items.map(positionIdOf),
          );
        } catch {
          // The used list remains usable if the supplementary status lookup fails.
          activeAllowedPositionIds = new Set();
        }
      } else if (orgUnitId != null && positionScope === "allowed") {
        activeAllowedPositionIds = new Set(normalized.items.map(positionIdOf));
      }

      if (seq !== loadSeqRef.current) return;

      setItems(normalized.items);
      setTotal(normalized.total);
      setFilterOrgUnitId(normalized.filterOrgUnitId);
      setFilterOrgUnitName(normalized.filterOrgUnitName);
      setAllowedPositionIds(activeAllowedPositionIds);
    } catch (error) {
      if (seq !== loadSeqRef.current) return;
      setPageError(extractErrorMessage(error));
      setItems([]);
      setTotal(0);
      setFilterOrgUnitId(null);
      setFilterOrgUnitName(null);
      setAllowedPositionIds(new Set());
    } finally {
      if (seq === loadSeqRef.current) setLoading(false);
    }
  }, [search, category, orgGroupId, orgUnitId, positionScope, deleteStatus, canDeletePositions, page]);

  async function loadExcel(): Promise<ExcelTable> {
    // Capture the visible filters once, including text still awaiting debounce.
    const filters = buildPositionsListQuery({
      search: searchInput, category, orgGroupId, orgUnitId, positionScope,
      deleteStatus: canDeletePositions ? deleteStatus : null,
    });
    const rows = await allExportPages<PositionItem>(async (pagination) =>
      normalizeExportPage(await apiFetchJson<PositionsResponse>(API_BASE, {
        query: { ...filters, ...pagination },
      })), PAGE_SIZE);
    return {
      headers: ["ID", "Название RU", "Название KK", "Категория", "Тип", "Общий код", "Тип записи",
        "Общий вид RU", "Общий вид KK", "Варианты названия / поисковые синонимы",
        "Документная форма RU", "Документная форма KK", "Статус перевода", "Статус документной формы"],
      rows: rows.map((item) => [
        positionIdOf(item), item.name ?? null, item.name_kk ?? null, item.category ?? null, item.type_name ?? null,
        item.job_code ?? null, item.record_kind ?? null,
        item.family_name_ru ?? null, item.family_name_kk ?? null,
        item.aliases?.join("\n") ?? null,
        item.document_nominative_ru ?? null, item.document_possessive_kk ?? null,
        item.translation_status ?? null, item.document_form_status ?? null,
      ]),
    };
  }

  const setPositionScope = React.useCallback(
    (nextScope: PositionListScope) => {
      pendingScopeTransitionRef.current = nextScope;
      setLocalPositionScope(nextScope);
      setPage(0);

      const params = new URLSearchParams(searchParamsKey);
      params.set(POSITION_SCOPE_PARAM, nextScope);
      params.delete("offset");
      const query = params.toString();
      router.replace(query ? `${pathname}?${query}` : pathname);
    },
    [pathname, router, searchParamsKey],
  );

  React.useEffect(() => {
    void loadItems();
  }, [loadItems]);

  React.useEffect(() => {
    if (page > 0 && total > 0 && page * PAGE_SIZE >= total) {
      setPage(Math.max(0, Math.ceil(total / PAGE_SIZE) - 1));
    }
  }, [page, total]);

  function openCreate() {
    if(saveInFlight.current)return;
    ++editorRequest.current;saveTargetId.current=null;pendingCreatedAllowedLink.current=null;
    setDrawerError(null);
    setSelectedItem(null);
    setDrawerMode("create");
    setDrawerOpen(true);
  }

  async function openEdit(item: PositionItem) {
    if(saveInFlight.current)return;
    pendingCreatedAllowedLink.current=null;
    const request=++editorRequest.current;
    setDrawerError(null);setPageError(null);
    try {
      const id=positionIdOf(item);
      const detail=await apiFetchJson<SavedPosition>(`${API_BASE}/${id}`);
      if(request!==editorRequest.current)return;
      if(Number(detail.position_id??detail.id)!==id)throw new Error("API вернул другую запись должности.");
      saveTargetId.current=id;setSelectedItem(detail);setDrawerMode("edit");setDrawerOpen(true);
    }catch(error){if(request===editorRequest.current)setPageError(extractErrorMessage(error));}
  }

  function closeDrawer() {
    if (saveInFlight.current) return;
    ++editorRequest.current;saveTargetId.current=null;pendingCreatedAllowedLink.current=null;
    setDrawerOpen(false);
    setDrawerError(null);
    setSelectedItem(null);
  }

  async function openAllowedPositionCatalog() {
    if (orgUnitId == null || positionScope !== "allowed" || !canDeletePositions) return;

    setAllowedPositionCatalogOpen(true);
    setAllowedPositionCatalogLoading(true);
    setAllowedPositionCatalogError(null);
    setPageError(null);
    setPageSuccess(null);
    try {
      const payload = await apiFetchJson<PositionsResponse>(API_BASE, {
        query: { limit: CATALOG_PAGE_SIZE, offset: 0, selectable_only: true },
      });
      setAllowedPositionCatalog(normalizeItems(payload).items);
    } catch (error) {
      setAllowedPositionCatalog([]);
      setAllowedPositionCatalogError(extractErrorMessage(error));
    } finally {
      setAllowedPositionCatalogLoading(false);
    }
  }

  function closeAllowedPositionCatalog() {
    if (allowedPositionAddingId != null) return;
    setAllowedPositionCatalogOpen(false);
    setAllowedPositionCatalogError(null);
  }

  async function handleAddAllowedPosition(item: PositionItem) {
    if (orgUnitId == null || positionScope !== "allowed" || !canDeletePositions) return;
    const positionId = positionIdOf(item);
    if (items.some((allowed) => positionIdOf(allowed) === positionId)) return;

    setAllowedPositionAddingId(positionId);
    setAllowedPositionCatalogError(null);
    setPageError(null);
    setPageSuccess(null);
    try {
      await apiFetchJson(
        `/directory/org-units/${orgUnitId}/allowed-positions/${positionId}`,
        { method: "PUT" },
      );
      setAllowedPositionCatalogOpen(false);
      setPageSuccess(`Должность «${item.name}» добавлена в список выбранного отделения.`);
      await loadItems();
    } catch (error) {
      setAllowedPositionCatalogError(extractErrorMessage(error));
    } finally {
      setAllowedPositionAddingId(null);
    }
  }

  async function handleSubmit(values: PositionFormValues):Promise<PositionSaveResult|void> {
    if(saveInFlight.current)return;
    saveInFlight.current=true;setSaving(true);setDrawerError(null);setPageSuccess(null);
    try {
      const payload={...values,name:values.name.trim(),category:values.category};
      const knownId=saveTargetId.current??(drawerMode==="edit"?positionIdOf(selectedItem as PositionItem):null);
      const mutation=await apiFetchJson<SavedPosition>(knownId==null?API_BASE:`${API_BASE}/${knownId}`,{
        method:knownId==null?"POST":"PUT",body:payload,
      });
      const id=Number(mutation.position_id??mutation.id??knownId);
      if(!Number.isSafeInteger(id)||id<=0)throw new Error("API не вернул ID сохранённой должности. Проверьте справочник перед повтором.");
      if(knownId!=null&&id!==knownId)throw new Error("API вернул другую запись должности. Повторная запись отменена.");
      if(knownId==null&&(typeof mutation.name!=="string"||normalizePositionName(mutation.name)!==normalizePositionName(payload.name)))throw new Error("API не подтвердил ID создаваемой должности. Проверьте справочник перед повтором.");
      // Remember a committed create before its verification GET. A read failure
      // must turn the next attempt into PUT for this ID, never another POST.
      saveTargetId.current=id;setSelectedItem({...payload,position_id:id,revision:mutation.revision??values.expected_revision});setDrawerMode("edit");
      if(knownId==null && canDeletePositions && orgUnitId!=null && positionScope==="allowed"){
        pendingCreatedAllowedLink.current={positionId:id,orgUnitId};
      }
      const readBack=await apiFetchJson<SavedPosition>(`${API_BASE}/${id}`);
      const savedValues=verifyPositionSaved(payload,readBack,id);
      const pendingLink=pendingCreatedAllowedLink.current;
      if(pendingLink?.positionId===id){
        try{
          await apiFetchJson(`/directory/org-units/${pendingLink.orgUnitId}/allowed-positions/${id}`,{method:"PUT"});
          pendingCreatedAllowedLink.current=null;
        }catch(error){
          throw new Error(`Должность создана в общем справочнике, но не добавлена в список отделения: ${extractErrorMessage(error)}. Повторите сохранение.`);
        }
      }
      setSelectedItem(readBack);setPageSuccess(`Должность «${readBack.name}» сохранена${pendingLink ? " и добавлена в список отделения" : ""}.`);
      if(page!==0)setPage(0);else void loadItems();
      return {savedValues};
    }catch(error){setDrawerError(positionSaveError(error));}
    finally{saveInFlight.current=false;setSaving(false);}
  }

  async function handleDeactivateAllowedPosition(item: PositionItem) {
    if (orgUnitId == null || positionScope !== "allowed" || !canDeletePositions) return;

    const unitName = filterOrgUnitName || orgUnitNameFromUrl || `ID ${orgUnitId}`;
    const confirmed = window.confirm(
      `Исключить должность «${item.name}» из списка должностей отделения «${unitName}»? ` +
        "Должность останется в глобальном справочнике. " +
        "Разрешённые списки других подразделений не изменятся.",
    );
    if (!confirmed) return;

    const positionId = positionIdOf(item);
    setAllowedPositionMutationId(positionId);
    setPageError(null);
    setPageSuccess(null);
    try {
      await apiFetchJson(
        `/directory/org-units/${orgUnitId}/allowed-positions/${positionId}`,
        { method: "DELETE" },
      );
      await loadItems();
    } catch (error) {
      setPageError(extractErrorMessage(error));
    } finally {
      setAllowedPositionMutationId(null);
    }
  }

  async function handleDelete(item: PositionItem) {
    const positionId = positionIdOf(item);
    setPageError(null);

    try {
      const assessment = await apiFetchJson<PositionDeleteAssessment>(
        `${API_BASE}/${positionId}/dependencies`,
      );
      if (!assessment.can_delete) {
        setItems((current) =>
          current.map((row) =>
            positionIdOf(row) === positionId
              ? { ...row, delete_assessment: assessment }
              : row,
          ),
        );
        setPageError(formatBlockedDeleteMessage(assessment));
        return;
      }

      const ok = window.confirm(`Удалить должность «${item.name}»?`);
      if (!ok) return;

      await apiFetchJson(`${API_BASE}/${positionId}`, { method: "DELETE" });
      await loadItems();
    } catch (error) {
      const assessment = deleteAssessmentFromError(error);
      if (assessment) {
        setItems((current) =>
          current.map((row) =>
            positionIdOf(row) === positionId
              ? { ...row, delete_assessment: assessment }
              : row,
          ),
        );
        setPageError(formatBlockedDeleteMessage(assessment));
      } else {
        setPageError(extractErrorMessage(error));
      }
    }
  }

  async function handleUsedPositionAllowedChange(item: PositionItem, nextAllowed: boolean) {
    if (orgUnitId == null || positionScope !== "used" || !canDeletePositions) return;
    const positionId = positionIdOf(item);
    const wasAllowed = allowedPositionIds.has(positionId);
    if (wasAllowed === nextAllowed) return;

    setAllowedPositionMutationId(positionId);
    setPageError(null);
    setPageSuccess(null);
    try {
      await apiFetchJson(
        `/directory/org-units/${orgUnitId}/allowed-positions/${positionId}`,
        { method: nextAllowed ? "PUT" : "DELETE" },
      );
      setPageSuccess(
        nextAllowed
          ? `Должность «${item.name}» разрешена для приёма.`
          : `Разрешение на приём для должности «${item.name}» снято.`,
      );
      await loadItems();
    } catch (error) {
      setPageError(extractErrorMessage(error));
    } finally {
      setAllowedPositionMutationId(null);
    }
  }

  const pageFrom = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const pageTo = Math.min(total, page * PAGE_SIZE + items.length);
  const hasPrev = page > 0;
  const hasNext = (page + 1) * PAGE_SIZE < total;
  const showUsedAllowedColumn = canDeletePositions && orgUnitId != null && positionScope === "used";

  const filterCaption =
    filterOrgUnitName ||
    orgUnitNameFromUrl ||
    (filterOrgUnitId != null
      ? `unit #${filterOrgUnitId}`
      : orgUnitId != null
        ? `unit #${orgUnitId}`
        : null);

  return (
    <div className="min-w-0 max-w-full bg-zinc-50 dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
      <div className="mx-auto w-full max-w-[1440px] px-4 py-3">
        <div className="overflow-hidden rounded-2xl border border-zinc-200 dark:border-zinc-800 bg-white dark:bg-zinc-950">
          <div className="border-b border-zinc-200 dark:border-zinc-800 px-4 py-3">
            <h1 className="text-xl font-semibold leading-none text-zinc-900 dark:text-zinc-50">
              Должности{filterCaption ? ` (${filterCaption})` : ""}
            </h1>
          </div>

          <div className="border-b border-zinc-200 dark:border-zinc-800 px-4 py-2">
            <div className="flex flex-col gap-2 xl:flex-row xl:flex-wrap xl:items-end">
              <OrgScopeFilter
                basePath="/directory/positions"
                className="min-w-[240px]"
                resetParamsOnChange={["offset", "org_unit_id", "org_unit_name", POSITION_SCOPE_PARAM]}
              />

              <OrgUnitScopeFilter
                basePath="/directory/positions"
                className="min-w-[240px]"
                resetParamsOnChange={["offset", POSITION_SCOPE_PARAM]}
              />

              {hasOrgUnitFilter ? (
                <div
                  className="flex items-center gap-1 rounded-lg border border-zinc-200 bg-zinc-100 p-0.5 dark:border-zinc-800 dark:bg-zinc-900"
                  data-testid="positions-scope-toggle"
                >
                  {POSITION_SCOPE_OPTIONS.map((option) => {
                    const active = positionScope === option.value;
                    return (
                      <button
                        key={option.value}
                        type="button"
                        data-testid={`positions-scope-${option.value}`}
                        aria-pressed={active}
                        onClick={() => setPositionScope(option.value)}
                        className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                          active
                            ? "bg-white text-zinc-900 shadow-sm dark:bg-zinc-950 dark:text-zinc-50"
                            : "text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
                        }`}
                      >
                        {option.label}
                      </button>
                    );
                  })}
                </div>
              ) : orgGroupId != null ? (
                <div
                  className="flex h-8.5 items-center rounded-lg border border-dashed border-zinc-300 px-2.5 text-xs text-zinc-600 dark:border-zinc-700 dark:text-zinc-400"
                  data-testid="positions-scope-hint"
                >
                  Выберите подразделение
                </div>
              ) : null}

              <div className="min-w-[220px] flex-1">
                <input
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Поиск по названию должности"
                  className="h-8.5 w-full rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 py-1 text-sm text-zinc-900 dark:text-zinc-50 outline-none transition placeholder:text-zinc-600 focus:border-zinc-400"
                />
              </div>

              <select
                value={category}
                onChange={(e) => {
                  setCategory(e.target.value as PositionCategory);
                  setPage(0);
                }}
                className="h-8.5 min-w-[220px] rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 py-1 text-sm text-zinc-900 dark:text-zinc-50 outline-none transition focus:border-zinc-400"
              >
                {CATEGORY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value} className="bg-white dark:bg-zinc-950 text-zinc-900 dark:text-zinc-50">
                    {opt.label}
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={() => void loadItems()}
                className="h-8.5 rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-3 py-1 text-sm text-zinc-800 dark:text-zinc-200 transition hover:bg-zinc-200 dark:hover:bg-zinc-700"
              >
                Обновить
              </button>

              <div className="shrink-0 whitespace-nowrap">
                <ExportExcelButton load={loadExcel} filename="Должности.xlsx" disabled={loading || !!pageError} />
              </div>

              {canDeletePositions && orgUnitId != null && positionScope === "allowed" ? (
                <details className="relative" data-testid="position-add-menu">
                  <summary className="h-8.5 cursor-pointer list-none rounded-lg bg-blue-600 px-3.5 py-1 text-sm font-medium text-white transition hover:bg-blue-500">
                    Добавить должность ▾
                  </summary>
                  <div className="absolute right-0 z-20 mt-1 w-64 rounded-lg border border-zinc-200 bg-white p-1 shadow-lg dark:border-zinc-800 dark:bg-zinc-950">
                    <button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); void openAllowedPositionCatalog(); }} data-testid="choose-existing-position" className="block w-full rounded-md px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-900">
                      Из общего справочника
                    </button>
                    <button type="button" onClick={(event) => { event.currentTarget.closest("details")?.removeAttribute("open"); openCreate(); }} data-testid="create-new-position" className="block w-full rounded-md px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-900">
                      Создать новую должность
                    </button>
                  </div>
                </details>
              ) : (
                <button type="button" onClick={openCreate} className="h-8.5 rounded-lg bg-blue-600 px-3.5 py-1 text-sm font-medium text-white transition hover:bg-blue-500">
                  Создать
                </button>
              )}
            </div>

            {canDeletePositions ? (
              <div className="mt-2 flex items-center gap-2" data-testid="positions-delete-status-filter">
                <span className="text-xs font-medium text-zinc-600 dark:text-zinc-400">Удаление:</span>
                {([
                  { value: null, label: "Все" },
                  { value: "deletable", label: "Можно удалить" },
                  { value: "blocked", label: "Удаление недоступно" },
                ] as const).map((option) => (
                  <button
                    key={option.value ?? "all"}
                    type="button"
                    aria-pressed={deleteStatus === option.value}
                    data-testid={`positions-delete-status-${option.value ?? "all"}`}
                    onClick={() => setDeleteStatus(option.value)}
                    className={`rounded-md border px-2.5 py-1 text-xs transition ${
                      deleteStatus === option.value
                        ? "border-zinc-400 bg-zinc-200 text-zinc-900 dark:border-zinc-600 dark:bg-zinc-800 dark:text-zinc-50"
                        : "border-zinc-200 text-zinc-600 hover:bg-zinc-100 dark:border-zinc-800 dark:text-zinc-400 dark:hover:bg-zinc-900"
                    }`}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            ) : null}
          </div>

          <div className="px-4 py-2">
            {!!pageError && (
              <div className="mb-2 rounded-xl border border-red-200 dark:border-red-900/55 bg-red-50 dark:bg-red-950/35 px-4 py-2 text-sm text-red-800 dark:text-red-200">
                {pageError}
              </div>
            )}
            {!!pageSuccess && (
              <div className="mb-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800 dark:border-emerald-900/55 dark:bg-emerald-950/35 dark:text-emerald-200" role="status">
                {pageSuccess}
              </div>
            )}

            <div className="mb-1.5 flex flex-col gap-1 text-[11px] text-zinc-600 dark:text-zinc-400 md:flex-row md:items-center md:justify-between">
              <div>
                {positionScopeCaption ? (
                  <span className="font-medium text-zinc-700 dark:text-zinc-300">
                    Режим: {positionScopeCaption}
                  </span>
                ) : null}
                {positionScopeCaption ? <span className="mx-2">·</span> : null}
                Всего: {total}
                {total > 0 ? <span className="ml-2">· показано: {pageFrom}–{pageTo}</span> : null}
              </div>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPage((prev) => Math.max(0, prev - 1))}
                  disabled={!hasPrev || loading}
                  className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-2 py-0.5 text-[10px] text-zinc-800 dark:text-zinc-200 transition hover:bg-zinc-200 dark:hover:bg-zinc-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Назад
                </button>

                <div className="min-w-[52px] text-center text-[10px] text-zinc-600 dark:text-zinc-400">
                  Стр. {page + 1}
                </div>

                <button
                  type="button"
                  onClick={() => setPage((prev) => prev + 1)}
                  disabled={!hasNext || loading}
                  className="rounded-lg border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-2 py-0.5 text-[10px] text-zinc-800 dark:text-zinc-200 transition hover:bg-zinc-200 dark:hover:bg-zinc-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Вперёд
                </button>
              </div>
            </div>

            <div className="overflow-hidden rounded-xl border border-zinc-200 dark:border-zinc-800">
              <div className="max-w-full overflow-x-auto" role="region" aria-label="Таблица должностей" tabIndex={0} data-testid="positions-table-scroll">
                <table className="w-full min-w-[760px] table-fixed border-collapse">
                  <thead>
                    <tr className="bg-zinc-100 dark:bg-zinc-900 text-left">
                      <th scope="col" className="w-[56px] px-3 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-600 dark:text-zinc-400">
                        ID
                      </th>
                      <th scope="col" className="px-3 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-600 dark:text-zinc-400">
                        Название RU
                      </th>
                      <th scope="col" className="px-3 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-600 dark:text-zinc-400">
                        Название KK
                      </th>
                      <th scope="col" className="w-[120px] px-3 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-600 dark:text-zinc-400">
                        Категория
                      </th>
                      <th scope="col" className="w-[170px] px-3 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-600 dark:text-zinc-400">
                        Тип
                      </th>
                      <th scope="col" className="w-[170px] px-3 py-1 text-[10px] font-medium uppercase tracking-[0.08em] text-zinc-600 dark:text-zinc-400">
                        Действия
                      </th>
                    </tr>
                  </thead>

                  <tbody>
                    {loading ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-2 text-[13px] text-zinc-600 dark:text-zinc-400">
                          Загрузка...
                        </td>
                      </tr>
                    ) : items.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-2 text-[13px] text-zinc-600 dark:text-zinc-400">
                          Записи не найдены.
                        </td>
                      </tr>
                    ) : (
                      items.map((item) => (
                        <tr key={positionIdOf(item)} className="border-t border-zinc-200 dark:border-zinc-800 align-middle">
                          <td className="px-3 py-1 text-[13px] leading-4 text-zinc-900 dark:text-zinc-50">
                            {positionIdOf(item)}
                          </td>
                          <td className="px-3 py-1 text-[13px] leading-4 text-zinc-900 dark:text-zinc-50">
                            <span className="block truncate" title={item.name}>{item.name}</span>
                            {item.record_kind === "search_synonym" ? (
                              <span className="text-[10px] text-amber-700" data-testid={`historical-position-${positionIdOf(item)}`}>
                                Историческая · не для новых назначений
                              </span>
                            ) : null}
                          </td>
                          <td className="px-3 py-1 text-[13px] leading-4 text-zinc-900 dark:text-zinc-50">
                            <span className="block truncate" title={item.name_kk || 'Казахское название требует уточнения'}>{item.name_kk || '—'}</span>
                          </td>
                          <td className="px-3 py-1 text-[13px] leading-4 text-zinc-600 dark:text-zinc-400">
                            <span className="block truncate" title={getCategoryLabel(item)}>{getCategoryLabel(item)}</span>
                          </td>
                          <td className="px-3 py-1 text-[13px] leading-4 text-zinc-600 dark:text-zinc-400">
                            <span className="block truncate" title={item.type_name??""}>{item.type_name??"—"}</span>
                          </td>
                          <td className="px-3 py-1">
                            <div className="flex flex-wrap items-center gap-1">
                            {canDeletePositions && (item.delete_assessment?.can_delete === false ||
                              (orgUnitId != null && positionScope === "allowed")) ? (
                              <div
                                className="mt-0.5 text-[11px] leading-4 text-zinc-600 dark:text-zinc-400"
                                data-testid={item.delete_assessment?.can_delete === false
                                  ? `position-delete-dependencies-${positionIdOf(item)}` : undefined}
                              >
                                  <details className="mt-1" data-testid={`position-delete-details-${positionIdOf(item)}`}>
                                    <summary className="cursor-pointer text-zinc-700 underline underline-offset-2 hover:no-underline dark:text-zinc-300">
                                      Подробнее
                                    </summary>
                                    <div className="mt-1 space-y-1">
                                      {item.delete_assessment?.can_delete === false ? <>
                                      <div>Используется в {item.delete_assessment.total_dependencies} связанных записях. Удаление недоступно.</div>
                                      {item.delete_assessment.dependencies.map((dependency) => (
                                        <div key={dependency.key}>{dependency.label}: {dependency.count}</div>
                                      ))}
                                      {item.delete_assessment.dependencies.flatMap(
                                        (dependency) => dependency.allowed_position_links ?? [],
                                      ).map((link) => (
                                        <div
                                          key={link.org_unit_allowed_position_id}
                                          className="flex flex-wrap items-center gap-x-1 gap-y-0.5 rounded-md border border-zinc-200 px-2 py-1 dark:border-zinc-800"
                                          data-testid={`allowed-position-dependency-${link.org_unit_allowed_position_id}`}
                                        >
                                          <span>
                                            {link.org_unit_name} · связь {link.is_active ? "активна" : "неактивна"}
                                          </span>
                                          {orgUnitId === link.org_unit_id && positionScope === "allowed" ? null : (
                                            <>
                                              <span>·</span>
                                              <a
                                                href={allowedPositionManagementHref(link)}
                                                className="font-medium underline underline-offset-2 hover:no-underline"
                                              >
                                                Перейти к управлению
                                              </a>
                                            </>
                                          )}
                                        </div>
                                      ))}
                                      </> : null}
                                      {orgUnitId != null && positionScope === "allowed" ? (
                                        <button
                                          type="button"
                                          onClick={() => void handleDeactivateAllowedPosition(item)}
                                          disabled={allowedPositionMutationId === positionIdOf(item)}
                                          data-testid={`exclude-allowed-position-${positionIdOf(item)}`}
                                          className="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-[11px] leading-4 text-amber-800 transition hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60 dark:border-amber-800 dark:bg-amber-950/35 dark:text-amber-200 dark:hover:bg-amber-950/60"
                                        >
                                          {allowedPositionMutationId === positionIdOf(item)
                                            ? "Исключаем..."
                                            : "Исключить из списка должностей отделения"}
                                        </button>
                                      ) : null}
                                    </div>
                                  </details>
                              </div>
                            ) : null}
                          {showUsedAllowedColumn ? (
                            <label className="inline-flex items-center gap-1 text-[10px] leading-4">
                              <input
                                type="checkbox"
                                checked={allowedPositionIds.has(positionIdOf(item))}
                                disabled={allowedPositionMutationId === positionIdOf(item)}
                                onChange={(event) => void handleUsedPositionAllowedChange(item, event.target.checked)}
                                aria-label={`Разрешена для приёма: ${item.name}`}
                                data-testid={`used-position-allowed-${positionIdOf(item)}`}
                              />
                              Приём
                            </label>
                          ) : null}
                              <button
                                type="button"
                                onClick={() => openEdit(item)}
                                className="rounded-md border border-zinc-200 dark:border-zinc-800 bg-zinc-100 dark:bg-zinc-900 px-2 py-0.5 text-[10px] leading-4 text-zinc-900 dark:text-zinc-50 transition hover:bg-zinc-200 dark:hover:bg-zinc-700"
                              >
                                Изменить
                              </button>

                              {canDeletePositions && item.delete_assessment?.can_delete !== false ? (
                                <button
                                  type="button"
                                  onClick={() => void handleDelete(item)}
                                  className="rounded-md border border-red-300 dark:border-red-800 bg-transparent px-2 py-0.5 text-[10px] leading-4 text-red-700 dark:text-red-300 transition hover:bg-red-50 dark:bg-red-950/35"
                                >
                                  Удалить
                                </button>
                              ) : null}
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      </div>

      <PositionDrawer
        open={drawerOpen}
        mode={drawerMode}
        position={selectedItem}
        orgUnitLabel={filterCaption}
        saving={saving}
        error={drawerError}
        onClose={closeDrawer}
        onSubmit={handleSubmit}
      />

      {allowedPositionCatalogOpen ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4" role="dialog" aria-modal="true" aria-label="Добавить должность в список отделения">
          <div className="max-h-[80vh] w-full max-w-lg overflow-hidden rounded-xl bg-white shadow-xl dark:bg-zinc-950">
            <div className="flex items-center justify-between border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
              <div>
                <h2 className="text-base font-semibold">Добавить должность в список отделения</h2>
                <p className="text-sm text-zinc-600 dark:text-zinc-400">Выберите существующую должность из общего каталога.</p>
              </div>
              <button type="button" onClick={closeAllowedPositionCatalog} disabled={allowedPositionAddingId != null} className="rounded-md border px-2 py-1 text-sm disabled:opacity-50">
                Закрыть
              </button>
            </div>
            <div className="max-h-[62vh] overflow-y-auto p-4">
              {allowedPositionCatalogLoading ? <p className="text-sm text-zinc-600">Загрузка каталога…</p> : null}
              {allowedPositionCatalogError ? <p className="mb-3 text-sm text-red-700 dark:text-red-300">{allowedPositionCatalogError}</p> : null}
              {!allowedPositionCatalogLoading && !allowedPositionCatalogError ? (
                <div className="space-y-2">
                  {allowedPositionCatalog.filter((candidate) => !items.some((allowed) => positionIdOf(allowed) === positionIdOf(candidate))).map((candidate) => {
                    const candidateId = positionIdOf(candidate);
                    const adding = allowedPositionAddingId === candidateId;
                    return (
                      <div key={candidateId} className="flex items-center justify-between gap-3 rounded-lg border border-zinc-200 px-3 py-2 dark:border-zinc-800">
                        <span className="text-sm">{candidate.name}</span>
                        <button type="button" onClick={() => void handleAddAllowedPosition(candidate)} disabled={allowedPositionAddingId != null} data-testid={`allow-catalog-position-${candidateId}`} className="rounded-md bg-emerald-600 px-2 py-1 text-xs font-medium text-white disabled:opacity-50">
                          {adding ? "Добавляем…" : "Добавить"}
                        </button>
                      </div>
                    );
                  })}
                  {allowedPositionCatalog.length > 0 && allowedPositionCatalog.every((candidate) => items.some((allowed) => positionIdOf(allowed) === positionIdOf(candidate))) ? <p className="text-sm text-zinc-600">Все должности из каталога уже разрешены.</p> : null}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
