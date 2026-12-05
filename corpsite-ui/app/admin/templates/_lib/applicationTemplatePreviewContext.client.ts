import { apiFetchJson } from "@/lib/api";
import { getEmployee, getEmployees } from "@/app/directory/employees/_lib/api.client";
import type { EmployeeDetails } from "@/app/directory/employees/_lib/types";
import { getOrgUnitsTree, type TreeNode } from "@/app/directory/org-units/_lib/api.client";
import { calculateKazakhPersonForm } from "@/app/directory/personnel/_lib/kazakhDocumentForms";
import { russianEmployeeDativeForOrder, russianEmployeeGenitiveForOrder, russianReferenceCase } from "@/app/directory/personnel/_lib/personnelOrderRussianWording";
import { loadTenant, type TenantInfo } from "@/lib/tenant";

const SAMPLE_EMPLOYEE_NAME = "Макибаева Акмарал Сабитовна";
const EXAMPLE_ORGANIZATION_RU = "Многопрофильный медицинский центр г. Астана";
const EXAMPLE_ORGANIZATION_KK = "Астана қаласының көпбейінді медициналық орталығы";

type PositionRow = { position_id: number; name: string; name_kk?: string | null; job_code?: string | null };
type DirectorCandidate = { employee: EmployeeDetails; assignmentId: number; positionId: number; unitId: number };

export type ApplicationPreviewContext = {
  values: Record<"ru" | "kk", Record<string, string>>;
  organizationSourceRu: string;
  organizationSourceKk: string;
  directorSource: string;
  employeeSource: string;
  issues: string[];
};

function firstText(...values: unknown[]): string {
  return values.find((value): value is string => typeof value === "string" && Boolean(value.trim()))?.trim() || "";
}

function titleCase(value: string): string {
  return value ? value[0].toLocaleUpperCase("ru-RU") + value.slice(1) : "";
}

function descendants(root: TreeNode): Set<number> {
  const ids = new Set<number>();
  const visit = (node: TreeNode) => {
    const id = Number(node.unit_id ?? node.id);
    if (Number.isInteger(id) && id > 0) ids.add(id);
    node.children?.forEach(visit);
  };
  visit(root);
  return ids;
}

export function chooseOrganizationRoot(roots: TreeNode[], tenant: TenantInfo): TreeNode | null {
  const active = roots.filter(root => root.is_active !== false);
  if (tenant.orgId) {
    const matches = active.filter(root => String(root.unit_id ?? root.id) === tenant.orgId || root.code === tenant.orgId);
    return matches.length === 1 ? matches[0] : null;
  }
  if (active.length === 1) return active[0];
  const tenantName = tenant.orgName.toLocaleLowerCase("ru-RU");
  const matches = tenantName ? active.filter(root => tenantName.includes(root.name.trim().toLocaleLowerCase("ru-RU"))) : [];
  return matches.length === 1 ? matches[0] : null;
}

async function directorCandidates(root: TreeNode): Promise<DirectorCandidate[]> {
  const positions = await apiFetchJson<{ items: PositionRow[]; total: number }>("/directory/positions", { query: { q: "Директор", limit: 1000 } });
  if (positions.total > positions.items.length) throw new Error("Уточните должность директора: список должностей не загружен полностью.");
  const directorPositions = positions.items.filter(position => position.name.trim().toLocaleLowerCase("ru-RU") === "директор" || position.job_code === "DIRECTOR");
  const unitIds = descendants(root);
  const results: DirectorCandidate[] = [];
  for (const position of directorPositions) {
    const roster = await getEmployees({ status: "active", position_id: position.position_id, limit: 200 });
    if (roster.total > roster.items.length) throw new Error("Уточните директора: список действующих сотрудников не загружен полностью.");
    for (const item of roster.items) {
      if (!item.id) continue;
      const employee = await getEmployee(String(item.id), true);
      for (const assignment of employee.assignments ?? []) {
        if (assignment.is_primary && assignment.position_id === position.position_id && unitIds.has(assignment.org_unit_id)) {
          results.push({ employee, assignmentId: assignment.assignment_id, positionId: assignment.position_id, unitId: assignment.org_unit_id });
        }
      }
    }
  }
  return results;
}

async function sampleEmployee(): Promise<EmployeeDetails | null> {
  const roster = await getEmployees({ status: "active", q: SAMPLE_EMPLOYEE_NAME, limit: 20 });
  const exact = roster.items.filter(item => item.fio?.trim() === SAMPLE_EMPLOYEE_NAME);
  return exact.length === 1 && exact[0].id ? getEmployee(String(exact[0].id), true) : null;
}

