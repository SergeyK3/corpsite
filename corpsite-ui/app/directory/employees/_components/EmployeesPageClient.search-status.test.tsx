import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import EmployeesPageClient from "./EmployeesPageClient";

const { getEmployees, replace } = vi.hoisted(() => ({ getEmployees: vi.fn(), replace: vi.fn() }));
let params = new URLSearchParams();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  usePathname: () => "/directory/staff",
  useSearchParams: () => params,
}));
vi.mock("@/components/OrgScopeFilter", () => ({ default: () => null }));
vi.mock("./EmployeeDrawer", () => ({ default: () => null }));
vi.mock("./EmployeeCreateDrawer", () => ({ default: () => null }));
vi.mock("./ControlListEntryDialog", () => ({ default: () => null }));
vi.mock("../_lib/api.client", () => ({
  getEmployees,
  getPositions: vi.fn(async () => ({ items: [] })),
  getDepartments: vi.fn(async () => ({ items: [] })),
  mapApiErrorToMessage: (error: Error) => error.message,
}));
vi.mock("../../org-units/_lib/api.client", () => ({ getOrgUnitsTree: vi.fn(async () => ({ items: [] })) }));

const props = {
  readOnly: true,
  managementView: true,
  initialFilters: {},
  initialDepartments: [],
  initialPositions: [],
  initialEmployees: { items: [], total: 0 },
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

beforeEach(() => {
  params = new URLSearchParams();
  replace.mockReset();
  getEmployees.mockReset().mockResolvedValue({ items: [], total: 0 });
});
afterEach(cleanup);

it("shows the submitted surname, actual total, and runs the same search again", async () => {
  const view = render(<EmployeesPageClient {...props} />);
  await waitFor(() => expect(getEmployees).toHaveBeenCalledTimes(1));

  const first = deferred<{ items: { id: string; fio: string }[]; total: number }>();
  getEmployees.mockImplementationOnce(() => first.promise);
  const input = screen.getByPlaceholderText("Поиск по ФИО или табельному номеру");
  fireEvent.change(input, { target: { value: "Кутжанова" } });
  fireEvent.click(screen.getByRole("button", { name: "Найти" }));
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("Ищем сотрудников по запросу „Кутжанова“…");

  params = new URL(replace.mock.calls.at(-1)![0], "http://localhost").searchParams;
  view.rerender(<EmployeesPageClient {...props} />);
  await waitFor(() => expect(getEmployees).toHaveBeenLastCalledWith(expect.objectContaining({ q: "Кутжанова" })));
  await act(async () => first.resolve({ items: [{ id: "1", fio: "Кутжанова" }], total: 3 }));
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("По запросу „Кутжанова“ найдено сотрудников: 3");

  fireEvent.change(input, { target: { value: "Другая фамилия" } });
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("Кутжанова");
  fireEvent.change(input, { target: { value: "Кутжанова" } });

  const second = deferred<{ items: { id: string; fio: string }[]; total: number }>();
  getEmployees.mockImplementationOnce(() => second.promise);
  const previousCalls = getEmployees.mock.calls.length;
  replace.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "Найти" }));
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("Ищем сотрудников по запросу „Кутжанова“…");
  expect(getEmployees).toHaveBeenCalledTimes(previousCalls + 1);
  expect(replace).not.toHaveBeenCalled();
  await act(async () => second.resolve({ items: [{ id: "1", fio: "Кутжанова" }], total: 2 }));
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("По запросу „Кутжанова“ найдено сотрудников: 2");
});

it("shows an empty result after Enter", async () => {
  const view = render(<EmployeesPageClient {...props} />);
  await waitFor(() => expect(getEmployees).toHaveBeenCalledTimes(1));
  const result = deferred<{ items: never[]; total: number }>();
  getEmployees.mockImplementationOnce(() => result.promise);
  const input = screen.getByPlaceholderText("Поиск по ФИО или табельному номеру");
  fireEvent.change(input, { target: { value: "Несуществующаяфамилия" } });
  fireEvent.submit(input.closest("form")!);
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("Ищем сотрудников по запросу „Несуществующаяфамилия“…");
  params = new URL(replace.mock.calls.at(-1)![0], "http://localhost").searchParams;
  view.rerender(<EmployeesPageClient {...props} />);
  await waitFor(() => expect(getEmployees).toHaveBeenLastCalledWith(expect.objectContaining({ q: "Несуществующаяфамилия" })));
  await act(async () => result.resolve({ items: [], total: 0 }));
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("По запросу „Несуществующаяфамилия“ сотрудники не найдены");
});

it("shows a retry message when the search fails", async () => {
  params = new URLSearchParams("q=Кутжанова");
  getEmployees.mockRejectedValueOnce(new Error("HTTP 500"));
  render(<EmployeesPageClient {...props} />);
  expect(screen.getByTestId("staff-search-status")).toHaveTextContent("Ищем сотрудников по запросу „Кутжанова“…");
  await waitFor(() => expect(screen.getByTestId("staff-search-status")).toHaveTextContent("Не удалось выполнить поиск. Повторите попытку"));
});
