import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TestDataCleanupDialog from "./TestDataCleanupDialog";

const apiMock = vi.fn();
vi.mock("@/lib/api", () => ({ apiFetchJson: (...args: unknown[]) => apiMock(...args) }));

const item = {
  kind: "task", id: 8, name: "Изолированная задача", is_test_marked: true,
  counts: { tasks: 1, unknown_a: 2, unknown_b: 3 }, retained_counts: { task_events: 1 },
  blockers: [], can_delete: true, snapshot_hash: "a".repeat(64),
};
const preview = { kind: "task", items: [item], can_delete: true, snapshot_hash: "b".repeat(64) };

beforeEach(() => {
  apiMock.mockReset().mockImplementation((path: string) => path.endsWith("/delete")
    ? Promise.resolve({ deleted_ids: [8], deleted_counts: { tasks: 1 }, retained_counts: { task_events: 1 } })
    : Promise.resolve(preview));
});
afterEach(cleanup);

describe("shared test-data cleanup dialog", () => {
  it("groups duplicate categories and requires the final checkbox", async () => {
    const onDeleted = vi.fn();
    render(<TestDataCleanupDialog kind="task" objectIds={[8]} onClose={vi.fn()} onDeleted={onDeleted} />);
    expect(await screen.findByText("Изолированная задача · ID 8")).toBeInTheDocument();
    expect(screen.getByText("Другие связанные данные").nextElementSibling).toHaveTextContent("5");
    const button = screen.getByRole("button", { name: "Удалить окончательно" });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Подтверждаю окончательное удаление" }));
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith("/admin/test-data-cleanup/task/delete", {
      method: "POST", body: { object_ids: [8], snapshot_hash: preview.snapshot_hash, confirmed: true },
    }));
    expect(await screen.findByText("Удалены записи ID: 8")).toBeInTheDocument();
    expect(onDeleted).toHaveBeenCalledOnce();
  });

  it("does not allow deletion while dependencies block the plan", async () => {
    apiMock.mockResolvedValue({ ...preview, can_delete: false, items: [{ ...item,
      can_delete: false, blockers: ["users.unit_id: 2"] }] });
    render(<TestDataCleanupDialog kind="task" objectIds={[8]} onClose={vi.fn()} onDeleted={vi.fn()} />);
    expect(await screen.findByText("Учётные записи подразделения: 2")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Подтверждаю окончательное удаление" }));
    expect(screen.getByRole("button", { name: "Удалить окончательно" })).toBeDisabled();
  });
});
