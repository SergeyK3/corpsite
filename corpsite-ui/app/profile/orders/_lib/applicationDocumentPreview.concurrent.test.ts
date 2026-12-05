import { describe, expect, it } from "vitest";
import { INITIAL_CONCURRENT_APPLICATION_TEMPLATE } from "@/app/admin/templates/_lib/applicationTemplateDraft";
import { renderApplicationDocument } from "./applicationDocumentPreview";
import type { ApplicationSnapshot, ConcurrentDetails, PublishedApplicationTemplate } from "./myApplicationsApi.client";

const person = { fio: "Тестовый Сотрудник", first_name: "Сотрудник", middle_name: "", last_name: "Тестовый",
  document_forms_ru: {}, document_forms_kk: {}, position: { name: "Аналитик", name_kk: "Талдаушы", document_possessive_kk: "лауазымы" },
  org_unit: { unit_id: 1, name: "IT отдел", name_kk: "IT бөлімі" } };
const snapshot = { employee_id: 1, employee: person, director: person, director_assignment_id: 2,
  organization_ru: "Тестовая организация", organization_kk: "Сынақ ұйымы", organization_unit_id: 1 } as ApplicationSnapshot;
const template = { ...INITIAL_CONCURRENT_APPLICATION_TEMPLATE, type_code: "CONCURRENT_DUTY.REQUEST",
  name_ru: "Заявление о совмещении", name_kk: "Қоса атқару туралы өтініш", version_id: 1, version_number: 1 } as PublishedApplicationTemplate;
const details: ConcurrentDetails = { base_assignment_id: 11, base_rate: "1", org_unit_id: 1, position_id: 3,
  org_unit_ru: "IT отдел", org_unit_kk: "IT бөлімі", position_ru: "Аналитик", position_kk: "Талдаушы",
  additional_rate: "0.5", total_rate: "1.5" };

describe("concurrent application preview", () => {
  it("renders directory names, start date, extra and total rates in RU and KK", () => {
    const ru = renderApplicationDocument(template, snapshot, "ru", "2027-07-01", "2027-07-01", null, details);
    const kk = renderApplicationDocument(template, snapshot, "kk", "2027-07-01", "2027-07-01", null, details);
    expect(ru.body).toBe("Прошу разрешить мне с 01.07.2027 совмещение по должности «Аналитик» в подразделении «IT отдел» на 0,5 ставки. Общая ставка с учётом совмещения — 1,5.");
    expect(kk.body).toBe("01.07.2027 бастап «IT бөлімі» бөлімшесінде «Талдаушы» лауазымын 0,5 мөлшерлеме көлемінде қоса атқаруға рұқсат беруіңізді сұраймын. Қоса атқаруды ескергендегі жалпы мөлшерлеме — 1,5.");
  });
});
