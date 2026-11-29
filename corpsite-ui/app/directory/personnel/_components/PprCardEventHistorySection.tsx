"use client";

import type { PprEventSummaryResponse } from "../_lib/pprQueryTypes";
import { formatPprDateTime, pprEventTypeLabel } from "../_lib/pprCardPresentation";

type Props = {
  events: PprEventSummaryResponse | null;
};

export default function PprCardEventHistorySection({ events }: Props) {
  return (
    <div className="overflow-x-auto"><table className="w-full min-w-[620px] text-left text-sm"><thead className="bg-zinc-50"><tr>
      <th className="px-3 py-2">Событие</th><th className="px-3 py-2">Дата и время</th><th className="px-3 py-2">Раздел</th></tr></thead><tbody>
      {(events?.recent ?? []).map((event) => <tr key={event.event_id} className="border-t dark:border-zinc-800">
        <td className="break-words px-3 py-2">{pprEventTypeLabel(event.event_type)}</td>
        <td className="px-3 py-2">{formatPprDateTime(event.occurred_at)}</td><td className="break-words px-3 py-2">{event.section_code || "—"}</td></tr>)}
      {!events?.recent.length && <tr><td colSpan={3} className="px-3 py-3 text-zinc-500">События изменений пока отсутствуют.</td></tr>}
    </tbody></table></div>
  );
}
