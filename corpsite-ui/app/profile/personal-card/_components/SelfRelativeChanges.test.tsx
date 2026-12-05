import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import SelfRelativeChanges from "./SelfRelativeChanges";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("allows another relative while pending requests exist and scopes edits to the existing record", async () => {
  const pending = (requestId: string, kind: "addition" | "correction", relativeId: number | null) => ({
    request_id: requestId, request_kind: kind, relative_id: relativeId, expected_updated_at: null,
    proposed: { relationship_type: "other", full_name: `TEST ${requestId}` },
    status: "pending", revision: 1, reason: "", approved_relative_id: null,
  });
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ items: [
    pending("first", "addition", null), pending("second", "addition", null),
    pending("edit-one", "correction", 1),
  ] }) })));
  const records = [1, 2].map((id) => ({ record_id: id, updated_at: "2026-11-30T00:00:00Z",
    relationship_type: "other", full_name: `TEST relative ${id}` }));
  render(<SelfRelativeChanges records={records} onSaved={vi.fn(async () => {})} />);

  expect(await screen.findByTestId("self-relative-proposal-first")).toBeInTheDocument();
  expect(screen.getByTestId("self-relative-proposal-second")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Добавить запись" })).toBeEnabled();
  expect(within(screen.getByTestId("self-relative-record-1")).getByRole("button", { name: "Изменить" })).toBeDisabled();
  expect(within(screen.getByTestId("self-relative-record-2")).getByRole("button", { name: "Изменить" })).toBeEnabled();
});
