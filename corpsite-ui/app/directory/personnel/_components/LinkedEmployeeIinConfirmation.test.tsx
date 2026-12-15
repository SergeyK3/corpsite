import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import LinkedEmployeeIinConfirmation from "./LinkedEmployeeIinConfirmation";

const confirm = vi.hoisted(() => vi.fn());
vi.mock("../_lib/personnelMigrationApi.client", () => ({ confirmExistingEmployeeIin: confirm }));
afterEach(cleanup);

it("requires document confirmation and refreshes the linked card without displaying the IIN", async () => {
  confirm.mockReset().mockResolvedValue({ employee_id: 54, confirmed: true, already_confirmed: false });
  const onSaved = vi.fn();
  render(<LinkedEmployeeIinConfirmation employeeId={54} onSaved={onSaved} />);
  const submit = screen.getByRole("button", { name: "Подтвердить ИИН" });
  expect(submit).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "ИИН из документа" }), { target: { value: "000000000054" } });
  expect(submit).toBeDisabled();
  fireEvent.click(screen.getByRole("checkbox", { name: "ИИН сверен с кадровым документом" }));
  fireEvent.click(submit);
  await waitFor(() => expect(confirm).toHaveBeenCalledWith(54, "000000000054"));
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("textbox", { name: "ИИН из документа" })).toHaveValue("");
});
