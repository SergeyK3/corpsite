export type ApplicationTemplateDraft = {
  header_ru: string;
  header_kk: string;
  title_ru: string;
  title_kk: string;
  body_ru: string;
  body_kk: string;
  signature_ru: string;
  signature_kk: string;
};

export const INITIAL_APPLICATION_TEMPLATE: ApplicationTemplateDraft = {
  header_ru: "{{recipient_position}}\n{{organization_name}}\n{{recipient_full_name}}\n\nОт {{employee_full_name}}\nДолжность: {{employee_position}}\nПодразделение: {{employee_department}}",
  header_kk: "{{recipient_position}}\n{{organization_name}}\n{{recipient_full_name}}\n\nКімнен: {{employee_full_name}}\nЛауазымы: {{employee_position}}\nБөлімшесі: {{employee_department}}",
  title_ru: "Заявление",
  title_kk: "Өтініш",
  body_ru: "Прошу предоставить мне ежегодный оплачиваемый трудовой отпуск с {{leave_start_date}} по {{leave_end_date}} включительно.",
  body_kk: "Маған {{leave_start_date}} бастап {{leave_end_date}} дейінгі кезеңге (соңғы күнін қоса алғанда) жыл сайынғы ақы төленетін еңбек демалысын беруіңізді сұраймын.",
  signature_ru: "Подпись: ____________________",
  signature_kk: "Қолы: ____________________",
};

export const INITIAL_TRANSFER_APPLICATION_TEMPLATE: ApplicationTemplateDraft = {
  ...INITIAL_APPLICATION_TEMPLATE,
  title_ru: "Заявление о переводе",
  title_kk: "Ауыстыру туралы өтініш",
  body_ru: "Прошу перевести меня с {{transfer_date}} в подразделение «{{target_org_unit}}» на должность «{{target_position}}» на {{transfer_rate}} ставки.",
  body_kk: "Мені {{transfer_date}} бастап «{{target_org_unit}}» бөлімшесіне «{{target_position}}» лауазымына {{transfer_rate}} мөлшерлемемен ауыстыруыңызды сұраймын.",
};

export const INITIAL_CONCURRENT_APPLICATION_TEMPLATE: ApplicationTemplateDraft = {
  ...INITIAL_APPLICATION_TEMPLATE,
  title_ru: "Заявление о совмещении",
  title_kk: "Қоса атқару туралы өтініш",
  body_ru: "Прошу разрешить мне с {{concurrent_start_date}} совмещение по должности «{{concurrent_position}}» в подразделении «{{concurrent_org_unit}}» на {{additional_rate}} ставки. Общая ставка с учётом совмещения — {{total_rate}}.",
  body_kk: "{{concurrent_start_date}} бастап «{{concurrent_org_unit}}» бөлімшесінде «{{concurrent_position}}» лауазымын {{additional_rate}} мөлшерлеме көлемінде қоса атқаруға рұқсат беруіңізді сұраймын. Қоса атқаруды ескергендегі жалпы мөлшерлеме — {{total_rate}}.",
};

const FIELDS = ["header_ru", "header_kk", "title_ru", "title_kk", "body_ru", "body_kk", "signature_ru", "signature_kk"] as const;
const LEGACY_HEADER_LINE = /^\s*(От|Должность|Подразделение|Кімнен|Лауазымы|Бөлімшесі)\s*:.*\{\{employee_(full_name|position|department)\}\}/u;

function isDraft(value: unknown): value is ApplicationTemplateDraft {
  return !!value && typeof value === "object" && FIELDS.every(field => typeof (value as Record<string, unknown>)[field] === "string");
}

function migrateLegacyBody(source: string, locale: "ru" | "kk") {
  const lines = source.split(/\r?\n/);
  const employeeLines: string[] = [];
  let signature = INITIAL_APPLICATION_TEMPLATE[`signature_${locale}`];
  const bodyLines: string[] = [];
  for (const line of lines) {
    if (LEGACY_HEADER_LINE.test(line)) employeeLines.push(line);
    else if (/^\s*(Подпись|Қолы)\s*:/u.test(line)) signature = line.trim();
    else bodyLines.push(line);
  }
  let body = bodyLines.join("\n").trim();
  if (locale === "kk") {
    body = body.replace(
      "дейін жыл сайынғы ақы төленетін еңбек демалысын",
      "дейінгі кезеңге (соңғы күнін қоса алғанда) жыл сайынғы ақы төленетін еңбек демалысын",
    );
  }
  const recipient = ["{{recipient_position}}", "{{organization_name}}", "{{recipient_full_name}}"];
  const employee = employeeLines.length ? employeeLines : INITIAL_APPLICATION_TEMPLATE[`header_${locale}`].split("\n").slice(4);
  return { header: [...recipient, "", ...employee].join("\n"), body, signature };
}

/** Read the previous four-field browser draft without losing user text edits. */
export function parseApplicationTemplateDraft(raw: string | null): ApplicationTemplateDraft {
  if (!raw) return INITIAL_APPLICATION_TEMPLATE;
  try {
    const value: unknown = JSON.parse(raw);
    if (isDraft(value)) return { ...value, header_ru: value.header_ru.replace("От: {{employee_full_name}}", "От {{employee_full_name}}") };
    if (!value || typeof value !== "object") return INITIAL_APPLICATION_TEMPLATE;
    const legacy = value as Record<string, unknown>;
    if (!["title_ru", "title_kk", "body_ru", "body_kk"].every(field => typeof legacy[field] === "string")) return INITIAL_APPLICATION_TEMPLATE;
    const ru = migrateLegacyBody(legacy.body_ru as string, "ru");
    const kk = migrateLegacyBody(legacy.body_kk as string, "kk");
    return {
      header_ru: ru.header.replace("От: {{employee_full_name}}", "От {{employee_full_name}}"),
      header_kk: kk.header,
      title_ru: legacy.title_ru === "Заявление на ежегодный оплачиваемый трудовой отпуск" ? "Заявление" : legacy.title_ru as string,
      title_kk: legacy.title_kk === "Жыл сайынғы ақы төленетін еңбек демалысын беру туралы өтініш" ? "Өтініш" : legacy.title_kk as string,
      body_ru: ru.body,
      body_kk: kk.body,
      signature_ru: ru.signature,
      signature_kk: kk.signature,
    };
  } catch { return INITIAL_APPLICATION_TEMPLATE; }
}
