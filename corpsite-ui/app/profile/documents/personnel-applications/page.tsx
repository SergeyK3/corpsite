import PositionCabinetSectionShell from "@/components/PositionCabinetSectionShell";
import PersonnelApplicationsTable from "@/components/PersonnelApplicationsTable";

export default function CabinetPersonnelApplicationsPage() {
  return <PositionCabinetSectionShell title="Кадровые заявки"><PersonnelApplicationsTable cabinet /></PositionCabinetSectionShell>;
}
