"use client";

import { useEffect, useState } from "react";
import { apiFetchJson } from "@/lib/api";

export type EducationDocumentKind = {
  code: string;
  name_ru: string;
  is_active: boolean;
};

export function useEducationDocumentKinds(enabled = true) {
  const [items, setItems] = useState<EducationDocumentKind[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void apiFetchJson<{ items: EducationDocumentKind[]; schema_ready: boolean }>("/api/ppr/document-kinds?state=all")
      .then((response) => {
        if (response.schema_ready === false) throw new Error("Справочник не подготовлен.");
        if (active) { setItems(response.items ?? []); setError(""); }
      })
      .catch(() => { if (active) setError("Не удалось загрузить виды документов об образовании. Обновите страницу."); });
    return () => { active = false; };
  }, [enabled]);
  return { items, error };
}

export function educationDocumentKindOptions(items: EducationDocumentKind[], current = "") {
  const options = items.filter((item) => item.is_active).map((item) => ({ value: item.code, label: item.name_ru }));
  if (current && !options.some((option) => option.value === current)) {
    const inactive = items.find((item) => item.code === current);
    options.push({
      value: current,
      label: inactive ? `${inactive.name_ru} (неактивно)` : `${current} (сохранённое значение)`,
    });
  }
  return options;
}

export function educationDocumentKindLabel(items: EducationDocumentKind[], value: unknown) {
  const current = String(value ?? "").trim();
  if (!current) return "—";
  return items.find((item) => item.code === current)?.name_ru || current;
}
