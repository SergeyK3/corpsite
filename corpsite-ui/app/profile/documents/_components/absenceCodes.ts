export type CodeLanguage = "ru" | "kk";

const kazakhDisplay: Record<string, string> = {
  "Б": "Ж/П", "О": "Е/Д", "ОТ": "Е/Д", "А": "Ә", "К": "І/С",
};

const kazakhInput: Record<string, string> = {
  "Ж/П": "Б", "Е/Д": "О", "Ә": "А", "Ә/Р": "А", "І": "К", "І/С": "К",
};

export function displayAbsenceCode(code: string | null, language: CodeLanguage): string | null {
  if (!code) return code;
  return language === "kk" ? kazakhDisplay[code] || code : code;
}

export function normalizeAbsenceCode(input: string): string | null {
  const value = input.trim().toLocaleUpperCase("ru-RU");
  return kazakhInput[value] || (new Set(["Б", "О", "ОТ", "А", "К", "ДО", "Н", "ПР"]).has(value) ? value : null);
}
