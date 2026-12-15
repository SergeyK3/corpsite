"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { getPersonnelSummaryAvailability } from "../_lib/personnelSummaryApi.client";
import { getTestSurg1ReferenceAvailability } from "../_lib/testSurg1ReferenceApi.client";
import { DOCUMENT_MONTH_EVENT, readDocumentMonth } from "./documentMonth";

const items = [
  { href: "/profile/documents", label: "Документы", id: "documents" },
  { href: "/profile/documents/schedule", label: "График", id: "schedule" },
  { href: "/profile/documents/timesheet", label: "Табель", id: "timesheet" },
] as const;

export default function DocumentsWorkspaceTabs() {
  const pathname = usePathname();
  const [available, setAvailable] = useState(false);
  const [month, setMonth] = useState<string | null>(null);
  useEffect(() => {
    const sync = () => setMonth(readDocumentMonth());
    sync();
    window.addEventListener(DOCUMENT_MONTH_EVENT, sync);
    window.addEventListener("popstate", sync);
    return () => { window.removeEventListener(DOCUMENT_MONTH_EVENT, sync); window.removeEventListener("popstate", sync); };
  }, [pathname]);
  useEffect(() => {
    Promise.all([getPersonnelSummaryAvailability().catch(() => false),
      getTestSurg1ReferenceAvailability().catch(() => false)])
      .then(([cabinet, reference]) => setAvailable(cabinet || reference));
  }, []);
  if (!available) return null;
  const active = pathname.startsWith("/profile/documents/schedule") ? "schedule"
    : pathname.startsWith("/profile/documents/timesheet") || pathname.startsWith("/profile/documents/personnel-summary")
      ? "timesheet" : "documents";
  return <nav aria-label="Вкладки кабинета: документы, график и табель"
      className="mb-4 flex flex-wrap gap-2 border-b border-zinc-200 px-1 pb-2 dark:border-zinc-700">
    {items.map((item) => <Link key={item.id} href={month && item.id !== "documents" ? `${item.href}?month=${month}` : item.href}
      aria-current={active === item.id ? "page" : undefined}
      className={`rounded-t-lg px-4 py-2 text-sm font-semibold ${active === item.id
        ? "bg-blue-700 text-white" : "bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-200"}`}>
      {item.label}
    </Link>)}
  </nav>;
}
