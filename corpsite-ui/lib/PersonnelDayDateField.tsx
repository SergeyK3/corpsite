"use client";

import * as React from "react";

import {
  formatPersonnelDayDateForDisplay,
  parsePersonnelDayDateInput,
  PERSONNEL_DAY_DATE_PLACEHOLDER,
  validatePersonnelDayDateInput,
  type PersonnelDayDateMode,
} from "@/lib/personnelDayDate";

export type PersonnelDayDateFieldProps = {
  label?: string;
  value: string;
  onChange: (value: string) => void;
  readOnly?: boolean;
  required?: boolean;
  testId?: string;
  fieldName?: string;
  mode?: PersonnelDayDateMode;
  className?: string;
  inputClassName?: string;
};

export default function PersonnelDayDateField({
  label,
  value,
  onChange,
  readOnly = false,
  required = false,
  testId,
  fieldName,
  mode = "document",
  className = "block",
  inputClassName = "mt-1 w-full rounded-lg border bg-white px-3 py-2 text-sm read-only:bg-zinc-50 dark:bg-zinc-950 dark:read-only:bg-zinc-900",
}: PersonnelDayDateFieldProps) {
  const [focused, setFocused] = React.useState(false);
  const [draft, setDraft] = React.useState("");
  const textRef = React.useRef<HTMLInputElement>(null);
  const caretDigits = React.useRef<number | null>(null);
  const pickerRef = React.useRef<HTMLInputElement>(null);
  const display = formatPersonnelDayDateForDisplay(value, mode);
  const hint = validatePersonnelDayDateInput(value, mode);
  const template = "ДД.ММ.ГГГГ";
  const slots = [0, 1, 3, 4, 6, 7, 8, 9];
  const mask = (text: string) => {
    if (/^[\dД]{2}\.[\dМ]{2}\.[\dГ]{4}$/.test(text)) return text;
    const result = template.split("");
    const digits = text.replace(/\D/g, "").slice(0, 8);
    if (/^\d{4} \(уточните дату\)$/.test(text)) {
      for (let index = 0; index < 4; index += 1) result[slots[index + 4]] = digits[index];
    } else {
      for (let index = 0; index < digits.length; index += 1) result[slots[index]] = digits[index];
    }
    return result.join("");
  };
  const commit = (next: string, position: number) => {
    caretDigits.current = position;
    setDraft(next);
    const raw = next.replace(/[ДМГ]/g, "");
    onChange(/\d/.test(raw) ? parsePersonnelDayDateInput(raw) : "");
  };

  React.useEffect(() => {
    if (!focused) setDraft(display);
  }, [display, focused]);

  React.useLayoutEffect(() => {
    const digitsBefore = caretDigits.current;
    if (!focused || digitsBefore === null || !textRef.current) return;
    caretDigits.current = null;
    textRef.current.setSelectionRange(digitsBefore, digitsBefore);
  }, [draft, focused]);

  return (
    <label className={className}>
      {label ? (
        <span className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
          {label}
          {required ? " *" : ""}
        </span>
      ) : null}
      <span className="relative mt-1 block">
        <input
          ref={textRef}
          type="text"
          inputMode="numeric"
          value={focused ? draft : mask(display)}
          readOnly={readOnly}
          data-testid={testId}
          data-date-field={fieldName}
          aria-invalid={Boolean(hint) || undefined}
          placeholder={PERSONNEL_DAY_DATE_PLACEHOLDER}
          onFocus={() => {
            setDraft(mask(display));
            setFocused(true);
            if (!value) caretDigits.current = 0;
          }}
          onClick={(event) => {
            if (!value) event.currentTarget.setSelectionRange(0, 0);
          }}
          onBlur={() => {
            setFocused(false);
          }}
          onKeyDown={(event) => {
            if (event.ctrlKey || event.metaKey || event.altKey) return;
            const current = mask(draft);
            const start = event.currentTarget.selectionStart ?? 0;
            const end = event.currentTarget.selectionEnd ?? start;
            if (/^\d$/.test(event.key)) {
              event.preventDefault();
              const slot = slots.find((position) => position >= start);
              if (slot === undefined) return;
              const next = current.split("");
              for (const position of slots) if (position >= start && position < end) next[position] = template[position];
              next[slot] = event.key;
              commit(next.join(""), slots.find((position) => position > slot) ?? 10);
            } else if (event.key === "Backspace" || event.key === "Delete") {
              event.preventDefault();
              const positions = start < end ? slots.filter((position) => position >= start && position < end)
                : [event.key === "Backspace" ? [...slots].reverse().find((position) => position < start)
                  : slots.find((position) => position >= start)].filter((position): position is number => position !== undefined);
              if (!positions.length) return;
              const next = current.split("");
              for (const position of positions) next[position] = template[position];
              commit(next.join(""), positions[0]);
            } else if (event.key.length === 1) event.preventDefault();
          }}
          onChange={(e) => {
            const before = (e.target.value.slice(0, e.target.selectionStart ?? e.target.value.length).match(/\d/g) ?? []).length;
            commit(mask(e.target.value), slots[before] ?? 10);
          }}
          onPaste={(event) => {
            const pasted = event.clipboardData.getData("text").trim();
            if (!/^\d{1,2}\.\d{1,2}\.\d{4}$/.test(pasted) && !/^\d{8}$/.test(pasted)) return;
            event.preventDefault();
            commit(mask(pasted), 10);
          }}
          className={`${inputClassName} pr-11 ${
            hint
              ? "border-red-500 text-red-900 dark:border-red-500 dark:text-red-200"
              : "border-zinc-300 dark:border-zinc-700"
          }`}
        />
        {!readOnly ? <>
          <button
            type="button"
            aria-label={label ? `Открыть календарь для ${label}` : "Открыть календарь"}
            className="absolute right-1 top-1/2 -translate-y-1/2 rounded p-2 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 dark:hover:bg-zinc-800 dark:hover:text-zinc-100"
            onClick={() => {
              try { pickerRef.current?.showPicker?.(); } catch { pickerRef.current?.focus(); }
            }}
          >
            <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 fill-none stroke-current" strokeWidth="2"><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></svg>
          </button>
          <input
            ref={pickerRef}
            type="date"
            tabIndex={-1}
            aria-hidden="true"
            value={hint ? "" : value}
            onChange={(event) => onChange(event.target.value)}
            className="pointer-events-none absolute h-px w-px opacity-0"
          />
        </> : null}
      </span>
        {hint ? (
        <span
          className="mt-1 block text-xs text-amber-700 dark:text-amber-300"
          data-testid={testId ? `${testId}-hint` : undefined}
        >
          {hint}
        </span>
      ) : null}
    </label>
  );
}

export function focusPersonnelDayDateField(container: Element, fieldName: string): void {
  container.querySelector<HTMLInputElement>(`[data-date-field="${fieldName}"]`)?.focus();
}
