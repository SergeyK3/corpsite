"use client";

import { useEffect, useMemo, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import { getMyOrder, getMyOrders, type MyOrder, type MyOrderDetail, type OrderLocale } from "../_lib/myOrdersApi.client";
import { listMyApplications, withdrawMyApplication, type MyApplicationSummary } from "../_lib/myApplicationsApi.client";
import MyApplicationDialog from "./MyApplicationDialog";
import VisaInbox from "./VisaInbox";
import SubstitutionInbox from "./SubstitutionInbox";
import { ApplicationsTable, OrdersTable } from "./MyOrdersTables";

type UiText = {
  title: string; description: string; year: string; status: string; all: string;
  confirmedFilter: string; unconfirmedFilter: string; open: string; close: string;
  confirmed: string; unconfirmed: string;
  warning: string; watermark: string; loading: string; loadError: string; openError: string;
  empty: string; noDate: string; noNumber: string; language: string;
  dialog: string;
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
  },
};

const missingContent: Record<OrderLocale, string> = {
  kk: "Бұйрық тармағының мәтіні электрондық нұсқада жоқ",
  ru: "Текст пункта приказа отсутствует в электронной версии",
};

const normalizeLocale = (value: string | null): OrderLocale => value === "ru" ? "ru" : "kk";

const tenureFallback: Record<OrderLocale, string> = {
  kk: "Жұмыс өтілі әлі анықталмаған.",
  ru: "Стаж работы ещё не определён.",
};

function compactItemText(value: string | null | undefined, locale: OrderLocale): string | null | undefined {
  const text = String(value || "").trim();
  const suffix = tenureFallback[locale];
  return text.endsWith(suffix) ? text.slice(0, -suffix.length).trim() : value;
}

