"use client";

import { useEffect, useState } from "react";
import { approveVisa, getVisaInboxItem, listVisaInbox, returnVisa, rejectVisa, type ApplicationLocale, type VisaInboxItem } from "../_lib/myApplicationsApi.client";
import { renderApplicationDocument } from "../_lib/applicationDocumentPreview";
import ApplicationLanguageSwitch from "./ApplicationLanguageSwitch";
import ApplicationHistory from "./ApplicationHistory";
import PersonnelOrderFromApplicationAction from "./PersonnelOrderFromApplicationAction";

function errorText(cause: unknown): string {
  const error = cause as { details?: { detail?: { message?: string } }; message?: string };
  return error?.details?.detail?.message || error?.message || "Не удалось выполнить действие.";
}

export default function VisaInbox({ focusApplicationId = null }: { focusApplicationId?: number | null }) {
  const [items, setItems] = useState<VisaInboxItem[]>([]);
  const [selected, setSelected] = useState<VisaInboxItem | null>(null);
  const [viewLocale, setViewLocale] = useState<ApplicationLocale>("ru");
  const [error, setError] = useState("");
  const [state, setState] = useState<"loading" | "success" | "error">("loading");
  const [busy, setBusy] = useState(false);
  const [returnReason, setReturnReason] = useState("");
  const refresh = () => {
    setState("loading"); setError("");
    return listVisaInbox().then(next => { setItems(next); setState("success"); })
      .catch(() => { setState("error"); setError("Не удалось загрузить заявления на визировании. Проверьте подключение к серверу и повторите попытку."); });
  };
  useEffect(() => { void refresh(); }, []);
  const open = async (id: number) => {
    try {
      const item = await getVisaInboxItem(id);
      setViewLocale(item.submitted_snapshot.language);
      setSelected(item);
      setError("");
    }
    catch (cause) { setError(errorText(cause)); }
  };
  useEffect(() => { if (focusApplicationId) void open(focusApplicationId); }, [focusApplicationId]);
  const approve = async () => {
    if (!selected) return;
    setBusy(true); setError("");
    try { setSelected(await approveVisa(selected.application_id)); await refresh(); }
    catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  };
  const returnApplication = async () => {
    if (!selected || !returnReason.trim()) return;
    setBusy(true); setError("");
    try { await returnVisa(selected.application_id, returnReason.trim()); setSelected(null); setReturnReason(""); await refresh(); }
    catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  };
  const rejectApplication = async () => {
    if (!selected || !returnReason.trim()) return;
    setBusy(true); setError("");
    try { await rejectVisa(selected.application_id, returnReason.trim()); setSelected(null); setReturnReason(""); await refresh(); }
    catch (cause) { setError(errorText(cause)); }
    finally { setBusy(false); }
  };
  const snapshot = selected?.submitted_snapshot;
  const document = snapshot ? renderApplicationDocument({
    ...snapshot, version_id: snapshot.template_version_id, version_number: 0,
    name_ru: snapshot.type_code === "MATERIAL_ASSISTANCE.REQUEST" ? "Об оказании материальной помощи"
      : snapshot.type_code === "TRANSFER.REQUEST" ? "Заявление о переводе"
      : snapshot.type_code === "CONCURRENT_DUTY.REQUEST" ? "Заявление о совмещении" : "Заявление на отпуск",
    name_kk: snapshot.type_code === "MATERIAL_ASSISTANCE.REQUEST" ? "Материалдық көмек көрсету туралы өтініш"
      : snapshot.type_code === "TRANSFER.REQUEST" ? "Ауыстыру туралы өтініш"
      : snapshot.type_code === "CONCURRENT_DUTY.REQUEST" ? "Қоса атқару туралы өтініш" : "Демалыс туралы өтініш",
  }, snapshot.context_snapshot, viewLocale, snapshot.leave_start_date, snapshot.leave_end_date,
    snapshot.transfer_details, snapshot.concurrent_details, snapshot.application_details) : null;
  return <section className="mt-8 space-y-3" data-testid="visa-inbox">
    <h2 className="text-lg font-semibold">Заявления на визировании и в отделе кадров</h2>
    {state === "loading" ? <p role="status">Загрузка заявлений на визировании…</p> : null}
    {state === "error" ? <div className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
      <p role="alert">{error}</p><button type="button" onClick={() => void refresh()} className="mt-3 rounded border border-amber-700 px-3 py-1.5 font-medium hover:bg-amber-100">Повторить</button>
    </div> : null}
    {state === "success" && items.length ? <div className="overflow-x-auto rounded-xl border"><table className="w-full text-left text-sm"><thead><tr><th className="p-3">Сотрудник</th><th className="p-3">Период</th><th className="p-3">Статус</th><th className="p-3">Действие</th></tr></thead><tbody>
      {items.map(item => <tr key={item.application_id} className="border-t"><td className="p-3">{item.submitted_snapshot.context_snapshot.employee.fio}</td><td className="p-3">{["TRANSFER.REQUEST", "CONCURRENT_DUTY.REQUEST", "MATERIAL_ASSISTANCE.REQUEST"].includes(item.submitted_snapshot.type_code) ? item.submitted_snapshot.leave_start_date : `${item.submitted_snapshot.leave_start_date} — ${item.submitted_snapshot.leave_end_date}`}</td><td className="p-3">{item.status === "ON_VISA" ? "На визировании" : "Передано в отдел кадров"}</td><td className="p-3"><button type="button" onClick={() => void open(item.application_id)} className="rounded border px-3 py-1">Открыть</button></td></tr>)}
    </tbody></table></div> : state === "success" ? <p className="text-sm text-zinc-500">Доступных заявлений нет.</p> : null}
    {selected ? <div className="fixed inset-0 z-50 overflow-auto bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Заявление на визировании"><article className="my-8 mx-auto max-w-3xl rounded bg-white p-6 text-zinc-900 shadow dark:bg-zinc-950 dark:text-zinc-100">
      <div className="flex justify-end"><button type="button" className="rounded border px-3 py-1" onClick={() => setSelected(null)}>Закрыть</button></div>
      <p className="text-sm">Отправлено: {new Date(selected.submitted_at).toLocaleString("ru-RU")}</p>
      <p className="text-sm">Визирующий: {snapshot?.reviewer.fio}, {snapshot?.reviewer.position}</p>
      <div className="mt-5"><ApplicationLanguageSwitch locale={viewLocale} onChange={setViewLocale} /></div>
      {document ? <div lang={viewLocale} className="space-y-5 whitespace-pre-wrap border p-5" data-testid="visa-application-preview"><p className="text-right">{document.header}</p><h3 className="text-center text-lg font-semibold">{document.title}</h3><p>{document.body}</p><p>{document.signature}</p></div> : null}
      {selected.visa_decided_at ? <p className="mt-4 text-green-700">Виза поставлена {new Date(selected.visa_decided_at).toLocaleString("ru-RU")}. Заявление передано в отдел кадров.</p> : null}
      {snapshot?.explanation ? <p className="mt-3 text-sm">Пояснение заявителя: {snapshot.explanation}</p> : null}
      {snapshot?.substitute ? <p className="mt-2 text-sm">Замещающий: {snapshot.substitute.full_name} · период {snapshot.leave_start_date} — {snapshot.leave_end_date}</p> : null}
      <ApplicationHistory events={selected.history ?? []} />
      {selected.status === "VISA_APPROVED" ? <PersonnelOrderFromApplicationAction
        applicationId={selected.application_id}
        canPrepare={selected.can_prepare_personnel_order === true}
        orderId={selected.personnel_order_id}
        typeCode={selected.submitted_snapshot.type_code}
        onLinked={orderId => setSelected(current => current ? { ...current, personnel_order_id: orderId } : current)}
      /> : null}
      {selected.can_visa ? <div className="mt-4 space-y-3"><button type="button" disabled={busy} onClick={() => void approve()} className="rounded bg-green-700 px-4 py-2 text-white disabled:opacity-50">Поставить визу</button>
        <label className="block text-sm">Причина возврата<textarea value={returnReason} onChange={event => setReturnReason(event.target.value)} maxLength={2000} className="mt-1 w-full rounded border p-2" /></label>
        <button type="button" disabled={busy || !returnReason.trim()} onClick={() => void returnApplication()} className="rounded border border-amber-700 px-4 py-2 text-amber-800 disabled:opacity-50">Вернуть на доработку</button>
        <button type="button" disabled={busy || !returnReason.trim()} onClick={() => void rejectApplication()} className="ml-2 rounded border border-red-700 px-4 py-2 text-red-800 disabled:opacity-50">Отклонить</button>
      </div> : null}
      {error ? <p role="alert" className="mt-3 text-red-700">{error}</p> : null}
    </article></div> : null}
  </section>;
}
