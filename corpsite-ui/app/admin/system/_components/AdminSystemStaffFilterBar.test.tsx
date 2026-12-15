import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import AdminSystemStaffFilterBar from "./AdminSystemStaffFilterBar";

const { fetchDepartmentGroups, getOrgUnitsTree, getPositions } = vi.hoisted(() => ({
  fetchDepartmentGroups: vi.fn(),
  getOrgUnitsTree: vi.fn(),
  getPositions: vi.fn(),
}));
vi.mock("@/lib/orgScope", () => ({ fetchDepartmentGroups }));
vi.mock("@/app/directory/org-units/_lib/api.client", () => ({ getOrgUnitsTree }));
vi.mock("@/app/directory/employees/_lib/api.client", () => ({ getPositions }));

const capabilities = { group: true, unit: true, position: true, fio: true };

beforeEach(() => {
  fetchDepartmentGroups.mockReset().mockResolvedValue([{ group_id: 1, group_name: "Клинические" }]);
  getOrgUnitsTree.mockReset().mockResolvedValue({ items: [
    { id: "47", unit_id: 47, name: "Хирургия 1" },
    { id: "48", unit_id: 48, name: "Терапия" },
  ] });
  getPositions.mockReset().mockImplementation(async (query: { org_unit_id?: number }) => ({
    items: query.org_unit_id === 47
      ? [{ position_id: 1, name: "Хирург" }]
      : query.org_unit_id === 48
        ? [{ position_id: 3, name: "Терапевт" }]
        : [{ position_id: 1, name: "Хирург" }, { position_id: 2, name: "Инженер" }],
  }));
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("resets dependent filters and keeps the FIO search with the selected department", async () => {
  const onApply = vi.fn();
  render(<AdminSystemStaffFilterBar capabilities={capabilities} onApply={onApply} />);
  const group = screen.getByRole("combobox", { name: "Группа отделений" });
  const unit = screen.getByRole("combobox", { name: "Отделение" });
  const position = screen.getByRole("combobox", { name: "Должность" });
  await within(group).findByRole("option", { name: "Клинические" });
  fireEvent.change(group, { target: { value: "1" } });
  await within(unit).findByRole("option", { name: "Хирургия 1" });
  fireEvent.change(unit, { target: { value: "47" } });
  await within(position).findByRole("option", { name: "Хирург" });
  expect(getPositions).toHaveBeenCalledWith(expect.objectContaining({ org_unit_id: 47, scope: "allowed" }));
  fireEvent.change(position, { target: { value: "1" } });
  fireEvent.change(screen.getByRole("textbox", { name: "Поиск по ФИО" }), { target: { value: "Иванов" } });
  fireEvent.click(screen.getByRole("button", { name: "Найти" }));
  expect(onApply).toHaveBeenLastCalledWith({ org_group_id: 1, org_unit_id: 47, position_id: 1, fio: "Иванов" });
  fireEvent.change(unit, { target: { value: "48" } });
  expect(onApply).toHaveBeenLastCalledWith({ org_group_id: 1, org_unit_id: 48, fio: "Иванов" });
  await within(position).findByRole("option", { name: "Терапевт" });
  expect(within(position).queryByRole("option", { name: "Хирург" })).not.toBeInTheDocument();
  expect(position).toHaveValue("");
});

it("opens the full catalog while keeping the department selected", async () => {
  const onApply = vi.fn();
  render(<AdminSystemStaffFilterBar capabilities={capabilities} onApply={onApply} />);
  const unit = screen.getByRole("combobox", { name: "Отделение" });
  const position = screen.getByRole("combobox", { name: "Должность" });
  await within(unit).findByRole("option", { name: "Хирургия 1" });
  fireEvent.change(unit, { target: { value: "47" } });
  await within(position).findByRole("option", { name: "Другое" });
  fireEvent.change(position, { target: { value: "other" } });
  await within(position).findByRole("option", { name: "Инженер" });
  fireEvent.change(position, { target: { value: "2" } });
  await waitFor(() => expect(onApply).toHaveBeenLastCalledWith({ org_unit_id: 47, position_id: 2, fio: undefined }));
  expect(unit).toHaveValue("47");
});
