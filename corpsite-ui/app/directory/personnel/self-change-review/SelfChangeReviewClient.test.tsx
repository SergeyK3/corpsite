import * as React from "react";
import { afterEach, expect, test, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("../_components/PprPersonalCardPageClient", () => ({
  default: ({ review }: { review: { activeSection: string; sectionPanels: Record<string, React.ReactNode>; footer: React.ReactNode } }) =>
    <main>{review.sectionPanels[review.activeSection]}{review.footer}</main>,
}));

import SelfChangeReviewClient from "./SelfChangeReviewClient";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test("a saved decision stays readable but cannot be selected or submitted again", async () => {
  const first = "11111111-1111-4111-8111-111111111111";
  const second = "22222222-2222-4222-8222-222222222222";
  const contact = (id: string) => ({ request_id: id, person_id: 41, section: "contacts",
    request_kind: "correction", record_id: null, revision: 1, employee_name: "Synthetic Person",
    current: { registration_address: "Old", version: 1, updated_at: "2026-11-30T10:00:00Z" },
    proposed: { registration_address: "New", residence_address: "Home", version: 2 },
    current_document: null, proposed_document: null, submitted_at: "2026-11-30T10:00:00Z" });
  const posts: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
    const url = String(input);
    if (options?.method === "POST") {
      posts.push(url);
      return new Response(JSON.stringify({ status: "returned", decided_at: "2026-11-30T11:00:00Z" }),
        { status: 200, headers: { "Content-Type": "application/json" } });
    }
    const items = url.includes("card-change-requests/review-queue") ? [contact(first), contact(second)] : [];
    return new Response(JSON.stringify({ items }), { status: 200, headers: { "Content-Type": "application/json" } });
  }));

  render(<SelfChangeReviewClient />);
  fireEvent.click(await screen.findByRole("button", { name: /Synthetic Person/ }));
  fireEvent.click(screen.getByRole("button", { name: "Контакты" }));
  const firstCard = screen.getByTestId(`review-card-request-${first}`);
  fireEvent.click(within(firstCard).getByLabelText("Вернуть на доработку"));
  fireEvent.change(within(firstCard).getByLabelText("Пояснение для возврата"), { target: { value: "Уточните адрес" } });
  expect(screen.getByText(/Выбрано 1 решений/)).toBeInTheDocument();
  fireEvent.click(within(firstCard).getByRole("button", { name: "Завершить решение по этой заявке" }));

  await waitFor(() => expect(screen.getByTestId(`review-single-status-${first}`)).toHaveTextContent("Возвращено на доработку"));
  const completedCard = screen.getByTestId(`review-card-request-${first}`);
  expect(within(completedCard).queryByLabelText("Вернуть на доработку")).not.toBeInTheDocument();
  expect(within(completedCard).queryByLabelText("Пояснение для возврата")).not.toBeInTheDocument();
  expect(within(completedCard).queryByRole("button", { name: "Завершить решение по этой заявке" })).not.toBeInTheDocument();
  expect(within(completedCard).getByText("История рассмотрения")).toBeInTheDocument();
  expect(within(completedCard).getByText("Адрес регистрации")).toBeInTheDocument();
  expect(within(completedCard).queryByText("version")).not.toBeInTheDocument();
  expect(within(completedCard).queryByText("updated_at")).not.toBeInTheDocument();
  expect(within(completedCard).queryByText(/уточните дату/)).not.toBeInTheDocument();
  expect(screen.getByText(/На проверке: 1 заявка. Выбрано 0 решений/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Завершить проверку" })).toBeDisabled();
  expect(posts).toHaveLength(1);
});
