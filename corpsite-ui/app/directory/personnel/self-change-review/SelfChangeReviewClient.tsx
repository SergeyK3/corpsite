"use client";

import * as React from "react";
import { buildHeaders, readJsonSafe, toApiError } from "@/lib/api";
import { resolveApiUrl } from "@/lib/apiBase";
import type { PprCardSectionId } from "@/lib/pprCardSections";
import { formatPersonnelDayDateForDisplay } from "@/lib/personnelDayDate";
import { relationshipTypeLabel } from "../_lib/pprCardPresentation";
import PprPersonalCardPageClient from "../_components/PprPersonalCardPageClient";
import CardDocumentOpenButton from "@/app/profile/personal-card/_components/CardDocumentOpenButton";
import type { CardDocument } from "@/app/profile/personal-card/_lib/selfPersonalCardApi.client";
import CardRequestCompare, { type CompareSection } from "./CardRequestCompare";

type Photo = { version_id: string; person_id: number; kind: string; title: string; revision: number; state: string; full_name: string; created_at?: string };
type RelativeRequest = { request_id: string; request_kind: "correction" | "addition" | "deletion"; person_id: number; relative_id: number | null; revision: number; employee_name: string;
  current: Record<string, unknown>; proposed: Record<string, unknown>; submitted_at?: string };
type CardRequest = { request_id: string; request_kind: "correction" | "addition" | "deletion"; person_id: number; section: PprCardSectionId;
  record_id: number | null; revision: number; employee_name: string; current: Record<string, unknown>; proposed: Record<string, unknown>;
  current_document: CardDocument | null; proposed_document: CardDocument | null; submitted_at?: string };
type CompletedDecision = { status: "approved" | "returned"; decidedAt: string | null; reason: string };
const documentTypeLabels: Record<string, string> = {
  diploma: "Диплом", certificate: "Сертификат", completion_document: "Документ об окончании",
  qualification_document: "Документ о квалификации", other: "Другой документ",
  category_certificate: "Сертификат категории",
};
const categoryLabels: Record<string, string> = { highest: "Высшая", first: "Первая", second: "Вторая" };
const categoryFieldLabels: Record<string, string> = {
  specialty: "Медицинская специальность", category: "Категория", assigned_at: "Дата присвоения",
  document_number: "Номер сертификата", document_date: "Дата документа",
  medical_specialty_id: "Код специальности в справочнике",
};
const cardLabels: Partial<Record<PprCardSectionId, string>> = { general: "Общие сведения", contacts: "Контакты", education: "Образование",
  training: "Обучение и повышение квалификации", category: "Категория", employment_biography: "Трудовая биография",
  military: "Воинский учёт", languages: "Знание иностранных языков", awards: "Награды" };
const reviewFieldLabels: Record<string, string> = {
  iin: "ИИН", birth_date: "Дата рождения", record_kind: "Вид записи",
  mobile_phone: "Мобильный телефон", email: "Email",
  registration_address: "Адрес регистрации", residence_address: "Адрес проживания",
  obligation_status: "Воинская обязанность", registration_category: "Категория учёта",
  military_rank: "Воинское звание", military_specialty_code: "Номер ВУС",
  personnel_composition: "Состав", fitness_category: "Категория годности",
  registration_status: "Статус учёта", commissariat_name: "Военкомат",
  registered_at: "Дата постановки на учёт", deregistered_at: "Дата снятия с учёта",
  military_id_book_series: "Серия военного билета", military_id_book_number: "Номер военного билета",
  registration_certificate_series: "Серия справки", registration_certificate_number: "Номер справки",
  notes: "Примечание",
};
const hiddenReviewFields = new Set(["version", "updated_at", "created_at", "created_by_user_id", "updated_by_user_id", "source_kind"]);
const reviewDateFields = new Set(["birth_date", "document_date", "assigned_at", "registered_at", "deregistered_at", "started_at", "ended_at", "awarded_at", "completed_at"]);
function reviewValue(key: string, value: unknown): string {
  if (value == null || value === "") return "—";
  return reviewDateFields.has(key) ? formatPersonnelDayDateForDisplay(String(value), key === "birth_date" ? "birth" : "document") : String(value);
}
const isCompareSection = (section: PprCardSectionId): section is CompareSection =>
  section === "education" || section === "training" || section === "category" ||
  section === "employment_biography" || section === "languages" || section === "awards";
