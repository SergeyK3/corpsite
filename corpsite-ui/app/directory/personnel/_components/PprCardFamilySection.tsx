"use client";

import * as React from "react";

import type { PprRelativeRecordResponse } from "../_lib/pprQueryTypes";
import { formatPprDate, relationshipTypeLabel } from "../_lib/pprCardPresentation";
import PersonnelCardTable from "./PersonnelCardTable";

type Props = {
  active: PprRelativeRecordResponse[];
  superseded: PprRelativeRecordResponse[];
  voided: PprRelativeRecordResponse[];
  showActive?: boolean;
};

function RelativeRecordTable({ records }: { records: PprRelativeRecordResponse[] }) {
  return <PersonnelCardTable columns={["ФИО", "Степень родства", "Дата рождения", "Место рождения", "Организация", "Адрес", "Примечание", "Статус"]}
    rows={records.map((record, index) => ({ key: record.record_id ?? index,
      cells: [record.full_name, record.relationship_label || relationshipTypeLabel(record.relationship_type),
        record.birth_date ? formatPprDate(record.birth_date, "day") : "—", record.birth_place || "—",
        record.organization_name || "—", record.residence_address || "—", record.notes || "—", record.lifecycle_status],
    }))} empty="Нет записей." actionColumn={false} testId="ppr-relatives-table" />;
}

function CollapsibleGroup({
  title,
  records,
  defaultOpen = false,
}: {
  title: string;
  records: PprRelativeRecordResponse[];
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = React.useState(defaultOpen);
  if (records.length === 0) return null;
  return (
    <div className="space-y-2">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="text-sm font-medium text-zinc-700 underline-offset-2 hover:underline dark:text-zinc-300"
        aria-expanded={open}
      >
        {title} ({records.length})
      </button>
      {open ? (
          <RelativeRecordTable records={records} />
      ) : null}
    </div>
  );
}

export default function PprCardFamilySection({ active, superseded, voided, showActive = true }: Props) {
  return (
    <div className="space-y-4">
      {showActive && <div className="space-y-2">
        <h3 className="text-sm font-semibold text-zinc-800 dark:text-zinc-200">Действующие записи</h3>
        <RelativeRecordTable records={active} />
      </div>}
      <CollapsibleGroup title="Заменённые записи" records={superseded} />
      <CollapsibleGroup title="Аннулированные записи" records={voided} />
    </div>
  );
}
