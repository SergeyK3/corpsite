"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import {
  createDirectProject, getDirectProjectOptions, searchDirectProjectPreparers,
  type DirectProjectOptions,
} from "@/app/directory/operational-orders/_lib/memoOrderApi";
import { SERVICE_DOCUMENT_BASES } from "@/lib/serviceDocumentBases";

type Person = { user_id: number; name: string; position_name: string };

export default function DirectOrderProjectForm({ onCancel }: { onCancel: () => void }) {
  const router = useRouter();
  const [options, setOptions] = useState<DirectProjectOptions | null>(null);
  const [title, setTitle] = useState("");
  const [unitId, setUnitId] = useState("");
  const [basis, setBasis] = useState("none");
  const [basisTypeCode, setBasisTypeCode] = useState("");
  const [manualRequisites, setManualRequisites] = useState("");
  const [preparer, setPreparer] = useState<Person | null>(null);
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<Person[]>([]);
  const [files, setFiles] = useState<Record<string, File | undefined>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const requestId = useRef<string | null>(null);
  const submitLock = useRef(false);

  useEffect(() => {
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !submitLock.current) onCancel();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => { document.body.style.overflow = oldOverflow; document.removeEventListener("keydown", onKeyDown); };
  }, [onCancel]);

  useEffect(() => {
    let live = true;
    getDirectProjectOptions().then(value => {
      if (!live) return;
      setOptions(value);
      setUnitId(value.default_unit_id == null ? "" : String(value.default_unit_id));
    }).catch(cause => live && setError(cause instanceof Error ? cause.message : "Не удалось открыть форму"));
    return () => { live = false; };
  }, []);

  useEffect(() => {
    let live = true;
    if (!unitId || query.trim().length < 2) return;
    const timer = window.setTimeout(() => {
      searchDirectProjectPreparers(Number(unitId), query).then(result => {
        if (live) setMatches(result.items);
      }).catch(cause => { if (live) setError(cause instanceof Error ? cause.message : "Поиск недоступен"); });
    }, 250);
    return () => { live = false; window.clearTimeout(timer); };
  }, [unitId, query]);

  const visibleMatches = unitId && query.trim().length >= 2 ? matches : [];

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitLock.current || success) return;
    submitLock.current = true;
    setError("");
    setBusy(true);
    try {
      const form = new FormData();
      if (!requestId.current) requestId.current = window.crypto.randomUUID();
      form.append("request_id", requestId.current);
      form.append("title", title.trim());
      form.append("unit_id", unitId);
      if (preparer) form.append("preparer_user_id", String(preparer.user_id));
      const [kind, id] = basis.split(":");
      if (basisTypeCode) form.append("basis_type_code", basisTypeCode);
      form.append("basis_kind", kind);
      if (id && (kind === "memo" || kind === "task")) form.append("basis_id", id);
      if (id && kind === "incoming") form.append("basis_incoming_document_id", id);
      if (kind === "manual") form.append("basis_manual_requisites", manualRequisites.trim());
      for (const [key, file] of Object.entries(files)) if (file) form.append(key, file);
      const result = await createDirectProject(form);
      setSuccess(`Черновик № ${result.workspace_id} сохранён. Открываем карточку…`);
      await new Promise<void>(resolve => window.setTimeout(resolve, 900));
      router.push(`/directory/operational-orders/workspaces/${result.workspace_id}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось сохранить черновик");
      setBusy(false);
      submitLock.current = false;
    }
  }

  return <div className="fixed inset-0 z-50 flex justify-end bg-black/50"
    onMouseDown={event => { if (event.target === event.currentTarget && !submitLock.current) onCancel(); }}>
    <aside role="dialog" aria-modal="true" aria-label="Создать проект приказа"
      className="flex h-full w-full max-w-4xl flex-col overflow-y-auto bg-white p-5 shadow-xl dark:bg-zinc-950">
    <div className="flex items-start justify-between gap-4">
      <h2 className="text-xl font-semibold">Создать проект приказа</h2>
      <button type="button" onClick={onCancel} disabled={busy}
        className="rounded border px-3 py-1 text-sm disabled:opacity-50 dark:border-zinc-700">Закрыть</button>
    </div>
    <form onSubmit={event => void save(event)} className="mt-5 space-y-4 text-sm">
    {error && <p role="alert" className="rounded border border-red-300 bg-red-50 p-2 text-red-800">{error}</p>}
    {success && <p role="status" className="rounded border border-green-300 bg-green-50 p-2 text-green-900">{success}</p>}
    {!options ? <p>Загрузка формы…</p> : <>
      <label className="block">Название проекта
        <input required maxLength={300} value={title} onChange={event => setTitle(event.target.value)}
          className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" />
      </label>
      <label className="block">Подразделение
        <select required value={unitId} onChange={event => { setUnitId(event.target.value); setPreparer(null); setQuery(""); }}
          className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
          <option value="">Выберите подразделение</option>
          {options.units.map(unit => <option key={unit.unit_id} value={unit.unit_id}>{unit.name}</option>)}
        </select>
      </label>
      <p>Инициатор: <strong>{options.initiator_name}</strong></p>
      <div>
        <p>Ответственный за подготовку: <strong>{preparer?.name || options.initiator_name}</strong></p>
        <label className="mt-2 block">Найти другого ответственного в выбранном подразделении
          <input value={query} onChange={event => setQuery(event.target.value)} disabled={!unitId}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" />
        </label>
        {visibleMatches.length > 0 && <div className="mt-1 max-h-40 overflow-y-auto rounded border bg-white dark:bg-zinc-900">
          {visibleMatches.map(person => <button type="button" key={person.user_id}
            className="block w-full border-b p-2 text-left hover:bg-blue-50 dark:hover:bg-zinc-800"
            onClick={() => { setPreparer(person); setQuery(""); setMatches([]); }}>
            {person.name}{person.position_name ? ` · ${person.position_name}` : ""}
          </button>)}
        </div>}
        {preparer && <button type="button" className="mt-1 text-blue-700 underline" onClick={() => setPreparer(null)}>Назначить себя</button>}
      </div>
      <fieldset className="space-y-3 rounded border p-3 dark:border-zinc-700">
        <legend className="px-1 font-semibold">Материалы и основание</legend>
        <label className="block">Вид основания
          <select value={basisTypeCode} onChange={event => {
            const code = event.target.value;
            setBasisTypeCode(code);
            if (!code || (basis.startsWith("memo:") && code !== "SERVICE_MEMO") ||
                (basis.startsWith("task:") && code !== "WRITTEN_INSTRUCTION")) setBasis("none");
          }} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
            <option value="">Не выбрано</option>
            {SERVICE_DOCUMENT_BASES.map(item => <option key={item.code} value={item.code}>{item.title}</option>)}
          </select>
        </label>
        <label className="block">Документ основания
          <select value={basis} onChange={event => {
            const value = event.target.value;
            setBasis(value);
            if (value.startsWith("memo:")) setBasisTypeCode("SERVICE_MEMO");
            if (value.startsWith("task:")) setBasisTypeCode("WRITTEN_INSTRUCTION");
            if (value.startsWith("incoming:") && !basisTypeCode) setBasisTypeCode("INCOMING_DOCUMENT");
            if (value === "none") setBasisTypeCode("");
          }} className="mt-1 w-full rounded border p-2 dark:bg-zinc-900">
            <option value="none">Выберите документ или укажите реквизиты вручную</option>
            {options.memos.map(memo => <option key={`memo-${memo.id}`} value={`memo:${memo.id}`}>Записка № {memo.id} · {memo.subject}</option>)}
            {options.tasks.map(task => <option key={`task-${task.id}`} value={`task:${task.id}`}>Поручение № {task.id} · {task.instruction}</option>)}
            {(options.incoming_documents ?? []).map(item => <option key={`incoming-${item.incoming_document_id}`} value={`incoming:${item.incoming_document_id}`}>
              Входящий документ {item.registration_number}{item.summary ? ` · ${item.summary}` : ""}
            </option>)}
            <option value="manual">Указать реквизиты вручную</option>
          </select>
        </label>
        {basis === "manual" && <label className="block">Реквизиты основания
          <textarea required maxLength={2000} value={manualRequisites} onChange={event => setManualRequisites(event.target.value)}
            placeholder="Номер, дата и наименование документа" className="mt-1 w-full rounded border p-2 dark:bg-zinc-900" />
        </label>}
        {basisTypeCode && basis === "none" && <p className="text-amber-800">Выберите документ основания или укажите реквизиты.</p>}
      </fieldset>
      <fieldset className="rounded border p-3 dark:border-zinc-700">
        <legend className="px-1 font-semibold">Комплект RU/KK · можно добавить позже</legend>
        {([ ["order_file", "Приказ RU"], ["kk_order_file", "Приказ KK"],
            ["regulation_file", "Приложение RU"], ["kk_regulation_file", "Приложение KK"] ] as const)
          .map(([key, label]) => <label key={key} className="mt-2 block">{label}
            <input type="file" accept=".docx" className="mt-1 block w-full" onChange={event =>
              setFiles(old => ({ ...old, [key]: event.target.files?.[0] }))} />
          </label>)}
      </fieldset>
      <p className="text-zinc-600 dark:text-zinc-300">Согласование запускается отдельно в карточке после сохранения комплекта.</p>
      <div className="flex gap-2">
        <button type="submit" disabled={busy || !!success || !title.trim() || !unitId || (!!basisTypeCode !== (basis !== "none")) || (basis === "manual" && !manualRequisites.trim())}
          className="rounded bg-blue-700 px-4 py-2 text-white disabled:opacity-50">{busy ? "Сохранение…" : "Сохранить черновик"}</button>
        <button type="button" onClick={onCancel} disabled={busy} className="rounded border px-4 py-2 disabled:opacity-50">Отмена</button>
      </div>
    </>}
    </form>
    </aside>
  </div>;
}
