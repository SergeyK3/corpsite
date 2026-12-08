"use client";

import * as React from "react";
import { apiFetchJson } from "@/lib/api";
import { useEducationProgramKinds } from "../_lib/educationProgramKinds";

type Batch = { batch_id: number; import_code: string; file_name: string; status: string };
type Source = { import_code: string; file_name: string; sheet: string; row: number; field: string; column: string | null; source_row_id: number };
type MatchedRow = { row_id: number; sheet: string; row: number; state: "included" | "candidate" | "excluded"; reason: string; match: string };
type Proposal = { proposal_id?: string; field_key?: string; section: string; label: string; current: string | null; source_value: string; source_fragment?: string | null; source_fragment_index?: number | null; split_available?: boolean; ai_education_saved?: boolean; proposal: string | null; status: string; reason?: string | null; source: Source; save_allowed?: boolean; proposal_data?: Record<string, string | number | null>; composite?: boolean; source_year?: string | null; date_quality?: Record<string, string>; source_level?: string | null; source_document?: string | null; current_data?: Record<string, string | number | null> | null; category_dictionary_code?: number | null; category_dictionary_name?: string | null; normalized_record_id?: number; destination?: "category" | "training" | "uncertain" };
type ReviewDraft = { record: Record<string, string | number | null>; document_checked: boolean; confirmed: boolean };
type MedicalSpecialty = { medical_specialty_id: number; name: string; is_active: boolean };
type Preview = { rows: MatchedRow[]; proposals: Proposal[]; assignment_discrepancies: Proposal[]; card_revision: string; preview_revision: string };
type AiRecord = { training_kind: string; title: string | null; organization_name: string | null; hours: string | number | null; completed_at: string | null; certificate_number: string | null };
type AiCourse = { source_span: string; fields: Record<string, { value: string | number | null; quote: string | null }>; record: AiRecord; status: string; reason?: string | null; selected: boolean; rejected: boolean; acceptance_token: string | null; document_checked?: boolean };
type AiAnalysis = { mode: string; analysis_token: string; courses: AiCourse[]; stale?: boolean };
type AiEducationEntry = { source_span: string; fields: Record<string, { value: string | null; quote: string | null }>; source_year: string | null; date_quality: Record<string, string>; record: Record<string, string | number | null>; status: string; reason?: string | null };
type AiEducationAnalysis = { mode: string; analysis_token: string; records: AiEducationEntry[] };

const STATUS: Record<string, string> = {
  add: "Дополнить", same: "Совпадает", difference: "Расхождение — приоритет карточки",
  duplicate: "Дубль", card_priority: "Сведения карточки сохранены", review: "Требуется уточнение", in_card: "Внесено в карточку",
};
const SECTION: Record<string, string> = { general: "Общие сведения", education: "Образование", training: "Обучение и повышение квалификации", category: "Квалификационные категории" };
const SOURCE_FIELD: Record<string, string> = {
  full_name: "ФИО", iin: "ИИН", birth_date: "Дата рождения", department: "Отделение",
  position_raw: "Занимаемая должность", position_date_raw: "Дата назначения",
  education_raw: "Образование", education_training_raw: "Повышение квалификации", training_raw: "Обучение",
  certification_raw: "Сертификация и категория", qualification_category_raw: "Квалификационная категория",
};
const REASON: Record<string, string> = {
  STAGE2_KIND_UNKNOWN: "Вид образования не распознан; требуется проверка кадровика",
  STAGE2_SOURCE_REVIEW_STATUS: "Запись источника ожидает проверки",
  STAGE2_CANONICAL_IDENTITY_AMBIGUOUS: "В карточке есть похожая запись; проверьте дубль",
  STAGE3_SOURCE_REVIEW_STATUS: "Запись источника ожидает проверки",
  STAGE3_TRAINING_CANDIDATE_INCOMPLETE: "Не хватает реквизитов обучения",
  STAGE3_CANONICAL_POSSIBLE_DUPLICATE: "В карточке есть похожее обучение; проверьте дубль",
  STAGE3_CANONICAL_EXACT_DUPLICATE: "Эта запись обучения уже есть в карточке",
  STAGE3_CANONICAL_CONTRADICTORY_RECORD: "Сведения расходятся с записью карточки",
};
const SAVE_ERROR: Record<string, string> = {
  EDUCATION_ALREADY_IN_CARD: "Это образование уже добавлено из выбранной строки. Обновите предпросмотр.",
  EDUCATION_POSSIBLE_DUPLICATE: "В карточке есть похожее образование. Сверьте документ и действующую запись.",
  EDUCATION_REVIEW_MUST_MATCH_SOURCE: "Для изменённых сведений подтвердите сверку с документом.",
  EDUCATION_SPLIT_REQUIRED: "Разделите исходную ячейку и уточните каждую запись отдельно.",
  CATEGORY_ALREADY_IN_CARD: "Эта категория уже внесена в карточку. Обновите предпросмотр.",
  CATEGORY_ASSIGNED_DATE_INVALID: "Проверьте дату присвоения категории по документу.",
  CATEGORY_REVIEW_MUST_MATCH_SOURCE: "Для изменённых сведений категории подтвердите сверку с документом.",
  CATEGORY_REVIEW_INCOMPLETE: "Проверьте вид категории и заполненные реквизиты. Пустые дата присвоения и документ допустимы.",
  CATEGORY_DICTIONARY_MISSING: "Категория отсутствует в справочнике. Проверьте выбранное значение.",
  CATEGORY_POSSIBLE_DUPLICATE: "В карточке уже есть похожая категория. Сверьте действующую запись.",
  CARD_METADATA_MISSING: "Не удалось создать служебную часть карточки. Повторите принятие предложения.",
  CERTIFICATE_ALREADY_IN_CARD: "Этот сертификат уже внесён в карточку. Обновите предпросмотр.",
  CERTIFICATE_DATE_INVALID: "Проверьте дату выдачи и срок действия сертификата по документу.",
  CERTIFICATE_REVIEW_MUST_MATCH_SOURCE: "Для изменённых сведений сертификата подтвердите сверку с документом.",
  CERTIFICATE_SPECIALTY_INVALID: "Выберите специальность сертификата из действующего справочника.",
  CERTIFICATE_DESTINATION_UNCLEAR: "По исходному тексту нельзя определить связь сертификата. Сверьте документ перед сохранением.",
  PREVIEW_STALE: "Источник или карточка изменились. Обновите предпросмотр и сверьте предложение заново.",
  TRAINING_ALREADY_IN_CARD: "Это обучение уже внесено в карточку. Обновите предпросмотр.",
  INVALID_REVIEWED_PROPOSAL: "Уточнённое предложение изменилось. Обновите предпросмотр и выберите запись снова.",
  INVALID_PROPOSAL_DATE: "Проверьте формат даты в этом предложении.",
};

function sourceText(source: Source): string {
  return `Пакет ${source.import_code} · ${source.file_name} · лист «${source.sheet}», строка ${source.row}${source.column ? `, колонка ${source.column}` : ""} · поле ${SOURCE_FIELD[source.field] || source.field}`;
}

function sameReviewSource(before: Proposal, after: Proposal): boolean {
  return before.status === after.status &&
    before.section === after.section && before.source_value === after.source_value &&
    JSON.stringify(before.source) === JSON.stringify(after.source) &&
    JSON.stringify(before.proposal_data) === JSON.stringify(after.proposal_data);
}

function needsEducationAnalysis(item: Proposal): boolean {
  return item.section === "education" && !item.split_available && item.source_fragment_index == null &&
    (item.status === "review" || Boolean(item.ai_education_saved) ||
      (item.source_value.match(/\b(?:19|20)\d{2}\b/g) || []).length > 1);
}

