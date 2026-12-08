import { describe, expect, it } from "vitest";
import { renderApplicationDocument } from "./applicationDocumentPreview";
import type { ApplicationSnapshot, PublishedApplicationTemplate } from "./myApplicationsApi.client";

const person = { fio: "Тестов Айдар Ерланович", first_name: "Айдар", middle_name: "Ерланович", last_name: "Тестов",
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

describe("record change application render", () => {
  it.each([
    ["EDUCATION_INFORMATION_CHANGE.REQUEST", "{{effective_date}} {{education_level_ru}} {{education_specialty_ru}} {{education_document_kind_ru}} {{education_document_number}} {{education_document_date}}",
      "{{effective_date}} {{education_level_kk}} {{education_specialty_kk}} {{education_document_kind_kk}} {{education_document_number}} {{education_document_date}}",
      {education_level_ru:"высшее",education_level_kk:"жоғары",education_specialty_ru:"Терапия",education_specialty_kk:"Терапия",education_document_kind_ru:"диплом",education_document_kind_kk:"диплом",education_document_number:"AB-12345",education_document_date:"2027-06-15"},
      "01.07.2027 высшее Терапия диплом AB-12345 15.06.2027", "01.07.2027 жоғары Терапия диплом AB-12345 15.06.2027"],
    ["QUALIFICATION_CATEGORY.REQUEST", "{{effective_date}} {{medical_specialty_ru}} {{category_level_ru}} {{category_valid_until}} {{certificate_number}} {{certificate_date}}",
      "{{effective_date}} {{medical_specialty_kk}} {{category_level_kk}} {{category_valid_until}} {{certificate_number}} {{certificate_date}}",
      {medical_specialty_ru:"Терапия",medical_specialty_kk:"Терапия",category_level_ru:"высшая",category_level_kk:"жоғары",category_valid_until:"2032-06-30",certificate_number:"CAT-01",certificate_date:"2027-07-01"},
      "01.07.2027 Терапия высшая 30.06.2032 CAT-01 01.07.2027", "01.07.2027 Терапия жоғары 30.06.2032 CAT-01 01.07.2027"],
    ["SERVICE_LENGTH_CHANGE.REQUEST", "{{effective_date}} {{service_length_ru}} {{basis_ru}}",
      "{{effective_date}} {{service_length_kk}} {{basis_kk}}",
      {service_length_ru:"12 лет 3 месяца",service_length_kk:"12 жыл 3 ай",basis_ru:"трудовая книжка",basis_kk:"еңбек кітапшасы"},
      "01.07.2027 12 лет 3 месяца трудовая книжка", "01.07.2027 12 жыл 3 ай еңбек кітапшасы"],
  ] as const)("renders %s on RU and KK", (type, ruBody, kkBody, details, expectedRu, expectedKk) => {
    const item = template(type, ruBody, kkBody);
    const ru = renderApplicationDocument(item, snapshot, "ru", "2027-07-01", "2027-07-01", null, null, details);
    const kk = renderApplicationDocument(item, snapshot, "kk", "2027-07-01", "2027-07-01", null, null, details);
    expect(ru.body).toBe(expectedRu); expect(kk.body).toBe(expectedKk);
    expect(ru.missing).toEqual([]); expect(kk.missing).toEqual([]);
  });
});
