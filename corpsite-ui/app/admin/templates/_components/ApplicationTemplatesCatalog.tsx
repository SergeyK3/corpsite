"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useCurrentUser } from "@/lib/currentUser";
import { usePersonnelSectionLanguage } from "@/app/directory/personnel/_lib/personnelSectionLanguage";
import { INITIAL_APPLICATION_TEMPLATE, INITIAL_TRANSFER_APPLICATION_TEMPLATE, INITIAL_CONCURRENT_APPLICATION_TEMPLATE, parseApplicationTemplateDraft, type ApplicationTemplateDraft } from "../_lib/applicationTemplateDraft";
import { loadApplicationPreviewContext, type ApplicationPreviewContext } from "../_lib/applicationTemplatePreviewContext.client";
import ApplicationTemplateCopyDialog from "./ApplicationTemplateCopyDialog";
import ApplicationTemplateVariantCopyDialog from "./ApplicationTemplateVariantCopyDialog";
import {
  APPLICATION_TYPE_CODE,
  UNPAID_APPLICATION_TYPE_CODE,
  TRANSFER_APPLICATION_TYPE_CODE,
  CONCURRENT_APPLICATION_TYPE_CODE,
  getApplicationTemplate,
  getApplicationTemplateById,
  listApplicationTemplates,
  publishApplicationTemplateDraft,
  publishApplicationTemplateDraftById,
  renameApplicationTemplateDraft,
  saveApplicationTemplateDraft,
  saveApplicationTemplateDraftById,
  type ApplicationTemplateCatalogItem,
  type ApplicationTemplateState,
  type ApplicationTypeCode,
} from "../_lib/applicationTemplatesApi.client";

type Locale = "ru" | "kk";
const INPUT = "mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-200 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-50";
const PREFIX = "corpsite.application-template.annual-paid-leave.v1";
const TYPE_NAME_RU = "Заявление на отпуск (трудовой)";
const TYPE_NAME_KK = "Еңбек демалысына өтініш";
const UNPAID_TYPE_NAME_RU = "Заявление на отпуск без сохранения заработной платы";
const UNPAID_TYPE_NAME_KK = "Жалақы сақталмайтын демалысқа өтініш";
const VARIABLES = [
  ["recipient_position", "Должность адресата / Адресаттың лауазымы"],
  ["organization_name", "Организация / Ұйым"],
  ["recipient_full_name", "ФИО адресата / Адресаттың аты-жөні"],
  ["employee_full_name", "ФИО сотрудника / Қызметкердің аты-жөні"],
  ["employee_position", "Должность сотрудника / Қызметкердің лауазымы"],
  ["employee_department", "Подразделение / Бөлімше"],
  ["leave_start_date", "Начало отпуска / Демалыстың басталуы"],
  ["leave_end_date", "Окончание отпуска / Демалыстың аяқталуы"],
  ["transfer_date", "Дата перевода / Ауыстыру күні"],
  ["target_org_unit", "Новое подразделение / Жаңа бөлімше"],
  ["target_position", "Новая должность / Жаңа лауазым"],
  ["transfer_rate", "Ставка после перевода / Ауыстырудан кейінгі мөлшерлеме"],
  ["concurrent_start_date", "Дата начала совмещения / Қоса атқарудың басталу күні"],
  ["concurrent_org_unit", "Подразделение по совмещению / Қосымша бөлімше"],
  ["concurrent_position", "Должность по совмещению / Қосымша лауазым"],
  ["additional_rate", "Дополнительная ставка / Қосымша мөлшерлеме"],
  ["total_rate", "Общая ставка / Жалпы мөлшерлеме"],
  ["replacement_start_date", "Начало замещения / Алмастырудың басталуы"],
  ["replacement_end_date", "Окончание замещения / Алмастырудың аяқталуы"],
  ["replacement_employee", "ФИО замещаемого / Алмастырылатын қызметкердің аты-жөні"],
  ["replacement_org_unit", "Подразделение замещаемого / Алмастырылатын қызметкердің бөлімшесі"],
  ["replacement_position", "Должность замещаемого / Алмастырылатын қызметкердің лауазымы"],
  ["allowance_percent", "Процент доплаты / Қосымша ақы пайызы"],
  ["allowance_basis", "База доплаты RU/KK / Қосымша ақы базасы"],
  ["own_salary_basis", "Собственный должностной оклад / Өз лауазымдық айлықақысы"],
] as const;

function substitute(source: string, locale: Locale, context: ApplicationPreviewContext) {
  return source.replace(/\{\{([a-z_]+)\}\}/g, (original, code: string) => context.values[locale][code] ?? original);
}

function sameText(left: ApplicationTemplateDraft, right: ApplicationTemplateDraft): boolean {
  return (["header_ru", "header_kk", "title_ru", "title_kk", "body_ru", "body_kk", "signature_ru", "signature_kk"] as const)
    .every(field => left[field] === right[field]);
}

