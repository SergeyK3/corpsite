"use client";

import type { PprCompositeReadResponse } from "../_lib/pprQueryTypes";
import {
  formatPprDate,
  hrRelationshipLabel,
  lifecycleStatusLabel,
} from "../_lib/pprCardPresentation";
import { deriveIntakeSurnameAlphabet } from "@/app/intake/_lib/intakePersonalFields";

type Props = {
  ppr: Pick<PprCompositeReadResponse, "general" | "materialization">;
  showPersonnelContext?: boolean;
  onEdit?: (field: "name" | "iin" | "birth_date") => void;
};

function Field({ label, value, onClick }: { label: string; value: string; onClick?: () => void }) {
  return (
    <div>
      <div className="text-xs text-zinc-500">{label}</div>
      {onClick ? <button type="button" onClick={onClick}
        className="mt-0.5 border-b border-dotted border-blue-600 text-left text-sm font-medium text-blue-800 hover:border-solid dark:text-blue-200"
        aria-label={`Изменить ${label}`}>{value || "—"}</button>
        : <div className="mt-0.5 text-sm font-medium text-zinc-900 dark:text-zinc-50">{value || "—"}</div>}
    </div>
  );
}

export default function PprCardGeneralSection({ ppr, showPersonnelContext = true, onEdit }: Props) {
  const g = ppr.general;
  const mat = ppr.materialization;
  const alphabet = deriveIntakeSurnameAlphabet(g.last_name);

  return (
    <div className="space-y-4">
      {showPersonnelContext && !onEdit ? <p className="text-xs text-zinc-500">
        Раздел доступен только для просмотра. Редактирование будет подключено на следующем этапе.
      </p> : null}
      {onEdit ? <p className="text-xs text-zinc-500">Нажмите на ФИО, ИИН или дату рождения, чтобы исправить значение.</p> : null}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="ФИО" value={g.full_name} onClick={onEdit ? () => onEdit("name") : undefined} />
        <Field label="Фамилия" value={g.last_name ?? ""} />
        <Field label="Имя" value={g.first_name ?? ""} />
        <Field label="Отчество" value={g.middle_name ?? ""} />
        <Field label="ИИН" value={g.iin ?? ""} onClick={onEdit ? () => onEdit("iin") : undefined} />
        <Field label="Дата рождения" value={formatPprDate(g.birth_date, "day")} onClick={onEdit ? () => onEdit("birth_date") : undefined} />
        <Field label="Алфавит" value={alphabet} />
        {showPersonnelContext ? <Field
          label="Статус личной карточки"
          value={lifecycleStatusLabel(mat.materialized, mat.lifecycle_state)}
        /> : null}
        {showPersonnelContext ? <Field label="Кадровая связь" value={hrRelationshipLabel(mat.hr_relationship_context)} /> : null}
      </div>
    </div>
  );
}