const fields = [["relationship_type", "Степень родства"], ["full_name", "ФИО"], ["birth_date", "Дата рождения"],
  ["birth_place", "Место рождения"], ["organization_name", "Организация"],
  ["residence_address", "Адрес проживания"], ["notes", "Примечание"]] as const;

function relativeValue(key: string, value: unknown): string {
  return key === "relationship_type" ? relationshipTypeLabel(typeof value === "string" ? value : null) : String(value ?? "—");
}

function requestWord(count: number): string {
  if (count % 10 === 1 && count % 100 !== 11) return "заявка";
  if (count % 10 >= 2 && count % 10 <= 4 && (count % 100 < 12 || count % 100 > 14)) return "заявки";
  return "заявок";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(resolveApiUrl(path), { ...init, headers: buildHeaders(init.headers as Record<string, string> | undefined), cache: "no-store" });
  if (!response.ok) throw toApiError(response.status, await readJsonSafe(response), { method: init.method ?? "GET", url: path });
  return response.json() as Promise<T>;
}

function decisionError(caught: unknown): string {
  if (caught instanceof TypeError) return "Ответ сервера не получен. Обновите очередь и проверьте статус заявки перед повторной попыткой.";
  if (caught && typeof caught === "object" && "message" in caught && typeof caught.message === "string") {
    if (/PPR envelope not materialized|person_id\s*=\s*\d+/i.test(caught.message)) {
      return "Решение не сохранено: личная карточка не подготовлена для изменения. Обновите очередь и повторите попытку.";
    }
    const status = "status" in caught && typeof caught.status === "number" ? caught.status : null;
    return status !== null && status < 500 ? `Решение не сохранено: ${caught.message}` : `Не удалось подтвердить решение: ${caught.message}`;
  }
  return "Не удалось подтвердить решение. Обновите очередь и проверьте статус заявки.";
}