function ProposalTable({ rows, selected, onToggle, onAnalyze, onAnalyzeEducation, renderAnalysis, busy }: { rows: Proposal[]; selected?: string[]; onToggle?: (item: Proposal) => void; onAnalyze?: (item: Proposal) => void; onAnalyzeEducation?: (item: Proposal) => void; renderAnalysis?: (item: Proposal) => React.ReactNode; busy?: boolean }) {
  return <div className="overflow-x-auto"><table className="min-w-full border-collapse text-left text-sm">
    <thead><tr className="border-b">{onToggle ? <th className="p-2">Выбор</th> : null}<th className="p-2">Поле</th><th className="p-2">В карточке</th><th className="p-2">В контрольном списке</th><th className="p-2">Предлагается</th><th className="p-2">Статус</th><th className="p-2">Источник</th></tr></thead>
    <tbody>{rows.map((item, index) => { const analysis = renderAnalysis?.(item); return <React.Fragment key={`${item.source.sheet}-${item.source.row}-${item.source.field}-${index}`}><tr className="border-b align-top">
      {onToggle ? <td className="p-2">{item.save_allowed && item.proposal_id ? <label className="flex items-center gap-1 whitespace-nowrap"><input type="checkbox" aria-label={`${item.status === "difference" ? "Заменить" : "Дополнить"}: ${item.label}, строка ${item.source.row}`} checked={selected?.includes(item.proposal_id) || false} onChange={() => onToggle(item)} />{item.status === "difference" ? "Заменить" : "Дополнить"}</label> : "—"}</td> : null}
      <th className="p-2 font-medium">{item.label}</th><td className="p-2">{item.current || "—"}</td>
      <td className="max-w-64 whitespace-pre-wrap break-words p-2">{item.source_fragment || item.source_value}
        {item.source_fragment && item.source_fragment !== item.source_value ? <details className="mt-2 text-xs"><summary className="cursor-pointer text-blue-700">Показать исходную ячейку</summary><p className="mt-1 whitespace-pre-wrap">{item.source_value}</p></details> : null}</td><td className="p-2">{item.proposal || "—"}</td>
      <td className="p-2">{STATUS[item.status] || item.status}{item.reason ? <p className="mt-1 text-xs text-zinc-500">{REASON[item.reason] || item.reason}</p> : null}
        {onAnalyze && item.section === "training" && item.status === "review" ? <button type="button" disabled={busy} className="mt-2 rounded border border-blue-600 px-2 py-1 text-blue-700 disabled:opacity-50" onClick={() => onAnalyze(item)}>Разобрать с ИИ</button> : null}
        {onAnalyzeEducation && needsEducationAnalysis(item) ?
          <button type="button" disabled={busy} className="mt-2 rounded border border-blue-600 px-2 py-1 text-blue-700 disabled:opacity-50" onClick={() => onAnalyzeEducation(item)}>Разобрать с ИИ</button> : null}
      </td>
      <td className="min-w-48 p-2 text-xs">{sourceText(item.source)}</td>
    </tr>{analysis ? <tr><td colSpan={onToggle ? 7 : 6} className="p-2">{analysis}</td></tr> : null}</React.Fragment>; })}</tbody>
  </table></div>;
}