export default function MyOrdersPageClient() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const locale = normalizeLocale(searchParams.get("lang"));
  const text = ui[locale];
  const [orders, setOrders] = useState<MyOrder[]>([]);
  const [year, setYear] = useState("");
  const [confirmation, setConfirmation] = useState("all");
  const [selected, setSelected] = useState<MyOrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [applications, setApplications] = useState<MyApplicationSummary[]>([]);
  const [applicationsState, setApplicationsState] = useState<"loading" | "success" | "error">("loading");
  const [applicationDialog, setApplicationDialog] = useState<"new" | number | null>(null);
  const [applicationsError, setApplicationsError] = useState("");

  const reloadApplications = () => {
    setApplicationsState("loading");
    setApplicationsError("");
    listMyApplications().then(items => { setApplications(items); setApplicationsState("success"); })
      .catch(() => {
        setApplicationsState("error");
        setApplicationsError("Не удалось загрузить заявления. Проверьте подключение к серверу и повторите попытку.");
      });
  };
  useEffect(() => { reloadApplications(); }, []);

  useEffect(() => {
    const value = searchParams.get("application_id");
    if (value && /^\d+$/.test(value) && Number(value) > 0) setApplicationDialog(Number(value));
  }, [searchParams]);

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
      .then((response) => { if (alive) setOrders(response.orders); })
      .catch(() => alive && setError(ui[locale].loadError))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [year, confirmation, locale]);

  const years = useMemo(() => [...new Set(orders.map((order) => order.order_date?.slice(0, 4)).filter(Boolean))] as string[], [orders]);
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
  const unconfirmed = selected?.confirmation_status === "UNCONFIRMED";

  return <PositionCabinetSectionShell title={text.title}>
    <p className="mb-5 text-zinc-600 dark:text-zinc-400">{text.description}</p>
    <div className="mb-4"><button type="button" onClick={() => setApplicationDialog("new")} className="rounded-lg bg-lime-300 px-4 py-2 font-semibold text-zinc-900 hover:bg-lime-200" data-testid="create-my-application">{locale === "kk" ? "Өтініш жасау" : "Создать заявление"}</button></div>
    <div className="mb-5 flex flex-wrap gap-3" data-testid="my-orders-filters">
      <label>{text.year} <select value={year} onChange={(event) => setYear(event.target.value)} className="ml-1 rounded border p-2"><option value="">{text.all}</option>{years.map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
      <label>{text.status} <select value={confirmation} onChange={(event) => setConfirmation(event.target.value)} className="ml-1 rounded border p-2"><option value="all">{text.all}</option><option value="confirmed">{text.confirmedFilter}</option><option value="unconfirmed">{text.unconfirmedFilter}</option></select></label>
      <fieldset className="inline-flex overflow-hidden rounded-md border border-blue-600" aria-label={text.language} data-testid="my-orders-language-switcher"><legend className="sr-only">{text.language}</legend><button type="button" className={`px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${locale === "kk" ? "bg-blue-600 text-white" : "bg-white text-blue-700 hover:bg-blue-50 dark:bg-zinc-950 dark:text-blue-300 dark:hover:bg-blue-950"}`} aria-pressed={locale === "kk"} onClick={() => setLocale("kk")}>Қазақша</button><button type="button" className={`border-l border-blue-600 px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 ${locale === "ru" ? "bg-blue-600 text-white" : "bg-white text-blue-700 hover:bg-blue-50 dark:bg-zinc-950 dark:text-blue-300 dark:hover:bg-blue-950"}`} aria-pressed={locale === "ru"} onClick={() => setLocale("ru")}>Русский</button></fieldset>
    </div>
    {error && <p role="alert">{error}</p>}
    <OrdersTable orders={orders} locale={locale} loading={loading} emptyText={text.empty} noNumber={text.noNumber} statusText={statusText} itemText={(value, language) => compactItemText(value, language) || missingContent[language]} onOpen={(id) => { void open(id); }} />
    {selected && <div className="fixed inset-0 z-50 overflow-auto bg-black/40 p-4" role="dialog" aria-modal="true" aria-label={text.dialog}><article className="relative my-8 mx-auto max-w-3xl bg-white p-6 text-zinc-900 shadow dark:bg-zinc-950 dark:text-zinc-100" data-testid="my-order-document"><div className="mb-5 flex justify-end gap-2"><button className="rounded border px-3 py-2" onClick={() => setSelected(null)}>{text.close}</button></div>{unconfirmed && <><div className="mb-4 rounded border border-amber-500 bg-amber-50 p-3 text-amber-900">{selected.warning || text.warning}</div><div className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 rotate-[-28deg] text-4xl font-bold text-red-600/25" data-testid="my-order-unconfirmed-watermark">{text.watermark}</div></>}<p className="text-sm">{dateText(selected.order_date)} · № {selected.order_number || text.noNumber}</p><h2 className="mt-2 text-xl font-bold">{selected.title}</h2><p className={unconfirmed ? "mt-3 text-amber-700" : "mt-3 text-green-700"}>{statusText(selected.confirmation_status)}</p><div className="mt-6 space-y-4">{selected.items.map((item) => <p key={item.item_number} className="whitespace-pre-wrap" data-testid={`my-order-item-${item.item_number}`}>{item.item_text || missingContent[locale]}</p>)}</div></article></div>}
    <ApplicationsTable applications={applications} locale={locale} state={applicationsState} error={applicationsError} onRetry={reloadApplications} onOpen={setApplicationDialog}
      onWithdraw={id => { void withdrawMyApplication(id).then(reloadApplications).catch(reason => setApplicationsError(reason?.details?.detail?.message || reason?.message || "Не удалось отозвать заявление.")); }} />
    <VisaInbox focusApplicationId={Number(searchParams.get("visa_application_id")) || null} />
    <SubstitutionInbox />
    {applicationDialog !== null ? <MyApplicationDialog key={applicationDialog} applicationId={applicationDialog === "new" ? null : applicationDialog} initialLocale={locale} onClose={() => {
      setApplicationDialog(null);
      if (searchParams.has("application_id")) {
        const params = new URLSearchParams(searchParams.toString());
        params.delete("application_id");
        router.replace(`${pathname}?${params.toString()}`, { scroll: false });
      }
    }} onSaved={() => { reloadApplications(); }} /> : null}
  </PositionCabinetSectionShell>;
}
