import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import EmployeePersonnelNumberField from "./EmployeePersonnelNumberField";

const { getEmployee, fillEmployeePersonnelNumber } = vi.hoisted(() => ({
  getEmployee: vi.fn(),
  fillEmployeePersonnelNumber: vi.fn(),
}));

vi.mock("@/app/directory/employees/_lib/api.client", () => ({
  getEmployee,
  fillEmployeePersonnelNumber,
}));

beforeEach(() => {
  getEmployee.mockReset().mockResolvedValue({ id: "54", personnel_number: null });
  fillEmployeePersonnelNumber.mockReset().mockResolvedValue({ id: "54", personnel_number: "0000000731" });
});
afterEach(cleanup);

it("saves a personnel number as text with its leading zeroes", async () => {
  render(<EmployeePersonnelNumberField employeeId="54" canEdit />);
  const input = await screen.findByRole("textbox", { name: "Новый табельный номер" });
  fireEvent.change(input, { target: { value: "0000000731" } });
  fireEvent.click(screen.getByRole("button", { name: "Сохранить" }));
  await waitFor(() => expect(fillEmployeePersonnelNumber).toHaveBeenCalledWith("54", "0000000731"));
  expect(await screen.findByTestId("employee-personnel-number-value")).toHaveTextContent("0000000731");
});

it("does not offer editing when the number is already present", async () => {
  getEmployee.mockResolvedValue({ id: "54", personnel_number: "0000000731" });
  render(<EmployeePersonnelNumberField employeeId="54" canEdit />);
  expect(await screen.findByTestId("employee-personnel-number-value")).toHaveTextContent("0000000731");
  expect(screen.queryByRole("textbox", { name: "Новый табельный номер" })).not.toBeInTheDocument();
});
