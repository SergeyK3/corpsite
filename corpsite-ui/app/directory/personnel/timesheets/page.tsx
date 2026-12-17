import Link from "next/link";
import TimesheetReviewQueue from "@/app/tasks/TimesheetReviewQueue";

export default async function HrTimesheetsPage({ searchParams }: {
  searchParams: Promise<{ view?: string }>;
}) {
  const journal = (await searchParams).view === "journal";
  return <main className="mx-auto max-w-7xl space-y-4 p-4">
    <nav aria-label="Табели" className="flex gap-2">
      <Link href="/directory/personnel/timesheets" aria-current={!journal ? "page" : undefined}
        className="rounded border px-3 py-2">На согласовании</Link>
      <Link href="/directory/personnel/timesheets?view=journal" aria-current={journal ? "page" : undefined}
        className="rounded border px-3 py-2">Журнал табелей</Link>
    </nav>
    <TimesheetReviewQueue role="hr" journal={journal} />
  </main>;
}
