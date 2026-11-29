import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import TestDataCleanupDialog from "./TestDataCleanupDialog";

const apiMock = vi.fn();
vi.mock("@/lib/api", () => ({ apiFetchJson: (...args: unknown[]) => apiMock(...args) }));
const item = { kind: "org_unit", id: 77, name: "pytest_unit_0635dd0b",
  origin_evidence: "tests/conftest.py fixture with matching group and roles",
  counts: { org_units: 1, users: 2 }, retained_counts: { personnel_applications: 1 },
  blocked_counts: {}, blockers: [], needs_evidence: [], can_delete: true,
  details: { users: [{ user_id: 1025, full_name: "Fixture user", employee_id: null,
    application_ids: [136] }] } };
const preview = { kind: "org_unit", items: [item], can_delete: true, snapshot_hash: "b".repeat(64) };

beforeEach(() => {
  apiMock.mockReset().mockImplementation((path: string) => path.endsWith("/delete")
    ? Promise.resolve({ deleted_ids: [77], deleted_counts: { org_units: 1, users: 2 },
        retained_counts: { personnel_applications: 1 } })
    : Promise.resolve(preview));
});
afterEach(cleanup);

describe("single confirmation cleanup dialog", () => {
  it("shows the server protection for an official specialty without requesting evidence", async () => {
    const officialMessage = "\u0428\u0442\u0430\u0442\u043d\u0430\u044f \u043f\u043e\u0437\u0438\u0446\u0438\u044f \u043a\u043b\u0430\u0441\u0441\u0438\u0444\u0438\u043a\u0430\u0442\u043e\u0440\u0430. \u0423\u0434\u0430\u043b\u0435\u043d\u0438\u0435 \u0447\u0435\u0440\u0435\u0437 \u0438\u043d\u0441\u0442\u0440\u0443\u043c\u0435\u043d\u0442 \u043e\u0447\u0438\u0441\u0442\u043a\u0438 \u0442\u0435\u0441\u0442\u043e\u0432\u044b\u0445 \u0434\u0430\u043d\u043d\u044b\u0445 \u0437\u0430\u043f\u0440\u0435\u0449\u0435\u043d\u043e";
    apiMock.mockResolvedValue({ ...preview, can_delete: false, items: [{
      ...item, kind: "medical_specialty", id: 20, name: "Therapy",
      protected_catalog: true, origin_evidence: null, counts: {}, blocked_counts: {},
      can_delete: false, blockers: [officialMessage], needs_evidence: [],
    }] });
    render(<TestDataCleanupDialog kind="medical_specialty" objectIds={[20]} onClose={vi.fn()} onDeleted={vi.fn()} />);
    expect(await screen.findByText(officialMessage)).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button").at(-1)).toBeDisabled();
  });

  it("enables deletion from one checkbox when server provenance covers dependencies", async () => {
    const onDeleted = vi.fn();
    render(<TestDataCleanupDialog kind="org_unit" objectIds={[77]} onClose={vi.fn()} onDeleted={onDeleted} />);
    expect(await screen.findByText("pytest_unit_0635dd0b · ID 77")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    const button = screen.getByRole("button", { name: "Удалить окончательно" });
    expect(button).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name:
      "Подтверждаю тестовое происхождение всех перечисленных объектов и их окончательное удаление" }));
    expect(button).toBeEnabled();
    fireEvent.click(button);
    await waitFor(() => expect(apiMock).toHaveBeenCalledWith(
      "/admin/test-data-cleanup/org_unit/delete", { method: "POST", body: {
        object_ids: [77], evidence: {}, snapshot_hash: preview.snapshot_hash, confirmed: true,
      } }));
    expect(await screen.findByText("Удалены записи ID: 77")).toBeInTheDocument();
    expect(onDeleted).toHaveBeenCalledOnce();
  });

  it("shows real blockers separately and keeps deletion disabled", async () => {
    apiMock.mockResolvedValue({ ...preview, can_delete: false, items: [{ ...item,
      counts: { org_units: 1 }, blocked_counts: { employees: 1 },
      can_delete: false, blockers: ["employees: 1"] }] });
    render(<TestDataCleanupDialog kind="org_unit" objectIds={[77]} onClose={vi.fn()} onDeleted={vi.fn()} />);
    expect(await screen.findByText("Реальные блокеры")).toBeInTheDocument();
    expect(screen.getByText("Сотрудники: 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name:
      "Подтверждаю тестовое происхождение всех перечисленных объектов и их окончательное удаление" }));
    expect(screen.getByRole("button", { name: "Удалить окончательно" })).toBeDisabled();
  });

  it("requests documented source in the same dialog, without a separate mark action", async () => {
    apiMock.mockResolvedValue({ ...preview, can_delete: false, items: [{ ...item,
      origin_evidence: null, can_delete: false,
      needs_evidence: [{ kind: "task", id: 16, name: "Согласовать приём" }] }] });
    render(<TestDataCleanupDialog kind="task" objectIds={[16]} onClose={vi.fn()} onDeleted={vi.fn()} />);
    expect(await screen.findByText("Требуется документированное основание тестового происхождения")).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Подтвердить тестовую запись" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Удалить окончательно" })).toBeDisabled();
  });
});
