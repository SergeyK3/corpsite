"use client";

import { useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { getMyOrder, getMyOrders, type MyOrder, type MyOrderDetail, type OrderLocale } from "../_lib/myOrdersApi.client";

type UiText = {
  title: string; description: string; year: string; status: string; all: string;
  confirmedFilter: string; unconfirmedFilter: string; open: string; close: string;
  confirmed: string; unconfirmed: string;
  warning: string; watermark: string; loading: string; loadError: string; openError: string;
  empty: string; noDate: string; noNumber: string; language: string;
  dialog: string; dateColumn: string; numberColumn: string; nameColumn: string; actionsColumn: string;
  createApplication: string; newApplication: string; applicationUnavailable: string;
};

const ui: Record<OrderLocale, UiText> = {
  kk: {
    title: "Менің бұйрықтарым",
    description: "Сіз қызметкер ретінде көрсетілген кадрлық бұйрықтар",
    year: "Жыл", status: "Мәртебе", all: "Барлығы",
    confirmedFilter: "Расталған", unconfirmedFilter: "Расталмаған",
    open: "Ашу", close: "Жабу",
    confirmed: "Кадр қызметімен расталған",
    unconfirmed: "Кадр қызметімен расталмаған",
    warning: "Бұйрық кадр қызметімен әлі расталмаған. Мәліметтер түпнұсқамен салыстырып тексерілгеннен кейін нақтылануы мүмкін.",
    watermark: "РАСТАЛМАҒАН",
    loading: "Бұйрықтар жүктелуде…",
    loadError: "Бұйрықтарды жүктеу мүмкін болмады.",
    openError: "Бұйрықты ашу мүмкін болмады.",
    empty: "Жеке карточкаңызға қатысты бұйрықтар әзірге жоқ.",
    noDate: "Күні көрсетілмеген", noNumber: "көрсетілмеген",
    language: "Бұйрық мазмұнының тілі", dialog: "Бұйрықты қарау",
    dateColumn: "Күні", numberColumn: "Нөмірі", nameColumn: "Атауы", actionsColumn: "Әрекеттер",
    createApplication: "Өтініш жасау", newApplication: "Жаңа өтініш",
    applicationUnavailable: "Өтініш беру нысаны әзірге қолжетімсіз. Өтініш беру үшін кадр қызметіне хабарласыңыз.",
  },
  ru: {
    title: "Мои приказы",
    description: "Кадровые приказы, в которых вы указаны как работник",
    year: "Год", status: "Статус", all: "Все",
    confirmedFilter: "Подтверждённые", unconfirmedFilter: "Неподтверждённые",
    open: "Открыть", close: "Закрыть",
    confirmed: "Подтверждено кадровой службой",
    unconfirmed: "Не подтверждено кадровой службой",
    warning: "Приказ ещё не подтверждён кадровой службой. Сведения могут быть уточнены после сверки с оригиналом.",
    watermark: "НЕ ПОДТВЕРЖДЕНО",
    loading: "Загрузка приказов…",
    loadError: "Не удалось загрузить приказы.",
    openError: "Не удалось открыть приказ.",
    empty: "Приказов, связанных с вашей личной карточкой, пока нет.",
    noDate: "Дата не указана", noNumber: "не указан",
    language: "Язык содержания приказа", dialog: "Просмотр приказа",
    dateColumn: "Дата", numberColumn: "Номер", nameColumn: "Наименование", actionsColumn: "Действия",
    createApplication: "Создать заявление", newApplication: "Новое заявление",
    applicationUnavailable: "Форма подачи заявления пока недоступна. Для подачи обратитесь в кадровую службу.",
  },
};

const missingContent: Record<OrderLocale, string> = {
  kk: "Бұйрық тармағының мәтіні электрондық нұсқада жоқ",
  ru: "Текст пункта приказа отсутствует в электронной версии",
};

const normalizeLocale = (value: string | null): OrderLocale => value === "ru" ? "ru" : "kk";

export default function MyOrdersPageClient() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const locale = normalizeLocale(searchParams.get("lang"));
  const text = ui[locale];
  const [orders, setOrders] = useState<MyOrder[]>([]);
  const [availableYears, setAvailableYears] = useState<string[]>([]);
  const [year, setYear] = useState("");
  const [confirmation, setConfirmation] = useState("all");
  const [selected, setSelected] = useState<MyOrderDetail | null>(null);
  const [applicationOpen, setApplicationOpen] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const requestedOrderId = Number(searchParams.get("order_id"));

  useEffect(() => {
    if (searchParams.get("lang") === locale) return;
    const params = new URLSearchParams(searchParams.toString());
    params.set("lang", locale);
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  }, [locale, pathname, router, searchParams]);

  useEffect(() => {
    let alive = true;
    queueMicrotask(() => { if (alive) setLoading(true); });
    getMyOrders(year || undefined, confirmation, locale)
      .then((response) => { if (alive) {
        setOrders(response.orders);
        setAvailableYears((current) => [...new Set([...current, ...response.orders.map((order) => order.order_date?.slice(0, 4)).filter((value): value is string => Boolean(value))])].sort().reverse());
      } })
      .catch(() => alive && setError(ui[locale].loadError))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [year, confirmation, locale]);

  const years = useMemo(() => [...new Set([...availableYears, ...(year ? [year] : [])])].sort().reverse(), [availableYears, year]);
  const dateText = (value: string | null) => value ? new Intl.DateTimeFormat("ru-RU").format(new Date(`${value}T00:00:00`)) : text.noDate;
  const statusText = (status: MyOrder["confirmation_status"]) => status === "CONFIRMED" ? text.confirmed : text.unconfirmed;
  const setLocale = (nextLocale: OrderLocale) => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("lang", nextLocale);
    router.replace(`${pathname}?${params.toString()}`, { scroll: false });
  };
  const open = async (id: number) => {
    try { setSelected(await getMyOrder(id, locale)); }
    catch { setError(ui[locale].openError); }
  };
  useEffect(() => {
    if (!Number.isInteger(requestedOrderId) || requestedOrderId <= 0 || loading) return;
    if (!orders.some((order) => order.order_id === requestedOrderId)) return;
    let cancelled = false;
    getMyOrder(requestedOrderId, locale)
      .then((detail) => { if (!cancelled) setSelected(detail); })
      .catch(() => { if (!cancelled) setError(ui[locale].openError); });
    return () => { cancelled = true; };
  }, [requestedOrderId, loading, orders, locale]);
  const unconfirmed = selected?.confirmation_status === "UNCONFIRMED";

  return <PositionCabinetSectionShell title={text.title}>
    <p className="mb-5 text-zinc-600 dark:text-zinc-400">{text.description}</p>
    <div className="mb-5 flex flex-wrap gap-3" data-testid="my-orders-filters">
      <label>{text.year} <select value={year} onChange={(event) => setYear(event.target.value)} className="ml-1 rounded border p-2"><option value="">{text.all}</option>{years.map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      <label>{text.status} <select value={confirmation} onChange={(event) => setConfirmation(event.target.value)} className="ml-1 rounded border p-2"><option value="all">{text.all}</option><option value="confirmed">{text.confirmedFilter}</option><option value="unconfirmed">{text.unconfirmedFilter}</option></select></label>
      <fieldset className="inline-flex overflow-hidden rounded-md border border-blue-600" aria-label={text.language} data-testid="my-orders-language-switcher"><legend className="sr-only">{text.language}</legend><button type="button" className={`px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${locale === "kk" ? "bg-blue-600 text-white" : "bg-white text-blue-700 hover:bg-blue-50 dark:bg-zinc-950 dark:text-blue-300 dark:hover:bg-blue-950"}`} aria-pressed={locale === "kk"} onClick={() => setLocale("kk")}>Қазақша</button><button type="button" className={`border-l border-blue-600 px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${locale === "ru" ? "bg-blue-600 text-white" : "bg-white text-blue-700 hover:bg-blue-50 dark:bg-zinc-950 dark:text-blue-300 dark:hover:bg-blue-950"}`} aria-pressed={locale === "ru"} onClick={() => setLocale("ru")}>Русский</button></fieldset>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="mb-3 flex justify-end">
      <button type="button" className="rounded-md bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2" onClick={() => setApplicationOpen(true)}>{text.createApplication}</button>
    </div>
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
      <table className="w-full min-w-[700px] text-left text-sm" data-testid="my-orders-table">
        <thead className="bg-zinc-50 text-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"><tr>
          <th scope="col" className="px-4 py-3 font-semibold">{text.dateColumn}</th>
          <th scope="col" className="px-4 py-3 font-semibold">{text.numberColumn}</th>
          <th scope="col" className="px-4 py-3 font-semibold">{text.nameColumn}</th>
          <th scope="col" className="px-4 py-3 font-semibold">{text.status}</th>
          <th scope="col" className="px-4 py-3 font-semibold">{text.actionsColumn}</th>
        </tr></thead>
        <tbody data-testid="my-orders-list" className="divide-y divide-zinc-200 dark:divide-zinc-800">
          {loading ? <tr><td colSpan={5} className="px-4 py-5">{text.loading}</td></tr>
            : orders.length === 0 ? <tr><td colSpan={5} className="px-4 py-5" data-testid="my-orders-empty">{text.empty}</td></tr>
              : orders.map((order) => <tr key={order.order_id} data-testid={`my-order-row-${order.order_id}`}>
                <td className="whitespace-nowrap px-4 py-3">{dateText(order.order_date)}</td>
                <td className="px-4 py-3">{order.order_number || text.noNumber}</td>
                <td className="px-4 py-3 font-medium">{order.title}</td>
                <td className={`px-4 py-3 ${order.confirmation_status === "CONFIRMED" ? "text-green-700 dark:text-green-400" : "text-amber-700 dark:text-amber-400"}`}>{statusText(order.confirmation_status)}</td>
                <td className="px-4 py-3"><button type="button" className="rounded-md bg-blue-600 px-3 py-2 font-medium text-white transition-colors hover:bg-blue-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2" onClick={() => open(order.order_id)}>{text.open}</button></td>
              </tr>)}
        </tbody>
      </table>
    </div>
    {applicationOpen && <div className="fixed inset-0 z-50 overflow-auto bg-black/40 p-4" role="dialog" aria-modal="true" aria-labelledby="new-application-title">
      <section className="my-8 mx-auto max-w-lg rounded-lg bg-white p-6 text-zinc-900 shadow dark:bg-zinc-950 dark:text-zinc-100" data-testid="new-application-dialog">
        <div className="flex items-start justify-between gap-4"><h2 id="new-application-title" className="text-xl font-semibold">{text.newApplication}</h2><button type="button" className="rounded border px-3 py-2" onClick={() => setApplicationOpen(false)}>{text.close}</button></div>
        <p className="mt-4 text-zinc-600 dark:text-zinc-400">{text.applicationUnavailable}</p>
      </section>
    </div>}
    {selected && <div className="fixed inset-0 z-50 overflow-auto bg-black/40 p-4" role="dialog" aria-modal="true" aria-label={text.dialog}><article className="relative my-8 mx-auto max-w-3xl bg-white p-6 text-zinc-900 shadow dark:bg-zinc-950 dark:text-zinc-100" data-testid="my-order-document"><div className="mb-5 flex justify-end gap-2"><button className="rounded border px-3 py-2" onClick={() => setSelected(null)}>{text.close}</button></div>{unconfirmed && <><div className="mb-4 rounded border border-amber-500 bg-amber-50 p-3 text-amber-900">{selected.warning || text.warning}</div><div className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 rotate-[-28deg] text-4xl font-bold text-red-600/25" data-testid="my-order-unconfirmed-watermark">{text.watermark}</div></>}<p className="text-sm">{dateText(selected.order_date)} · № {selected.order_number || text.noNumber}</p><h2 className="mt-2 text-xl font-bold">{selected.title}</h2><p className={unconfirmed ? "mt-3 text-amber-700" : "mt-3 text-green-700"}>{statusText(selected.confirmation_status)}</p><div className="mt-6 space-y-4">{selected.items.map((item) => <p key={item.item_number} className="whitespace-pre-wrap" data-testid={`my-order-item-${item.item_number}`}>{item.item_text || missingContent[locale]}</p>)}</div></article></div>}
  </PositionCabinetSectionShell>;
}
