"use client";

import * as React from "react";
import { editWorkspace, getDraftEditorOptions, mapOoApiError } from "../_lib/api";
import type { DraftEditorOptions } from "../_lib/api";
import type { WorkspaceDetail } from "../_lib/types";

type Person = DraftEditorOptions["people"][number];

function PersonPicker({ label, workspaceId, value, currentName, onChange }: {
  label: string; workspaceId: number; value: number; currentName: string;
  onChange: (value: number, name: string) => void;
}) {
  const [query, setQuery] = React.useState("");
  const [results, setResults] = React.useState<Person[]>([]);
  const [open, setOpen] = React.useState(false);
  const [error, setError] = React.useState("");
  React.useEffect(() => {
    if (!open) return;
    let active = true;
    const timeout = window.setTimeout(() => {
      getDraftEditorOptions(workspaceId, query).then(data => {
        if (active) { setResults(data.people); setError(""); }
      }).catch(() => { if (active) setError("Не удалось найти сотрудников."); });
    }, 200);
    return () => { active = false; window.clearTimeout(timeout); };
  }, [open, query, workspaceId]);
  return <div className="relative space-y-1">
    <label className="block text-sm font-medium">{label}</label>
    <p className="text-sm">{currentName || `Пользователь #${value}`}</p>
    <input aria-label={`Найти ${label.toLowerCase()}`} value={query}
      onFocus={() => setOpen(true)} onChange={event => { setQuery(event.target.value); setOpen(true); }}
      placeholder="Найти действующего сотрудника" className="w-full rounded border px-3 py-2 text-sm dark:bg-zinc-900" />
    {open && <div className="max-h-44 overflow-auto rounded border bg-white shadow dark:bg-zinc-900">
      {results.map(item => <button key={item.user_id} type="button"
        className="block w-full border-b px-3 py-2 text-left text-sm hover:bg-zinc-100 dark:hover:bg-zinc-800"
        onClick={() => { onChange(item.user_id, item.name); setQuery(""); setOpen(false); }}>
        {item.name}{item.position_name ? ` · ${item.position_name}` : ""}
      </button>)}
      {!results.length && !error && <p className="p-2 text-sm text-zinc-500">Сотрудники не найдены</p>}
      {error && <p role="alert" className="p-2 text-sm text-red-700">{error}</p>}
    </div>}
  </div>;
}

