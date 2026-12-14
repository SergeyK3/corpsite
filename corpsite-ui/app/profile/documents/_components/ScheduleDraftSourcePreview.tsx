"use client";

import { displayAbsenceCode, type CodeLanguage } from "./absenceCodes";
import type { DraftMark, DraftPreview } from "./scheduleDraftApi.client";

const reasonText = {
  ru: {
    ambiguous: "Исходная клетка без ID назначения при нескольких назначениях.",
    empty: "Последний день предыдущего месяца пуст.",
    absence_or_empty: "Исходный код отсутствия или пустая клетка: часы не предлагаются.",
    invalid_hours: "Исходные часы не подходят для дневной клетки.",
  },
  kk: {
    ambiguous: "Бірнеше тағайындау бар, бастапқы ұяшықта тағайындау ID жоқ.",
    empty: "Өткен айдың соңғы күні бос.",
    absence_or_empty: "Бастапқы ұяшықта келмеу коды немесе бос мән бар: сағат ұсынылмайды.",
    invalid_hours: "Бастапқы сағат күндік ұяшыққа сай емес.",
  },
} as const;

function markText(mark: DraftMark | null | undefined, language: CodeLanguage): string {
  if (!mark) return "—";
  if (mark.absence_code) return displayAbsenceCode(mark.absence_code, language) || mark.absence_code;
  if (mark.hours != null) return String(mark.hours);
  return mark.shift_code || "—";
}

export default function ScheduleDraftSourcePreview({ preview, language }: {
  preview: DraftPreview; language: CodeLanguage;
}) {
  const skipped = new Map(preview.skipped.map((row) => [row.assignment_id, row]));
  const labels = language === "ru" ?
    { employee: "Сотрудник / назначение", source: "Исходная клетка", first: "Первые рабочие дни", saved: "сохранено",
      proposed: "предложено", manual: "вручную" } :
    { employee: "Қызметкер / тағайындау", source: "Бастапқы ұяшық", first: "Алғашқы жұмыс күндері", saved: "сақталған",
      proposed: "ұсынылған", manual: "қолмен" };
  return <div className="max-h-72 overflow-auto rounded border text-sm" data-testid="schedule-draft-source-preview">
    <table className="w-full border-collapse"><thead><tr>
      <th className="border p-1 text-left">{labels.employee}</th>
      <th className="border p-1 text-left">{labels.source}</th>
      <th className="border p-1 text-left">{labels.first}</th>
    </tr></thead><tbody>{preview.source_rows.map((row) => {
      const skip = skipped.get(row.assignment_id);
      return <tr key={row.assignment_id}>
        <td className="border p-1">{row.employee_name} · {row.position_name}</td>
        <td className="border p-1"><span data-testid={`draft-source-${row.assignment_id}`}>
          {row.source_date}: {markText(row.source, language)}</span>
          {skip && <span className="block text-amber-700">{reasonText[language][skip.reason_code] || skip.reason}</span>}
        </td>
        <td className="border p-1" data-testid={`draft-target-${row.assignment_id}`}>
          {row.first_days.map((day) => <span key={day.date} className="mr-3 inline-block">
            {day.date}: {markText(day, language)} ({labels[day.status]})
          </span>)}
        </td>
      </tr>;
    })}</tbody></table>
  </div>;
}