function editableText(source: ApplicationTemplateDraft): ApplicationTemplateDraft {
  return {
    header_ru: source.header_ru, header_kk: source.header_kk,
    title_ru: source.title_ru, title_kk: source.title_kk,
    body_ru: source.body_ru, body_kk: source.body_kk,
    signature_ru: source.signature_ru, signature_kk: source.signature_kk,
  };
}

function errorMessage(cause: unknown): string {
  const error = cause as { status?: number; details?: { detail?: { message?: string } }; message?: string };
  return error?.details?.detail?.message || error?.message || "Не удалось выполнить действие с шаблоном.";
}

function PreviewArticle({ locale, values, context }: { locale: Locale; values: ApplicationTemplateDraft; context: ApplicationPreviewContext }) {
  const header = substitute(values[`header_${locale}`], locale, context);
  return <div className="space-y-2">
    <p className="text-sm font-semibold text-zinc-600 dark:text-zinc-300 print:hidden">{locale === "ru" ? "Русский" : "Қазақша"}</p>
    <article lang={locale} aria-label={locale === "ru" ? "Предпросмотр заявления на русском" : "Қазақ тіліндегі өтінішті алдын ала қарау"} data-testid={`application-template-preview-${locale}`} className="min-h-[440px] rounded-lg border border-zinc-200 bg-white p-5 shadow-sm dark:border-zinc-700 dark:bg-zinc-950">
      <div data-testid={`application-template-header-${locale}`} className="ml-auto w-full max-w-[80%] text-right text-sm leading-6">
        {header.split("\n").map((line, index) => line ? <div key={index}>{line}</div> : <div key={index} className="h-5" aria-hidden="true" />)}
      </div>
      <h5 className="my-8 text-center text-lg font-semibold">{substitute(values[`title_${locale}`], locale, context)}</h5>
      <p className="whitespace-pre-wrap text-sm leading-7">{substitute(values[`body_${locale}`], locale, context)}</p>
      <p className="mt-10 whitespace-pre-wrap text-sm leading-7">{substitute(values[`signature_${locale}`], locale, context)}</p>
    </article>
  </div>;
}

