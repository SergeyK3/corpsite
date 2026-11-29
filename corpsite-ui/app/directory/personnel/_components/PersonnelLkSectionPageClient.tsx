"use client";

import { useSearchParams } from "next/navigation";

import PersonnelLkPageClient from "./PersonnelLkPageClient";
import PersonnelLkSubNav from "./PersonnelLkSubNav";
import PersonnelSummaryPageClient from "./PersonnelSummaryPageClient";
import SelfChangeReviewClient from "../self-change-review/SelfChangeReviewClient";

export default function PersonnelLkSectionPageClient() {
  const searchParams = useSearchParams();
  const reportsOpen = searchParams.get("view") === "reports";
  const requestsOpen = searchParams.get("view") === "requests";

  return <div className="space-y-3">
    <PersonnelLkSubNav activeTab={requestsOpen ? "requests" : reportsOpen ? "reports" : "list"} />
    {requestsOpen ? <SelfChangeReviewClient /> : reportsOpen ? <PersonnelSummaryPageClient /> : <PersonnelLkPageClient />}
  </div>;
}