export default function ControlListCardPreviewDialog({ personId, initialBatchId, initialRowNumber, onClose, onSaved }: { personId: number; initialBatchId?: number; initialRowNumber?: number; onClose: () => void; onSaved: () => void }) {
  const [batches, setBatches] = React.useState<Batch[]>([]);
  const [batchId, setBatchId] = React.useState(initialBatchId ? String(initialBatchId) : "");
  const [splitEducationIds, setSplitEducationIds] = React.useState<number[]>([]);
  const [confirmationToken, setConfirmationToken] = React.useState<string | null>(null);
  const [preview, setPreview] = React.useState<Preview | null>(null);
  const [selected, setSelected] = React.useState<string[]>([]);
  const [replacementIds, setReplacementIds] = React.useState<string[]>([]);
  const [refreshKey, setRefreshKey] = React.useState(0);
  const [requestId, setRequestId] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState("");
  const [stale, setStale] = React.useState<string[]>([]);
  const [error, setError] = React.useState("");
  const [saveError, setSaveError] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [refreshPending, setRefreshPending] = React.useState(false);
  const [analyses, setAnalyses] = React.useState<Record<string, AiAnalysis>>({});
  const [educationAnalyses, setEducationAnalyses] = React.useState<Record<string, AiEducationAnalysis>>({});
  const [reviewDrafts, setReviewDrafts] = React.useState<Record<string, ReviewDraft>>({});
  const [expandedReviews, setExpandedReviews] = React.useState<Record<string, boolean>>({});
  const [singleErrors, setSingleErrors] = React.useState<Record<string, string>>({});
  const singleRequestIds = React.useRef<Record<string, string>>({});
  const [medicalSpecialties, setMedicalSpecialties] = React.useState<MedicalSpecialty[]>([]);
  const kinds = useEducationProgramKinds(Boolean(preview?.proposals.some((item) => item.section === "education" && ["review", "add"].includes(item.status))));
  const retainSavedAi = React.useRef(false);
  const refreshSnapshot = React.useRef<{ preview: Preview; drafts: Record<string, ReviewDraft>; selected: string[];
    replacementIds: string[]; analyses: Record<string, AiAnalysis> } | null>(null);
  const autoAnalysisKey = React.useRef("");
  const base = `/api/ppr/persons/${personId}/control-list-preview/batches`;

  React.useEffect(() => {
    if (!preview?.proposals.some((item) => item.section === "certificate" && ["review", "add"].includes(item.status))) return;
    let live = true;
    void apiFetchJson<{ items: MedicalSpecialty[] }>("/directory/medical-specialties", { query: { is_active: true, limit: 1000 } })
      .then((result) => { if (live) setMedicalSpecialties(result.items.filter((row) => row.is_active)); })
      .catch((cause) => { if (live) setError(String((cause as Error)?.message || "Не удалось загрузить специальности")); });
    return () => { live = false; };
  }, [preview]);

  React.useEffect(() => {
    let live = true;
    void apiFetchJson<{ batches: Batch[] }>(base).then((data) => { if (live) setBatches(data.batches); })
      .catch((err) => { if (live) setError(String(err?.message || "Не удалось загрузить пакеты")); });
    return () => { live = false; };
  }, [base]);

  React.useEffect(() => {
    if (!batchId) { setPreview(null); return; }
    let live = true;
    setBusy(true);
    const query = new URLSearchParams();
    if (confirmationToken) query.set("confirmation_token", confirmationToken);
    splitEducationIds.forEach((id) => query.append("split_education_record_ids", String(id)));
    void apiFetchJson<Preview>(`${base}/${batchId}${query.size ? `?${query}` : ""}`)
      .then((data) => { if (live) {
        const snapshot = refreshSnapshot.current;
        refreshSnapshot.current = null;
        const prior = new Map(snapshot?.preview.proposals.map((item) => [item.proposal_id, item]) || []);
        const current = new Map(data.proposals.map((item) => [item.proposal_id, item]));
        const sameCard = Boolean(snapshot && snapshot.preview.card_revision === data.card_revision);
        const unchanged = (id: string) => {
          const before = prior.get(id);
          const after = current.get(id);
          return sameCard && Boolean(before && after && sameReviewSource(before, after));
        };
        const pending = Object.entries(snapshot?.drafts || {}).filter(([id, draft]) => {
          const before = prior.get(id);
          return draft.document_checked || draft.confirmed ||
            JSON.stringify(draft.record) !== JSON.stringify(before?.proposal_data || {});
        });
        const needsRecheck = snapshot && (pending.some(([id]) => !unchanged(id)) ||
          snapshot.selected.some((id) => !current.has(id) || !sameCard) ||
          (Object.keys(snapshot.analyses).length > 0 && snapshot.preview.preview_revision !== data.preview_revision));
        setPreview(data); setError(""); setSaveError("");
        setExpandedReviews((old) => ({ ...old, ...Object.fromEntries(data.proposals.filter((item) =>
          item.section === "education" && item.source_fragment_index != null && item.proposal_id).map((item) => [item.proposal_id!, true])) }));
        if (snapshot) {
          setStale(needsRecheck ? ["Исходная строка или данные карточки изменились. Сверьте предложения заново."] : []);
          setNotice(needsRecheck ? "" : pending.length ? "Несохранённые уточнения сохранены." : "");
        }
        setReviewDrafts(Object.fromEntries(data.proposals.filter((item) =>
          item.proposal_id && ["review", "add"].includes(item.status) && ["education", "training", "category", "certificate"].includes(item.section)
        ).map((item) => [item.proposal_id!, snapshot?.drafts[item.proposal_id!] &&
          sameReviewSource(prior.get(item.proposal_id!)!, item) ? {
            ...snapshot.drafts[item.proposal_id!], document_checked: unchanged(item.proposal_id!) && snapshot.drafts[item.proposal_id!].document_checked,
            confirmed: unchanged(item.proposal_id!) && snapshot.drafts[item.proposal_id!].confirmed,
          } :
          { record: { ...(item.proposal_data || {}) }, document_checked: false, confirmed: false }])));
        if (retainSavedAi.current) {
          retainSavedAi.current = false;
          setAnalyses((old) => Object.fromEntries(Object.entries(old).map(([key, analysis]) => [key, {
            ...analysis, stale: true, courses: analysis.courses.map((course) => course.status === "in_card" ? course :
              { ...course, status: "needs_check", reason: "Предпросмотр изменился; повторите разбор с ИИ", selected: false, acceptance_token: null }),
          }])));
        } else if (snapshot && snapshot.preview.preview_revision === data.preview_revision) {
          setAnalyses(snapshot.analyses);
        } else setAnalyses({});
        const unique = new Set<string>();
        const defaultSelected = data.proposals.filter((item) => {
          if (initialRowNumber) return false;
          if (!item.save_allowed || item.status !== "add" || !item.proposal_id) return false;
          const key = item.section === "general" ? `${item.section}:${item.field_key}` : item.proposal_id;
          if (unique.has(key)) return false;
          unique.add(key); return true;
        }).map((item) => item.proposal_id!);
        const preservedSelected = snapshot?.selected.filter((id) => sameCard && current.has(id) &&
          JSON.stringify(prior.get(id)) === JSON.stringify(current.get(id)));
        setSelected(snapshot ? preservedSelected || [] : defaultSelected);
        setReplacementIds(snapshot ? snapshot.replacementIds.filter((id) => preservedSelected?.includes(id)) : []);
      } })
      .catch((err) => { if (live) { setPreview(null); setError(String(err?.message || "Не удалось построить предпросмотр")); } })
      .finally(() => { if (live) { setBusy(false); setRefreshPending(false); } });
    return () => { live = false; };
  }, [base, batchId, confirmationToken, refreshKey, initialRowNumber, splitEducationIds]);

  async function confirmRow(rowId: number) {
    if (!batchId) return;
    setBusy(true); setError("");
    try {
      const result = await apiFetchJson<{ confirmation_token: string }>(`${base}/${batchId}/confirm-row`, { method: "POST", body: { row_id: rowId, confirmation_token: confirmationToken } });
      setConfirmationToken(result.confirmation_token);
    } catch (err) { setError(String((err as Error)?.message || "Не удалось подтвердить строку")); }
    finally { setBusy(false); }
  }

  function toggle(item: Proposal) {
    if (!item.proposal_id) return;
    const id = item.proposal_id;
    setSelected((old) => old.includes(id) ? old.filter((value) => value !== id) : [...old, id]);
    if (item.status === "difference") setReplacementIds((old) => old.includes(id) ? old.filter((value) => value !== id) : [...old, id]);
    setRequestId(null); setStale([]); setNotice(""); setSaveError("");
  }

  function editReview(id: string, patch: Partial<ReviewDraft>) {
    setReviewDrafts((old) => ({ ...old, [id]: { ...old[id], ...patch, confirmed: false } }));
    delete singleRequestIds.current[id];
    setRequestId(null); setNotice(""); setSaveError("");
  }

  function reviewField(id: string, key: string, value: string | number | null) {
    editReview(id, { record: { ...reviewDrafts[id].record, [key]: value }, document_checked: false });
  }

  async function acceptSingle(item: Proposal, override?: Record<string, string | number | null>, checkedOverride = false, courseIndex?: number) {
    if (!batchId || !preview || !item.proposal_id || busy || refreshPending || item.destination === "uncertain" || !["review", "add"].includes(item.status) || item.split_available) return;
    const id = item.proposal_id;
    const key = courseIndex === undefined ? id : `${id}:${courseIndex}`;
    const draft = reviewDrafts[id];
    const record = override || draft?.record || item.proposal_data;
    if (!record) return;
    const documentChecked = override ? checkedOverride : Boolean(draft?.document_checked);
    const request = singleRequestIds.current[key] || crypto.randomUUID();
    singleRequestIds.current[key] = request;
    setBusy(true); setSingleErrors((old) => ({ ...old, [key]: "" }));
    try {
      await apiFetchJson(`${base}/${batchId}/save`, { method: "POST", body: {
        request_id: request, preview_revision: preview.preview_revision, proposal_ids: [], replacement_ids: [],
        split_education_record_ids: splitEducationIds,
        confirmation_token: confirmationToken, ai_records: [], ai_rejections: [],
        reviewed_records: [{ proposal_id: id, section: item.section, record,
          document_checked: documentChecked, confirmed: true }],
      } });
      delete singleRequestIds.current[key];
      if (courseIndex === undefined) setPreview((old) => old ? { ...old, proposals: old.proposals.map((row) => row.proposal_id === id ?
        { ...row, status: "in_card", current: row.proposal || row.source_value } : row) } : old);
      else setAnalyses((old) => ({ ...old, [id]: { ...old[id], courses: old[id].courses.map((course, index) =>
        index === courseIndex ? { ...course, status: "in_card", selected: false } : course) } }));
      setSelected((old) => old.filter((value) => value !== id));
      if (courseIndex === undefined) setReviewDrafts((old) => {
        const next = { ...old };
        delete next[id];
        return next;
      });
      setNotice("Запись внесена в карточку.");
      refreshSnapshot.current = { preview,
        drafts: Object.fromEntries(Object.entries(reviewDrafts).filter(([draftId]) => draftId !== id || courseIndex !== undefined)),
        selected: selected.filter((value) => value !== id),
        replacementIds, analyses };
      if (courseIndex !== undefined) retainSavedAi.current = true;
      onSaved();
      setRefreshPending(true);
      setRefreshKey((value) => value + 1);
    } catch (cause) {
      const detail = (cause as { details?: { detail?: { code?: string } } })?.details?.detail;
      setSingleErrors((old) => ({ ...old, [key]: SAVE_ERROR[detail?.code || ""] ||
        String((cause as Error)?.message || "Не удалось принять предложение") }));
    } finally { setBusy(false); }
  }

  function renderReview(item: Proposal) {
    if (!item.proposal_id || !["review", "add"].includes(item.status) ||
        !["education", "training", "category", "certificate"].includes(item.section)) return null;
    const id = item.proposal_id;
    const draft = reviewDrafts[id];
    if (!draft) return null;
    const today = new Date().toISOString().slice(0, 10);
    const assigned = String(draft.record.assigned_at || "");
    const issued = String(draft.record.issued_at || "");
    const expiry = String(draft.record.valid_until || "");
    const ready = item.section === "training" ? true : item.section === "education" ? Boolean(draft.record.education_kind &&
      kinds.items.some((kind) => kind.code === draft.record.education_kind && kind.is_active)) :
      item.section === "category" ? Boolean(draft.record.category && draft.record.specialty && draft.record.document_basis &&
        assigned && expiry && assigned <= today && assigned <= expiry) :
      Boolean(draft.record.kind === "SPECIALIST_CERTIFICATION" && draft.record.specialty &&
        medicalSpecialties.some((row) => row.medical_specialty_id === draft.record.medical_specialty_id && row.name === draft.record.specialty) &&
        issued && expiry && issued <= today && issued <= expiry);
    return <div className="mt-3 rounded border border-amber-400 p-3 text-sm" aria-label={`Уточнение: ${item.label}, строка ${item.source.row}${item.source_fragment_index != null ? `, запись ${item.source_fragment_index + 1}` : ""}`}>
      <p className="font-medium">{sourceText(item.source)}</p>
      {item.source_fragment_index != null ? <p className="mt-1 font-semibold">Запись {item.source_fragment_index + 1} из 2</p> : null}
      {item.source_fragment ? <details className="mt-1"><summary className="cursor-pointer text-blue-700">Показать исходную ячейку</summary><p className="whitespace-pre-wrap">{item.source_value}</p></details> :
        <p className="mt-1 whitespace-pre-wrap">Исходная ячейка: {item.source_value}</p>}
      {item.source_fragment ? <p className="mt-1 whitespace-pre-wrap">Фрагмент записи: {item.source_fragment}</p> : null}
      {item.current ? <p className="mt-1">В карточке: {item.current}</p> : <p className="mt-1">В карточке запись не найдена.</p>}
      {expandedReviews[id] ? <fieldset disabled={busy || refreshPending} className="border-0 p-0">{item.section === "education" ? <>
        <div className="mt-2 grid gap-1 sm:grid-cols-2">
          <p>Учебное заведение: {draft.record.institution_name || "—"}</p>
          <p>Тип учреждения: {draft.record.institution_type === "university" ? "ВУЗ" : draft.record.institution_type === "college" ? "Колледж" : "не определён"}</p>
          <p>Год окончания из списка: {item.source_year || "не указан"}</p>
          {item.source_level ? <p>Уровень из списка: {item.source_level}</p> : null}
          {item.source_document ? <p>Документ из списка: {item.source_document}</p> : null}
          {draft.record.specialty ? <p>Специальность из списка: {draft.record.specialty}</p> : null}
          {draft.record.diploma_number ? <p>Документ об образовании №: {draft.record.diploma_number}</p> : null}
          <p>Дата начала: {draft.record.started_at || "не указана"}{item.date_quality?.started_at === "calculated" ? " · Расчётная" : ""}</p>
          <p>Дата окончания: {draft.record.completed_at || "не указана"}{item.date_quality?.completed_at === "calculated" ? " · Расчётная" : ""}</p>
        </div>
        {!draft.record.institution_type && item.source_year ? <p className="mt-1 text-amber-700">Тип учреждения не определён: даты не рассчитаны.</p> : null}
        <p className="mt-1 text-zinc-600">Недостающие сведения об уровне, специальности и документе внесите в личной карточке через «Редактировать» после сверки.</p>
        <label className="mt-2 block">Вид образования по документу
          <select className="ml-2 rounded border bg-transparent p-1" aria-label={`Вид образования по документу, строка ${item.source.row}${item.source_fragment_index != null ? `, запись ${item.source_fragment_index + 1}` : ""}`}
            value={draft.record.education_kind || ""} onChange={(event) => reviewField(id, "education_kind", event.target.value || null)}>
            <option value="">Выберите вид</option>{kinds.items.filter((kind) => kind.is_active).map((kind) =>
              <option key={kind.code} value={kind.code}>{kind.name_ru}</option>)}</select></label>
        <div className="mt-2 grid gap-2 md:grid-cols-2">{([
          ["institution_name", "Учебное заведение", "text"], ["education_level", "Уровень образования", "text"],
          ["education_document", "Документ об образовании", "text"], ["specialty", "Специальность", "text"],
          ["qualification", "Квалификация", "text"], ["diploma_number", "Номер документа", "text"],
          ["started_at", "Дата начала", "date"], ["completed_at", "Дата окончания", "date"],
        ] as const).map(([key, label, type]) => <label key={key}>{label}<input className="mt-1 block w-full rounded border bg-transparent p-1"
          aria-label={`${label} образования, строка ${item.source.row}${item.source_fragment_index != null ? `, запись ${item.source_fragment_index + 1}` : ""}`} type={type} value={String(draft.record[key] || "")}
          onChange={(event) => reviewField(id, key, event.target.value || null)} /></label>)}</div>
        {kinds.error ? <p role="alert">{kinds.error}</p> : null}
      </> : item.section === "training" ? <>
        <div className="mt-2 grid gap-2 md:grid-cols-3">{([
          ["title", "Название", "text"], ["organization_name", "Организация", "text"],
          ["hours", "Часы", "number"], ["completed_at", "Точная дата", "date"],
          ["certificate_number", "Номер документа", "text"],
        ] as const).map(([key, label, type]) => <label key={key}>{label}<input className="mt-1 block w-full rounded border bg-transparent p-1"
          aria-label={`${label} обучения, строка ${item.source.row}`} type={type} value={String(draft.record[key] || "")}
          onChange={(event) => reviewField(id, key, event.target.value || null)} /></label>)}
          <label>Вид обучения<select className="mt-1 block w-full rounded border bg-transparent p-1" value={String(draft.record.training_kind || "course")}
            onChange={(event) => reviewField(id, "training_kind", event.target.value)}>
              <option value="course">Курс</option><option value="continuing_education">Повышение квалификации</option>
              <option value="seminar">Семинар</option><option value="master_class">Мастер-класс</option>
              <option value="certificate">Сертификат</option><option value="other">Другое</option>
            </select></label>
        </div>
      </> : item.section === "category" ? <>
        <p className="mt-2">Из источника: {item.category_dictionary_name || "категория не распознана"} (код {item.category_dictionary_code || "—"}), специальность {item.proposal_data?.specialty || "—"}, действует до {item.proposal_data?.valid_until || "—"}.</p>
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          <label>Категория<select className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Категория по документу, строка ${item.source.row}`}
            value={String(draft.record.category || "")} onChange={(event) => reviewField(id, "category", event.target.value || null)}>
            <option value="">Выберите категорию</option><option value="second">Вторая</option><option value="first">Первая</option><option value="highest">Высшая</option>
          </select></label>
          <label>Специальность<input className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Специальность категории, строка ${item.source.row}`}
            value={String(draft.record.specialty || "")} onChange={(event) => reviewField(id, "specialty", event.target.value || null)} /></label>
          <label>Дата присвоения<input className="mt-1 block w-full rounded border bg-transparent p-1" type="date" aria-label={`Дата присвоения категории, строка ${item.source.row}`}
            value={assigned} onChange={(event) => reviewField(id, "assigned_at", event.target.value || null)} /></label>
          <label>Срок действия<input className="mt-1 block w-full rounded border bg-transparent p-1" type="date" aria-label={`Срок действия категории, строка ${item.source.row}`}
            value={expiry} onChange={(event) => reviewField(id, "valid_until", event.target.value || null)} /></label>
          <label>Документ-основание<input className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Документ-основание категории, строка ${item.source.row}`}
            value={String(draft.record.document_basis || "")} onChange={(event) => reviewField(id, "document_basis", event.target.value || null)} /></label>
          <label>Номер документа<input className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Номер документа категории, строка ${item.source.row}`}
            value={String(draft.record.document_number || "")} onChange={(event) => reviewField(id, "document_number", event.target.value || null)} /></label>
          <label>Дата документа<input className="mt-1 block w-full rounded border bg-transparent p-1" type="date" aria-label={`Дата документа категории, строка ${item.source.row}`}
            value={String(draft.record.document_date || "")} onChange={(event) => reviewField(id, "document_date", event.target.value || null)} /></label>
        </div>
      </> : <>
        <p className="mt-2">Из источника: сертификат по специальности {item.proposal_data?.specialty || "—"}, действует до {item.proposal_data?.valid_until || "—"}. Дата выдачи не установлена по сроку действия.</p>
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          <label>Вид<select className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Вид сертификата, строка ${item.source.row}`}
            value={String(draft.record.kind || "")} onChange={(event) => reviewField(id, "kind", event.target.value || null)}>
            <option value="SPECIALIST_CERTIFICATION">Сертификация специалиста</option></select></label>
          <label>Специальность<select className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Специальность сертификата, строка ${item.source.row}`}
            value={String(draft.record.medical_specialty_id || "")} onChange={(event) => {
              const row = medicalSpecialties.find((value) => value.medical_specialty_id === Number(event.target.value));
              editReview(id, { record: { ...draft.record, medical_specialty_id: row?.medical_specialty_id || null, specialty: row?.name || null }, document_checked: false });
            }}><option value="">Выберите специальность</option>{medicalSpecialties.map((row) =>
              <option key={row.medical_specialty_id} value={row.medical_specialty_id}>{row.name}</option>)}</select></label>
          <label>Номер<input className="mt-1 block w-full rounded border bg-transparent p-1" aria-label={`Номер сертификата, строка ${item.source.row}`}
            value={String(draft.record.number || "")} onChange={(event) => reviewField(id, "number", event.target.value || null)} /></label>
          <label>Дата выдачи<input className="mt-1 block w-full rounded border bg-transparent p-1" type="date" aria-label={`Дата выдачи сертификата, строка ${item.source.row}`}
            value={issued} onChange={(event) => reviewField(id, "issued_at", event.target.value || null)} /></label>
          <label>Срок действия<input className="mt-1 block w-full rounded border bg-transparent p-1" type="date" aria-label={`Срок действия сертификата, строка ${item.source.row}`}
            value={expiry} onChange={(event) => reviewField(id, "valid_until", event.target.value || null)} /></label>
        </div>
      </>}
      <label className="mt-2 flex items-center gap-2"><input type="checkbox" checked={draft.document_checked}
        onChange={(event) => editReview(id, { document_checked: event.target.checked })} />Сверил сведения с документом</label>
      {item.section === "education" && (item.source_fragment_index != null || needsEducationAnalysis(item)) ?
        <p className="mt-2 text-zinc-600">{item.source_fragment_index != null ? "Примите каждую запись отдельной кнопкой." : "Разберите неоднозначную ячейку на отдельные записи."} Пустые вид образования и отсутствующие в источнике реквизиты можно уточнить позже.</p> : <button type="button" className="mt-2 rounded border border-blue-600 px-2 py-1 disabled:opacity-50"
        disabled={busy || !ready || !draft.document_checked || item.destination === "uncertain"} onClick={() => { setReviewDrafts((old) => ({ ...old, [id]: { ...old[id], confirmed: !old[id].confirmed } })); setRequestId(null); }}>
        {draft.confirmed ? "Снять выбор" : "Выбрать для сохранения"}</button>}
      {draft.confirmed ? <span className="ml-2">Выбрано и подтверждено</span> : null}
      </fieldset> : <p className="mt-2">Предложение: {item.proposal || Object.values(item.proposal_data || {}).filter(Boolean).join(" · ") || "Реквизиты не распознаны"}</p>}
      {item.destination === "uncertain" ? <p className="mt-2 text-amber-800">Связь сертификата с категорией или обучением не определена. Сверьте исходный текст и документ.</p> : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {item.split_available && item.normalized_record_id ? <button type="button" disabled={busy || refreshPending}
          className="rounded border border-blue-600 px-3 py-1.5 disabled:opacity-50"
          onClick={() => setSplitEducationIds((old) => old.includes(item.normalized_record_id!) ? old : [...old, item.normalized_record_id!])}>Разделить на две записи</button> : null}
        {!item.split_available && !needsEducationAnalysis(item) && (!item.composite || item.section !== "training") ? <button type="button" disabled={busy || refreshPending || item.destination === "uncertain"} className="rounded border border-emerald-600 px-3 py-1.5 disabled:opacity-50"
          aria-label={`Принять предложение: ${item.label}, строка ${item.source.row}${item.source_fragment_index != null ? `, запись ${item.source_fragment_index + 1}` : ""}`} onClick={() => void acceptSingle(item)}>Принять предложение</button> : null}
        {!item.split_available ? <button type="button" disabled={busy || refreshPending} className="rounded border px-3 py-1.5 disabled:opacity-50" onClick={() => setExpandedReviews((old) => ({ ...old, [id]: !old[id] }))}>
          {expandedReviews[id] ? "Скрыть уточнение" : "Уточнить"}</button> : null}
        {singleErrors[id] ? <span role="alert" className="text-red-700">{singleErrors[id]}</span> : null}
      </div>
    </div>;
  }

  function draftList(analysis: AiAnalysis) {
    return analysis.courses.map((course, index) => ({ analysis_token: analysis.analysis_token, index, record: course.record }))
      .filter((_, index) => !analysis.courses[index].rejected && analysis.courses[index].status !== "in_card");
  }

  async function checkAnalysis(proposalId: string, analysis: AiAnalysis) {
    const drafts = draftList(analysis);
    if (!drafts.length) return;
    const checkedValues = JSON.stringify(drafts);
    const result = await apiFetchJson<{ checks: { index: number; status: string; reason?: string | null; saved_record?: AiRecord | null }[] }>(`${base}/${batchId}/validate-ai-training`, {
      method: "POST", body: { confirmation_token: confirmationToken, drafts },
    });
    setAnalyses((old) => {
      const current = old[proposalId];
      if (!current || current.analysis_token !== analysis.analysis_token || JSON.stringify(draftList(current)) !== checkedValues) return old;
      return { ...old, [proposalId]: { ...current, courses: current.courses.map((course, index) => {
        const check = result.checks.find((value) => value.index === index);
        return check ? { ...course, status: check.status, reason: check.reason,
          record: check.status === "in_card" && check.saved_record ? check.saved_record : course.record,
          selected: check.status === "ready" && course.selected,
          acceptance_token: check.status === "ready" ? course.acceptance_token : null } : course;
      }) } };
    });
  }

  async function analyze(item: Proposal) {
    if (!batchId || !item.proposal_id) return;
    setBusy(true); setError("");
    try {
      const result = await apiFetchJson<{ mode: string; analysis_token: string; rejected_source_spans?: string[]; courses: Omit<AiCourse, "status" | "selected" | "rejected" | "acceptance_token">[] }>(`${base}/${batchId}/analyze-training`, {
        method: "POST", body: { proposal_id: item.proposal_id, confirmation_token: confirmationToken },
      });
      const analysis: AiAnalysis = { mode: result.mode, analysis_token: result.analysis_token,
        courses: result.courses.map((course) => ({ ...course, status: "needs_check", selected: false,
          rejected: result.rejected_source_spans?.includes(course.source_span) ?? false, acceptance_token: null })) };
      setAnalyses((old) => ({ ...old, [item.proposal_id!]: analysis }));
      await checkAnalysis(item.proposal_id, analysis);
    } catch (err) { setError(String((err as Error)?.message || "Не удалось разобрать запись")); }
    finally { setBusy(false); }
  }

  async function analyzeEducation(item: Proposal) {
    if (!batchId || !item.proposal_id || busy) return;
    setBusy(true); setError("");
    try {
      const result = await apiFetchJson<AiEducationAnalysis>(`${base}/${batchId}/analyze-education`, {
        method: "POST", body: { proposal_id: item.proposal_id, confirmation_token: confirmationToken },
      });
      setEducationAnalyses((old) => ({ ...old, [item.proposal_id!]: result }));
    } catch (cause) {
      setError(String((cause as Error)?.message || "Не удалось разобрать образование. Используйте ручное разделение."));
    } finally { setBusy(false); }
  }

  function editAiEducation(proposalId: string, index: number, key: string, value: string | null) {
    delete singleRequestIds.current[`${proposalId}:education:${index}`];
    setSingleErrors((old) => ({ ...old, [`${proposalId}:education:${index}`]: "" }));
    setEducationAnalyses((old) => ({ ...old, [proposalId]: { ...old[proposalId], records: old[proposalId].records.map((entry, i) => {
      if (i !== index) return entry;
      const record = { ...entry.record, [key]: value };
      const dateQuality = { ...entry.date_quality };
      if (key === "source_span" || key === "institution_name") {
        for (const field of ["started_at", "completed_at"] as const) {
          if (dateQuality[field] === "calculated") record[field] = null;
        }
        delete dateQuality.started_at; delete dateQuality.completed_at;
      } else if (key === "started_at" || key === "completed_at") delete dateQuality[key];
      return { ...entry, status: "review", reason: null, source_year: key === "source_span" ? null : entry.source_year,
        date_quality: dateQuality, record };
    }) } }));
  }

  async function acceptAiEducation(item: Proposal, index: number) {
    const id = item.proposal_id;
    const analysis = id ? educationAnalyses[id] : null;
    const entry = analysis?.records[index];
    if (!id || !analysis || !entry || !batchId || !preview || busy || refreshPending || entry.status === "in_card") return;
    const key = `${id}:education:${index}`;
    const request = singleRequestIds.current[key] || crypto.randomUUID();
    singleRequestIds.current[key] = request;
    setBusy(true); setSingleErrors((old) => ({ ...old, [key]: "" }));
    try {
      await apiFetchJson(`${base}/${batchId}/save`, { method: "POST", body: {
        request_id: request, preview_revision: preview.preview_revision,
        proposal_ids: [], replacement_ids: [], confirmation_token: confirmationToken,
        split_education_record_ids: splitEducationIds,
        ai_records: [], ai_rejections: [], reviewed_records: [],
        ai_education_records: [{ analysis_token: analysis.analysis_token, index, record: entry.record }],
      } });
      delete singleRequestIds.current[key];
      setEducationAnalyses((old) => ({ ...old, [id]: { ...old[id], records: old[id].records.map((row, i) =>
        i === index ? { ...row, status: "in_card", reason: null } : row) } }));
      setNotice("Запись внесена в карточку.");
      onSaved();
      setRefreshPending(true);
      setRefreshKey((value) => value + 1);
    } catch (cause) {
      const detail = (cause as { details?: { detail?: { code?: string } } })?.details?.detail;
      setSingleErrors((old) => ({ ...old, [key]: SAVE_ERROR[detail?.code || ""] ||
        String((cause as Error)?.message || "Не удалось принять предложение") }));
    } finally { setBusy(false); }
  }

  function renderAiEducation(item: Proposal) {
    const id = item.proposal_id || "";
    const analysis = educationAnalyses[id];
    if (!analysis) return null;
    return <div className="mt-3 rounded border border-blue-300 bg-blue-50 p-3 text-sm dark:bg-zinc-900" data-testid={`ai-education-${item.source.row}`}>
      <p className="font-medium">{analysis.mode === "model" ? "Предложения ИИ — проверьте каждый фрагмент" :
        "ИИ не смог разобрать ячейку. Разделите её вручную и укажите фрагмент для каждой записи."}</p>
      <details className="mt-1"><summary className="cursor-pointer text-blue-700">Показать исходную ячейку</summary><p className="whitespace-pre-wrap">{item.source_value}</p></details>
      {analysis.records.map((entry, index) => <div key={index} className="mt-3 rounded border bg-white p-3 dark:bg-zinc-950">
        <div className="flex items-center gap-3"><strong>Запись {index + 1}</strong><span>{entry.status === "in_card" ? "Внесено в карточку" :
          entry.status === "duplicate" ? "Похожая запись в карточке" : "Требуется проверка"}</span></div>
        <fieldset disabled={busy || refreshPending || entry.status === "in_card"} className="mt-2 border-0 p-0">
          <label className="block">Исходный фрагмент<input className="mt-1 block w-full rounded border bg-transparent p-1.5"
            aria-label={`Фрагмент образования ИИ, строка ${item.source.row}, запись ${index + 1}`}
            value={String(entry.record.source_span || "")} onChange={(event) => editAiEducation(id,index,"source_span",event.target.value)} /></label>
          <p className="mt-1 text-xs">Год окончания из фрагмента: {entry.source_year || "не определён"}</p>
          <div className="mt-2 grid gap-2 md:grid-cols-2">{([
            ["institution_name","Учебное заведение","text"], ["education_level","Уровень образования","text"],
            ["education_document","Документ об образовании","text"], ["specialty","Специальность","text"],
            ["qualification","Квалификация","text"], ["diploma_number","Номер документа","text"],
            ["started_at","Дата начала","date"], ["completed_at","Дата окончания","date"],
          ] as const).map(([field,label,type]) => <label key={field}>{label}{entry.date_quality[field] === "calculated" &&
            entry.record[field] ? " · Расчётная" : ""}<input className="mt-1 block w-full rounded border bg-transparent p-1.5"
            aria-label={`${label} образования ИИ, строка ${item.source.row}, запись ${index + 1}`} type={type}
            value={String(entry.record[field] || "")} onChange={(event) => editAiEducation(id,index,field,event.target.value || null)} /></label>)}</div>
          <div className="mt-2 flex flex-wrap gap-3"><label>Вид образования<select className="ml-2 rounded border bg-transparent p-1"
            aria-label={`Вид образования ИИ, строка ${item.source.row}, запись ${index + 1}`}
            value={String(entry.record.education_kind || "")} onChange={(event) => editAiEducation(id,index,"education_kind",event.target.value || null)}>
            <option value="">Не указан</option>{kinds.items.filter((kind) => kind.is_active).map((kind) =>
              <option key={kind.code} value={kind.code}>{kind.name_ru}</option>)}</select></label>
            <label>Тип учреждения<select className="ml-2 rounded border bg-transparent p-1"
              value={String(entry.record.institution_type || "")} onChange={(event) => editAiEducation(id,index,"institution_type",event.target.value || null)}>
              <option value="">Не определён</option><option value="university">ВУЗ</option><option value="college">Колледж</option></select></label></div>
        </fieldset>
        <div className="mt-3 flex flex-wrap items-center gap-3">{entry.status !== "in_card" ? <button type="button"
          className="rounded border border-emerald-600 px-3 py-1.5 disabled:opacity-50"
          aria-label={`Принять предложение: образование ИИ, строка ${item.source.row}, запись ${index + 1}`}
          disabled={busy || refreshPending} onClick={() => void acceptAiEducation(item,index)}>Принять предложение</button> : null}
          {entry.reason && entry.status !== "in_card" ? <span className="text-amber-700">{entry.reason}</span> : null}
          {singleErrors[`${id}:education:${index}`] ? <span role="alert" className="text-red-700">{singleErrors[`${id}:education:${index}`]}</span> : null}</div>
      </div>)}
    </div>;
  }

  React.useEffect(() => {
    if (!preview || !initialRowNumber || !batchId) return;
    const item = preview.proposals.find((proposal) => proposal.section === "training" && proposal.source.row === initialRowNumber && proposal.status === "review");
    if (!item?.proposal_id) return;
    const key = `${batchId}:${preview.preview_revision}:${item.proposal_id}`;
    if (autoAnalysisKey.current === key) return;
    autoAnalysisKey.current = key;
    void analyze(item);
  }, [preview, batchId, initialRowNumber]);

  function editAi(proposalId: string, index: number, patch: Partial<AiCourse> | { record: AiRecord }) {
    delete singleRequestIds.current[`${proposalId}:${index}`];
    setAnalyses((old) => {
      const analysis = old[proposalId];
      if (!analysis) return old;
      return { ...old, [proposalId]: { ...analysis, courses: analysis.courses.map((course, i) => i === index ?
        { ...course, ...patch, status: "needs_check", reason: null, selected: false,
          rejected: false, acceptance_token: null, document_checked: "record" in patch ? false : course.document_checked } : course) } };
    });
    setRequestId(null);
  }

  async function acceptAi(proposalId: string, index: number) {
    const analysis = analyses[proposalId];
    const course = analysis?.courses[index];
    if (!batchId || !analysis || !course || course.status !== "ready" || busy) return;
    const recordVersion = JSON.stringify(course.record);
    setBusy(true); setError("");
    try {
      const result = await apiFetchJson<{ check: { status: string; reason?: string | null }; acceptance_token: string | null }>(`${base}/${batchId}/accept-ai-training`, {
        method: "POST", body: { confirmation_token: confirmationToken,
          draft: { analysis_token: analysis.analysis_token, index, record: course.record } },
      });
      setAnalyses((old) => {
        const current = old[proposalId];
        if (!current || current.analysis_token !== analysis.analysis_token ||
            JSON.stringify(current.courses[index]?.record) !== recordVersion) return old;
        return { ...old, [proposalId]: { ...current, courses: current.courses.map((value, i) => i === index ? {
          ...value, status: result.check.status, reason: result.check.reason,
          selected: result.check.status === "ready" && Boolean(result.acceptance_token),
          rejected: false, acceptance_token: result.acceptance_token,
        } : value) } };
      });
      setRequestId(null);
    } catch (err) { setError(String((err as Error)?.message || "Не удалось принять предложение ИИ")); }
    finally { setBusy(false); }
  }

  function rejectAi(proposalId: string, index: number) {
    setAnalyses((old) => {
      const analysis = old[proposalId];
      if (!analysis) return old;
      return { ...old, [proposalId]: { ...analysis, courses: analysis.courses.map((course, i) => i === index ?
        { ...course, selected: false, rejected: true, acceptance_token: null } : course) } };
    });
    setRequestId(null);
  }

  function renderAi(item: Proposal) {
    const proposalId = item.proposal_id || "";
    const analysis = analyses[proposalId];
    if (!analysis) return null;
    return <div className="rounded border border-blue-200 bg-blue-50 p-3 dark:bg-zinc-900">
      <p className="text-sm font-medium">{analysis.mode === "model" ? "Предложения ИИ — проверьте каждое поле" : "Модель недоступна. Разберите исходный текст вручную."}</p>
      {analysis.courses.map((course, index) => <div key={index} className="mt-3 rounded border bg-white p-3 dark:bg-zinc-950">
        <div className="flex flex-wrap items-center gap-3"><strong>Курс {index + 1}</strong><span className="text-xs">Фрагмент: «{course.source_span}»</span></div>
        <p className="mt-2 text-xs">Год: {course.fields.year?.value ?? "—"}{course.fields.year?.quote ? ` · из текста: «${course.fields.year.quote}»` : " · в источнике не найден"}</p><div className="mt-2 grid gap-2 md:grid-cols-3">
          {([ ["title", "Название"], ["completed_at", "Точная дата"], ["hours", "Часы"], ["organization_name", "Организация"], ["certificate_number", "Документ"] ] as const).map(([field, label]) =>
            <label key={field} className="text-xs">{label}<input className="mt-1 block w-full rounded border bg-transparent p-1.5 text-sm" aria-label={`${label}, курс ${index + 1}, строка ${item.source.row}`}
              type={field === "completed_at" ? "date" : field === "hours" ? "number" : "text"} value={course.record[field] ?? ""} disabled={course.status === "in_card"}
              onChange={(event) => editAi(proposalId, index, { record: { ...course.record, [field]: event.target.value || null } })} />
              {course.status === "in_card" && field === "completed_at" && !course.fields.completed_at?.quote && course.fields.year?.value && course.record.completed_at ?
                <span className="block text-amber-700">В Excel указан только год: {course.fields.year.value}; точная дата сохранена в карточке: {course.record.completed_at.split("-").reverse().join(".")}</span> :
                course.fields[field]?.quote ? <span className="block text-zinc-600">Из текста: «{course.fields[field].quote}»</span> :
                field === "completed_at" && course.fields.year?.value ? <span className="block text-amber-700">В источнике только год {course.fields.year.value}; точная дата остаётся пустой</span> :
                <span className="block text-amber-700">В источнике не найдено</span>}</label>)}
          <label className="text-xs">Вид обучения<select className="mt-1 block w-full rounded border bg-transparent p-1.5 text-sm" value={course.record.training_kind} disabled={course.status === "in_card"}
            onChange={(event) => editAi(proposalId, index, { record: { ...course.record, training_kind: event.target.value } })}>
              <option value="course">Курс</option><option value="continuing_education">Повышение квалификации</option><option value="seminar">Семинар</option><option value="master_class">Мастер-класс</option><option value="certificate">Сертификат</option><option value="other">Другое</option>
            </select></label>
        </div>{course.status !== "in_card" ? <label className="mt-2 flex items-center gap-2 text-sm"><input type="checkbox"
          checked={Boolean(course.document_checked)} onChange={(event) => setAnalyses((old) => ({ ...old, [proposalId]: {
            ...old[proposalId], courses: old[proposalId].courses.map((value, i) => i === index ?
              { ...value, document_checked: event.target.checked } : value) } }))} />Сверил сведения с документом</label> : null}
        <div className="mt-2 flex flex-wrap items-center gap-3"><span className="text-sm">{
          course.status === "in_card" ? "Внесено в карточку" : course.rejected ? "Отклонено" :
          course.selected && course.acceptance_token ? "Принято" : course.status === "ready" ? "Ожидает решения" :
          course.status === "duplicate" ? "Дубль" : "Требуется уточнение"
        }{course.reason && course.status !== "in_card" ? `: ${course.reason}` : ""}</span>
          {course.status !== "in_card" ? <>
            <button type="button" className="rounded border border-emerald-600 px-2 py-1 text-sm disabled:opacity-50"
              aria-label={`Принять предложение: курс ${index + 1}, строка ${item.source.row}`}
              disabled={busy || analysis.stale || course.rejected || course.status === "duplicate"}
              onClick={() => void acceptSingle(item, { ...course.record, source_span: course.source_span }, Boolean(course.document_checked), index)}>Принять предложение</button>
            <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() =>
              document.querySelector<HTMLInputElement>(`[aria-label="Название, курс ${index + 1}, строка ${item.source.row}"]`)?.focus()}>Уточнить</button>
            <button type="button" className="rounded border border-emerald-600 px-2 py-1 text-sm disabled:opacity-50" aria-label={`Принять курс ${index + 1}, строка ${item.source.row}`}
              disabled={busy || course.status !== "ready" || Boolean(course.selected && course.acceptance_token)} onClick={() => void acceptAi(proposalId, index)}>Принять</button>
            <button type="button" className="rounded border px-2 py-1 text-sm disabled:opacity-50" aria-label={`Отклонить курс ${index + 1}, строка ${item.source.row}`}
              disabled={busy || course.rejected} onClick={() => rejectAi(proposalId, index)}>Отклонить</button>
            {course.rejected ? <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => editAi(proposalId, index, {})}>Вернуть к уточнению</button> : null}
          </> : null}
          {singleErrors[`${proposalId}:${index}`] ? <span role="alert" className="text-red-700">{singleErrors[`${proposalId}:${index}`]}</span> : null}</div>
      </div>)}
      <div className="mt-3 flex gap-3"><button type="button" className="rounded border px-2 py-1 text-sm" disabled={busy || analysis.stale} onClick={() => void checkAnalysis(proposalId, analysis).catch((err) => setError(String(err?.message || err)))}>Проверить записи</button>
        {analysis.mode !== "model" && !analysis.stale && analysis.courses.length < 5 ? <button type="button" className="rounded border px-2 py-1 text-sm" onClick={() => setAnalyses((old) => ({ ...old, [proposalId]: { ...old[proposalId], courses: [...old[proposalId].courses, { source_span: item.source_value, fields: {}, record: { training_kind: "course", title: null, hours: null, completed_at: null, organization_name: null, certificate_number: null }, status: "needs_check", selected: false, rejected: false, acceptance_token: null }] } }))}>Добавить запись вручную</button> : null}</div>
    </div>;
  }

  async function save() {
    const aiRecords = Object.values(analyses).flatMap((analysis) => analysis.courses.map((course, index) => ({
      analysis_token: analysis.analysis_token, index, record: course.record, acceptance_token: course.acceptance_token,
      selected: course.selected && Boolean(course.acceptance_token) && !course.rejected && course.status === "ready",
    }))).filter((value) => value.selected).map((value) => ({
      analysis_token: value.analysis_token, index: value.index, record: value.record,
      acceptance_token: value.acceptance_token,
    }));
    const aiRejections = Object.values(analyses).flatMap((analysis) => analysis.courses.map((course, index) => (
      course.rejected ? { analysis_token: analysis.analysis_token, index, record: course.record } : null
    )).filter((value): value is { analysis_token: string; index: number; record: AiRecord } => value !== null));
    const reviewedRecords = preview?.proposals.filter((item) => item.proposal_id && reviewDrafts[item.proposal_id]?.confirmed)
      .map((item) => ({ proposal_id: item.proposal_id!, section: item.section, record: reviewDrafts[item.proposal_id!].record,
        document_checked: reviewDrafts[item.proposal_id!].document_checked, confirmed: true })) || [];
    if (!batchId || !preview || (!selected.length && !aiRecords.length && !aiRejections.length && !reviewedRecords.length) || busy) return;
    const id = requestId || crypto.randomUUID();
    setRequestId(id); setBusy(true); setError(""); setSaveError(""); setStale([]); setNotice("");
    try {
      const result = await apiFetchJson<{ saved: unknown[]; replayed: boolean }>(`${base}/${batchId}/save`, { method: "POST", body: {
        request_id: id, preview_revision: preview.preview_revision, proposal_ids: selected,
        split_education_record_ids: splitEducationIds,
        replacement_ids: replacementIds, confirmation_token: confirmationToken, ai_records: aiRecords,
        ai_rejections: aiRejections, reviewed_records: reviewedRecords,
      } });
      setNotice(result.replayed ? "Повторный запрос распознан; записи не дублированы." : `Сохранено предложений: ${result.saved.length}.`);
      if (aiRecords.length && !initialRowNumber) {
        const savedAi = new Set(aiRecords.map((value) => `${value.analysis_token}:${value.index}`));
        setAnalyses((old) => Object.fromEntries(Object.entries(old).map(([key, analysis]) => [key, {
          ...analysis, courses: analysis.courses.map((course, index) => savedAi.has(`${analysis.analysis_token}:${index}`) ?
            { ...course, status: "in_card", reason: null, selected: false, acceptance_token: null } : course),
        }])));
        retainSavedAi.current = true;
      }
      if (initialRowNumber) { setAnalyses({}); autoAnalysisKey.current = ""; }
      refreshSnapshot.current = null;
      setRequestId(null); setRefreshKey((value) => value + 1); onSaved();
    } catch (err) {
      const detail = (err as { details?: { detail?: { code?: string; stale_proposals?: { label: string }[] } } })?.details?.detail;
      if (detail?.code === "PREVIEW_STALE") {
        setStale((detail.stale_proposals || []).map((item) => item.label));
        setSaveError("Карточка или источник изменились. Обновите предпросмотр и проверьте указанные предложения.");
        setRequestId(null);
      } else setSaveError(SAVE_ERROR[detail?.code || ""] || String((err as Error)?.message || "Не удалось сохранить выбор"));
    } finally { setBusy(false); }
  }

  const selectedCount = selected.length + Object.values(reviewDrafts).filter((draft) => draft.confirmed).length +
    Object.values(analyses).reduce((count, analysis) => count + analysis.courses.filter((course) =>
      course.selected && course.acceptance_token && course.status === "ready" && !course.rejected).length, 0);

  const visibleProposals = preview?.proposals.filter((item) => !initialRowNumber || item.source.row === initialRowNumber) ?? [];
  const linkedCertificate = (category: Proposal) => visibleProposals.find((item) => item.section === "certificate" &&
    item.normalized_record_id != null && item.normalized_record_id === category.normalized_record_id &&
    item.source.source_row_id === category.source.source_row_id);
  const hasCategory = (certificate: Proposal) => visibleProposals.some((item) => item.section === "category" &&
    item.normalized_record_id != null && item.normalized_record_id === certificate.normalized_record_id &&
    item.source.source_row_id === certificate.source.source_row_id);
  const rowsFor = (section: string) => visibleProposals.filter((item) => item.section === section ||
    item.section === "certificate" && !hasCategory(item) &&
    (section === "category" ? item.destination === "category" : section === "training" && item.destination !== "category"));
  const proposalDetails = (item: Proposal) => {
    const review = ["review", "add"].includes(item.status) ? renderReview(item) : null;
    const analysis = item.section === "training" && ["review", "add"].includes(item.status) ? renderAi(item) : null;
    const educationAnalysis = item.section === "education" ? renderAiEducation(item) : null;
    const linked = item.section === "category" ? linkedCertificate(item) : null;
    if (!review && !analysis && !educationAnalysis && !linked) return null;
    return <>{review}{educationAnalysis}{linked ? <div className="mt-2 rounded border border-zinc-300 p-3 text-sm" data-testid={`linked-certificate-proposal-${item.source.row}`}>
      <p className="font-medium">Связанный сертификат · {linked.proposal_data?.specialty || "специальность не указана"}</p>
      <p>Срок сертификата: {linked.proposal_data?.valid_until || "не указан"}</p>
      <p>Дата выдачи: {linked.proposal_data?.issued_at || "не указана"}</p>
      <p>Номер: {linked.proposal_data?.number || "не указан"}</p>
      <p className="whitespace-pre-wrap">Исходный текст: {linked.source_fragment || linked.source_value}</p>
      {["review", "add"].includes(linked.status) ? renderReview(linked) : null}
    </div> : null}{analysis}</>;
  };

  return <div role="dialog" aria-modal="true" aria-label="Дополнить из контрольного списка" className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-3">
    <div className="max-h-[94vh] w-full max-w-7xl overflow-y-auto rounded-xl bg-white p-5 text-zinc-900 shadow-xl dark:bg-zinc-950 dark:text-zinc-50">
      <div className="flex items-start justify-between gap-4"><div><h2 className="text-xl font-semibold">Дополнить из контрольного списка</h2><p className="mt-1 text-sm">Проверьте предложения перед сохранением. Назначение из этого окна не меняется.</p></div><button type="button" className="rounded border px-3 py-1.5" onClick={onClose}>Закрыть</button></div>
      <label className="mt-4 block text-sm">Загруженный пакет stage-import
        <select aria-label="Загруженный пакет stage-import" className="mt-1 block w-full rounded border bg-transparent p-2" value={batchId} disabled={Boolean(initialBatchId)} onChange={(event) => { setConfirmationToken(null); setSplitEducationIds([]); setSelected([]); setReplacementIds([]); setReviewDrafts({}); setEducationAnalyses({}); setRequestId(null); setNotice(""); setBatchId(event.target.value); }}>
          <option value="">Выберите пакет</option>{batches.map((batch) => <option key={batch.batch_id} value={batch.batch_id}>{batch.import_code} · {batch.file_name} · {batch.status}</option>)}
        </select>
      </label>
      {error ? <p role="alert" className="mt-3 text-red-700">{error}</p> : null}
      {stale.length ? <p className="mt-2 text-sm text-amber-800">Пересмотреть: {stale.join(", ")}.</p> : null}
      {notice ? <p role="status" className="mt-3 text-green-700">{notice}</p> : null}
      {busy ? <p role="status" className="mt-3">Формируем предпросмотр…</p> : null}
      {preview ? <>
        {initialRowNumber ? <p className="mt-4 font-medium">Пакет №{batchId}, строка {initialRowNumber}</p> : null}
        <section className="mt-5"><h3 className="font-semibold">Строки сотрудника</h3><ul className="mt-2 space-y-2">{preview.rows.filter((row) => !initialRowNumber || row.row === initialRowNumber).map((row) => <li key={row.row_id} className="rounded border p-2 text-sm">
          Лист «{row.sheet}», строка {row.row}: {row.reason}
          {row.state === "candidate" ? <button type="button" disabled={busy} className="ml-3 rounded border border-blue-600 px-2 py-1 text-blue-800 dark:text-blue-200" onClick={() => void confirmRow(row.row_id)}>Подтвердить для предпросмотра</button> : null}
          {row.match === "fio" && row.state === "included" ? <button type="button" className="ml-3 rounded border px-2 py-1" onClick={() => setConfirmationToken(null)}>Сбросить подтверждения</button> : null}
        </li>)}</ul>{preview.rows.length === 0 ? <p className="mt-2 text-sm">Подходящих строк не найдено.</p> : null}</section>
        {(["general", "education", "training", "category"] as const).map((section) => <section className="mt-6" key={section}><h3 className="font-semibold">{SECTION[section]}</h3>
          {rowsFor(section).length ? <ProposalTable rows={rowsFor(section)} selected={selected} onToggle={toggle} onAnalyze={section === "training" ? (item) => void analyze(item) : undefined} onAnalyzeEducation={section === "education" ? (item) => void analyzeEducation(item) : undefined} renderAnalysis={section !== "general" ? proposalDetails : undefined} busy={busy} /> : <p className="mt-2 text-sm text-zinc-500">Предложений нет.</p>}
        </section>)}
        <section className="mt-6"><h3 className="font-semibold">Сверка текущего назначения</h3><p className="text-sm">Расхождения по подразделению, должности и дате оформляются штатным кадровым процессом.</p>
          {preview.assignment_discrepancies.length ? <ProposalTable rows={preview.assignment_discrepancies} /> : <p className="mt-2 text-sm text-zinc-500">Расхождений нет.</p>}
        </section>
        <div className="mt-6 flex flex-wrap items-center gap-3 border-t pt-4"><button type="button" disabled={busy || refreshPending || selectedCount === 0} onClick={() => void save()} className="rounded bg-blue-600 px-4 py-2 font-medium text-white disabled:opacity-50">Сохранить выбранное</button>{saveError ? <span role="alert" className="text-sm text-red-700">{saveError}</span> : null}<span className="text-sm text-zinc-500">Выбрано: {selectedCount}. Отклонено: {Object.values(analyses).reduce((count, analysis) => count + analysis.courses.filter((course) => course.rejected).length, 0)}.</span><button type="button" disabled={busy || refreshPending} className="text-sm underline disabled:opacity-50" onClick={() => { if (preview) refreshSnapshot.current = { preview, drafts: reviewDrafts, selected, replacementIds, analyses }; setRequestId(null); setRefreshKey((value) => value + 1); }}>Обновить предпросмотр</button></div>
      </> : null}
    </div>
  </div>;
}
