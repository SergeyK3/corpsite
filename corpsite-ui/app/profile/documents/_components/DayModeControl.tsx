"use client";

export default function DayModeControl({ day, mode, disabled, onSelect, language = "ru" }: {
  day: string; mode: 0 | 1 | 2; disabled: boolean;
  onSelect: (mode: 0 | 1 | 2) => Promise<void>;
  language?: "ru" | "kk";
}) {
  const titles = language === "ru"
    ? ["День открыт для правок", "Утвердить текущие значения дня",
      "Скопировать предыдущий рабочий день и утвердить"]
    : ["Күн өңдеуге ашық", "Күннің ағымдағы мәндерін бекіту",
      "Алдыңғы жұмыс күнін көшіріп, бекіту"];
  return <div role="group" aria-label={`${language === "ru" ? "День утверждён" : "Күн бекітілді"} ${day}`}
    className="inline-flex rounded border border-white/50" data-testid={`day-mode-${day}`}>
    {([0, 1, 2] as const).map((value) =>
      <button key={value} type="button" disabled={disabled}
        aria-label={`${language === "ru" ? "Режим" : "Режим"} ${value} ${day}`}
        aria-pressed={mode === value} title={titles[value]}
        onClick={() => void onSelect(value)}
        className={`min-w-6 px-1 py-1 text-xs font-semibold disabled:opacity-50 ${mode === value
          ? value === 2 ? "bg-blue-400 text-black" : "bg-green-400 text-black"
          : "bg-zinc-700 text-white hover:bg-zinc-500"}`}>{value}</button>)}
  </div>;
}
