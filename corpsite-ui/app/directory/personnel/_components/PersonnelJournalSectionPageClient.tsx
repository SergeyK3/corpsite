"use client";

import { useRouter, useSearchParams } from "next/navigation";

import WorkspaceSectionTabs from "@/components/WorkspaceSectionTabs";
import { useCurrentUser } from "@/lib/currentUser";
import { canSeeHrProcessesNav } from "@/lib/personnelNav";
import PersonnelJournalPageClient from "./PersonnelJournalPageClient";
import PersonnelJournalDashboards from "./PersonnelJournalDashboards";
import PersonnelTypeHeadcountReport from "./PersonnelTypeHeadcountReport";
import PersonnelApplicationsTable from "@/components/PersonnelApplicationsTable";

const SECTIONS = [
  { id: "applications", label: "Заявки" },
  { id: "journal", label: "Журнал" },
  { id: "reports", label: "Отчёты" },
  { id: "dashboards", label: "Дашборды" },
] as const;

export default function PersonnelJournalSectionPageClient() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const canSeeReport = canSeeHrProcessesNav(useCurrentUser());
  const requestedSection = searchParams.get("view");
  const activeSection = canSeeReport && (requestedSection === "reports" || requestedSection === "dashboards")
    ? requestedSection : requestedSection === "journal" ? "journal" : "applications";

  function selectSection(sectionId: string) {
    const params = new URLSearchParams(searchParams.toString());
    if (sectionId === "reports" || sectionId === "dashboards" || sectionId === "journal") params.set("view", sectionId);
    else params.delete("view");
    const query = params.toString();
    router.replace(`/directory/personnel/journal${query ? `?${query}` : ""}`);
  }

  return <div>
    <WorkspaceSectionTabs
      ariaLabel="Подразделы кадрового журнала"
      sections={canSeeReport ? SECTIONS : SECTIONS.slice(0, 2)}
      activeSectionId={activeSection}
      onSelect={selectSection}
    />
    {activeSection === "reports" ? <PersonnelTypeHeadcountReport />
      : activeSection === "dashboards" ? <PersonnelJournalDashboards />
      : activeSection === "applications" ? <PersonnelApplicationsTable />
      : <PersonnelJournalPageClient />}
  </div>;
}
