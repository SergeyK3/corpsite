export const WORKING_UNIT_KEY = "corpsite:working-unit-id";

export function selectedWorkingUnit(): number | null {
  if (typeof window === "undefined") return null;
  const raw = window.sessionStorage.getItem(WORKING_UNIT_KEY);
  if (!raw || !/^[1-9]\d*$/.test(raw)) return null;
  return Number(raw);
}

export function setWorkingUnit(unitId: number | null): void {
  if (typeof window === "undefined") return;
  if (unitId === null) window.sessionStorage.removeItem(WORKING_UNIT_KEY);
  else window.sessionStorage.setItem(WORKING_UNIT_KEY, String(unitId));
}
