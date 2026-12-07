"use client";

import {
  formatIntakeAcademicDegreeDateCell,
  formatIntakeAwardDateCell,
  intakeAdditionalCellValue,
  normalizeIntakeAcademicDegreeEntry,
  normalizeIntakeAcademicTitleEntry,
  normalizeIntakeAwardEntry,
  normalizeIntakeForeignLanguageEntry,
  resolveIntakeAcademicDegreeDisplay,
  resolveIntakeAcademicTitleDisplay,
  resolveIntakeAwardCategoryDisplay,
  resolveIntakeAwardNameDisplay,
  resolveIntakeForeignLanguageDisplay,
} from "@/app/intake/_lib/intakeAdditional";
import type {
  PprAdditionalAcademicDegreeResponse,
  PprAdditionalAcademicTitleResponse,
  PprAdditionalAwardResponse,
  PprAdditionalForeignLanguageResponse,
  PprQualificationCategoryRecordResponse,
  PprAdditionalProfileResponse,
} from "../_lib/pprQueryTypes";
import PprAdditionalStatusFactsEditor from "./PprAdditionalStatusFactsEditor";
import { cardCompareColumns, compareCellValue } from "../self-change-review/CardRequestCompare";
import { SelfCardFileCell } from "@/app/profile/personal-card/_components/SelfCardProposalRow";
import type { ApprovedCardRecord } from "../_lib/pprQueryApi.client";
import { CardCertificateDetails, groupCategoryCertificates, type CardCertificate } from "./PprCardCertificatesSection";
import DirectCardDocumentAction from "./DirectCardDocumentAction";

type Props = {
  additional: PprAdditionalProfileResponse;
  mode?: "languages" | "category" | "awards" | "notes" | "additional";
  personId?: number;
  editableStatusFacts?: boolean;
  showStatusFacts?: boolean;
  onStatusFactsSaved?: () => void;
  approvedCategoryRecords?: ApprovedCardRecord[];
  certificates?: CardCertificate[];
  certificatesError?: string | null;
  directUpload?: { personId: number; onSaved: () => Promise<void> };
};

function EmptyRecordsMessage({ label }: { label: string }) {
  return <p className="text-sm text-zinc-500">{label}: записей пока нет.</p>;
}

