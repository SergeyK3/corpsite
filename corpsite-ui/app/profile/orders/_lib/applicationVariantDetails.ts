import type { ApplicationLocale, SpecialApplicationDetails } from "./myApplicationsApi.client";

const dateText = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value)
  ? `${value.slice(8)}.${value.slice(5, 7)}.${value.slice(0, 4)}` : "";
const field = (details: SpecialApplicationDetails | null | undefined, key: string) => details?.[key]?.trim() || "";

export function applicationVariantTokens(typeCode: string, details: SpecialApplicationDetails | null | undefined,
  locale: ApplicationLocale): Record<string, string> {
  const value = (key: string) => field(details, key);
  if (typeCode === "LEAVE.ANNUAL.RECALL.REQUEST") {
    const employer = value("recall_initiator") === "EMPLOYER";
    const order = value("original_leave_order_number") && dateText(value("original_leave_order_date"));
    return {
      original_leave_start: dateText(value("original_leave_start")),
      original_leave_end: dateText(value("original_leave_end")),
      [`recall_statement_${locale}`]: !value("recall_initiator") ? "" : locale === "ru"
        ? employer ? "Подтверждаю согласие на отзыв меня из отпуска и выход на работу" : "Прошу прервать отпуск и разрешить мне выйти на работу"
        : employer ? "мені демалыстан кері шақырып, жұмысқа шығуыма келісім беремін" : "демалысымды тоқтатып, жұмысқа шығуыма рұқсат беруіңізді сұраймын",
      [`original_leave_order_clause_${locale}`]: order
        ? locale === "ru" ? `Приказ о предоставлении отпуска: № ${value("original_leave_order_number")} от ${dateText(value("original_leave_order_date"))}.`
          : `Демалыс беру туралы бұйрық: ${dateText(value("original_leave_order_date"))} күнгі № ${value("original_leave_order_number")}.`
        : "",
    };
  }
  if (typeCode === "TERMINATION.EMPLOYEE_INITIATIVE.REQUEST") {
    const reason = value(`termination_reason_${locale}`);
    return { [`termination_reason_clause_${locale}`]: reason
      ? locale === "ru" ? `Причина: ${reason}.` : `Себебі: ${reason}.` : "" };
  }
  if (typeCode === "LEAVE.CHILDCARE.RETURN.REQUEST") {
    const early = value("return_mode") === "EARLY";
    const order = value("source_order_number") && dateText(value("source_order_date"));
    return {
      [`return_statement_${locale}`]: !value("return_mode") ? "" : locale === "ru"
        ? early ? "Прошу разрешить мне досрочно выйти на работу из отпуска по уходу за ребёнком"
          : "Сообщаю о выходе на работу по окончании отпуска по уходу за ребёнком"
        : early ? "бала күтіміне байланысты демалыстан мерзімінен бұрын жұмысқа шығуыма рұқсат етуіңізді сұраймын"
          : "бала күтіміне байланысты демалыс аяқталған соң жұмысқа шығатынымды хабарлаймын",
      [`source_order_clause_${locale}`]: order
        ? locale === "ru" ? `Приказ о предоставлении отпуска: № ${value("source_order_number")} от ${dateText(value("source_order_date"))}.`
          : `Демалыс беру туралы бұйрық: ${dateText(value("source_order_date"))} күнгі № ${value("source_order_number")}.`
        : "",
    };
  }
  if (typeCode === "PERSONAL_NAME_CHANGE.REQUEST") {
    const surnameChanged = Boolean(value("old_surname"));
    const patronymicChanged = Boolean(value("old_patronymic"));
    const subject = locale === "ru"
      ? surnameChanged && patronymicChanged ? "О смене фамилии и отчества"
        : surnameChanged ? "О смене фамилии" : patronymicChanged ? "О смене отчества" : ""
      : surnameChanged && patronymicChanged ? "Тегі мен әкесінің атын өзгерту туралы"
        : surnameChanged ? "Тегін өзгерту туралы" : patronymicChanged ? "Әкесінің атын өзгерту туралы" : "";
    const changes = locale === "ru" ? [
      value("old_surname") ? `фамилию «${value("old_surname")}» на «${value("new_surname") }»` : "",
      value("old_patronymic") ? `отчество «${value("old_patronymic")}» на «${value("new_patronymic") }»` : "",
    ] : [
      value("old_surname") ? `«${value("old_surname")}» тегін «${value("new_surname") }» тегіне` : "",
      value("old_patronymic") ? `«${value("old_patronymic")}» әкесінің атын «${value("new_patronymic") }» әкесінің атына` : "",
    ];
    const issuer = value(`identity_document_issuer_${locale}`);
    return {
      [`name_change_subject_${locale}`]: subject,
      [`name_change_details_${locale}`]: changes.filter(Boolean).join(locale === "ru" ? "; " : " және "),
      [`identity_document_kind_${locale}`]: value(`identity_document_kind_${locale}`),
      identity_document_number: value("identity_document_number"),
      identity_document_date: dateText(value("identity_document_date")),
      [`identity_document_issuer_clause_${locale}`]: issuer
        ? locale === "ru" ? `Орган, выдавший документ: ${issuer}.` : `Құжатты берген орган: ${issuer}.` : "",
    };
  }
  return {};
}
