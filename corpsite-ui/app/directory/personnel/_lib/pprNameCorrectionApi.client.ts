import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";

export type PprNameCorrectionInput = {
  expected_full_name: string;
  last_name: string;
  first_name: string;
  middle_name: string | null;
  reason: string;
};

export type PprNameCorrectionResult = {
  person_id: number;
  full_name: string;
  employee_ids: number[];
  event_id: number;
};

export async function correctPprName(
  personId: number,
  input: PprNameCorrectionInput,
): Promise<PprNameCorrectionResult> {
  const path = `/api/ppr/persons/${personId}/general/name`;
  const response = await fetch(resolveApiUrl(path), {
    method: "PUT",
    headers: buildHeaders({ Accept: "application/json", "Content-Type": "application/json" }),
    body: JSON.stringify(input),
    cache: "no-store",
  });
  const payload = await readJsonSafe(response);
  if (!response.ok) throw toApiError(response.status, payload, { method: "PUT", url: path });
  return payload as PprNameCorrectionResult;
}