function ForeignLanguagesBlock({
  items,
  declaredEmpty,
}: {
  items: PprAdditionalForeignLanguageResponse[];
  declaredEmpty: boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
      <table className="min-w-full divide-y divide-zinc-200 dark:divide-zinc-800" data-testid="ppr-additional-languages-table">
        <thead className="bg-zinc-50 dark:bg-zinc-900/60">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Язык</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">
              Уровень владения
            </th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Действия</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => {
            const normalized = normalizeIntakeForeignLanguageEntry(item);
            return (
              <tr key={`ppr-language-${index}`} data-testid={`ppr-additional-language-row-${index}`}>
                <td className="break-words px-3 py-2 text-sm">{resolveIntakeForeignLanguageDisplay(normalized.language)}</td>
                <td className="break-words px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.proficiency)}</td>
                <td className="px-3 py-2 text-sm">—</td>
              </tr>
            );
          })}
          {items.length === 0 && <tr><td colSpan={3} className="px-3 py-3 text-sm text-zinc-500">{declaredEmpty ? "Иностранные языки: нет сведений." : "Иностранные языки: записей пока нет."}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function AwardsBlock({
  items,
  declaredEmpty,
}: {
  items: PprAdditionalAwardResponse[];
  declaredEmpty: boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
      <table className="min-w-full divide-y divide-zinc-200 dark:divide-zinc-800" data-testid="ppr-additional-awards-table">
        <thead className="bg-zinc-50 dark:bg-zinc-900/60">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">
              Название награды
            </th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Кем выдана</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Дата</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">№ документа</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Действия</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => {
            const normalized = normalizeIntakeAwardEntry(item);
            return (
              <tr key={`ppr-award-${index}`} data-testid={`ppr-additional-award-row-${index}`}>
                <td className="break-words px-3 py-2 text-sm">
                  <div>{resolveIntakeAwardNameDisplay(normalized)}</div>
                  {normalized.category ? (
                    <div className="mt-0.5 text-xs text-zinc-500">{resolveIntakeAwardCategoryDisplay(normalized)}</div>
                  ) : null}
                </td>
                <td className="break-words px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.issued_by)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-sm">{formatIntakeAwardDateCell(normalized.awarded_at)}</td>
                <td className="break-words px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.document_number)}</td>
                <td className="px-3 py-2 text-sm">—</td>
              </tr>
            );
          })}
          {items.length === 0 && <tr><td colSpan={5} className="px-3 py-3 text-sm text-zinc-500">{declaredEmpty ? "Награды: нет сведений." : "Награды: записей пока нет."}</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

function AcademicDegreesBlock({
  items,
  declaredEmpty,
}: {
  items: PprAdditionalAcademicDegreeResponse[];
  declaredEmpty: boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
      <table
        className="min-w-full divide-y divide-zinc-200 dark:divide-zinc-800"
        data-testid="ppr-additional-degrees-table"
      >
        <thead className="bg-zinc-50 dark:bg-zinc-900/60">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Степень</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">
              Область наук
            </th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Дата</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">
              № документа
            </th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={4} className="px-3 py-3 text-sm text-zinc-500">{declaredEmpty ? "Учёные степени: нет сведений." : "Учёные степени: записей пока нет."}</td></tr>}
          {items.map((item, index) => {
            const normalized = normalizeIntakeAcademicDegreeEntry({
              ...item,
              label: item.label ?? undefined,
              degree_type: item.degree_type ?? undefined,
            });
            return (
              <tr key={`ppr-degree-${index}`} data-testid={`ppr-additional-degree-row-${index}`}>
                <td className="px-3 py-2 text-sm">{resolveIntakeAcademicDegreeDisplay(normalized)}</td>
                <td className="px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.field_of_science)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-sm">
                  {formatIntakeAcademicDegreeDateCell(normalized.completed_at)}
                </td>
                <td className="px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.document_number)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function AcademicTitlesBlock({
  items,
  declaredEmpty,
}: {
  items: PprAdditionalAcademicTitleResponse[];
  declaredEmpty: boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
      <table
        className="min-w-full divide-y divide-zinc-200 dark:divide-zinc-800"
        data-testid="ppr-additional-titles-table"
      >
        <thead className="bg-zinc-50 dark:bg-zinc-900/60">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Звание</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">
              Область наук
            </th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Дата</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">
              № документа
            </th>
          </tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={4} className="px-3 py-3 text-sm text-zinc-500">{declaredEmpty ? "Учёные звания: нет сведений." : "Учёные звания: записей пока нет."}</td></tr>}
          {items.map((item, index) => {
            const normalized = normalizeIntakeAcademicTitleEntry({
              ...item,
              label: item.label ?? undefined,
              degree_type: item.degree_type ?? undefined,
            });
            return (
              <tr key={`ppr-title-${index}`} data-testid={`ppr-additional-title-row-${index}`}>
                <td className="px-3 py-2 text-sm">{resolveIntakeAcademicTitleDisplay(normalized)}</td>
                <td className="px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.field_of_science)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-sm">
                  {formatIntakeAcademicDegreeDateCell(normalized.completed_at)}
                </td>
                <td className="px-3 py-2 text-sm">{intakeAdditionalCellValue(normalized.document_number)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function SourceNoteHint({ value }: { value?: string | null }) {
  if (!value) return null;
  return <aside className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100" data-testid="ppr-additional-source-note-hint">
    <span className="font-medium">Исходный текст из импорта — подсказка кадровику:</span>{" "}{value}
  </aside>;
}

function StatusFactsBlock({ additional }: { additional: PprAdditionalProfileResponse }) {
  const pension = additional.status_facts.filter((fact) => fact.fact_kind === "PENSION");
  const disability = additional.status_facts.filter((fact) => fact.fact_kind === "DISABILITY");
  return (
    <div className="space-y-5" data-testid="ppr-status-facts-table">
      <SourceNoteHint value={additional.source_note_hint} />
      <div className="space-y-2"><h4 className="text-sm font-semibold">Пенсионный статус</h4><div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800"><table className="min-w-full divide-y divide-zinc-200 dark:divide-zinc-800">
        <thead className="bg-zinc-50 dark:bg-zinc-900/60">
          <tr>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Вид</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Дата установления</th>
            <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Статус проверки</th>
          </tr>
        </thead>
        <tbody>
          {pension.length === 0 ? <tr><td colSpan={3} className="px-3 py-2 text-sm text-zinc-500">Записей пока нет.</td></tr> : pension.map((fact) => (
            <tr key={fact.status_fact_id} data-testid={`ppr-status-fact-${fact.status_fact_id}`}>
              <td className="px-3 py-2 text-sm">{fact.pension_kind === "AGE" ? "По возрасту" : fact.pension_kind === "SERVICE" ? "За выслугу лет" : "Не указан"}</td>
              <td className="whitespace-nowrap px-3 py-2 text-sm">{fact.effective_date || "Не указана"}</td>
              <td className="px-3 py-2 text-sm">{fact.review_status === "AUTO_READY" ? "Готово к согласованию" : "Требуется ручная проверка"}</td>
            </tr>
          ))}
        </tbody>
      </table></div></div>
      <div className="space-y-2"><h4 className="text-sm font-semibold">Инвалидность</h4><div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800"><table className="min-w-full divide-y divide-zinc-200 dark:divide-zinc-800">
        <thead className="bg-zinc-50 dark:bg-zinc-900/60"><tr>
          <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Группа</th>
          <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Дата установления</th>
          <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Код заболевания по МКБ-10</th>
          <th className="px-3 py-2 text-left text-xs font-semibold uppercase tracking-wide text-zinc-500">Статус проверки</th>
        </tr></thead>
        <tbody>{disability.length === 0 ? <tr><td colSpan={4} className="px-3 py-2 text-sm text-zinc-500">Записей пока нет.</td></tr> : disability.map((fact) => <tr key={fact.status_fact_id} data-testid={`ppr-status-fact-${fact.status_fact_id}`}>
          <td className="px-3 py-2 text-sm">{fact.disability_group || "Не указана"}</td><td className="px-3 py-2 text-sm">{fact.effective_date || "Не указана"}</td><td className="px-3 py-2 text-sm">{fact.icd10_code || "Не указан"}</td><td className="px-3 py-2 text-sm">{fact.review_status === "AUTO_READY" ? "Готово к согласованию" : "Требуется ручная проверка"}</td>
        </tr>)}</tbody>
      </table></div></div>
    </div>
  );
}

function QualificationCategoriesBlock({ items, approvedRecords = [], certificates = [], certificatesError, directUpload }: { items: PprQualificationCategoryRecordResponse[]; approvedRecords?: ApprovedCardRecord[]; certificates?: CardCertificate[]; certificatesError?: string | null; directUpload?: Props["directUpload"] }) {
  const grouped = groupCategoryCertificates(items, certificates);
  if (items.length === 0 && grouped.unmatched.length === 0) return <>{certificatesError ? <p role="alert">{certificatesError}</p> : null}<EmptyRecordsMessage label="Категория" /></>;
  return (
    <div className="space-y-3">
    {certificatesError ? <p role="alert" className="text-sm text-red-700">{certificatesError}</p> : null}
    {items.length ? <div className="overflow-x-auto rounded-xl border border-zinc-200 dark:border-zinc-800">
      <table className="w-full min-w-[1150px] table-fixed divide-y divide-zinc-200 text-left text-sm dark:divide-zinc-800" data-testid="ppr-qualification-categories-table">
        <thead className="bg-zinc-50 dark:bg-zinc-900/60"><tr>
          <th className="w-24 px-2 py-2">Версия</th>
          {cardCompareColumns.category.map((column) => <th key={column.key} className="px-2 py-2">{column.label}</th>)}
          <th className="w-64 px-2 py-2">Сертификат категории</th>
          <th className="w-48 px-2 py-2">Файл</th><th className="w-44 px-2 py-2">Статус документа</th>
        </tr></thead>
        <tbody>{items.map((item, index) => { const linked = approvedRecords.find((entry) => entry.record_id === index + 1); const document = linked?.document;
          return <tr key={`ppr-category-${index}`} data-testid={`ppr-qualification-category-row-${index}`} className="border-t">
            <th scope="row" className="px-2 py-2 text-left">Сейчас</th>
            {cardCompareColumns.category.map((column) => { const value = compareCellValue("category", column, item as unknown as Record<string, unknown>);
              const categoryLabel = item.category === "second" ? "Вторая категория" : item.category === "first" ? "Первая категория" : item.category === "highest" ? "Высшая категория" : `${value} категория`;
              return <td key={column.key} className="truncate px-2 py-2" title={value}>{column.key === "category" ? `${categoryLabel} · ${item.specialty}` : value}</td>; })}
            <td className="px-2 py-2">{grouped.linked.get(index)?.length ? grouped.linked.get(index)!.map((certificate) =>
              <CardCertificateDetails key={certificate.document_id} item={certificate} context="category" />) : "—"}</td>
            <td className="px-2 py-2"><SelfCardFileCell document={document} />{directUpload &&
              <DirectCardDocumentAction personId={directUpload.personId} section="category" recordId={index + 1} onSaved={directUpload.onSaved} />}</td>
            <td className={`px-2 py-2 ${document ? "bg-lime-100/70 dark:bg-lime-950/35" : ""}`}>{item.control_list_document_checked === true ? "Сверено с документом" :
              item.control_list_document_checked === false ? "Требует сверки с документом" : document ? linked?.direct_upload ? "Прикреплён кадровой службой" : "Одобрен кадровиком" : "Нет документа"}</td>
          </tr>; })}</tbody>
      </table></div> : <EmptyRecordsMessage label="Категория" />}
      {grouped.unmatched.length ? <div className="rounded border border-amber-300 p-3 text-sm">
        <p className="font-medium">Сертификаты без однозначной связи с категорией — сверьте исходный документ.</p>
        {grouped.unmatched.map((certificate) => <CardCertificateDetails key={certificate.document_id} item={certificate} context="category" />)}
      </div> : null}
    </div>
  );
}

export default function PprCardAdditionalSection({ additional, mode = "additional", personId, editableStatusFacts = false, showStatusFacts = true, onStatusFactsSaved, approvedCategoryRecords = [], certificates = [], certificatesError, directUpload }: Props) {
  if (mode === "languages") {
    return (
      <div className="space-y-3" data-testid="ppr-foreign-languages-section">
        <ForeignLanguagesBlock items={additional.foreign_languages} declaredEmpty={additional.foreign_languages_none} />
      </div>
    );
  }
  if (mode === "category") {
    return <QualificationCategoriesBlock items={additional.qualification_categories ?? []} approvedRecords={approvedCategoryRecords} certificates={certificates} certificatesError={certificatesError} directUpload={directUpload} />;
  }
  if (mode === "awards") {
    return <AwardsBlock items={additional.awards} declaredEmpty={additional.awards_none} />;
  }
  if (mode === "notes") {
    return <StatusFactsBlock additional={additional} />;
  }
  return (
    <div className="space-y-8" data-testid="ppr-additional-section">
      {showStatusFacts ? <section className="space-y-3 print:hidden" data-testid="ppr-additional-status-facts-block">
        <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-50">Примечание</h3>
        {editableStatusFacts && personId && onStatusFactsSaved ? <><SourceNoteHint value={additional.source_note_hint} /><PprAdditionalStatusFactsEditor personId={personId} facts={additional.status_facts} onSaved={onStatusFactsSaved} /></> : <StatusFactsBlock additional={additional} />}
      </section> : null}

      <section className="space-y-3" data-testid="ppr-additional-awards-block">
        <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-50">Награды</h3>
        <AwardsBlock items={additional.awards} declaredEmpty={additional.awards_none} />
      </section>

      <section className="space-y-3" data-testid="ppr-additional-degrees-block">
        <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-50">Учёные степени</h3>
        <AcademicDegreesBlock items={additional.academic_degrees} declaredEmpty={additional.academic_degrees_none} />
      </section>

      <section className="space-y-3" data-testid="ppr-additional-titles-block">
        <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-50">Учёные звания</h3>
        <AcademicTitlesBlock items={additional.academic_titles} declaredEmpty={additional.academic_titles_none} />
      </section>
    </div>
  );
}
