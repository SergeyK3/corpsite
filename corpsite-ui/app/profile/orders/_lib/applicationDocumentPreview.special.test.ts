import { describe, expect, it } from "vitest";
import { renderApplicationDocument } from "./applicationDocumentPreview";
import type { ApplicationSnapshot, PublishedApplicationTemplate } from "./myApplicationsApi.client";

const person = { fio: "Тестов Алексей Петрович", first_name: "Алексей", middle_name: "Петрович", last_name: "Тестов",
  document_forms_ru: {}, document_forms_kk: {}, position: { name: "Врач", name_kk: "Дәрігер", document_possessive_kk: "дәрігері" },
  org_unit: { unit_id: 1, name: "Отделение", name_kk: "Бөлімше" } };
const snapshot = { employee_id: 52, employee: person, director: person, director_assignment_id: 2,
  organization_ru: "Тестовая организация", organization_kk: "Сынақ ұйымы", organization_unit_id: 1 } as ApplicationSnapshot;
function template(type_code: string, body_ru: string, body_kk: string): PublishedApplicationTemplate {
  return { type_code, name_ru: "Тест", name_kk: "Сынақ", version_id: 1, version_number: 1,
    header_ru: "{{recipient_position}} {{organization_name}} {{recipient_full_name}} {{employee_full_name}} {{employee_position}} {{employee_department}}",
    header_kk: "{{recipient_position}} {{organization_name}} {{recipient_full_name}} {{employee_full_name}} {{employee_position}} {{employee_department}}",
    title_ru: "Заявление", title_kk: "Өтініш", body_ru, body_kk, signature_ru: "Подпись", signature_kk: "Қолы" };
}

describe("special application preview", () => {
  it.each(["25", "50"])("renders supplementary %s percent and distinct RU/KK grounds", percent => {
    const item = template("SUPPLEMENTARY_PAY.REQUEST", "{{effective_date}} {{supplementary_percent}} {{supplementary_basis}}",
      "{{effective_date}} {{supplementary_percent}} {{supplementary_basis}}");
    const details = { percent, basis_ru: "личное заявление", basis_kk: "жеке өтініш" };
    const ru = renderApplicationDocument(item, snapshot, "ru", "2027-07-01", "2027-07-01", null, null, details);
    const kk = renderApplicationDocument(item, snapshot, "kk", "2027-07-01", "2027-07-01", null, null, details);
    expect(ru.body).toBe(`01.07.2027 ${percent} личное заявление`);
    expect(kk.body).toBe(`01.07.2027 ${percent} жеке өтініш`);
    expect(ru.missing).toEqual([]);
    expect(kk.missing).toEqual([]);
  });

  it("renders certificate in both languages and leaves ordinary unpaid leave independent", () => {
    const childcare = template("LEAVE.CHILDCARE.REQUEST",
      "{{leave_start_date}} {{leave_end_date}} {{birth_certificate_date}} № {{birth_certificate_number}}",
      "{{leave_start_date}} {{leave_end_date}} {{birth_certificate_date}} № {{birth_certificate_number}}");
    const details = {birth_certificate_date: "2027-06-01", birth_certificate_number: "CERT-52"};
    for (const locale of ["ru", "kk"] as const) {
      const rendered = renderApplicationDocument(childcare, snapshot, locale, "2027-07-01", "2027-07-14", null, null, details);
      expect(rendered.body).toBe("01.07.2027 14.07.2027 01.06.2027 № CERT-52");
      expect(rendered.missing).toEqual([]);
      const unpaid = renderApplicationDocument(template("LEAVE.UNPAID.REQUEST", "{{leave_start_date}} {{leave_end_date}}",
        "{{leave_start_date}} {{leave_end_date}}"), snapshot, locale, "2027-07-01", "2027-07-14");
      expect(unpaid.missing).toEqual([]);
    }
  });
});