export async function loadApplicationPreviewContext(): Promise<ApplicationPreviewContext> {
  const [tenant, tree] = await Promise.all([loadTenant(), getOrgUnitsTree({ include_inactive: false })]);
  const root = chooseOrganizationRoot(tree.items, tenant);
  const issues: string[] = [];
  const rootKkName = (root as (TreeNode & { name_kk?: string | null }) | null)?.name_kk;
  const tenantKkName = (tenant as TenantInfo & { orgNameKk?: string | null }).orgNameKk;
  if (!root) issues.push("Уточните код или ID корня организации в orgId файла tenant.json: действующий корень нельзя выбрать однозначно.");
  const organizationRu = firstText(root?.name_ru, root?.name, tenant.orgName, EXAMPLE_ORGANIZATION_RU);
  const organizationKk = firstText(rootKkName, tenantKkName, EXAMPLE_ORGANIZATION_KK);
  const organizationSourceRu = firstText(root?.name_ru, root?.name) ? "корень справочника подразделений" : tenant.orgName ? "tenant.json → orgName" : "пример";
  const organizationSourceKk = rootKkName ? "корень справочника подразделений" : tenantKkName ? "tenant.json → orgNameKk" : "пример, официальное название KK не задано";

  let director: DirectorCandidate | null = null;
  if (root) {
    try {
      const candidates = await directorCandidates(root);
      if (candidates.length === 1) director = candidates[0];
      else issues.push(candidates.length ? "Уточните ID действующего назначения директора для этой организации: найдено несколько." : "Уточните действующее основное назначение директора для этой организации: подходящая запись не найдена.");
    } catch (cause) {
      issues.push(cause instanceof Error ? cause.message : "Не удалось проверить назначение директора.");
    }
  }

  let employee: EmployeeDetails | null = null;
  try { employee = await sampleEmployee(); }
  catch { issues.push("Не удалось загрузить пример сотрудника из «Персонала»."); }
  if (!employee) issues.push("Уточните сотрудника для предпросмотра: запись Макибаевой не найдена однозначно.");

  const directorNameRu = director ? russianEmployeeDativeForOrder(director.employee) : "";
  const directorPositionRu = director ? titleCase(russianReferenceCase(director.employee.position?.name, "dative")) : "";
  if (director && (!directorNameRu || !directorPositionRu)) issues.push("Уточните должность и ФИО директора в дательном падеже RU.");
  const directorNameKkCalculated = director ? calculateKazakhPersonForm(director.employee, "dative") : null;
  const directorNameKk = directorNameKkCalculated && !directorNameKkCalculated.needsReview ? directorNameKkCalculated.value : "";
  if (director && !directorNameKk) issues.push("Уточните ФИО директора в дательном падеже KK.");
  const possessiveKk = firstText(director?.employee.position?.document_possessive_kk);
  const directorPositionKk = possessiveKk.endsWith("ы") ? titleCase(possessiveKk + "на") : possessiveKk.endsWith("і") ? titleCase(possessiveKk + "не") : "";
  if (director && !directorPositionKk) issues.push("Уточните должность директора в адресной форме KK.");

  const currentAssignments = employee?.assignments?.filter(assignment => assignment.is_primary) ?? [];
  const assignment = currentAssignments.length === 1 ? currentAssignments[0] : null;
  const employeePositionRu = firstText(assignment?.position?.name, employee?.status === "active" && !employee?.date_to ? employee.position?.name : null);
  const employeePositionKk = firstText(assignment?.position?.name_kk, employee?.status === "active" && !employee?.date_to ? employee.position?.name_kk : null);
  const employeeUnitRu = firstText(assignment?.org_unit?.name, employee?.status === "active" && !employee?.date_to ? employee.org_unit?.name : null);
  const employeeUnitKk = firstText(assignment?.org_unit?.name_kk, employee?.status === "active" && !employee?.date_to ? employee.org_unit?.name_kk : null);
  const employeeSource = assignment ? `действующее основное назначение №${assignment.assignment_id}` : employeePositionRu && employeeUnitRu ? "активная карточка сотрудника; отдельного действующего назначения нет" : "пример";
  const employeeNameRu = employee ? russianEmployeeGenitiveForOrder(employee) : "";
  if (employee && !employeeNameRu) issues.push("Уточните ФИО сотрудника в родительном падеже RU.");

  return {
    values: {
      ru: {
        recipient_position: directorPositionRu || "Уточните должность директора",
        organization_name: organizationRu,
        recipient_full_name: directorNameRu || "Уточните ФИО директора",
        employee_full_name: employeeNameRu || "Уточните ФИО сотрудника в родительном падеже",
        employee_position: employeePositionRu || "Уточните должность сотрудника",
        employee_department: employeeUnitRu || "Уточните подразделение сотрудника",
        leave_start_date: "01.07.2027",
        leave_end_date: "14.07.2027",
        transfer_date: "01.07.2027",
        target_org_unit: employeeUnitRu || "Уточните новое подразделение",
        target_position: employeePositionRu || "Уточните новую должность",
        transfer_rate: "1,0",
        concurrent_start_date: "01.07.2027",
        concurrent_org_unit: employeeUnitRu || "Уточните подразделение совмещения",
        concurrent_position: employeePositionRu || "Уточните должность совмещения",
        additional_rate: "0,5",
        total_rate: "1,5",
      },
      kk: {
        recipient_position: directorPositionKk || "Директор лауазымын нақтылаңыз",
        organization_name: organizationKk,
        recipient_full_name: directorNameKk || "Директордың аты-жөнін нақтылаңыз",
        employee_full_name: employee?.fio || "Қызметкердің аты-жөнін нақтылаңыз",
        employee_position: employeePositionKk || "Қызметкердің лауазымын нақтылаңыз",
        employee_department: employeeUnitKk || "Қызметкердің бөлімшесін нақтылаңыз",
        leave_start_date: "01.07.2027",
        leave_end_date: "14.07.2027",
        transfer_date: "01.07.2027",
        target_org_unit: employeeUnitKk || "Жаңа бөлімшені нақтылаңыз",
        target_position: employeePositionKk || "Жаңа лауазымды нақтылаңыз",
        transfer_rate: "1.0",
        concurrent_start_date: "01.07.2027",
        concurrent_org_unit: employeeUnitKk || "Қосымша бөлімшені нақтылаңыз",
        concurrent_position: employeePositionKk || "Қосымша лауазымды нақтылаңыз",
        additional_rate: "0,5",
        total_rate: "1,5",
      },
    },
    organizationSourceRu,
    organizationSourceKk,
    directorSource: director ? `«Персонал», действующее назначение №${director.assignmentId}, подразделение №${director.unitId}` : "не определён",
    employeeSource,
    issues,
  };
}
