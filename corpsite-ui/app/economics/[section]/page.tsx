import Link from "next/link";
import { notFound } from "next/navigation";
import TimesheetReviewQueue from "@/app/tasks/TimesheetReviewQueue";

const sections = [
  { id: "staffing", label: "Штатное расписание" },
  { id: "timesheets", label: "Табели" },
  { id: "tariffing", label: "Тарификация" },
  { id: "accounting", label: "Передача в бухгалтерию" },
  { id: "orders", label: "Кадровые приказы" },
  { id: "reports", label: "Отчёты" },
] as const;

export default async function EconomicsSectionPage({ params, searchParams }: {
  params: Promise<{ section: string }>;
  searchParams: Promise<{ view?: string }>;
}) {
  const { section } = await params;
  const { view } = await searchParams;
  const selected = sections.find((item) => item.id === section);
  if (!selected) notFound();
  const journal = view === "journal";
  return <main className="space-y-5" data-testid="economics-workspace">
    <header className="space-y-2">
      <h1 className="text-2xl font-semibold">Экономическое планирование</h1>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">Рабочее пространство отдела экономического планирования и анализа</p>
    </header>
    <nav aria-label="Разделы экономического планирования" className="flex flex-wrap gap-2 border-b border-zinc-200 pb-3 dark:border-zinc-800">
      {sections.map((item) => <Link key={item.id} href={`/economics/${item.id}`}
        aria-current={section === item.id ? "page" : undefined}
        className={`rounded-md px-3 py-2 text-sm ${section === item.id
          ? "bg-blue-700 text-white" : "bg-zinc-100 text-zinc-800 hover:bg-zinc-200 dark:bg-zinc-900 dark:text-zinc-200"}`}>
        {item.label}</Link>)}
    </nav>
    {section === "timesheets" ? <>
      <nav aria-label="Табели" className="flex flex-wrap gap-2">
        <Link href="/economics/timesheets" aria-current={!journal ? "page" : undefined}
          className={`rounded border px-3 py-2 text-sm ${!journal ? "border-blue-700 text-blue-700 dark:text-blue-300" : "border-zinc-300 dark:border-zinc-700"}`}>На согласовании</Link>
        <Link href="/economics/timesheets?view=journal" aria-current={journal ? "page" : undefined}
          className={`rounded border px-3 py-2 text-sm ${journal ? "border-blue-700 text-blue-700 dark:text-blue-300" : "border-zinc-300 dark:border-zinc-700"}`}>Журнал табелей</Link>
      </nav>
      <TimesheetReviewQueue role="economist" journal={journal} />
    </> : <section className="rounded-xl border border-zinc-200 bg-zinc-50 p-6 dark:border-zinc-800 dark:bg-zinc-900"
      aria-label={selected.label}>
      <h2 className="text-lg font-medium">{selected.label}</h2>
      <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">Раздел в разработке.</p>
    </section>}
  </main>;
}
