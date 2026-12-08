"use client";

import { useEffect, useState } from "react";
import { apiFetchJson } from "@/lib/api";

type EducationLevel = { code: string; name_ru: string };

export function useEducationLevels(enabled = true) {
  const [items, setItems] = useState<EducationLevel[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void apiFetchJson<{ items: EducationLevel[] }>("/api/ppr/education-levels?state=active")
      .then((response) => { if (active) { setItems(response.items ?? []); setError(""); } })
      .catch(() => { if (active) setError("Не удалось загрузить уровни образования. Обновите страницу."); });
    return () => { active = false; };
  }, [enabled]);
  return { items, error };
}

export function educationLevelOptions(items: EducationLevel[], current = "") {
  const names = [...new Set(items.map((item) => item.name_ru.trim()).filter(Boolean))];
  const options = names.map((name) => ({ value: name, label: name }));
  if (current && !names.includes(current)) {
    options.push({ value: current, label: `${current} (сохранённое значение)` });
  }
  return options;
}
