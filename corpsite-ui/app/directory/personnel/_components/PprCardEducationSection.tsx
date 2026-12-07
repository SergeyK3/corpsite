"use client";

import * as React from "react";

import type { PprEducationRecordResponse } from "../_lib/pprQueryTypes";
import { formatPersonnelDateRange } from "@/lib/personnelDateFormat";
import { educationKindLabel } from "../_lib/pprCardPresentation";
import { cardCompareColumns, compareCellValue } from "../self-change-review/CardRequestCompare";
import { SelfCardFileCell } from "@/app/profile/personal-card/_components/SelfCardProposalRow";
import type { ApprovedCardRecord } from "../_lib/pprQueryApi.client";
import { useEducationDocumentKinds, educationDocumentKindLabel } from "../_lib/educationDocumentKinds";
import DirectCardDocumentAction from "./DirectCardDocumentAction";

type Props = {
  active: PprEducationRecordResponse[];
  superseded: PprEducationRecordResponse[];
  voided: PprEducationRecordResponse[];
  approvedRecords?: ApprovedCardRecord[];
  directUpload?: { personId: number; onSaved: () => Promise<void> };
  onEditRecord?: (record: PprEducationRecordResponse) => void;
};

function EducationRecordCard({ record }: { record: PprEducationRecordResponse }) {
  return (
    <div className="rounded-lg border border-zinc-200 px-3 py-2 text-sm dark:border-zinc-800" data-testid={record.record_id != null ? `ppr-education-record-${record.record_id}` : undefined}>
      <div className="font-medium text-zinc-900 dark:text-zinc-50">
        {record.institution_name || "Учебное заведение не указано"}
      </div>
      <dl className="mt-2 grid gap-1 text-xs text-zinc-600 dark:text-zinc-400 sm:grid-cols-2">
        <div>
          <dt className="inline">Вид: </dt>
          <dd className="inline">{record.education_kind_name_ru || educationKindLabel(record.education_kind)}</dd>
        </div>
        {record.specialty ? (
          <div>
            <dt className="inline">Специальность: </dt>
            <dd className="inline">{record.specialty}</dd>
          </div>
        ) : null}
        {record.qualification ? (
          <div>
            <dt className="inline">Квалификация: </dt>
            <dd className="inline">{record.qualification}</dd>
          </div>
        ) : null}
        <div>
          <dt className="inline">Период: </dt>
          <dd className="inline">
            {formatPersonnelDateRange(record.started_at, record.completed_at, { precision: "year" })}
          </dd>
        </div>
        <div>
          <dt className="inline">Статус: </dt>
          <dd className="inline">{record.lifecycle_status}</dd>
        </div>
      </dl>
    </div>
  );
}

function CollapsibleGroup({
  title,
  records,
  defaultOpen = false,
}: {
  title: string;
  records: PprEducationRecordResponse[];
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
        <div className="space-y-2">
          {records.map((record) => (
            <EducationRecordCard key={record.record_id ?? `${record.institution_name}-${record.education_kind}`} record={record} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

export default function PprCardEducationSection({ active, superseded, voided, approvedRecords = [], onEditRecord, directUpload }: Props) {
  const documentKinds = useEducationDocumentKinds();
  if (active.length === 0 && superseded.length === 0 && voided.length === 0) {
    return <p className="text-sm text-zinc-500">Записи об образовании отсутствуют.</p>;
  }

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <h3 className="text-sm font-semibold text-zinc-800 dark:text-zinc-200">Действующие записи</h3>
        {active.length === 0 ? (
          <p className="text-sm text-zinc-500">Нет действующих записей.</p>
        ) : (
          <div className="overflow-x-auto"><table className="w-full min-w-[1150px] table-fixed text-left text-sm" aria-label="Записи об образовании кадровика">
            <thead className="bg-zinc-50 text-xs"><tr><th className="w-24 px-2 py-2">Версия</th>
              {cardCompareColumns.education.map((column) => <th key={column.key} className="px-2 py-2">{column.label}</th>)}
              <th className="w-48 px-2 py-2">Файл</th><th className="w-44 px-2 py-2">Статус документа</th>
              {onEditRecord ? <th className="w-32 px-2 py-2">Действия</th> : null}</tr></thead>
            <tbody>{active.map((record) => { const linked = approvedRecords.find((item) => item.record_id === record.record_id); const document = linked?.document;
              return <tr key={record.record_id ?? record.institution_name} data-testid={record.record_id != null ? `ppr-education-record-${record.record_id}` : undefined} className="border-t">
                <th scope="row" className="px-2 py-2 text-left">Сейчас</th>
                {cardCompareColumns.education.map((column) => { const value = column.key === "education_document"
                  ? educationDocumentKindLabel(documentKinds.items, record.education_document)
                  : compareCellValue("education", column, record as unknown as Record<string, unknown>);
                  return <td key={column.key} className="truncate px-2 py-2" title={value}>{value}</td>; })}
                <td className="px-2 py-2"><SelfCardFileCell document={document} />{directUpload && record.record_id != null &&
                  <DirectCardDocumentAction personId={directUpload.personId} section="education" recordId={record.record_id} onSaved={directUpload.onSaved} />}</td>
                <td className={`px-2 py-2 ${document ? "bg-lime-100/70 dark:bg-lime-950/35" : ""}`}>{record.control_list_document_checked === true ? "Сверено с документом" :
                  record.control_list_document_checked === false ? "Из контрольного списка · требует сверки с документом" : document ? linked?.direct_upload ? "Прикреплён кадровой службой" : "Одобрен кадровиком" : "Нет документа"}</td>
                {onEditRecord ? <td className="px-2 py-2">{record.record_id != null ? <button type="button" className="text-blue-700 underline dark:text-blue-300" onClick={() => onEditRecord(record)}>Редактировать</button> : null}</td> : null}
              </tr>; })}</tbody></table></div>
        )}
      </div>
      <CollapsibleGroup title="Заменённые записи" records={superseded} />
      <CollapsibleGroup title="Аннулированные записи" records={voided} />
    </div>
  );
}
