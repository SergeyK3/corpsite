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
  apiFetchJson.mockResolvedValue({ items: [], filters: {
    groups: [{ id: 1, name: "Клинические" }, { id: 2, name: "Другие" }],
    units: [{ id: 30, name: "Хирургия 1", group_id: 1 }, { id: 31, name: "Другое отделение", group_id: 2 }],
    positions: [{ id: 18, name: "Заведующий отделением" }], employees: [],
  } });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("restores journal filters from the URL even in an empty month", async () => {
  render(<PersonnelApplicationsTable />);
  await waitFor(() => expect(screen.getAllByRole("combobox")[2]).toHaveTextContent("Заведующий отделением"));
  expect(screen.getAllByRole("combobox")[0]).toHaveValue("1");
  expect(screen.getAllByRole("combobox")[1]).toHaveValue("30");
  expect(apiFetchJson).toHaveBeenCalledWith("/directory/personnel-applications", {
    query: { month: "2026-11", group_id: 1, unit_id: 30, position_id: undefined, employee_id: undefined },
  });
});

it("clears dependent journal filters when the group changes", async () => {
  params = new URLSearchParams("view=applications&month=2026-12&group_id=1&unit_id=30&position_id=18&employee_id=53");
  render(<PersonnelApplicationsTable />);
  await waitFor(() => expect(screen.getAllByRole("combobox")[1]).toHaveTextContent("Хирургия 1"));
  fireEvent.change(screen.getAllByRole("combobox")[0], { target: { value: "2" } });
  expect(replace).toHaveBeenLastCalledWith("/directory/personnel/journal?view=applications&month=2026-12&group_id=2");
});

it("shows only the month filter in the cabinet and ignores URL department filters", async () => {
  params = new URLSearchParams("month=2026-11&group_id=1&unit_id=30&position_id=78");
  const view = render(<PersonnelApplicationsTable cabinet />);
  await waitFor(() => expect(apiFetchJson).toHaveBeenCalled());
  const monthInput = view.container.querySelector('input[type="month"]');
  expect(monthInput).not.toBeNull();
  expect(screen.queryAllByRole("combobox")).toHaveLength(0);
  expect(fetchDepartmentGroups).not.toHaveBeenCalled();
  expect(loadOrgUnitSelectOptions).not.toHaveBeenCalled();
  expect(loadScopedPositionOptions).not.toHaveBeenCalled();
  expect(apiFetchJson).toHaveBeenCalledWith("/directory/cabinet-personnel-applications", { query: { month: "2026-11" } });
  fireEvent.change(monthInput!, { target: { value: "2026-12" } });
  expect(replace).toHaveBeenCalledWith("/directory/personnel/journal?month=2026-12");
});
