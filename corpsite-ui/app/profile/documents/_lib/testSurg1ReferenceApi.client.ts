"use client";

import { buildHeaders } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export async function getTestSurg1ReferenceAvailability(): Promise<boolean> {
  const response = await fetch(resolveApiUrl("/directory/test-surg1-nov2026-timesheet/availability"), {
    cache: "no-store", headers: buildHeaders({ Accept: "application/json" }),
  });
  if (!response.ok) return false;
  const result = await response.json() as { available?: boolean };
  return result.available === true;
}
