import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import PersonnelOrderLifecycleActions from "./PersonnelOrderLifecycleActions";
import type { PersonnelOrderDetailResponse, PersonnelOrderHeader } from "../_lib/personnelOrdersApi.client";
import { getPersonnelOrderRegistrationNumberSuggestion, registerPersonnelOrder } from "../_lib/personnelOrdersApi.client";

vi.mock("../_lib/personnelOrdersApi.client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../_lib/personnelOrdersApi.client")>()),
  registerPersonnelOrder: vi.fn(),
  getPersonnelOrderRegistrationNumberSuggestion: vi.fn(async (_orderId: number, orderDate: string) => ({
    year: Number(orderDate.slice(0, 4)),
    suggested_number: orderDate.startsWith("2025") ? "11-к" : "4-к",
    suggestions: [{series: "-к", number: orderDate.startsWith("2025") ? "11-к" : "4-к"}],
  })),
}));

vi.mock("@/lib/api", () => ({
  apiAuthMe: vi.fn(async () => ({
    user_id: 7,
    has_personnel_orders_archive: true,
    has_personnel_orders_restore: true,
  })),
}));

const baseOrder: PersonnelOrderHeader = {
  order_id: 55,
  order_number: "55-К",
  order_date: "2026-07-12",
  order_type_code: "HIRE",
  order_class: "PERSONNEL",
  status: "REGISTERED",
  source_mode: "PAPER",
  created_by: 1,
};

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("PersonnelOrderLifecycleActions archive buttons", () => {
  it("keeps an existing book number while showing a suggestion", async () => {
    render(<PersonnelOrderLifecycleActions
      order={{...baseOrder, status: "READY_FOR_SIGNATURE"}}
      itemCount={1} linkedEventCount={0} onChanged={vi.fn()}
    />);
    fireEvent.click(screen.getByRole("button", {name: "Зарегистрировать приказ"}));
    await waitFor(() => expect(screen.getByTestId("registration-number-suggestion")).toHaveTextContent("4-к"));
    expect(screen.getByRole("textbox", {name: "Номер из книги кадровых приказов"})).toHaveValue("55-К");
  });
  it("updates the year hint and keeps a manually edited number after a conflict", async () => {
    vi.mocked(registerPersonnelOrder).mockRejectedValueOnce(new Error("Номер уже занят в книге кадровых приказов."));
    render(<PersonnelOrderLifecycleActions
      order={{...baseOrder, order_id: 100, status: "READY_FOR_SIGNATURE", order_number: "ПРОЕКТ-ЗАЯВЛЕНИЕ-3"}}
      itemCount={1} linkedEventCount={0} onChanged={vi.fn()}
    />);
    fireEvent.click(screen.getByRole("button", {name: "Зарегистрировать приказ"}));
    const number = screen.getByRole("textbox", {name: "Номер из книги кадровых приказов"});
    const date = screen.getByLabelText("Дата приказа из книги кадровых приказов");
    fireEvent.change(date, {target: {value: "2025-12-02"}});
    await waitFor(() => expect(number).toHaveValue("11-к"));
    fireEvent.change(date, {target: {value: "2026-12-02"}});
    await waitFor(() => expect(number).toHaveValue("4-к"));
    fireEvent.change(number, {target: {value: "2-к"}});
    fireEvent.click(screen.getByRole("button", {name: "Подтвердить"}));
    await waitFor(() => expect(screen.getByText("Номер уже занят в книге кадровых приказов.")).toBeInTheDocument());
    await waitFor(() => expect(getPersonnelOrderRegistrationNumberSuggestion).toHaveBeenCalledTimes(3));
    expect(number).toHaveValue("2-к");
    expect(screen.getByTestId("registration-number-suggestion")).toHaveTextContent("4-к");
  });
  it("requires book requisites for an application project and retains them after a conflict", async () => {
    vi.mocked(registerPersonnelOrder).mockRejectedValueOnce(new Error("Уже существует приказ с такими же номером и датой."));
    render(<PersonnelOrderLifecycleActions
      order={{...baseOrder, order_id: 100, status: "READY_FOR_SIGNATURE", order_number: "ПРОЕКТ-ЗАЯВЛЕНИЕ-3", order_date: "2026-12-01"}}
      itemCount={1} linkedEventCount={0} onChanged={vi.fn()}
    />);
    fireEvent.click(screen.getByRole("button", {name: "Зарегистрировать приказ"}));
    const number = screen.getByRole("textbox", {name: "Номер из книги кадровых приказов"});
    const date = screen.getByLabelText("Дата приказа из книги кадровых приказов");
    const confirm = screen.getByRole("button", {name: "Подтвердить"});
    expect(number).toHaveValue("");
    expect(date).toHaveValue("");
    expect(confirm).toBeDisabled();
    fireEvent.change(number, {target: {value: "123-к"}});
    expect(confirm).toBeDisabled();
    fireEvent.change(date, {target: {value: "2026-12-02"}});
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    await waitFor(() => expect(screen.getByText("Уже существует приказ с такими же номером и датой.")).toBeInTheDocument());
    expect(number).toHaveValue("123-к");
    expect(date).toHaveValue("2026-12-02");
    expect(confirm).toBeEnabled();
    expect(registerPersonnelOrder).toHaveBeenCalledWith(100, "REGISTERED", {orderNumber: "123-к", orderDate: "2026-12-02"});
  });
  it("allows assistant application without exposing void or administrator capabilities", async () => {
    const { apiAuthMe } = await import("@/lib/api");
    vi.mocked(apiAuthMe).mockResolvedValueOnce({user_id:970001,is_sysadmin_assistant:true,
      has_sysadmin_api:false,assistant_permissions:{ASSISTANT_PERSONNEL_ORDERS_APPLY:true}});
    render(<PersonnelOrderLifecycleActions order={baseOrder} itemCount={1} linkedEventCount={0} onChanged={vi.fn()} />);
    await waitFor(() => expect(screen.queryByRole("button",{name:"Аннулировать"})).not.toBeInTheDocument());
    expect(screen.getByTestId("personnel-order-apply-button")).toBeEnabled();
  });

  it("removes assistant application action when its separate grant is revoked", async () => {
    const { apiAuthMe } = await import("@/lib/api");
    vi.mocked(apiAuthMe).mockResolvedValueOnce({user_id:970001,is_sysadmin_assistant:true,assistant_permissions:{}});
    render(<PersonnelOrderLifecycleActions order={baseOrder} itemCount={1} linkedEventCount={0} onChanged={vi.fn()} />);
    await waitFor(() => expect(screen.queryByTestId("personnel-order-apply-button")).not.toBeInTheDocument());
  });

  it("shows archive button for archivable order with permission", async () => {
    render(
      <PersonnelOrderLifecycleActions
        order={baseOrder}
        itemCount={1}
        linkedEventCount={0}
        onChanged={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("personnel-order-archive-button")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("personnel-order-restore-button")).not.toBeInTheDocument();
  });

  it("shows restore button for archived order with permission", async () => {
    render(
      <PersonnelOrderLifecycleActions
        order={{ ...baseOrder, is_archived: true }}
        itemCount={1}
        linkedEventCount={0}
        onChanged={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByTestId("personnel-order-restore-button")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("personnel-order-archive-button")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Аннулировать" })).not.toBeInTheDocument();
  });

  it("hides lifecycle actions for archived order without restore permission", async () => {
    const { apiAuthMe } = await import("@/lib/api");
    vi.mocked(apiAuthMe).mockResolvedValueOnce({
      user_id: 7,
      has_personnel_orders_archive: false,
      has_personnel_orders_restore: false,
    });

    render(
      <PersonnelOrderLifecycleActions
        order={{ ...baseOrder, is_archived: true }}
        itemCount={1}
        linkedEventCount={0}
        onChanged={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(apiAuthMe).toHaveBeenCalled();
    });
    expect(screen.queryByTestId("personnel-order-restore-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("personnel-order-archive-button")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Аннулировать" })).not.toBeInTheDocument();
  });

  it("keeps void button for active registered order", async () => {
    render(
      <PersonnelOrderLifecycleActions
        order={baseOrder}
        itemCount={1}
        linkedEventCount={0}
        onChanged={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Аннулировать" })).toBeInTheDocument();
    });
    expect(screen.getByTestId("personnel-order-archive-button")).toBeInTheDocument();
  });
});
