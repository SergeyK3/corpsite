// FILE: corpsite-ui/lib/adminNav.ts
import type { MeInfo } from "./types";
import {
  canSeeHrProcessesNav,
  canSeeEconomicsNav,
  canSeePersonnelJournalNav,
  canSeePersonnelDirectoryNav,
  isHrProcessesRoute,
  isEconomicsRoute,
  isPersonnelDirectoryRoute,
} from "./personnelNav";
import { hasPersonnelVisibility } from "./visibilityNav";
import {
  canSeeTestPersonnelAdmin,
  canSeeTestPersonnelApprovals,
  isTestPersonnelAdminRoute,
  isTestPersonnelApprovalsRoute,
} from "./testPersonnelDeletionNav";

/** Task/directory admin shell — unchanged: system admin role only. */
export function isSystemAdminRole(me: MeInfo | null | undefined): boolean {
  return Number(me?.role_id ?? 0) === 2;
}

/**
 * Backend-aligned privileged operator (role_id=2 OR env allowlist on server).
 * Does NOT include SYSADMIN_CABINET grant until C2.
 */
export function isPrivilegedOperator(me: MeInfo | null | undefined): boolean {
  if (isSystemAdminRole(me)) return true;
  return me?.is_privileged === true;
}

/** Full admin sidebar (directory, sync, regular-tasks) — role_id=2 only. */
export function canSeeAdminShell(me: MeInfo | null | undefined): boolean {
  return isSystemAdminRole(me) || me?.is_documentation_viewer === true || me?.is_sysadmin_assistant === true;
}

/** Run journal — aligned with GET /regular-task-runs (_require_admin_or_privileged). */
export function canSeeRegularTaskRunsJournal(me: MeInfo | null | undefined): boolean {
  return isPrivilegedOperator(me);
}

/** Sysadmin cabinet nav — role_id=2 or explicit sysadmin API access only. */
export function canSeeSysadminCabinetNav(me: MeInfo | null | undefined): boolean {
  if (me?.is_documentation_viewer || me?.is_sysadmin_assistant) return true;
  if (isSystemAdminRole(me)) return true;
  return me?.has_sysadmin_api === true;
}

/** ADR-043 C4.2 — personnel lifecycle section (ADMIN or HR_ENROLLMENT_MANAGER). */
export function canSeePersonnelLifecycleNav(me: MeInfo | null | undefined): boolean {
  if (canSeeSysadminCabinetNav(me)) return true;
  return me?.has_personnel_admin === true;
}

export function isPersonnelLifecycleRoute(pathname: string): boolean {
  return pathname === "/admin/system/personnel-lifecycle" || pathname.startsWith("/admin/system/personnel-lifecycle/");
}

/** ADR-044 R2.5g — personnel identity operations UI (personnel admin baseline). */
export function isPersonnelIdentityOperationsRoute(pathname: string): boolean {
  return (
    pathname === "/admin/system/personnel-identity/operations" ||
    pathname.startsWith("/admin/system/personnel-identity/")
  );
}

export function canSeePersonnelIdentityOperationsNav(me: MeInfo | null | undefined): boolean {
  return canSeePersonnelLifecycleNav(me);
}

export function isForbiddenAdminRoute(
  pathname: string,
  me: MeInfo | null | undefined,
): boolean {
  if (isEconomicsRoute(pathname)) return !canSeeEconomicsNav(me);
  if (isTestPersonnelAdminRoute(pathname)) {
    return !canSeeTestPersonnelAdmin(me);
  }
  if (isTestPersonnelApprovalsRoute(pathname)) {
    return !canSeeTestPersonnelApprovals(me);
  }
  if (isPersonnelLifecycleRoute(pathname)) {
    return !canSeePersonnelLifecycleNav(me);
  }
  if (isPersonnelIdentityOperationsRoute(pathname)) {
    return !canSeePersonnelIdentityOperationsNav(me);
  }
  if (pathname.startsWith("/admin/system")) {
    return !canSeeSysadminCabinetNav(me);
  }
  // Template API access is granted by the sysadmin cabinet capability, even
  // when the user's primary role is ADMIN for personnel-language settings.
  if (pathname === "/admin/templates" || pathname.startsWith("/admin/templates/")) {
    return !canSeeSysadminCabinetNav(me);
  }
  if (pathname.startsWith("/regular-task-runs")) {
    return !canSeeRegularTaskRunsJournal(me);
  }
  if (isHrProcessesRoute(pathname)) {
    if (pathname === "/directory/personnel/journal" || pathname.startsWith("/directory/personnel/journal/")) {
      return !canSeePersonnelJournalNav(me);
    }
    return !canSeeHrProcessesNav(me);
  }
  if (isPersonnelDirectoryRoute(pathname)) {
    return !canSeePersonnelDirectoryNav(me);
  }
  if (
    pathname.startsWith("/directory") ||
    pathname.startsWith("/regular-tasks") ||
    pathname.startsWith("/admin")
  ) {
    if (pathname.startsWith("/directory") && hasPersonnelVisibility(me)) {
      return false;
    }
    return !canSeeAdminShell(me);
  }
  return false;
}
