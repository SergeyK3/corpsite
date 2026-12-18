"use client";

import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import { downloadExcelBlob } from "@/lib/tableExport";
import { cabinetExcelFilename } from "./cabinetExcelFilename";
import type { MonthGrid, GridDisplayRow } from "./cabinetGridApi.client";
import type { ScheduleTotals, ScheduleLanguage } from "./scheduleLayout";

export type ScheduleViewEmployee = GridDisplayRow & {
  row_number: number;
  position_name: string | null;
  rate_raw: string | null;
  basis_index: string | null;
  status: string;
  note: string | null;
  assignment_id: number | null;
  row_key?: string;
  start_date?: string | null;
  end_date?: string | null;
  totals: ScheduleTotals | null;
  norm_hours: number | null;
  deviation_hours: number | null;
};

export async function getScheduleGridView(month: string): Promise<MonthGrid> {
  const path = `/directory/cabinet-schedule-view?month=${encodeURIComponent(month)}`;
  const response = await fetch(resolveApiUrl(path), { cache: "no-store", headers: buildHeaders({ Accept: "application/json" }) });
  const body = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, body, { method: "GET", url: path });
  return body as MonthGrid;
}

export async function downloadScheduleGridExcel(month: string, language: ScheduleLanguage): Promise<void> {
  const path = `/directory/cabinet-schedule-view/export.xlsx?month=${encodeURIComponent(month)}&language=${language}`;
  const response = await fetch(resolveApiUrl(path), {
    cache: "no-store", headers: buildHeaders({ Accept: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }),
  });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method: "GET", url: path });
  downloadExcelBlob(await response.blob(), cabinetExcelFilename(response, `schedule-${month}-${language}.xlsx`));
}