function PhotoCompare({ photo, actions, completed }: { photo: Photo; actions: React.ReactNode; completed?: boolean }) {
  const [current, setCurrent] = React.useState<string | null>(null);
  const [proposed, setProposed] = React.useState<string | null>(null);
  const [currentLoaded, setCurrentLoaded] = React.useState(false);
  const [proposedLoaded, setProposedLoaded] = React.useState(false);
  const [largeOpen, setLargeOpen] = React.useState(false);
  const closeRef = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => {
    let active = true;
    const load = async (path: string, setter: (url: string) => void, onSettled: () => void) => {
      try {
        const response = await fetch(resolveApiUrl(path), { headers: buildHeaders(), cache: "no-store" });
        if (!response.ok) return;
        const blob = await response.blob();
        if (active) setter(URL.createObjectURL(blob));
      } finally { if (active) onSettled(); }
    };
    void load(`/api/personnel-files/persons/${photo.person_id}/current-photo`, setCurrent, () => setCurrentLoaded(true)).catch(() => {});
    void load(`/api/personnel-files/versions/${photo.version_id}/preview`, setProposed, () => setProposedLoaded(true)).catch(() => {});
    return () => { active = false; };
  }, [photo.person_id, photo.version_id]);
  React.useEffect(() => () => { if (current) URL.revokeObjectURL(current); }, [current]);
  React.useEffect(() => () => { if (proposed) URL.revokeObjectURL(proposed); }, [proposed]);
  React.useEffect(() => {
    if (!largeOpen) return;
    closeRef.current?.focus();
    const closeOnEscape = (event: KeyboardEvent) => { if (event.key === "Escape") setLargeOpen(false); };
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [largeOpen]);
  return <div className="mt-3 flex flex-wrap items-start gap-6">
    <div><p className="text-sm font-medium">Текущее фото</p>{current ? <img src={current} alt="Текущее фото" className="mt-2 h-48 w-36 rounded object-contain" /> : <p className="mt-2 text-sm text-zinc-500">{currentLoaded ? "Фото отсутствует" : "Загрузка фото…"}</p>}</div>
    <div className="flex flex-wrap items-start gap-5">
      <div><p className="text-sm font-medium">Новое фото на проверке</p>{proposed ? <button type="button" onClick={() => setLargeOpen(true)} aria-label="Открыть новое фото крупно" className="mt-2 rounded text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"><img src={proposed} alt="Новое фото на проверке" className="h-48 w-36 rounded object-contain" /><span className="mt-1 block text-sm text-blue-700 underline dark:text-blue-300">Открыть крупно</span></button> : <p className="mt-2 text-sm text-zinc-500">{proposedLoaded ? "Не удалось загрузить новое фото. Обновите карточку." : "Загрузка фото…"}</p>}</div>
      <div className="min-w-56">{completed || (proposed && currentLoaded) ? actions : <p className="text-sm text-zinc-500">Решение доступно после загрузки фото для сравнения.</p>}</div>
    </div>
    {largeOpen && proposed && <div role="presentation" className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget) setLargeOpen(false); }}>
      <section role="dialog" aria-modal="true" aria-label={`Новое фото на проверке: ${photo.full_name}`} className="max-h-[95vh] w-full max-w-[700px] overflow-y-auto rounded-xl bg-white p-4 text-zinc-900 shadow-xl dark:bg-zinc-950 dark:text-zinc-50">
        <div className="flex items-start justify-between gap-4"><div><h2 className="text-lg font-semibold">Новое фото на проверке</h2><p className="text-sm text-zinc-500">{photo.full_name} · сохранённый кадр целиком</p></div><button ref={closeRef} type="button" onClick={() => setLargeOpen(false)} className="rounded border px-3 py-1.5 text-sm">Закрыть</button></div>
        <img src={proposed} alt="Полный сохранённый кадр нового фото" className="mx-auto mt-4 max-h-[75vh] max-w-full object-contain" />
      </section>
    </div>}
  </div>;
}

