import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import MyOrdersPageClient from "./MyOrdersPageClient";

const list = vi.fn();
const detail = vi.fn();
const replace = vi.fn();
let search = "";

vi.mock("../_lib/myOrdersApi.client", () => ({
  getMyOrders: (...args: unknown[]) => list(...args),
  getMyOrder: (...args: unknown[]) => detail(...args),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/profile/orders",
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(search),
}));
vi.mock("@/components/PositionCabinetSectionShell", () => ({
  default: ({ title, children }: { title: string; children: React.ReactNode }) => <main><h1>{title}</h1>{children}</main>,
}));

const kkOrder = {
  order_id: 1, order_number: "125-к", order_date: "2026-07-10",
  title: "Бала күтіміне байланысты демалыстан жұмысқа шығу туралы",
  items: [{ item_number: 1, item_text: "Қазақша жеке тармақ" }], confirmation_status: "UNCONFIRMED" as const,
};
const ruOrder = {
  ...kkOrder,
  title: "О выходе на работу из отпуска по уходу за ребёнком",
  items: [{ item_number: 1, item_text: "Русский личный пункт" }],
};

beforeEach(() => { search = ""; });
afterEach(() => { cleanup(); list.mockReset(); detail.mockReset(); replace.mockReset(); });

describe("MyOrdersPageClient", () => {
  it("fully localizes the list and detail chrome in Kazakh", async () => {
    list.mockResolvedValue({ status: "READY", orders: [kkOrder] });
    detail.mockResolvedValue({ ...kkOrder, warning: null });
    render(<MyOrdersPageClient />);

    expect(await screen.findByRole("heading", { name: "Менің бұйрықтарым" })).toBeInTheDocument();
    expect(screen.getByText("Сіз қызметкер ретінде көрсетілген кадрлық бұйрықтар")).toBeInTheDocument();
    expect(screen.getByText("Жыл")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Мәртебе" })).toBeInTheDocument();
    expect(screen.getAllByText("Барлығы")).toHaveLength(2);
    expect(screen.getByText("Кадр қызметімен расталмаған")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ашу" }));
    expect(await screen.findByText("Бұйрық кадр қызметімен әлі расталмаған. Мәліметтер түпнұсқамен салыстырып тексерілгеннен кейін нақтылануы мүмкін.")).toBeInTheDocument();
    expect(screen.getByTestId("my-order-unconfirmed-watermark")).toHaveTextContent("РАСТАЛМАҒАН");
    expect(screen.getByRole("button", { name: "Жабу" })).toBeInTheDocument();

    for (const russianServiceText of [
      "Мои приказы", "Год", "Статус", "Все", "Открыть", "Закрыть",
      "Не подтверждено кадровой службой",
      "Подтверждено кадровой службой", "НЕ ПОДТВЕРЖДЕНО",
      "Приказ ещё не подтверждён кадровой службой. Сведения могут быть уточнены после сверки с оригиналом.",
    ]) {
      expect(screen.queryByText(russianServiceText, { exact: true })).not.toBeInTheDocument();
    }
  });

  it("defaults to Kazakh, normalizes the URL, and keeps year/status filters", async () => {
    list.mockResolvedValue({ status: "READY", orders: [] });
    render(<MyOrdersPageClient />);
    expect(await screen.findByTestId("my-orders-empty")).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Өтініш жасау" }));
    expect(screen.getByRole("dialog", { name: "Жаңа өтініш" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Жабу" }));
    expect(screen.getByTestId("my-orders-language-switcher")).toHaveClass("rounded-md", "border-blue-600");
    expect(screen.getByRole("button", { name: "Қазақша" })).toHaveClass("bg-blue-600", "text-white");
    expect(screen.getByRole("button", { name: "Русский" })).toHaveAttribute("aria-pressed", "false");
    expect(list).toHaveBeenLastCalledWith(undefined, "all", "kk");
    expect(replace).toHaveBeenCalledWith("/profile/orders?lang=kk", { scroll: false });
    fireEvent.change(screen.getAllByRole("combobox")[1], { target: { value: "unconfirmed" } });
    await waitFor(() => expect(list).toHaveBeenLastCalledWith(undefined, "unconfirmed", "kk"));
  });

  it("switches title and content to Russian and preserves lang in the URL", async () => {
    list.mockImplementation((_year: unknown, _confirmation: unknown, locale: string) => Promise.resolve({ status: "READY", orders: locale === "ru" ? [ruOrder] : [kkOrder] }));
    render(<MyOrdersPageClient />);
    expect(await screen.findByText(kkOrder.title)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Русский" }));
    expect(replace).toHaveBeenCalledWith("/profile/orders?lang=ru", { scroll: false });

    // The router refresh supplies the URL parameter after navigation.
    search = "lang=ru";
    cleanup();
    render(<MyOrdersPageClient />);
    expect(await screen.findByText(ruOrder.title)).toBeInTheDocument();
    for (const heading of ["Дата", "Номер", "Наименование", "Статус", "Действия"]) {
      expect(screen.getByRole("columnheader", { name: heading })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("button", { name: "Создать заявление" }));
    expect(screen.getByRole("dialog", { name: "Новое заявление" })).toBeInTheDocument();
    expect(list).toHaveBeenLastCalledWith(undefined, "all", "ru");
  });

  it("uses the selected language for detail and close", async () => {
    search = "lang=ru";
    list.mockResolvedValue({ status: "READY", orders: [ruOrder] });
    detail.mockResolvedValue({ ...ruOrder, warning: "Предупреждение" });
    render(<MyOrdersPageClient />);
    fireEvent.click(await screen.findByRole("button", { name: "Открыть" }));
    expect(await screen.findByTestId("my-order-item-1")).toHaveTextContent("Русский личный пункт");
    expect(screen.queryByText("Русская преамбула")).not.toBeInTheDocument();
    expect(detail).toHaveBeenCalledWith(1, "ru");
    fireEvent.click(screen.getByRole("button", { name: "Закрыть" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Русский" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Русский" })).toHaveClass("bg-blue-600", "text-white");
    expect(screen.getByRole("button", { name: "Қазақша" })).toHaveClass("bg-white", "text-blue-700");
  });

  it("shows the employee's items only in the existing detail dialog without full-document links", async () => {
    search = "lang=ru";
    const body = "Разрешить сотруднику Иванова Алия Сериковна, должность: руководитель отдела кадров (отдел кадров) приступить к работе в связи с выходом из отпуска по уходу за ребёнком с 5 августа 2026 года.";
    const items = [{ item_number: 1, item_text: body }, { item_number: 3, item_text: "Второй личный пункт" }];
    list.mockResolvedValue({ status: "READY", orders: [{ ...ruOrder, items }] });
    detail.mockResolvedValue({ ...ruOrder, items, warning: null });
    render(<MyOrdersPageClient />);
    expect(await screen.findByText(ruOrder.title)).toBeInTheDocument();
    expect(screen.queryByText(body)).not.toBeInTheDocument();
    expect(screen.queryByText("Стаж работы ещё не определён.")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Открыть" }));
    expect((await screen.findByTestId("my-order-document")).textContent).toContain(body);
    expect(screen.getByTestId("my-order-item-3")).toHaveTextContent("Второй личный пункт");
    expect(screen.getByTestId("my-order-document").querySelector("a")).toBeNull();
    for (const forbidden of ["Исполнитель", "С приказом ознакомлен", "Бұйрықпен таныстым", "Распечатать"]) {
      expect(screen.queryByText(forbidden, { exact: false })).not.toBeInTheDocument();
    }
  });

  it("renders one row per order, keeps both filters, and opens the selected order", async () => {
    search = "lang=ru";
    const second = { ...ruOrder, order_id: 2, order_number: "77", order_date: "2025-03-04", title: "Второй приказ", confirmation_status: "CONFIRMED" as const };
    list.mockImplementation((year: string | undefined, status: string) => Promise.resolve({ status: "READY", orders: [ruOrder, second].filter((order) => (!year || order.order_date.startsWith(year)) && (status === "all" || (status === "confirmed") === (order.confirmation_status === "CONFIRMED"))) }));
    detail.mockResolvedValue({ ...second, warning: null });
    render(<MyOrdersPageClient />);

    expect(await screen.findByTestId("my-order-row-2")).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(3);
    fireEvent.click(screen.getByTestId("my-order-row-2").querySelector("button")!);
    expect(await screen.findByRole("dialog", { name: "Просмотр приказа" })).toHaveTextContent("Второй приказ");
    expect(detail).toHaveBeenCalledWith(2, "ru");
    fireEvent.click(screen.getByRole("button", { name: "Закрыть" }));

    fireEvent.change(screen.getAllByRole("combobox")[0], { target: { value: "2025" } });
    await waitFor(() => expect(list).toHaveBeenLastCalledWith("2025", "all", "ru"));
    expect(await screen.findByTestId("my-order-row-2")).toBeInTheDocument();
    expect(screen.queryByTestId("my-order-row-1")).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: "2026" })).toBeInTheDocument();

    fireEvent.change(screen.getAllByRole("combobox")[1], { target: { value: "unconfirmed" } });
    await waitFor(() => expect(list).toHaveBeenLastCalledWith("2025", "unconfirmed", "ru"));
    expect(await screen.findByTestId("my-orders-empty")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Создать заявление" })).toBeInTheDocument();
  });

  it("keeps the TEST deep link to an employee-visible order", async () => {
    search = "lang=ru&order_id=2";
    const second = { ...ruOrder, order_id: 2, title: "Приказ по ссылке" };
    list.mockResolvedValue({ status: "READY", orders: [ruOrder, second] });
    detail.mockResolvedValue({ ...second, warning: null });
    render(<MyOrdersPageClient />);
    expect(await screen.findByRole("dialog", { name: "Просмотр приказа" })).toHaveTextContent("Приказ по ссылке");
    expect(detail).toHaveBeenCalledWith(2, "ru");
  });

  it("does not silently substitute Russian content when Kazakh blocks are absent", async () => {
    list.mockResolvedValue({ status: "READY", orders: [{ ...kkOrder, items: [{ item_number: 1, item_text: null }] }] });
    detail.mockResolvedValue({ ...kkOrder, items: [{ item_number: 1, item_text: null }], warning: null });
    render(<MyOrdersPageClient />);
    fireEvent.click(await screen.findByRole("button", { name: "Ашу" }));
    expect(await screen.findByText("Бұйрық тармағының мәтіні электрондық нұсқада жоқ")).toBeInTheDocument();
    expect(screen.queryByText("Бұйрықтың кіріспе мәтіні электрондық нұсқада жоқ")).not.toBeInTheDocument();
    expect(screen.queryByText("RETURN_FROM_CHILDCARE_LEAVE")).not.toBeInTheDocument();
    expect(screen.queryByText("COMPOSITE")).not.toBeInTheDocument();
  });
});
