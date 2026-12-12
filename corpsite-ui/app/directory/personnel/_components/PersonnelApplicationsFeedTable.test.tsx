import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import PersonnelApplicationsTable from "@/components/PersonnelApplicationsTable";

let params = new URLSearchParams();
const replace = vi.fn();
const apiFetchJson = vi.fn();
const fetchDepartmentGroups = vi.fn();
const loadOrgUnitSelectOptions = vi.fn();
const loadScopedPositionOptions = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  usePathname: () => "/directory/personnel/journal",
  useSearchParams: () => params,
}));
vi.mock("@/lib/api", () => ({ apiFetchJson: (...args: unknown[]) => apiFetchJson(...args) }));
vi.mock("@/lib/orgScope", () => ({ fetchDepartmentGroups: () => fetchDepartmentGroups() }));
vi.mock("@/lib/orgUnitsSelect", () => ({ loadOrgUnitSelectOptions: () => loadOrgUnitSelectOptions() }));
vi.mock("@/lib/taskOrgFilters", () => ({ loadScopedPositionOptions: (...args: unknown[]) => loadScopedPositionOptions(...args) }));

beforeEach(() => {
  params = new URLSearchParams("month=2026-11&group_id=1&unit_id=30");
  fetchDepartmentGroups.mockResolvedValue([{ group_id: 1, group_name: "Клинические" }, { group_id: 2, group_name: "Другие" }]);
  loadOrgUnitSelectOptions.mockResolvedValue([
    { unit_id: 30, name: "Хирургия 1", group_id: 1 },
    { unit_id: 31, name: "Другое отделение", group_id: 2 },
  ]);
  loadScopedPositionOptions.mockResolvedValue([{ id: 18, label: "Заведующий отделением" }]);
  apiFetchJson.mockResolvedValue({ items: [], filters: { groups: [], units: [], positions: [], employees: [] } });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("restores group and unit from URL and keeps dictionary options in an empty month", async () => {
  render(<PersonnelApplicationsTable />);
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Должность" })).toHaveTextContent("Заведующий отделением"));
  expect(screen.getByRole("combobox", { name: "Группа отделений" })).toHaveValue("1");
  expect(screen.getByRole("combobox", { name: "Отделение" })).toHaveValue("30");
  expect(screen.getByRole("combobox", { name: "Группа отделений" })).toHaveTextContent("Клинические");
  expect(screen.getByRole("combobox", { name: "Отделение" })).toHaveTextContent("Хирургия 1");
  expect(apiFetchJson).toHaveBeenCalledWith("/directory/personnel-applications", {
    query: { month: "2026-11", group_id: 1, unit_id: 30, position_id: undefined, employee_id: undefined },
  });
  expect(replace).not.toHaveBeenCalled();
});

it("clears dependent filters when group or unit changes and preserves the month", async () => {
  params = new URLSearchParams("view=applications&month=2026-12&group_id=1&unit_id=30&position_id=18&employee_id=53");
  apiFetchJson.mockResolvedValue({ items: [], filters: { groups: [], units: [], positions: [], employees: [{ id: 53, name: "Сотрудник" }] } });
  const view = render(<PersonnelApplicationsTable />);
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Отделение" })).toHaveTextContent("Хирургия 1"));
  fireEvent.change(screen.getByRole("combobox", { name: "Группа отделений" }), { target: { value: "2" } });
  expect(replace).toHaveBeenLastCalledWith("/directory/personnel/journal?view=applications&month=2026-12&group_id=2");

  params = new URLSearchParams("view=applications&month=2026-12&group_id=1&unit_id=30&position_id=18&employee_id=53");
  view.rerender(<PersonnelApplicationsTable />);
  fireEvent.change(screen.getByRole("combobox", { name: "Отделение" }), { target: { value: "" } });
  expect(replace).toHaveBeenLastCalledWith("/directory/personnel/journal?view=applications&month=2026-12&group_id=1");
});

it("uses only the cabinet-scoped catalog and retains compatible filters across months", async () => {
  params = new URLSearchParams("month=2026-11&group_id=1&unit_id=30&position_id=78");
  apiFetchJson.mockResolvedValue({
    items: [],
    filters: {
      groups: [{ id: 1, name: "Клинические" }],
      units: [{ id: 30, name: "Хирургия 1", group_id: 1 }],
      positions: [{ id: 78, name: "Старшая медсестра" }],
      employees: [],
    },
  });
  render(<PersonnelApplicationsTable cabinet />);
  await waitFor(() => expect(screen.getByRole("combobox", { name: "Должность" })).toHaveValue("78"));
  expect(screen.getByRole("combobox", { name: "Группа отделений" })).toHaveValue("1");
  expect(screen.getByRole("combobox", { name: "Отделение" })).toHaveValue("30");
  expect(fetchDepartmentGroups).not.toHaveBeenCalled();
  expect(loadOrgUnitSelectOptions).not.toHaveBeenCalled();
  expect(loadScopedPositionOptions).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Календарный месяц заявок"), { target: { value: "2026-12" } });
  expect(replace).toHaveBeenCalledWith("/directory/personnel/journal?month=2026-12&group_id=1&unit_id=30&position_id=78");
});
