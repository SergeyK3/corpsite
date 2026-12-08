import { renderApplicationDocument } from "../_lib/applicationDocumentPreview";
import type { ApplicationEvent, SubmittedApplication } from "../_lib/myApplicationsApi.client";

const LABELS: Record<string, string> = {
  submitted: "Отправлено",
  returned: "Возвращено на доработку",
  substitute_declined: "Замещающий отказался",
  substitute_agreed: "Замещающий согласился",
  visa_approved: "Виза поставлена",
};

function SentVersion({ snapshot }: { snapshot: SubmittedApplication }) {
  const document = renderApplicationDocument({
    ...snapshot, version_id: snapshot.template_version_id, version_number: 0,
    name_ru: snapshot.type_code === "TRANSFER.REQUEST" ? "Заявление о переводе"
      : snapshot.type_code === "CONCURRENT_DUTY.REQUEST" ? "Заявление о совмещении" : "Заявление на отпуск",
    name_kk: snapshot.type_code === "TRANSFER.REQUEST" ? "Ауыстыру туралы өтініш"
      : snapshot.type_code === "CONCURRENT_DUTY.REQUEST" ? "Қоса атқару туралы өтініш" : "Демалыс туралы өтініш",
  }, snapshot.context_snapshot, snapshot.language, snapshot.leave_start_date, snapshot.leave_end_date,
    snapshot.transfer_details, snapshot.concurrent_details, snapshot.application_details);
  return <details className="mt-2"><summary className="cursor-pointer">Отправленная версия · {["TRANSFER.REQUEST", "CONCURRENT_DUTY.REQUEST"].includes(snapshot.type_code) ? snapshot.leave_start_date : `${snapshot.leave_start_date} — ${snapshot.leave_end_date}`}</summary>
    <div className="mt-2 whitespace-pre-wrap rounded border p-3"><p className="text-right">{document.header}</p><p className="mt-3 text-center font-semibold">{document.title}</p><p className="mt-3">{document.body}</p><p className="mt-3">{document.signature}</p>
      {snapshot.explanation ? <p className="mt-2">Пояснение: {snapshot.explanation}</p> : null}
      {snapshot.substitute ? <p className="mt-2">Замещающий: {snapshot.substitute.full_name}</p> : null}
    </div>
  </details>;
}

export default function ApplicationHistory({ events }: { events: ApplicationEvent[] }) {
  if (!events.length) return null;
  return <details className="mt-4 text-sm"><summary className="cursor-pointer">История заявления ({events.length})</summary>
    <ol className="mt-2 space-y-2">{events.map(event => <li key={event.event_id} className="rounded border p-2">
      <p>{new Date(event.created_at).toLocaleString("ru-RU")} · {LABELS[event.event_code] ?? event.event_code} · {event.actor_name || `пользователь №${event.actor_user_id}`}</p>
      {event.comment ? <p className="mt-1">{event.comment}</p> : null}
      {event.submitted_snapshot && event.event_code === "submitted" ? <SentVersion snapshot={event.submitted_snapshot} /> : null}
    </li>)}</ol>
  </details>;
}
