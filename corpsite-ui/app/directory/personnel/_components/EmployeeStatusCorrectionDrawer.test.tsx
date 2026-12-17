import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import EmployeeStatusCorrectionDrawer from "./EmployeeStatusCorrectionDrawer";

vi.mock("@/lib/taskOrgFilters", () => ({
  loadGlobalPositionCatalogCached: vi.fn(async () => [
    { id: 1, label: "Архивариус" },
    { id: 94, label: "Эксперт ОВЭиПД госпитальный" },
  ]),
}));

describe("EmployeeStatusCorrectionDrawer", () => {
  afterEach(cleanup);

  it("shows current position and finds an unused position in the full catalog", async () => {
    const onSavePosition = vi.fn();
    render(<EmployeeStatusCorrectionDrawer
      open fullName="Тестовый сотрудник" currentStatus="working"
      currentAssignmentId={136} currentRate={1}
      currentPositionId={1} currentPositionName="Архивариус"
      onClose={vi.fn()} onSubmit={vi.fn()} onSavePosition={onSavePosition}
    />);
    fireEvent.click(screen.getByTestId("employee-correction-position-tab"));
    expect(screen.getByTestId("employee-position-correction-current")).toHaveTextContent("Архивариус · №1");
    expect(screen.queryByTestId("employee-status-correction-reason")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("employee-position-correction-select")).not.toBeDisabled());
    fireEvent.change(screen.getByTestId("employee-position-correction-search"), { target: { value: "госпитальный" } });
    fireEvent.change(screen.getByTestId("employee-position-correction-select"), { target: { value: "94" } });
    expect(screen.getByTestId("employee-position-correction-save")).toBeDisabled();
    fireEvent.change(screen.getByTestId("employee-position-correction-reason"), { target: { value: "Ошибка переноса" } });
    fireEvent.click(screen.getByTestId("employee-position-correction-save"));
    expect(onSavePosition).toHaveBeenCalledWith({
      expected_assignment_id: 136, expected_position_id: 1,
      position_id: 94, reason: "Ошибка переноса",
    });
  });

  it("keeps the two correction reasons and save actions independent", async () => {
    const onSubmit = vi.fn();
    const onSavePosition = vi.fn();
    render(<EmployeeStatusCorrectionDrawer
      open fullName="Тестовый сотрудник" currentStatus="working"
      currentAssignmentId={136} currentRate={1}
      currentPositionId={1} currentPositionName="Архивариус"
      onClose={vi.fn()} onSubmit={onSubmit} onSavePosition={onSavePosition}
    />);
    fireEvent.click(screen.getByTestId("employee-correction-position-tab"));
    await waitFor(() => expect(screen.getByTestId("employee-position-correction-select")).not.toBeDisabled());
    expect(screen.getByTestId("employee-correction-position-tab")).toHaveAttribute("aria-selected", "true");
    expect(screen.queryByTestId("employee-status-correction-select")).not.toBeInTheDocument();
    fireEvent.change(screen.getByTestId("employee-position-correction-select"), { target: { value: "94" } });
    fireEvent.change(screen.getByTestId("employee-position-correction-reason"), { target: { value: "Ошибка переноса" } });
    fireEvent.click(screen.getByTestId("employee-correction-status-tab"));
    expect(screen.queryByTestId("employee-position-correction-section")).not.toBeInTheDocument();
    expect(screen.getByTestId("employee-status-correction-reason")).toHaveValue("");
    fireEvent.change(screen.getByTestId("employee-status-correction-select"), { target: { value: "not_working" } });
    expect(screen.getByTestId("employee-status-correction-submit")).toBeDisabled();
    fireEvent.change(screen.getByTestId("employee-status-correction-reason"), { target: { value: "Сверка статуса" } });
    fireEvent.click(screen.getByTestId("employee-status-correction-submit"));
    expect(onSubmit).toHaveBeenCalledWith({
      status: "not_working", expected_assignment_id: 136,
      expected_assignment_rate: 1, reason: "Сверка статуса", comment: undefined,
    });
    expect(onSavePosition).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("employee-correction-position-tab"));
    expect(screen.queryByTestId("employee-status-correction-reason")).not.toBeInTheDocument();
    expect(screen.getByTestId("employee-position-correction-reason")).toHaveValue("Ошибка переноса");
    fireEvent.click(screen.getByTestId("employee-position-correction-save"));
    expect(onSavePosition).toHaveBeenCalledWith({
      expected_assignment_id: 136, expected_position_id: 1,
      position_id: 94, reason: "Ошибка переноса",
    });
  });

  it("submits an order-free not-working correction with optional notes", () => {
    const onSubmit = vi.fn();
    render(
      <EmployeeStatusCorrectionDrawer
        open
        fullName="Иванова Анна"
        currentStatus="working"
        currentAssignmentId={17}
        currentRate={1}
        onClose={vi.fn()}
        onSubmit={onSubmit}
      />,
    );

    fireEvent.change(screen.getByTestId("employee-status-correction-select"), {
      target: { value: "not_working" },
    });
    fireEvent.change(screen.getByTestId("employee-status-correction-reason"), {
      target: { value: "Сверка" },
    });
    fireEvent.click(screen.getByTestId("employee-status-correction-submit"));

    expect(onSubmit).toHaveBeenCalledWith({
      status: "not_working",
      expected_assignment_id: 17,
      expected_assignment_rate: 1,
      reason: "Сверка",
      comment: undefined,
    });
    expect(screen.getByTestId("employee-status-correction-fio")).toHaveTextContent("Иванова Анна");
    expect(screen.getByTestId("employee-status-correction-current")).toHaveTextContent("Работает");
  });

  it("keeps its own save button disabled until status or rate changes", () => {
    const onClose = vi.fn();
    render(
      <EmployeeStatusCorrectionDrawer
        open
        fullName="Иванова"
        currentStatus="not_working"
        currentAssignmentId={17}
        currentRate={1}
        onClose={onClose}
        onSubmit={vi.fn()}
      />,
    );

    expect(screen.getByTestId("employee-status-correction-close-top")).toHaveTextContent("Закрыть");
    expect(screen.getByTestId("employee-status-correction-select-other-status")).toHaveTextContent("Измените статус или ставку");
    expect(screen.getByTestId("employee-status-correction-submit")).toBeDisabled();
    fireEvent.click(screen.getByTestId("employee-status-correction-close-top"));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("accepts a comma rate without changing status and shows the saved rate on reopen", () => {
    const onSubmit = vi.fn();
    const props = {
      open: true, fullName: "Иванова Анна", currentStatus: "working" as const,
      currentAssignmentId: 17, currentRate: 1, onClose: vi.fn(), onSubmit,
    };
    const { rerender } = render(<EmployeeStatusCorrectionDrawer {...props} />);
    fireEvent.change(screen.getByTestId("employee-status-correction-rate"), { target: { value: "0,75" } });
    fireEvent.change(screen.getByTestId("employee-status-correction-reason"), { target: { value: "Сверка" } });
    fireEvent.click(screen.getByTestId("employee-status-correction-submit"));
    expect(onSubmit).toHaveBeenCalledWith({
      status: "working", expected_assignment_id: 17, expected_assignment_rate: 1,
      employment_rate: 0.75, reason: "Сверка", comment: undefined,
    });
    rerender(<EmployeeStatusCorrectionDrawer {...props} open={false} />);
    rerender(<EmployeeStatusCorrectionDrawer {...props} currentRate={0.75} />);
    expect(screen.getByTestId("employee-status-correction-current-rate")).toHaveTextContent("0.75");
    expect((screen.getByTestId("employee-status-correction-rate") as HTMLInputElement).value).toBe("0.75");
  });

  it("keeps status-only correction available when the assignment link is ambiguous", () => {
    const onSubmit = vi.fn();
    render(<EmployeeStatusCorrectionDrawer open fullName="Иванова Анна"
      currentStatus="not_working" currentAssignmentId={null} currentRate={null}
      onClose={vi.fn()} onSubmit={onSubmit} />);
    expect(screen.getByTestId("employee-status-correction-rate")).toBeDisabled();
    fireEvent.change(screen.getByTestId("employee-status-correction-select"), { target: { value: "working" } });
    fireEvent.change(screen.getByTestId("employee-status-correction-reason"), { target: { value: "Сверка" } });
    fireEvent.click(screen.getByTestId("employee-status-correction-submit"));
    expect(onSubmit).toHaveBeenCalledWith({ status: "working", reason: "Сверка", comment: undefined });
  });
});
