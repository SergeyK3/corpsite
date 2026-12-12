import { Suspense } from "react";
import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import PersonnelSummariesPageClient from "./PersonnelSummariesPageClient";

export default function PersonnelSummariesPage() {
  return <PositionCabinetSectionShell title="Кадровые сводки">
    <Suspense fallback={<p>Загрузка кадровой сводки…</p>}><PersonnelSummariesPageClient /></Suspense>
  </PositionCabinetSectionShell>;
}