export default function ApplicationTemplatesCatalog() {
  const searchParams = useSearchParams();
  const requestedType = searchParams.get("type");
  const initialType: ApplicationTypeCode = requestedType === UNPAID_APPLICATION_TYPE_CODE || requestedType === TRANSFER_APPLICATION_TYPE_CODE || requestedType === CONCURRENT_APPLICATION_TYPE_CODE
    ? requestedType : APPLICATION_TYPE_CODE;
  const requestedTemplateId = Number(searchParams.get("template_id"));
  const initialTemplateId = Number.isSafeInteger(requestedTemplateId) && requestedTemplateId > 0 ? requestedTemplateId : null;
  const user = useCurrentUser();
  const { language } = usePersonnelSectionLanguage();
  const key = `${PREFIX}:${user?.user_id ?? "local"}`;
  const [selectedType, setSelectedType] = useState<ApplicationTypeCode>(initialType);
  const [selectedTemplateId, setSelectedTemplateId] = useState<number | null>(initialTemplateId);
  const [catalog, setCatalog] = useState<ApplicationTemplateCatalogItem[]>([]);
  const [saved, setSaved] = useState<ApplicationTemplateDraft>(INITIAL_APPLICATION_TEMPLATE);
  const [values, setValues] = useState<ApplicationTemplateDraft>(INITIAL_APPLICATION_TEMPLATE);
  const [server, setServer] = useState<ApplicationTemplateState | null>(null);
  const [nameRu, setNameRu] = useState("");
  const [nameKk, setNameKk] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [localConflict, setLocalConflict] = useState(false);
  const [previewMode, setPreviewMode] = useState<"editor" | "published">("editor");
  const [context, setContext] = useState<ApplicationPreviewContext | null>(null);
  const [contextError, setContextError] = useState("");
  const [open, setOpen] = useState(initialTemplateId !== null);
  const [copyOpen, setCopyOpen] = useState(false);
  const [variantCopyOpen, setVariantCopyOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [previewStart, setPreviewStart] = useState("2027-07-01");
  const [previewEnd, setPreviewEnd] = useState("2027-07-05");
  const [replacementSample, setReplacementSample] = useState({
    employee_ru: "Иванов Иван Иванович", employee_kk: "Иван Иванович Иванов",
    position_ru: "Аналитик ЭРОБ", position_kk: "ЭРОБ талдаушысы",
    unit_ru: "IT отдел", unit_kk: "IT бөлімі", base_rate: "1", additional_rate: "0.5",
    allowance_percent: "25", allowance_basis_ru: "должностного оклада замещаемого работника",
    allowance_basis_kk: "орны алмастырылатын қызметкердің лауазымдық жалақысының",
  });
  useEffect(() => {
    let active = true;
    listApplicationTemplates().then(items => { if (active) setCatalog(items); }).catch(() => { if (active) setError("Не удалось загрузить каталог шаблонов заявлений."); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (!user?.user_id) return;
    let active = true;
    void (async () => {
      try {
        let state = selectedTemplateId === null ? await getApplicationTemplate(selectedType) : await getApplicationTemplateById(selectedTemplateId);
        const raw = selectedTemplateId === null && selectedType === APPLICATION_TYPE_CODE ? window.localStorage.getItem(key) : null;
        if (raw && !state.draft) {
          const local = parseApplicationTemplateDraft(raw);
          if (!state.published || !sameText(local, state.published)) {
            await saveApplicationTemplateDraft(local, { versionId: null, revision: null, publishedVersionId: state.published?.version_id ?? null }, selectedType);
            state = await getApplicationTemplate(selectedType);
            if (!state.draft || !sameText(local, state.draft)) throw new Error("Не удалось подтвердить перенос локального черновика.");
            if (active) setNotice("Черновик из браузера перенесён на сервер без публикации.");
          }
          window.localStorage.removeItem(key);
        } else if (raw && state.draft) {
          if (sameText(parseApplicationTemplateDraft(raw), state.draft)) window.localStorage.removeItem(key);
          else if (active) setLocalConflict(true);
        }
        if (!active) return;
        const baseline = editableText(state.draft ?? state.published ?? (selectedType === TRANSFER_APPLICATION_TYPE_CODE ? INITIAL_TRANSFER_APPLICATION_TEMPLATE : selectedType === CONCURRENT_APPLICATION_TYPE_CODE ? INITIAL_CONCURRENT_APPLICATION_TEMPLATE : INITIAL_APPLICATION_TEMPLATE));
        setServer(state);
        setNameRu(state.name_ru); setNameKk(state.name_kk);
        setSaved(baseline);
        setValues(baseline);
      } catch (cause) {
        if (active) setError(errorMessage(cause));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [key, selectedType, selectedTemplateId, user?.user_id]);
  useEffect(() => {
    let active = true;
    loadApplicationPreviewContext()
      .then(result => { if (active) setContext(result); })
      .catch(() => { if (active) setContextError("Не удалось загрузить данные для предпросмотра из «Персонала» и справочника подразделений."); });
    return () => { active = false; };
  }, []);
  const isDirty = !sameText(values, saved);
  const viewedVersion = previewMode === "published" && server?.published ? server.published : server?.draft ?? server?.published ?? null;
  const copyNeedsSave = previewMode === "editor" && isDirty;
  const isReplacement = selectedType === CONCURRENT_APPLICATION_TYPE_CODE && /\{\{\s*replacement_employee\s*\}\}/.test(
    previewMode === "published" && server?.published ? server.published.body_ru : values.body_ru);
  const isPayReplacement = isReplacement && /\{\{\s*allowance_percent\s*\}\}/.test(values.body_ru + values.body_kk);
  const isOwnSalary = isPayReplacement && /\{\{\s*own_salary_basis\s*\}\}/.test(values.body_ru + values.body_kk);
  const dateStart = Date.parse(`${previewStart}T00:00:00Z`);
  const dateEnd = Date.parse(`${previewEnd}T00:00:00Z`);
  const previewDays = Number.isFinite(dateStart) && Number.isFinite(dateEnd) && dateEnd >= dateStart
    ? Math.round((dateEnd - dateStart) / 86400000) + 1 : null;
  const previewDayWord = previewDays === null ? "" : new Intl.PluralRules("ru").select(previewDays) === "one" ? "день"
    : new Intl.PluralRules("ru").select(previewDays) === "few" ? "дня" : "дней";
  const formatPreviewDate = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value.slice(8, 10)}.${value.slice(5, 7)}.${value.slice(0, 4)}` : value;
  const previewValid = isReplacement ? previewDays !== null
    : selectedType === TRANSFER_APPLICATION_TYPE_CODE || selectedType === CONCURRENT_APPLICATION_TYPE_CODE ? Number.isFinite(dateStart) : previewDays !== null;
  const sampleTotalRate = Number(replacementSample.base_rate) + Number(replacementSample.additional_rate);
  const replacementCommon = { replacement_start_date: formatPreviewDate(previewStart), replacement_end_date: formatPreviewDate(previewEnd),
    additional_rate: replacementSample.additional_rate.replace(".", ","),
    total_rate: Number.isFinite(sampleTotalRate) ? String(sampleTotalRate).replace(".", ",") : "",
    allowance_percent: replacementSample.allowance_percent.replace(".", ",") };
  const cessationCommon = { cessation_date: formatPreviewDate(previewStart),
    source_order_number: "123", source_order_date: "01.06.2027",
    cessation_rate: replacementSample.additional_rate.replace(".", ","),
    remaining_rate: replacementSample.base_rate.replace(".", ",") };
  const previewContext = context && previewValid ? {
    ...context,
    values: {
      ru: { ...context.values.ru, leave_start_date: formatPreviewDate(previewStart), leave_end_date: formatPreviewDate(previewEnd), transfer_date: formatPreviewDate(previewStart), concurrent_start_date: formatPreviewDate(previewStart), ...replacementCommon, ...cessationCommon,
        replacement_employee: replacementSample.employee_ru, replacement_org_unit: replacementSample.unit_ru, replacement_position: replacementSample.position_ru,
        cessation_org_unit: replacementSample.unit_ru, cessation_position: replacementSample.position_ru,
        allowance_basis: replacementSample.allowance_basis_ru, own_salary_basis: "собственного должностного оклада" },
      kk: { ...context.values.kk, leave_start_date: formatPreviewDate(previewStart), leave_end_date: formatPreviewDate(previewEnd), transfer_date: formatPreviewDate(previewStart), concurrent_start_date: formatPreviewDate(previewStart), ...replacementCommon, ...cessationCommon,
        replacement_employee: replacementSample.employee_kk, replacement_org_unit: replacementSample.unit_kk, replacement_position: replacementSample.position_kk,
        cessation_org_unit: replacementSample.unit_kk, cessation_position: replacementSample.position_kk,
        allowance_basis: replacementSample.allowance_basis_kk, own_salary_basis: "өз лауазымдық айлықақымнан" },
    },
  } : context;
  const annualCatalog = catalog.find(item => item.type_code === APPLICATION_TYPE_CODE && item.is_default);
  const unpaidCatalog = catalog.find(item => item.type_code === UNPAID_APPLICATION_TYPE_CODE && item.is_default);
  const transferCatalog = catalog.find(item => item.type_code === TRANSFER_APPLICATION_TYPE_CODE && item.is_default);
  const concurrentCatalog = catalog.find(item => item.type_code === CONCURRENT_APPLICATION_TYPE_CODE && item.is_default);
  const status = server?.published ? server.draft ? "Опубликовано · есть черновик" : "Опубликовано" : server?.draft ? "Черновик" : "Нет сохранённой версии";
  const publishDisabledReason = loading ? "Загрузка шаблона…"
    : busy ? "Дождитесь завершения операции."
    : !server?.draft && isDirty ? "Сначала сохраните изменения как новый черновик."
    : !server?.draft && server?.published ? "Действующая версия уже опубликована. Измените шаблон и сохраните новый черновик."
    : !server?.draft ? "Сначала сохраните черновик."
    : isDirty ? "Сначала сохраните изменения черновика."
    : server.publication_issues?.length ? "Исправьте поля подстановки перед публикацией."
    : "";
  function openEditor(typeCode: ApplicationTypeCode, templateId: number | null = null) {
    if (selectedType !== typeCode || selectedTemplateId !== templateId) {
      if (open && isDirty && !window.confirm("Несохранённые правки будут потеряны. Открыть другой тип?")) return;
      const initial = typeCode === TRANSFER_APPLICATION_TYPE_CODE ? INITIAL_TRANSFER_APPLICATION_TEMPLATE : typeCode === CONCURRENT_APPLICATION_TYPE_CODE ? INITIAL_CONCURRENT_APPLICATION_TEMPLATE : INITIAL_APPLICATION_TEMPLATE;
      setLoading(true); setServer(null); setSaved(initial); setValues(initial);
      setLocalConflict(false); setSelectedType(typeCode); setSelectedTemplateId(templateId);
    } else if (!open) setValues(saved);
    setNotice(""); setError(""); setOpen(true); setPreviewMode("editor");
  }
  function openCopiedType() {
    setCopyOpen(false);
    void listApplicationTemplates().then(setCatalog).catch(() => setError("Не удалось обновить каталог шаблонов заявлений."));
    openEditor(UNPAID_APPLICATION_TYPE_CODE);
  }
  function openCopiedVariant(templateId: number, typeCode: ApplicationTypeCode) {
    setVariantCopyOpen(false);
    void listApplicationTemplates().then(setCatalog).catch(() => setError("Не удалось обновить каталог шаблонов заявлений."));
    openEditor(typeCode, templateId);
  }
  function update(field: keyof ApplicationTemplateDraft, value: string) { setValues(current => ({ ...current, [field]: value })); setPreviewMode("editor"); setNotice(""); setError(""); }
  async function rename() {
    if (selectedTemplateId === null || !server?.draft) return;
    setBusy(true); setError("");
    try {
      await renameApplicationTemplateDraft(selectedTemplateId, { nameRu, nameKk },
        { versionId: server.draft.version_id, revision: server.draft.revision });
      const refreshed = await getApplicationTemplateById(selectedTemplateId);
      setServer(refreshed); setNameRu(refreshed.name_ru); setNameKk(refreshed.name_kk);
      void listApplicationTemplates().then(setCatalog);
      setNotice("Название черновика сохранено.");
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  async function save() {
    if (!server) return;
    if (Object.values(values).some(value => !value.trim())) { setError("Заполните шапку, заголовок, текст и подпись на обоих языках."); return; }
    setBusy(true);
    try {
      const expected = {
        versionId: server.draft?.version_id ?? null,
        revision: server.draft?.revision ?? null,
        publishedVersionId: server.published?.version_id ?? null,
      };
      const result = selectedTemplateId === null ? await saveApplicationTemplateDraft(values, expected, selectedType)
        : await saveApplicationTemplateDraftById(selectedTemplateId, values, expected);
      const refreshed = selectedTemplateId === null ? await getApplicationTemplate(selectedType) : await getApplicationTemplateById(selectedTemplateId);
      if (refreshed.draft?.version_id !== result.version_id || refreshed.draft.revision !== result.revision || !sameText(refreshed.draft, values)) throw new Error("Не удалось подтвердить сохранение черновика.");
      setServer(refreshed); setSaved(editableText(refreshed.draft)); setValues(editableText(refreshed.draft));
      void listApplicationTemplates().then(setCatalog).catch(() => setError("Не удалось обновить каталог шаблонов заявлений."));
      setError(""); setNotice("Черновик сохранён на сервере.");
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  async function publish() {
    if (!server?.draft || isDirty || busy) return;
    setBusy(true);
    try {
      const result = selectedTemplateId === null ? await publishApplicationTemplateDraft(server.draft, selectedType)
        : await publishApplicationTemplateDraftById(selectedTemplateId, server.draft);
      const refreshed = selectedTemplateId === null ? await getApplicationTemplate(selectedType) : await getApplicationTemplateById(selectedTemplateId);
      if (refreshed.published?.version_id !== result.version_id || refreshed.draft) throw new Error("Не удалось подтвердить публикацию.");
      setServer(refreshed); setSaved(editableText(refreshed.published)); setValues(editableText(refreshed.published));
      void listApplicationTemplates().then(setCatalog).catch(() => setError("Не удалось обновить каталог шаблонов заявлений."));
      setPreviewMode("published"); setError(""); setNotice("Версия опубликована.");
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  async function importLocalDraft() {
    if (!server || !localConflict) return;
    const raw = window.localStorage.getItem(key);
    if (!raw) { setLocalConflict(false); return; }
    const local = parseApplicationTemplateDraft(raw);
    setBusy(true);
    try {
      const result = await saveApplicationTemplateDraft(local, {
        versionId: server.draft?.version_id ?? null,
        revision: server.draft?.revision ?? null,
        publishedVersionId: server.published?.version_id ?? null,
      }, selectedType);
      const refreshed = await getApplicationTemplate(selectedType);
      if (refreshed.draft?.version_id !== result.version_id || !sameText(refreshed.draft, local)) throw new Error("Не удалось подтвердить перенос локального черновика.");
      window.localStorage.removeItem(key);
      setServer(refreshed); setSaved(editableText(refreshed.draft)); setValues(editableText(refreshed.draft));
      setLocalConflict(false); setNotice("Локальный черновик перенесён на сервер."); setError("");
    } catch (cause) { setError(errorMessage(cause)); }
    finally { setBusy(false); }
  }
  function cancel() { setValues(saved); setOpen(false); setError(""); setNotice(""); }

  return <section className="space-y-4" aria-labelledby="application-templates-heading" data-testid="application-templates-catalog">
    <div>
      <h2 id="application-templates-heading" className="text-xl font-semibold">Шаблоны заявлений</h2>
      <p className="mt-2 text-sm text-zinc-600 dark:text-zinc-400">Выберите группу, чтобы открыть черновик заявления на русском и казахском.</p>
    </div>
    <div role="group" aria-label="Группы заявлений" className="flex flex-wrap gap-2" data-testid="application-template-type-picker">
      <button type="button" onClick={() => openEditor(APPLICATION_TYPE_CODE)} aria-pressed={open && selectedType === APPLICATION_TYPE_CODE && selectedTemplateId === null} className={`rounded border px-3 py-2 text-left text-sm font-medium transition hover:bg-blue-100 dark:hover:bg-blue-900/60 ${open && selectedType === APPLICATION_TYPE_CODE && selectedTemplateId === null ? "border-blue-600 bg-blue-100 text-blue-900 dark:bg-blue-950 dark:text-blue-100" : "border-blue-300 bg-blue-50 text-blue-900 dark:border-blue-700 dark:bg-blue-950/40 dark:text-blue-100"}`}>
        <span className="block">Трудовой отпуск</span>
        <span className="mt-1 block text-xs font-normal">{language === "kk" ? annualCatalog?.name_kk ?? TYPE_NAME_KK : annualCatalog?.name_ru ?? TYPE_NAME_RU}</span>
      </button>
      {unpaidCatalog ? <button type="button" onClick={() => openEditor(UNPAID_APPLICATION_TYPE_CODE)} aria-pressed={open && selectedType === UNPAID_APPLICATION_TYPE_CODE} className={`rounded border px-3 py-2 text-left text-sm font-medium transition hover:bg-blue-100 dark:hover:bg-blue-900/60 ${open && selectedType === UNPAID_APPLICATION_TYPE_CODE ? "border-blue-600 bg-blue-100 text-blue-900 dark:bg-blue-950 dark:text-blue-100" : "border-blue-300 bg-blue-50 text-blue-900 dark:border-blue-700 dark:bg-blue-950/40 dark:text-blue-100"}`}>
        <span className="block">Отпуск без сохранения заработной платы</span>
        <span className="mt-1 block text-xs font-normal">{language === "kk" ? unpaidCatalog.name_kk ?? UNPAID_TYPE_NAME_KK : unpaidCatalog.name_ru ?? UNPAID_TYPE_NAME_RU}</span>
        {unpaidCatalog.has_draft ? <span className="mt-1 block text-xs font-semibold">Черновик</span> : null}
      </button> : null}
      {transferCatalog ? <button type="button" onClick={() => openEditor(TRANSFER_APPLICATION_TYPE_CODE)} aria-pressed={open && selectedType === TRANSFER_APPLICATION_TYPE_CODE} className={`rounded border px-3 py-2 text-left text-sm font-medium transition hover:bg-blue-100 dark:hover:bg-blue-900/60 ${open && selectedType === TRANSFER_APPLICATION_TYPE_CODE ? "border-blue-600 bg-blue-100 text-blue-900 dark:bg-blue-950 dark:text-blue-100" : "border-blue-300 bg-blue-50 text-blue-900 dark:border-blue-700 dark:bg-blue-950/40 dark:text-blue-100"}`}>
        <span className="block">Перевод</span>
        <span className="mt-1 block text-xs font-normal">{language === "kk" ? transferCatalog.name_kk : transferCatalog.name_ru}</span>
        {transferCatalog.has_draft ? <span className="mt-1 block text-xs font-semibold">Черновик</span> : null}
      </button> : null}
      {concurrentCatalog ? <button type="button" onClick={() => openEditor(CONCURRENT_APPLICATION_TYPE_CODE)} aria-pressed={open && selectedType === CONCURRENT_APPLICATION_TYPE_CODE} className={`rounded border px-3 py-2 text-left text-sm font-medium transition hover:bg-blue-100 dark:hover:bg-blue-900/60 ${open && selectedType === CONCURRENT_APPLICATION_TYPE_CODE ? "border-blue-600 bg-blue-100 text-blue-900 dark:bg-blue-950 dark:text-blue-100" : "border-blue-300 bg-blue-50 text-blue-900 dark:border-blue-700 dark:bg-blue-950/40 dark:text-blue-100"}`}>
        <span className="block">Совмещение</span>
        <span className="mt-1 block text-xs font-normal">{language === "kk" ? concurrentCatalog.name_kk : concurrentCatalog.name_ru}</span>
        {concurrentCatalog.has_draft ? <span className="mt-1 block text-xs font-semibold">Черновик</span> : null}
      </button> : null}
      {catalog.filter(item => !item.is_default).map(item => <button key={item.template_id} type="button" onClick={() => openEditor(item.type_code, item.template_id)} aria-pressed={open && selectedTemplateId === item.template_id} className="rounded border border-violet-300 bg-violet-50 px-3 py-2 text-left text-sm hover:bg-violet-100 dark:border-violet-700 dark:bg-violet-950/40">
        <span className="block">{language === "kk" ? item.name_kk : item.name_ru}</span>
        <span className="mt-1 block text-xs">ID {item.template_id} · {item.has_draft ? "Черновик" : item.has_published ? "Опубликовано" : "Без версии"}</span>
      </button>)}
    </div>
    {open ? <div className="space-y-5 rounded-xl border border-zinc-200 bg-zinc-50 p-4 dark:border-zinc-800 dark:bg-zinc-900/40" data-testid="application-template-editor">
      <div>
        <h3 className="text-lg font-semibold">{language === "kk" ? server?.name_kk ?? TYPE_NAME_KK : server?.name_ru ?? TYPE_NAME_RU}</h3>
        <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Тип {selectedType} · русский и казахский языки</p>
        <p className="mt-2 text-sm font-medium" data-testid="application-template-status">{loading ? "Загрузка…" : status}</p>
        {selectedTemplateId !== null && server?.draft ? <div className="mt-3 grid gap-2 md:grid-cols-[1fr_1fr_auto]">
          <label className="text-sm">Название RU<input className={INPUT} value={nameRu} maxLength={250} onChange={event => setNameRu(event.target.value)} /></label>
          <label className="text-sm">Атауы KK<input className={INPUT} value={nameKk} maxLength={250} onChange={event => setNameKk(event.target.value)} /></label>
          <button type="button" onClick={rename} disabled={busy || !nameRu.trim() || !nameKk.trim() || (nameRu === server.name_ru && nameKk === server.name_kk)} className="self-end rounded border border-blue-700 px-3 py-2 text-sm disabled:opacity-50">Сохранить название</button>
        </div> : null}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {selectedType === APPLICATION_TYPE_CODE && selectedTemplateId === null ? <button type="button" onClick={() => setCopyOpen(true)} disabled={busy || loading || !viewedVersion || copyNeedsSave} className="rounded border border-blue-700 px-3 py-2 text-sm font-medium text-blue-800 hover:bg-blue-50 disabled:opacity-50 dark:text-blue-300">Копировать в другой тип</button> : null}
          {viewedVersion ? <span className="text-sm text-zinc-600 dark:text-zinc-400">Просматривается версия №{viewedVersion.version_number} ({viewedVersion.status === "PUBLISHED" ? "опубликована" : "черновик"})</span> : null}
          {copyNeedsSave ? <span className="text-sm text-zinc-600">Для копирования текущего текста сначала сохраните правки или откройте опубликованную версию.</span> : null}
        </div>
        {server?.draft?.copied_from_version_id ? <p className="mt-2 text-sm text-zinc-600">Создано на основе версии ID {server.draft.copied_from_version_id}.</p> : null}
        {server?.publication_issues?.length ? <div className="mt-2 rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"><p className="font-semibold">Перед публикацией исправьте:</p><ul className="list-disc pl-5">{server.publication_issues.map(issue => <li key={issue}>{issue}</li>)}</ul></div> : null}
        {localConflict ? <div className="mt-2 rounded border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900">В этом браузере есть другой черновик. Серверный черновик сохранён отдельно. <button type="button" onClick={importLocalDraft} disabled={busy} className="ml-2 underline disabled:opacity-50">Перенести локальный черновик на сервер</button></div> : null}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">{(["ru", "kk"] as const).map(locale => <section key={locale} lang={locale} className="space-y-3 rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-700 dark:bg-zinc-950">
        <h4 className="font-semibold">{locale === "ru" ? "Русский" : "Қазақша"}</h4>
        <label className="block text-sm font-medium">{`Шапка ${locale.toUpperCase()}`}<textarea rows={8} className={`${INPUT} min-h-44 resize-y text-right font-mono leading-6`} value={values[`header_${locale}`]} onChange={event => update(`header_${locale}`, event.target.value)} /></label>
        <label className="block text-sm font-medium">{`Заголовок печатной формы ${locale.toUpperCase()}`}<input className={INPUT} value={values[`title_${locale}`]} onChange={event => update(`title_${locale}`, event.target.value)} /></label>
        <label className="block text-sm font-medium">{`Текст заявления ${locale.toUpperCase()}`}<textarea rows={6} className={`${INPUT} min-h-36 resize-y font-mono leading-6`} value={values[`body_${locale}`]} onChange={event => update(`body_${locale}`, event.target.value)} /></label>
        <label className="block text-sm font-medium">{`Подпись ${locale.toUpperCase()}`}<input className={INPUT} value={values[`signature_${locale}`]} onChange={event => update(`signature_${locale}`, event.target.value)} /></label>
      </section>)}</div>
      <section className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-700 dark:bg-zinc-950" aria-labelledby="application-variables-heading">
        <h4 id="application-variables-heading" className="font-semibold">Доступные переменные</h4>
        <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Вставьте код с фигурными скобками в текст на любом языке.</p>
        <dl className="mt-3 grid gap-2 text-sm md:grid-cols-2">{VARIABLES.map(([code, label]) => <div key={code}><dt className="font-mono text-xs text-blue-800 dark:text-blue-300">{`{{${code}}}`}</dt><dd className="text-zinc-600 dark:text-zinc-400">{label}</dd></div>)}</dl>
        {context ? <div className="mt-3 space-y-1 text-xs text-zinc-600 dark:text-zinc-400" data-testid="application-preview-sources">
          <p>Организация RU: {context.organizationSourceRu}. Организация KK: {context.organizationSourceKk}.</p>
          <p>Адресат: {context.directorSource}. Сотрудник: {context.employeeSource}.</p>
          {context.issues.map(issue => <p key={issue} className="text-amber-800 dark:text-amber-300">{issue}</p>)}
        </div> : null}
      </section>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={save} disabled={busy || loading || !server || (Boolean(server.draft || server.published) && !isDirty)} className="rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50">{busy ? "Сохранение…" : "Сохранить"}</button>
        <button type="button" onClick={() => setVariantCopyOpen(true)} disabled={busy || loading || !viewedVersion || copyNeedsSave} className="rounded-lg border border-blue-700 px-4 py-2 text-sm font-semibold text-blue-800 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-blue-300">Создать на основе…</button>
        <button type="button" onClick={publish} disabled={Boolean(publishDisabledReason)} aria-describedby={publishDisabledReason ? "application-template-publish-reason" : undefined} className="rounded-lg border border-blue-700 px-4 py-2 text-sm font-semibold text-blue-800 hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50 dark:text-blue-300">Опубликовать</button>
        {publishDisabledReason ? <span id="application-template-publish-reason" data-testid="application-template-publish-reason" className="text-sm text-zinc-600 dark:text-zinc-400">{publishDisabledReason}</span> : null}
        <button type="button" onClick={cancel} className="rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-950 dark:hover:bg-zinc-800">Отмена</button>
        {notice ? <span role="status" className="text-sm text-green-700 dark:text-green-300">{notice}</span> : null}
        {error ? <span role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</span> : null}
      </div>
      <section aria-labelledby="application-preview-heading" data-testid="application-template-preview">
        <h4 id="application-preview-heading" className="text-lg font-semibold">Предварительный просмотр</h4>
        <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">Пример с подставленными данными. Предпросмотр обновляется при редактировании.</p>
        <div className="mt-3 flex flex-wrap items-end gap-3 text-sm" data-testid="application-preview-dates">
          <label>{selectedType === TRANSFER_APPLICATION_TYPE_CODE ? "Дата перевода (пример)" : isReplacement ? "Начало замещения (пример)" : selectedType === CONCURRENT_APPLICATION_TYPE_CODE ? "Дата начала совмещения (пример)" : "Начало (пример)"}<input type="date" className={INPUT} value={previewStart} onChange={event => setPreviewStart(event.target.value)} /></label>
          {isReplacement || (selectedType !== TRANSFER_APPLICATION_TYPE_CODE && selectedType !== CONCURRENT_APPLICATION_TYPE_CODE) ? <>
            <label>Конец (пример, включительно)<input type="date" className={INPUT} value={previewEnd} min={previewStart} onChange={event => setPreviewEnd(event.target.value)} /></label>
            <span className="pb-2 text-zinc-600 dark:text-zinc-400">{previewDays ? `${previewDays} ${previewDayWord} (конечная дата включена)` : "Укажите конечную дату не раньше начальной."}</span>
          </> : null}
        </div>
        {isReplacement ? <div className="mt-3 grid gap-3 text-sm md:grid-cols-2 lg:grid-cols-4" data-testid="replacement-preview-fields">
          {([
            ["employee_ru", "ФИО замещаемого RU"], ["employee_kk", "Алмастырылатын қызметкер KK"],
            ["position_ru", "Должность RU"], ["position_kk", "Лауазымы KK"],
            ["unit_ru", "Подразделение RU"], ["unit_kk", "Бөлімшесі KK"],
          ] as const).map(([key, label]) => <label key={key}>{label}<input className={INPUT} value={replacementSample[key]} onChange={event => setReplacementSample(current => ({ ...current, [key]: event.target.value }))} /></label>)}
          {isPayReplacement ? <>
            <label>Процент доплаты{isOwnSalary ? " (25 или 50)" : ""}<input type="number" min="0.01" step="0.01" className={INPUT} value={replacementSample.allowance_percent} onChange={event => setReplacementSample(current => ({ ...current, allowance_percent: event.target.value }))} /></label>
            {isOwnSalary ? <p className="md:col-span-2">База: собственный должностной оклад выбранного назначения.</p> : <>
              <label>База доплаты RU<input className={INPUT} value={replacementSample.allowance_basis_ru} onChange={event => setReplacementSample(current => ({ ...current, allowance_basis_ru: event.target.value }))} /></label>
              <label>Қосымша ақы базасы KK<input className={INPUT} value={replacementSample.allowance_basis_kk} onChange={event => setReplacementSample(current => ({ ...current, allowance_basis_kk: event.target.value }))} /></label>
            </>}
          </> : <>
            <label>Ставка основного назначения<input type="number" min="0" step="0.01" className={INPUT} value={replacementSample.base_rate} onChange={event => setReplacementSample(current => ({ ...current, base_rate: event.target.value }))} /></label>
            <label>Дополнительная ставка<input type="number" min="0.01" step="0.01" className={INPUT} value={replacementSample.additional_rate} onChange={event => setReplacementSample(current => ({ ...current, additional_rate: event.target.value }))} /></label>
            <p className="md:col-span-2">Общая ставка по примеру: {Number.isFinite(sampleTotalRate) ? String(sampleTotalRate).replace(".", ",") : "—"}</p>
          </>}
        </div> : null}
        {server?.published ? <div className="mt-2 flex gap-2">
          <button type="button" onClick={() => setPreviewMode("editor")} aria-pressed={previewMode === "editor"} className="rounded border px-3 py-1 text-sm">Текущий текст</button>
          <button type="button" onClick={() => setPreviewMode("published")} aria-pressed={previewMode === "published"} className="rounded border px-3 py-1 text-sm">Действующая опубликованная версия</button>
        </div> : null}
        {contextError ? <p role="alert" className="mt-3 text-sm text-red-700">{contextError}</p> : null}
        {previewContext && previewValid ? <div className="mt-3 grid gap-4 lg:grid-cols-2">{(["ru", "kk"] as const).map(locale => <PreviewArticle key={locale} locale={locale} values={previewMode === "published" && server?.published ? server.published : values} context={previewContext} />)}</div> : !contextError && previewValid ? <p className="mt-3 text-sm">Загрузка данных для предпросмотра…</p> : null}
      </section>
    </div> : null}
    {copyOpen && viewedVersion ? <ApplicationTemplateCopyDialog source={viewedVersion} sourceName={server?.name_ru ?? TYPE_NAME_RU} onClose={() => setCopyOpen(false)} onOpenTarget={openCopiedType} /> : null}
    {variantCopyOpen && viewedVersion && server ? <ApplicationTemplateVariantCopyDialog catalog={catalog} initialTemplateId={server.template_id} initialVersionId={viewedVersion.version_id} onClose={() => setVariantCopyOpen(false)} onCreated={openCopiedVariant} /> : null}
  </section>;
}
