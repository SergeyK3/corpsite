export type CodeLanguage = "ru" | "kk";
export type AbsenceKind = "leave" | "sick" | "admin_leave" | "trip";

export const ABSENCE_CODES: Record<CodeLanguage, Record<AbsenceKind, string>> = {
  ru: { leave: "О", sick: "Б", admin_leave: "Обс", trip: "К" },
  kk: { leave: "ЕД", sick: "ЕЖ", admin_leave: "ЖСД", trip: "ІС" },
};

const kinds: Record<string, AbsenceKind> = {
  "О": "leave", "ОТ": "leave", "ЕД": "leave", "Е/Д": "leave",
  "Б": "sick", "ЕЖ": "sick", "Ж/П": "sick",
  "ОБС": "admin_leave", "ЖСД": "admin_leave", "А": "admin_leave", "ДО": "admin_leave",
  "К": "trip", "ІС": "trip", "І/С": "trip",
};
const legacyAdminTotalOnly = new Set(["А", "ДО", "Д", "Ә", "Ә/Р"]);
const otherAccepted = new Set(["Н", "ПР"]);

export function absenceKind(code: string | null | undefined): AbsenceKind | null {
  if (!code) return null;
  const normalized = code.trim().toLocaleUpperCase("ru-RU");
  return kinds[normalized] || (legacyAdminTotalOnly.has(normalized) ? "admin_leave" : null);
}

export function displayAbsenceCode(code: string | null | undefined, language: CodeLanguage): string | null {
  if (!code) return code ?? null;
  const normalized = code.trim().toLocaleUpperCase("ru-RU");
  if (legacyAdminTotalOnly.has(normalized)) return normalized === "А" && language === "kk" ? "Ә" : code.trim();
  const kind = absenceKind(code);
  return kind ? ABSENCE_CODES[language][kind] : code.trim();
}

export function normalizeAbsenceCode(input: string): string | null {
  const normalized = input.trim().toLocaleUpperCase("ru-RU");
  const kind = absenceKind(input);
  if (kind && !legacyAdminTotalOnly.has(normalized)) return kind === "admin_leave" ? "ОБС" : ABSENCE_CODES.ru[kind];
  return legacyAdminTotalOnly.has(normalized) && new Set(["А", "ДО"]).has(normalized) ? normalized :
    otherAccepted.has(normalized) ? normalized : null;
}
