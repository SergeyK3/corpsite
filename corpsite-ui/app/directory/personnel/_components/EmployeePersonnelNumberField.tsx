"use client";

import * as React from "react";
import { fillEmployeePersonnelNumber, getEmployee } from "@/app/directory/employees/_lib/api.client";

type Props = {
  employeeId: string | null;
  canEdit: boolean;
  onSaved?: (value: string) => void;
};

export default function EmployeePersonnelNumberField({ employeeId, canEdit, onSaved }: Props) {
  const [current, setCurrent] = React.useState<string | null>(null);
  const [input, setInput] = React.useState("");
  const [loading, setLoading] = React.useState(false);
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!employeeId) return;
    let cancelled = false;
    setCurrent(null);
    setLoading(true);
    setError(null);
    void getEmployee(employeeId)
      .then((employee) => {
        if (!cancelled) {
          setCurrent(employee.personnel_number ?? null);
          setInput(employee.personnel_number ?? "");
        }
      })
      .catch(() => {
        if (!cancelled) setError("Не удалось загрузить табельный номер.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [employeeId]);

  if (!employeeId) return null;

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!employeeId || saving || !canEdit) return;
    const number = input.trim();
    if (!number) {
      setError("Укажите табельный номер.");
      return;
    }
    if (number === current) {
      setError("Укажите другой табельный номер.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const updated = await fillEmployeePersonnelNumber(employeeId, number);
      setCurrent(updated.personnel_number ?? null);
      setInput(updated.personnel_number ?? "");
      onSaved?.(updated.personnel_number ?? "");
    } catch (reason) {
      const status = (reason as { status?: number }).status;
      setError(status === 409
        ? "Карточка изменилась. Обновите страницу."
        : "Не удалось сохранить табельный номер.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-4 rounded-lg border border-zinc-200 p-3 text-sm dark:border-zinc-800" data-testid="employee-personnel-number">
      <div className="text-xs text-zinc-500">Табельный номер</div>
      <div className="mt-1 font-medium tabular-nums" data-testid="employee-personnel-number-value">
        {loading ? "Загрузка…" : current || "Не указан"}
      </div>
      {canEdit && !loading ? (
        <form onSubmit={(event) => void save(event)} className="mt-2 flex flex-wrap gap-2">
          <input
            type="text"
            inputMode="numeric"
            maxLength={64}
            value={input}
            onChange={(event) => setInput(event.target.value)}
            aria-label="Табельный номер"
            className="h-9 rounded-lg border border-zinc-300 bg-white px-3 tabular-nums dark:border-zinc-700 dark:bg-zinc-900"
          />
          <button type="submit" disabled={saving} className="h-9 rounded-lg bg-zinc-900 px-3 text-white disabled:opacity-50 dark:bg-zinc-100 dark:text-zinc-900">
            {saving ? "Сохранение…" : "Сохранить"}
          </button>
        </form>
      ) : null}
      {error ? <p role="alert" className="mt-2 text-red-700 dark:text-red-300">{error}</p> : null}
    </div>
  );
}
