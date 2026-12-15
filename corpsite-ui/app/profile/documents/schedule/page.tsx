import MonthGridPageClient from "../_components/MonthGridPageClient";
import Link from "next/link";

export default function SchedulePage() {
  return <>
    <div className="mx-auto max-w-7xl px-4 pt-4">
      <Link href="/profile/documents/schedule/hir1-august" className="text-sm underline underline-offset-2">
        Архивный предпросмотр: «Хирургия 1», август 2026 (TEST)
      </Link>
    </div>
    <MonthGridPageClient kind="schedule" />
  </>;
}
