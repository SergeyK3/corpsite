"use client";

import { inclusiveCalendarDays } from "../_lib/applicationDocumentPreview";
import type { MyApplicationSummary } from "../_lib/myApplicationsApi.client";
import type { MyOrder, OrderLocale } from "../_lib/myOrdersApi.client";

const WRAP = "overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800";
const TABLE = "w-full min-w-[760px] border-collapse text-left text-sm";
const TH = "border-b border-zinc-200 bg-zinc-50 px-4 py-3 font-semibold text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200";
const TD = "border-b border-zinc-100 px-4 py-3 align-top dark:border-zinc-800";
const OPEN = "rounded-md border border-blue-600 px-3 py-1.5 font-medium text-blue-700 hover:bg-blue-50 dark:text-blue-300 dark:hover:bg-blue-950";
const dateText = (value: string | null, locale: OrderLocale) => value
  ? new Intl.DateTimeFormat(locale === "kk" ? "kk-KZ" : "ru-RU").format(new Date(`${value.slice(0, 10)}T00:00:00`)) : "—";
const createdDateText = (value: string, locale: OrderLocale) => value
  ? new Intl.DateTimeFormat(locale === "kk" ? "kk-KZ" : "ru-RU").format(new Date(value)) : "—";

export function OrdersTable({ orders, locale, loading, emptyText, noNumber, statusText, itemText, onOpen }: {
  orders: MyOrder[]; locale: OrderLocale; loading: boolean; emptyText: string; noNumber: string;
  statusText: (status: MyOrder["confirmation_status"]) => string;
  itemText: (value: string | null | undefined, locale: OrderLocale) => string;
  onOpen: (id: number) => void;
}) {
  return <div className={WRAP} data-testid="my-orders-list">
    <table className={TABLE}>
      <thead><tr>
        {(locale === "kk" ? ["Күні", "Нөмірі", "Атауы", "Мәртебесі", "Әрекеттер"] : ["Дата", "Номер", "Наименование", "Статус", "Действия"]).map(label => <th key={label} scope="col" className={TH}>{label}</th>)}
      </tr></thead>
      <tbody>{loading || !orders.length ? <tr><td colSpan={5} className={TD} data-testid={!loading ? "my-orders-empty" : undefined}>{loading ? (locale === "kk" ? "Бұйрықтар жүктелуде…" : "Загрузка приказов…") : emptyText}</td></tr>
        : orders.map(order => <tr key={order.order_id} data-testid={`my-order-row-${order.order_id}`}>
          <td className={TD}>{dateText(order.order_date, locale)}</td>
          <td className={TD}>{order.order_number || noNumber}</td>
          <td className={`${TD} min-w-64`}><span className="font-medium">{order.title}</span>{order.items.map(item => <p key={item.item_number} className="mt-1 whitespace-pre-wrap text-xs text-zinc-600 dark:text-zinc-400">{itemText(item.item_text, locale)}</p>)}</td>
          <td className={TD}>{statusText(order.confirmation_status)}</td>
          <td className={TD}><button type="button" onClick={() => onOpen(order.order_id)} className={OPEN}>{locale === "kk" ? "Ашу" : "Открыть"}</button></td>
        </tr>)}</tbody>
    </table>
  </div>;
}

export function ApplicationsTable({ applications, locale, state, error, onRetry, onOpen, onWithdraw }: {
  applications: MyApplicationSummary[]; locale: OrderLocale; state: "loading" | "success" | "error";
  error: string; onRetry: () => void; onOpen: (id: number) => void; onWithdraw: (id: number) => void;
}) {
  return <section className="mt-8 space-y-3" data-testid="my-applications-list">
    <h2 className="text-lg font-semibold">{locale === "kk" ? "Менің өтініштерім" : "Мои заявления"}</h2>
    {state === "loading" ? <p role="status">{locale === "kk" ? "Өтініштер жүктелуде…" : "Загрузка заявлений…"}</p> : null}
    {state === "error" ? <div className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
      <p role="alert">{error || "Не удалось загрузить заявления."}</p>
      <button type="button" onClick={onRetry} className="mt-3 rounded border border-amber-700 px-3 py-1.5 font-medium hover:bg-amber-100">{locale === "kk" ? "Қайталау" : "Повторить"}</button>
    </div> : null}
    {state === "success" ? <div className={WRAP}><table className={TABLE}>
      <thead><tr>{(locale === "kk"
        ? ["Жасалған күні", "Өтініш түрі", "Күні / кезеңі", "Күнтізбелік күндер", "Мәртебесі", "Әрекеттер"]
        : ["Дата создания", "Вид заявления", "Дата / период", "Календарные дни", "Статус", "Действия"]
      ).map(label => <th key={label} scope="col" className={TH}>{label}</th>)}</tr></thead>
      <tbody>{!applications.length ? <tr><td colSpan={6} className={TD}>{locale === "kk" ? "Өтініштер жоқ." : "Заявлений пока нет."}</td></tr>
        : applications.map(item => <tr key={item.application_id} data-testid={`my-application-${item.application_id}`}>
          <td className={TD}>{createdDateText(item.created_at, locale)}</td>
          <td className={`${TD} min-w-56 font-medium`}>{locale === "kk" ? item.name_kk : item.name_ru}</td>
          <td className={TD}>{item.type_code === "TRANSFER.REQUEST" || item.type_code === "CONCURRENT_DUTY.REQUEST" ? dateText(item.leave_start_date, locale) : `${dateText(item.leave_start_date, locale)} — ${dateText(item.leave_end_date, locale)}`}</td>
          <td className={TD}>{item.type_code === "TRANSFER.REQUEST" || item.type_code === "CONCURRENT_DUTY.REQUEST" ? "—" : inclusiveCalendarDays(item.leave_start_date, item.leave_end_date) ?? "—"}</td>
          <td className={TD}>{item.status === "DRAFT" ? locale === "kk" ? "Жоба" : "Черновик" : item.status === "RETURNED" ? "Возвращено на доработку" : item.status === "REJECTED" ? "Отклонено" : item.status === "WITHDRAWN" ? "Отозвано" : item.status === "SUBSTITUTE_PENDING" ? "Ожидает согласия замещающего" : item.status === "ON_VISA" ? "На визировании" : "Завизировано · передано в отдел кадров"}</td>
          <td className={TD}><button type="button" onClick={() => onOpen(item.application_id)} className={OPEN}>{locale === "kk" ? "Ашу" : "Открыть"}</button>
            {item.personnel_order_id == null && ["DRAFT", "RETURNED", "ON_VISA", "SUBSTITUTE_PENDING", "VISA_APPROVED"].includes(item.status) &&
              <button type="button" onClick={() => onWithdraw(item.application_id)} className="ml-2 rounded border border-red-700 px-3 py-1.5 text-red-700">Отозвать</button>}</td>
        </tr>)}</tbody>
    </table></div> : null}
  </section>;
}