export default function SelfChangeReviewClient() {
  const [photos, setPhotos] = React.useState<Photo[]>([]);
  const [relatives, setRelatives] = React.useState<RelativeRequest[]>([]);
  const [cards, setCards] = React.useState<CardRequest[]>([]);
  const [selectedPersonId, setSelectedPersonId] = React.useState<number | null>(null);
  const [decisions, setDecisions] = React.useState<Record<string, "approve" | "return">>({});
  const [reasons, setReasons] = React.useState<Record<string, string>>({});
  const [error, setError] = React.useState("");
  const [confirmation, setConfirmation] = React.useState("");
  const [completed, setCompleted] = React.useState<Record<string, CompletedDecision>>({});
  const [busy, setBusy] = React.useState(false);
  const [stale, setStale] = React.useState(false);
  const [reviewEpoch, setReviewEpoch] = React.useState(0);
  const [activeSection, setActiveSection] = React.useState<PprCardSectionId>("general");
  const load = React.useCallback(async () => {
    const results = await Promise.allSettled([
      request<{ items: Photo[] }>("/api/personnel-files/review-queue"),
      request<{ items: RelativeRequest[] }>("/api/ppr/relative-change-requests/review-queue"),
      request<{ items: CardRequest[] }>("/api/ppr/card-change-requests/review-queue"),
    ]);
    const unavailable = [results[0].status === "rejected" ? "фото" : null, results[1].status === "rejected" ? "родственников" : null,
      results[2].status === "rejected" ? "разделов карточки" : null].filter(Boolean);
    if (unavailable.length) {
      setError(`Не удалось обновить очередь ${unavailable.join(" и ")}.`);
      setStale(true);
      return false;
    }
    setPhotos((results[0] as PromiseFulfilledResult<{ items: Photo[] }>).value.items.filter((item) => item.kind === "photo"));
    setRelatives((results[1] as PromiseFulfilledResult<{ items: RelativeRequest[] }>).value.items);
    setCards((results[2] as PromiseFulfilledResult<{ items: CardRequest[] }>).value.items);
    setError("");
    return true;
  }, []);
  React.useEffect(() => { void load(); }, [load]);
  React.useEffect(() => {
    if (selectedPersonId !== null) return;
    const refresh = () => { void load(); };
    window.addEventListener("focus", refresh);
    const timer = window.setInterval(refresh, 15000);
    return () => { window.removeEventListener("focus", refresh); window.clearInterval(timer); };
  }, [load, selectedPersonId]);
  const people = new Map<number, { name: string; photos: Photo[]; relatives: RelativeRequest[]; cards: CardRequest[] }>();
  for (const photo of photos) {
    const person = people.get(photo.person_id) ?? { name: photo.full_name, photos: [], relatives: [], cards: [] };
    person.photos.push(photo); people.set(photo.person_id, person);
  }
  for (const relative of relatives) {
    const person = people.get(relative.person_id) ?? { name: relative.employee_name, photos: [], relatives: [], cards: [] };
    person.relatives.push(relative); people.set(relative.person_id, person);
  }
  for (const card of cards) {
    const person = people.get(card.person_id) ?? { name: card.employee_name, photos: [], relatives: [], cards: [] };
    person.cards.push(card); people.set(card.person_id, person);
  }
  const selected = selectedPersonId === null ? null : people.get(selectedPersonId);
  const items = selected ? [
    ...selected.photos.map((item) => ({ kind: "photo" as const, id: item.version_id, revision: item.revision })),
    ...selected.relatives.map((item) => ({ kind: "relative" as const, id: item.request_id, revision: item.revision })),
    ...selected.cards.map((item) => ({ kind: "card" as const, id: item.request_id, revision: item.revision })),
  ].filter((item) => !completed[item.id]) : [];
  const ready = items.length > 0 && items.every((item) => decisions[item.id] &&
    (decisions[item.id] !== "return" || (reasons[item.id] ?? "").trim()));
  const chosenCount = items.filter((item) => Boolean(decisions[item.id])).length;
  const itemSection = (item: typeof items[number]): PprCardSectionId => item.kind === "photo" ? "general" : item.kind === "relative" ? "family" : selected?.cards.find((card) => card.request_id === item.id)?.section ?? "general";
  const missingDecisionSections = [...new Set(items.filter((item) => !decisions[item.id]).map(itemSection))];
  const missingReasonSections = [...new Set(items.filter((item) => decisions[item.id] === "return" && !(reasons[item.id] ?? "").trim()).map(itemSection))];
  const sectionName = (section: PprCardSectionId) => section === "family" ? "Родственники" : cardLabels[section] ?? section;

  async function refreshForReview() {
    if (await load()) {
      setDecisions({}); setReasons({}); setCompleted({}); setStale(false); setConfirmation(""); setReviewEpoch((value) => value + 1);
    }
  }
  async function complete() {
    if (selectedPersonId === null || !ready || busy || stale) return;
    setBusy(true); setError("");
    try {
      const result = await request<{ results: { kind: string; id: string; status: string }[]; has_remaining_pending: boolean }>(
        `/api/ppr/self-change-review/persons/${selectedPersonId}/complete`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ decisions: items.map((item) => ({ kind: item.kind, id: item.id,
            expected_revision: item.revision, action: decisions[item.id], reason: reasons[item.id] ?? "" })) }),
        });
      if (result.results.length !== items.length || result.results.some((item) =>
        item.status !== (decisions[item.id] === "approve" ? "approved" : "returned"))) {
        throw new Error("Сервер вернул неполный результат. Обновите очередь и проверьте решения.");
      }
      setConfirmation(result.has_remaining_pending
        ? `Доступные решения по сотруднику ${selected?.name ?? ""} сохранены. Другие заявки остаются на проверке у уполномоченных пользователей.`
        : `Проверка сотрудника ${selected?.name ?? ""} завершена. Все решения сохранены вместе.`);
      setPhotos((old) => old.filter((item) => item.person_id !== selectedPersonId));
      setRelatives((old) => old.filter((item) => item.person_id !== selectedPersonId));
      setCards((old) => old.filter((item) => item.person_id !== selectedPersonId));
      setSelectedPersonId(null); setDecisions({}); setReasons({}); setCompleted({});
      void load();
    } catch (caught) {
      const conflict = caught && typeof caught === "object" && "status" in caught && caught.status === 409;
      if (conflict) {
        setStale(true);
        setError("Заявки сотрудника изменились. Ни одно решение не применено. Обновите карточку и перепроверьте все заявки.");
      } else setError(decisionError(caught));
    } finally { setBusy(false); }
  }
  async function completeOne(kind: "photo" | "relative" | "card", id: string, revision: number) {
    const action = decisions[id];
    const reason = reasons[id] ?? "";
    if (completed[id] || !action || (action === "return" && !reason.trim()) || busy || stale) return;
    setBusy(true); setError("");
    try {
      const path = kind === "photo" ? `/api/personnel-files/versions/${id}/decision`
        : kind === "relative" ? `/api/ppr/relative-change-requests/${id}/decision`
        : `/api/ppr/card-change-requests/${id}/decision`;
      const result = await request<{ status?: string; state?: string; decided_at?: string | null }>(path, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: revision, action, reason }),
      });
      const status = action === "approve" ? "approved" : "returned";
      if ((result.status ?? result.state) !== status) throw new Error("Сервер вернул неполный результат. Обновите очередь.");
      setCompleted((old) => ({ ...old, [id]: { status, decidedAt: result.decided_at ?? null, reason: action === "return" ? reason.trim() : "" } }));
      setConfirmation(action === "approve" ? "Одобрено" : "Возвращено на доработку");
      setDecisions((old) => { const next = { ...old }; delete next[id]; return next; });
      setReasons((old) => { const next = { ...old }; delete next[id]; return next; });
      setReviewEpoch((value) => value + 1);
    } catch (caught) {
      setError(decisionError(caught));
    } finally { setBusy(false); }
  }
  const singleDecision = (kind: "photo" | "relative" | "card", id: string, revision: number) =>
    completed[id] ? null : <div className="mt-3 flex flex-wrap items-center gap-3">
      <button type="button" data-testid={`review-single-${kind}-${id}`}
        disabled={!decisions[id] || (decisions[id] === "return" && !(reasons[id] ?? "").trim()) || busy || stale}
        className="rounded border border-blue-600 px-3 py-1.5 text-sm text-blue-700 disabled:opacity-50"
        onClick={() => void completeOne(kind, id, revision)}>Завершить решение по этой заявке</button>
    </div>;
  const actions = (id: string, kind: "photo" | "relative" | "card") => completed[id] ?
    <div className="mt-4 text-sm" data-testid={`review-single-status-${id}`}>
      <p className="font-medium text-emerald-700">{completed[id].status === "approved" ? "Одобрено" : "Возвращено на доработку"}</p>
      <details className="mt-2"><summary className="cursor-pointer text-blue-700">История рассмотрения</summary>
        <ol className="mt-2 list-inside list-decimal text-zinc-600">
          {(() => { const submittedAt = kind === "photo" ? selected?.photos.find((item) => item.version_id === id)?.created_at
            : kind === "relative" ? selected?.relatives.find((item) => item.request_id === id)?.submitted_at
              : selected?.cards.find((item) => item.request_id === id)?.submitted_at;
            return submittedAt ? <li>Заявка отправлена: {new Date(submittedAt).toLocaleString("ru-RU")}</li> : null; })()}
          <li>{completed[id].status === "approved" ? "Одобрено" : "Возвращено на доработку"}
            {completed[id].decidedAt ? `: ${new Date(completed[id].decidedAt!).toLocaleString("ru-RU")}` : ""}</li>
        </ol>
        {completed[id].reason ? <p className="mt-1">Пояснение: {completed[id].reason}</p> : null}
      </details>
    </div> : <fieldset className="mt-4 flex flex-wrap items-center gap-3 text-sm" disabled={busy || stale}>
    <legend className="font-medium">Решение по заявке</legend>
    <label><input type="radio" name={`decision-${id}`} checked={decisions[id] === "approve"} onChange={() => setDecisions((old) => ({ ...old, [id]: "approve" }))} /> Одобрить</label>
    <label><input type="radio" name={`decision-${id}`} checked={decisions[id] === "return"} onChange={() => setDecisions((old) => ({ ...old, [id]: "return" }))} /> Вернуть на доработку</label>
    {decisions[id] === "return" && <div className="w-full"><label className="block font-medium">Пояснение для возврата<input className="mt-1 block w-full max-w-xl rounded border px-2 py-2 font-normal dark:bg-zinc-950" value={reasons[id] ?? ""} onChange={(event) => setReasons((old) => ({ ...old, [id]: event.target.value }))} /></label>
      {kind === "relative" && <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-300">Укажите, какие сведения нужно исправить. Подтверждающие документы не требуются</p>}
    </div>}
  </fieldset>;
  const pendingSections: PprCardSectionId[] = selected ? [
    ...(selected.photos.some((item) => !completed[item.version_id]) ? ["general" as const] : []),
    ...(selected.relatives.some((item) => !completed[item.request_id]) ? ["family" as const] : []),
    ...selected.cards.filter((item) => !completed[item.request_id]).map((item) => item.section),
  ] : [];
  const generalPanel = selected?.photos.length ? <section className="mt-5 border-t pt-4">
    <h3 className="text-lg font-semibold">Фото на проверке</h3>
    {selected.photos.map((photo) => <article key={photo.version_id} className="my-3 rounded-lg border p-4">
      <PhotoCompare photo={photo} completed={Boolean(completed[photo.version_id])} actions={<>{actions(photo.version_id, "photo")}{singleDecision("photo", photo.version_id, photo.revision)}</>} />
    </article>)}
  </section> : null;
  const familyPanel = selected?.relatives.length ? <section className="mt-5 border-t pt-4">
    <h3 className="text-lg font-semibold">Предложенные изменения</h3>
    <p className="mt-2 rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-950 dark:border-blue-900 dark:bg-blue-950/30 dark:text-blue-100">Сведения принимаются со слов сотрудника. Если они заполнены без явной ошибки или противоречия, одобрите заявку. Свидетельство о рождении, реквизиты, сканы и другие подтверждающие документы не требуются.</p>
    {selected.relatives.map((item) => <article key={item.request_id} className="my-3 rounded-lg border p-4">
      <h4 className="font-medium">{item.request_kind === "addition" ? "Новый родственник" : item.request_kind === "deletion" ? `Удаление записи #${item.relative_id}` : `Исправление записи #${item.relative_id}`}</h4>
      <div className="mt-3 overflow-x-auto"><table className="w-full min-w-[850px] text-left text-sm"><thead><tr><th>Поле</th><th>Сейчас</th><th>Предложено</th><th className="w-64">Действия</th></tr></thead><tbody>{fields.map(([key, label], index) => <tr key={key} className="border-t"><th className="break-words py-2">{label}</th><td className="break-words py-2">{relativeValue(key, item.current[key])}</td><td className="break-words py-2">{relativeValue(key, item.proposed[key])}</td>{index === 0 && <td rowSpan={fields.length} className="align-top">{actions(item.request_id, "relative")}{singleDecision("relative", item.request_id, item.revision)}</td>}</tr>)}</tbody></table></div>
    </article>)}
  </section> : null;
  const sectionPanels = Object.fromEntries([...new Set(selected?.cards.map((item) => item.section) ?? [])].map((section) => [section,
    <section key={section} className="mt-5 rounded-xl border border-blue-300 bg-blue-50/30 p-4">
      <h3 className="text-lg font-semibold">Заявки: {sectionName(section)}</h3>
      {selected?.cards.filter((item) => item.section === section).map((item) => <article key={item.request_id} className="my-3 rounded-lg border bg-white p-4" data-testid={`review-card-request-${item.request_id}`}>
        <h4 className="font-medium">{item.request_kind === "addition" ? "Новая запись" : item.request_kind === "deletion" ? `Удаление записи #${item.record_id}` : item.section === "contacts" ? "Изменение контактов" : `Исправление записи #${item.record_id}`}</h4>
        {isCompareSection(item.section) ? <CardRequestCompare requestId={item.request_id} section={item.section}
          requestKind={item.request_kind} current={item.current} proposed={item.proposed}
          currentDocument={item.current_document} proposedDocument={item.proposed_document}
          actions={<div className="space-y-2">{actions(item.request_id, "card")}
            {singleDecision("card", item.request_id, item.revision)}</div>} /> : <>
        <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th>Поле</th><th>Сейчас</th><th>Предложено</th></tr></thead><tbody>
           {[...new Set([...Object.keys(item.current), ...Object.keys(item.proposed)])].filter((key) => !hiddenReviewFields.has(key)).map((key) => <tr key={key} className="border-t"><th className="py-2">{reviewFieldLabels[key] ?? key}</th><td className="py-2">{reviewValue(key, item.current[key])}</td><td className="py-2">{reviewValue(key, item.proposed[key])}</td></tr>)}
        </tbody></table></div>
        {item.proposed_document && <div data-testid={`review-document-${item.request_id}`} className="mt-3 flex flex-wrap items-center gap-4 rounded border border-blue-200 bg-blue-50 p-3 text-sm">
          {String(item.section) === "category" && <>
            <div><span className="font-medium">Категория:</span> {categoryLabels[String(item.proposed.category)] ?? String(item.proposed.category ?? "—")}</div>
             <div><span className="font-medium">Медицинская специальность:</span> {String(item.proposed.specialty ?? "—")}</div>
          </>}
          <div><span className="font-medium">Тип документа:</span> {documentTypeLabels[item.proposed_document.document_type] ?? item.proposed_document.document_type}</div>
          <div><span className="font-medium">Номер:</span> {String(item.proposed[String(item.section) === "education" ? "diploma_number" : String(item.section) === "category" ? "document_number" : "certificate_number"] ?? "—")}</div>
          <div><span className="font-medium">Дата:</span> {String(item.proposed.document_date ?? "—")}</div>
          <CardDocumentOpenButton document={item.proposed_document} />
          {item.current_document && item.current_document.document_id !== item.proposed_document.document_id &&
            <div className="w-full flex items-center gap-3">Действующий документ: <CardDocumentOpenButton document={item.current_document} /></div>}
        </div>}</>}
        {!isCompareSection(item.section) && actions(item.request_id, "card")}
        {!isCompareSection(item.section) && singleDecision("card", item.request_id, item.revision)}
      </article>)}
    </section>])) as Partial<Record<PprCardSectionId, React.ReactNode>>;
  const sectionLinks = (sections: PprCardSectionId[]) => sections.map((section, index) => <React.Fragment key={section}>{index > 0 ? ", " : null}<button type="button" className="font-semibold text-blue-700 underline underline-offset-2 hover:text-blue-900 dark:text-blue-300" onClick={() => setActiveSection(section)}>{sectionName(section)}</button></React.Fragment>);
  const reviewFooter = <div className="mt-6 rounded-xl border-2 border-blue-500 bg-white p-4 dark:bg-zinc-950" data-testid="review-progress">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div><p className="text-lg font-bold">На проверке: {items.length} {requestWord(items.length)}. Выбрано {chosenCount} решений.</p>
        {missingDecisionSections.length > 0 && <p className="mt-1 text-sm">Осталось: {sectionLinks(missingDecisionSections)}</p>}
        {missingReasonSections.length > 0 && <p className="mt-1 text-sm text-rose-700 dark:text-rose-300">Укажите причину возврата: {sectionLinks(missingReasonSections)}</p>}
        {ready && <p className="mt-1 text-sm text-emerald-700">Все решения готовы. Они применятся вместе после завершения проверки.</p>}
        {stale && <p className="mt-1 text-sm text-rose-700">Состав или версия заявок изменились. Обновите карточку и перепроверьте решения.</p>}
      </div>
      <button type="button" disabled={!ready || busy || stale} className="rounded-lg bg-blue-700 px-6 py-3 text-base font-semibold text-white shadow-sm hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50" onClick={() => void complete()}>{busy ? "Завершаем проверку…" : "Завершить проверку"}</button>
    </div>
    {stale && <button type="button" className="mt-3 rounded border px-4 py-2 text-sm" onClick={() => void refreshForReview()}>Обновить карточку и перепроверить</button>}
  </div>;
  return <div className="space-y-5 p-4">{!selected && <h1 className="text-2xl font-semibold">Изменения личных карточек на проверке</h1>}
    {confirmation && <p role="status" className="rounded border border-emerald-400 bg-emerald-50 px-3 py-2 text-sm text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">{confirmation}</p>}
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    {error && !selected && <button type="button" className="rounded border px-3 py-1.5 text-sm" onClick={() => void refreshForReview()}>Обновить очередь</button>}
    {!selected && <section><div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-lg font-semibold">Очередь сотрудников</h2><button type="button" className="rounded-md border px-3 py-2 text-sm font-medium" onClick={() => void load()}>Обновить очередь</button></div>
      {people.size === 0 && <p className="mt-3 text-sm text-zinc-500">Нет заявок на проверке.</p>}
      <div className="mt-3 space-y-2">{[...people.entries()].map(([personId, person]) => {
        const count = person.photos.filter((item) => !completed[item.version_id]).length +
          person.relatives.filter((item) => !completed[item.request_id]).length +
          person.cards.filter((item) => !completed[item.request_id]).length;
        return <button key={personId} type="button" className="group block w-full rounded-xl border-2 border-zinc-300 bg-white p-5 text-left shadow-sm transition hover:border-blue-500 hover:bg-blue-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:border-zinc-700 dark:bg-zinc-950 dark:hover:border-blue-400 dark:hover:bg-zinc-900" onClick={() => { setSelectedPersonId(personId); setActiveSection("general"); setDecisions({}); setReasons({}); setStale(false); setError(""); }}>
          <span className="block text-xl font-bold">{person.name}</span>
          <span className="mt-2 block text-base font-semibold">На проверке: {count} {requestWord(count)}</span>
          <span className="mt-3 flex flex-wrap gap-2">{person.photos.length > 0 && <span className="rounded-full border border-blue-500 bg-blue-100 px-3 py-1 text-sm font-semibold text-blue-950 dark:bg-blue-950 dark:text-blue-100">Фото</span>}{person.relatives.length > 0 && <span className="rounded-full border border-rose-500 bg-rose-100 px-3 py-1 text-sm font-semibold text-rose-950 dark:bg-rose-950 dark:text-rose-100">Родственники</span>}{[...new Set(person.cards.map((item) => item.section))].map((section) => <span key={section} className="rounded-full border border-blue-500 bg-blue-100 px-3 py-1 text-sm font-semibold text-blue-950">{sectionName(section)}</span>)}</span>
          <span className="mt-4 inline-block rounded-md bg-blue-700 px-4 py-2 text-sm font-semibold text-white group-hover:bg-blue-800">Открыть на проверку →</span>
        </button>;
      })}</div>
    </section>}
    {selected && selectedPersonId !== null && <PprPersonalCardPageClient key={`${selectedPersonId}-${reviewEpoch}`}
      personId={String(selectedPersonId)} canEditPprSections={false}
      review={{ pendingSections, activeSection, onSelectSection: setActiveSection, generalPanel, familyPanel, sectionPanels, footer: reviewFooter,
        onBack: () => { setSelectedPersonId(null); setStale(false); setError("");
          void load().then((ok) => { if (ok) setCompleted({}); }); } }} />}
  </div>;
}
