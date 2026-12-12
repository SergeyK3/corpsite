"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { getPersonnelSummaryAvailability } from "../_lib/personnelSummaryApi.client";
import { getTestSurg1ReferenceAvailability } from "../_lib/testSurg1ReferenceApi.client";
import { apiFetchJson } from "@/lib/api";

const items = [
  { href: "/profile/documents", label: "Документы", id: "documents" },
  { href: "/profile/documents/personnel-applications", label: "Кадровые заявки", id: "applications" },
  { href: "/profile/documents/personnel-summaries", label: "Кадровые сводки", id: "summaries" },
  { href: "/profile/documents/schedule", label: "График", id: "schedule" },
  { href: "/profile/documents/timesheet", label: "Табель", id: "timesheet" },
] as const;

export default function DocumentsWorkspaceTabs() {
  const pathname = usePathname();
  const [available, setAvailable] = useState(false);
  const [summaryAvailable, setSummaryAvailable] = useState(false);
  useEffect(() => {
    let active = true;
    Promise.all([
      getPersonnelSummaryAvailability().catch(() => false),
      getTestSurg1ReferenceAvailability().catch(() => false),
      apiFetchJson<{ available: boolean }>("/directory/cabinet-personnel-applications/availability")
        .then(result => result.available).catch(() => false),
    ]).then(([summary, reference, applications]) => {
      if (active) { setSummaryAvailable(summary); setAvailable(summary || reference || applications); }
    });
    return () => { active = false; };
  }, [pathname]);
  if (!available) return null;
  const active = pathname.startsWith("/profile/documents/personnel-applications") ? "applications"
    : pathname.startsWith("/profile/documents/personnel-summaries") ? "summaries"
    : pathname.startsWith("/profile/documents/schedule") ? "schedule"
    : pathname.startsWith("/profile/documents/timesheet") || pathname.startsWith("/profile/documents/personnel-summary")
      ? "timesheet" : "documents";
  return <nav aria-label="Вкладки кабинета: документы, кадровые заявки, кадровые сводки, график и табель"
      className="mb-4 flex flex-wrap gap-2 border-b border-zinc-200 px-1 pb-2 dark:border-zinc-700">
    {items.filter(item => item.id !== "summaries" || summaryAvailable).map((item) => <Link key={item.id} href={item.href}
      aria-current={active === item.id ? "page" : undefined}
      className={`rounded-t-lg px-4 py-2 text-sm font-semibold ${active === item.id
        ? "bg-blue-700 text-white" : "bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-200"}`}>
      {item.label}
    </Link>)}
  </nav>;
}