export default function DraftWorkspaceEditor({ detail, onSaved, onCancel }: {
  detail: WorkspaceDetail; onSaved: (detail: WorkspaceDetail) => void; onCancel: () => void;
}) {
  const ws = detail.workspace;
  const [units, setUnits] = React.useState<DraftEditorOptions["units"]>([]);
  const [unitQuery, setUnitQuery] = React.useState("");
  const [unitId, setUnitId] = React.useState(ws.submitting_org_unit_id);
  const [authorId, setAuthorId] = React.useState(Number(ws.content_author_reference));
  const [authorName, setAuthorName] = React.useState(ws.content_author_display_name || "");
  const [initiatorId, setInitiatorId] = React.useState(Number(ws.initiator_reference));
  const [initiatorName, setInitiatorName] = React.useState(ws.initiator_display_name || "");
  const [title, setTitle] = React.useState(ws.proposed_title || "");
  const [texts, setTexts] = React.useState<Record<number, string>>(() => Object.fromEntries(
    detail.blocks.map(block => [block.block_id, block.workspace_effective_text || block.submitted_text]),
  ));
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const normalizedUnitQuery = unitQuery.trim().toLocaleLowerCase("ru-RU").replaceAll("ё", "е");
  const matchingUnits = units.filter(item => item.name.toLocaleLowerCase("ru-RU")
    .replaceAll("ё", "е").split(/\s+/).some(word => word.startsWith(normalizedUnitQuery)));
  const currentUnit = units.find(item => item.unit_id === unitId);
  const visibleUnits = currentUnit && !matchingUnits.some(item => item.unit_id === unitId)
    ? [currentUnit, ...matchingUnits] : matchingUnits;
  React.useEffect(() => {
    let active = true;
    getDraftEditorOptions(ws.workspace_id).then(data => {
      if (active) setUnits(data.units);
    }).catch(cause => { if (active) setError(mapOoApiError(cause, "Не удалось загрузить подразделения")); });
    return () => { active = false; };
  }, [ws.workspace_id]);

  function changeTitle(value: string) {
    setTitle(value);
    const titleBlock = detail.blocks.find(block => block.locale === "ru" && block.block_type === "TITLE");
    if (titleBlock) setTexts(old => ({ ...old, [titleBlock.block_id]: value }));
  }

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    if (!unitId || !authorId || !initiatorId || !title.trim()) {
      setError("Заполните подразделение, автора, инициатора и заголовок."); return;
    }
    if (detail.blocks.some(block => !String(texts[block.block_id] || "").trim())) {
      setError("Текст каждого блока документа должен быть заполнен."); return;
    }
    setBusy(true);
    try {
      const updated = await editWorkspace(ws.workspace_id, {
        expected_version: ws.version, submitting_org_unit_id: unitId,
        initiator_user_id: initiatorId, content_author_user_id: authorId,
        proposed_title: title.trim(),
        blocks: detail.blocks.map(block => ({ block_id: block.block_id, text: texts[block.block_id] })),
      });
      onSaved(updated);
    } catch (cause) {
      setError(mapOoApiError(cause, "Не удалось сохранить проект"));
    } finally { setBusy(false); }
  }

  return <form onSubmit={event => void save(event)} className="mt-5 space-y-4" aria-label="Редактирование проекта">
    <div><label htmlFor="oo-draft-unit" className="block text-sm font-medium">Подающее подразделение</label>
      <input aria-label="Поиск подающего подразделения" value={unitQuery}
        onChange={event => setUnitQuery(event.target.value)} placeholder="Начните вводить название, например при"
        className="mt-1 w-full rounded border px-3 py-2 text-sm dark:bg-zinc-900" />
      <select id="oo-draft-unit" value={unitId} onChange={event => setUnitId(Number(event.target.value))}
        className="mt-1 w-full rounded border px-3 py-2 text-sm dark:bg-zinc-900">
        {!units.some(item => item.unit_id === unitId) && <option value={unitId}>Текущее: {ws.submitting_org_unit_name || `#${unitId}`}</option>}
        {visibleUnits.map(item => <option key={item.unit_id} value={item.unit_id}>{item.name}</option>)}
      </select>
      {normalizedUnitQuery && !matchingUnits.length && <p className="text-xs text-zinc-500">Подразделения не найдены</p>}
    </div>
    <PersonPicker label="Инициатор" workspaceId={ws.workspace_id} value={initiatorId}
      currentName={initiatorName} onChange={(id, name) => { setInitiatorId(id); setInitiatorName(name); }} />
    <PersonPicker label="Автор" workspaceId={ws.workspace_id} value={authorId}
      currentName={authorName} onChange={(id, name) => { setAuthorId(id); setAuthorName(name); }} />
    <div><label htmlFor="oo-draft-title" className="block text-sm font-medium">Заголовок</label>
      <input id="oo-draft-title" value={title} onChange={event => changeTitle(event.target.value)}
        className="mt-1 w-full rounded border px-3 py-2 text-sm dark:bg-zinc-900" /></div>
    <fieldset className="space-y-3"><legend className="text-sm font-medium">Текст документа</legend>
      {detail.blocks.map(block => <div key={block.block_id}>
        <label htmlFor={`oo-draft-block-${block.block_id}`} className="text-sm">
          {block.locale === "ru" ? "Русский" : "Қазақша"} · {block.block_type}
        </label>
        <textarea id={`oo-draft-block-${block.block_id}`} rows={block.block_type === "BODY" ? 10 : 3}
          value={texts[block.block_id] || ""}
          onChange={event => setTexts(old => ({ ...old, [block.block_id]: event.target.value }))}
          className="mt-1 w-full rounded border px-3 py-2 text-sm dark:bg-zinc-900" />
      </div>)}
    </fieldset>
    {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
    <div className="flex gap-2"><button type="submit" disabled={busy || !units.length}
      className="rounded bg-blue-700 px-4 py-2 text-sm text-white disabled:opacity-50">
      {busy ? "Сохранение…" : "Сохранить проект"}
    </button><button type="button" onClick={onCancel} className="rounded border px-4 py-2 text-sm">Отмена</button></div>
  </form>;
}
