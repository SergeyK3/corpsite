"use client";

import { useEffect, useState } from "react";
import type { MonthGrid, GridDisplayRow } from "./cabinetGridApi.client";
import { gridErrorMessage } from "./cabinetGridApi.client";
import { addRosterRow, getRemovePreview, getRosterPreview, previewAddRosterRow, refreshRoster, removeRosterRow,
  type AddPreview, type AddRosterBody, type RemovePreview, type RosterPreview } from "./scheduleRosterApi.client";

type Mode = "refresh" | "add" | "remove";
const dateText = (value: string) => value.split("-").reverse().join(".");

export default function ScheduleRosterControls({ grid, onChanged }: {
  grid: MonthGrid; onChanged: () => Promise<void>;
}) {
  const [mode, setMode] = useState<Mode | null>(null);
  const [preview, setPreview] = useState<RosterPreview | null>(null);
  const [removePreview, setRemovePreview] = useState<RemovePreview | null>(null);
  const [rowKey, setRowKey] = useState("");
  const [employeeId, setEmployeeId] = useState("");
  const [employeeSearch, setEmployeeSearch] = useState("");
  const [assignmentId, setAssignmentId] = useState("");
  const [draft, setDraft] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [positionId, setPositionId] = useState("");
  const [rate, setRate] = useState("");
  const [startDate, setStartDate] = useState(`${grid.month}-01`);
  const [addPreview, setAddPreview] = useState<AddPreview | null>(null);
  const [addPreviewKey, setAddPreviewKey] = useState("");
  const [previewingAdd, setPreviewingAdd] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const rows = ((grid.display_rows ?? grid.employees) as GridDisplayRow[]).filter((row) =>
    !!(row as { row_key?: string }).row_key);
  const selectedAssignments = preview?.assignments.filter((item) => String(item.employee_id) === employeeId) ?? [];
  const selectedAssignment = selectedAssignments.find((item) => String(item.assignment_id) === assignmentId);
  const matchingPeople = preview?.people.filter((person) =>
    person.employee_name.toLocaleLowerCase().includes((draft ? draftName : employeeSearch).trim().toLocaleLowerCase())) ?? [];
  const addBody: AddRosterBody = draft
    ? { month: grid.month, expected_revision: grid.revision,
        employee_id: employeeId ? Number(employeeId) : null,
        draft_name: draftName, position_id: positionId ? Number(positionId) : null,
        rate: rate ? Number(rate) : null, start_date: startDate }
    : { month: grid.month, expected_revision: grid.revision,
        employee_id: employeeId ? Number(employeeId) : null,
        assignment_id: assignmentId ? Number(assignmentId) : null };
  const addKey = JSON.stringify(addBody);
  const addReady = !!addPreview && addPreviewKey === addKey && !addPreview.already_added
    && addPreview.revision === grid.revision;

  useEffect(() => {
    if (!mode) return;
    let active = true;
    getRosterPreview(grid.month).then((data) => {
      if (active) {
        if (data.unit_id !== grid.unit_id) throw new Error("Отделение изменилось. Обновите график.");
        setPreview(data); setError("");
      }
    }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [grid.month, grid.unit_id, mode]);
  useEffect(() => {
    if (!rowKey || mode !== "remove") { setRemovePreview(null); return; }
    let active = true;
    getRemovePreview(grid.month, rowKey).then((data) => {
      if (active) { setRemovePreview(data); setError(""); }
    }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); });
    return () => { active = false; };
  }, [grid.month, mode, rowKey]);

  useEffect(() => {
    const complete = draft
      ? draftName.trim().split(/\s+/).length >= 2 && !!positionId && Number(rate) > 0 && !!startDate
      : !!employeeId && !!assignmentId;
    if (mode !== "add" || !preview || preview.month !== grid.month || !complete) {
      setAddPreview(null); setPreviewingAdd(false); return;
    }
    let active = true;
    setAddPreview(null); setPreviewingAdd(true);
    const timer = window.setTimeout(() => {
      previewAddRosterRow(addBody).then((result) => {
        if (!active) return;
        if (result.unit_id !== grid.unit_id) throw new Error("Отделение изменилось. Обновите график.");
        setAddPreview(result); setAddPreviewKey(addKey); setError("");
      }).catch((reason) => { if (active) setError(gridErrorMessage(reason)); })
        .finally(() => { if (active) setPreviewingAdd(false); });
    }, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [addKey, draft, draftName, employeeId, assignmentId, positionId, rate, startDate,
      mode, preview, grid.month, grid.unit_id]);

  const scrollToAddedRow = (key: string, attempts = 12) => {
    const row = Array.from(document.querySelectorAll<HTMLTableRowElement>("tr[data-row-key]"))
      .find((item) => item.dataset.rowKey === key);
    if (!row) {
      if (attempts > 0) window.setTimeout(() => scrollToAddedRow(key, attempts - 1), 100);
      return;
    }
    row.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    row.style.outline = "3px solid #38bdf8";
    window.setTimeout(() => { row.style.outline = ""; }, 2500);
  };

  const submit = async () => {
    if (!mode || !preview) return;
    setBusy(true); setError("");
    try {
      if (mode === "refresh") await refreshRoster(grid.month, grid.revision);
      let addedRowKey: string | null = null;
      if (mode === "add") {
        if (!addReady) throw new Error("Сначала проверьте группу и место строки в предпросмотре.");
        const result = await addRosterRow(addBody);
        addedRowKey = result.row_key;
      }
      if (mode === "remove") {
        if (!removePreview || removePreview.revision !== grid.revision) throw new Error("Обновите предпросмотр удаления.");
        await removeRosterRow(grid.month, rowKey, grid.revision);
      }
      await onChanged();
      setMode(null); setPreview(null); setRemovePreview(null); setRowKey("");
      if (addedRowKey) window.setTimeout(() => scrollToAddedRow(addedRowKey), 100);
    } catch (reason) { setError(gridErrorMessage(reason)); }
    finally { setBusy(false); }
  };

  return <>
    <div className="contents" aria-label="Состав графика">
      <button type="button" className="min-w-0 max-w-full rounded bg-sky-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white" onClick={() => setMode("add")}>Добавить строку</button>
      <button type="button" className="min-w-0 max-w-full rounded bg-rose-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white" onClick={() => setMode("remove")}>Убрать из графика</button>
      <button type="button" className="min-w-0 max-w-full rounded bg-amber-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white" onClick={() => setMode("refresh")}>Обновить состав из кадровых данных</button>
    </div>
    {mode && <div role="dialog" aria-modal="true" aria-label="Состав графика"
      className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 p-4">
      <div className="max-h-[90vh] w-full max-w-3xl space-y-4 overflow-y-auto rounded-xl bg-white p-5 text-zinc-900 shadow-xl dark:bg-zinc-900 dark:text-white">
        <div className="flex items-start justify-between gap-4"><div>
          <h2 className="text-xl font-semibold">{mode === "refresh" ? "Обновить состав из кадровых данных" : mode === "add" ? "Добавить строку" : "Убрать из графика"}</h2>
          <p className="text-sm">{grid.unit_name} · {grid.month}</p>
        </div><button type="button" className="rounded border px-3 py-1" onClick={() => setMode(null)}>Закрыть</button></div>
        {!preview && !error && <p>Загрузка предпросмотра…</p>}
        {error && <p role="alert" className="text-red-700">{error}</p>}
        {mode === "refresh" && preview && <div className="space-y-3 text-sm">
          <p>Прибыли или восстановятся: {preview.arriving.length}. Выбыли за месяц или отсутствуют в кадровом составе: {preview.departing.length}.</p>
          <ul className="space-y-1">{preview.arriving.map((item) => <li key={item.row_key}>
            + {item.employee_name} · {item.position_name} · с {dateText(item.start_date)}
            {item.manually_removed && " · строка ранее убрана вручную"}</li>)}</ul>
          <ul className="space-y-1">{preview.departing.map((item) => <li key={item.row_key}>
            − {item.employee_name} · {item.position_name} · последний день {item.end_date ? dateText(item.end_date) : "до месяца"}
            {item.filled_after_end.length > 0 && <strong className="ml-1 text-amber-700">Заполненные даты после выбытия: {item.filled_after_end.map(dateText).join(", ")}</strong>}
          </li>)}</ul>
          <p>Отметки до последнего рабочего дня сохраняются. Заполненные даты после выбытия требуют проверки.</p>
        </div>}
        {mode === "add" && preview && <div className="space-y-3 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={draft}
            onChange={(event) => { setDraft(event.target.checked); setAddPreview(null); }} />
            Черновая строка — карточки или назначения ещё нет</label>
          {!draft ? <div className="space-y-3">
            <label className="block">Поиск сотрудника по ФИО<input type="search" value={employeeSearch}
              onChange={(event) => { setEmployeeSearch(event.target.value); setEmployeeId(""); setAssignmentId(""); setAddPreview(null); }}
              placeholder="Введите часть ФИО" className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
            <label className="block">Сотрудник с назначением в отделении<select value={employeeId}
              onChange={(event) => { setEmployeeId(event.target.value); setAssignmentId(""); setAddPreview(null); }}
              size={Math.min(6, Math.max(2, matchingPeople.length + 1))}
              className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
              <option value="">Выберите сотрудника</option>{matchingPeople.map((person) =>
                <option key={person.employee_id} value={person.employee_id}>{person.employee_name}</option>)}
            </select></label>
            {employeeId && <label className="block">Должность и ставка<select value={assignmentId}
              onChange={(event) => { setAssignmentId(event.target.value); setAddPreview(null); }}
              className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
              <option value="">Выберите назначение</option>{selectedAssignments.map((item) =>
                <option key={item.assignment_id} value={item.assignment_id} disabled={item.already_added}>
                  {item.position_name} · {item.rate} ставки · {dateText(item.start_date)}–{item.end_date ? dateText(item.end_date) : "без окончания"}{item.already_added ? " · уже в графике" : ""}
                </option>)}
            </select></label>}
            {selectedAssignment && <p className="rounded bg-blue-50 p-2 text-blue-950 dark:bg-blue-950 dark:text-blue-100">
              Должность: {selectedAssignment.position_name} · ставка: {selectedAssignment.rate} · действует с {dateText(selectedAssignment.start_date)}
              {selectedAssignment.end_date ? ` по ${dateText(selectedAssignment.end_date)}` : " без даты окончания"}.
            </p>}
            {!matchingPeople.length && <p>За выбранный месяц сотрудников с таким ФИО и назначением в отделении нет. Используйте черновую строку.</p>}
          </div> : <div className="space-y-3">
            <label className="block">ФИО черновой строки<input type="text" value={draftName}
              onChange={(event) => { setDraftName(event.target.value); setEmployeeId(""); setAddPreview(null); }}
              placeholder="Фамилия Имя Отчество" className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
            {matchingPeople.length > 0 && <label className="block">Связать с найденной карточкой (необязательно)
              <select value={employeeId} onChange={(event) => { setEmployeeId(event.target.value); setAddPreview(null); }}
                className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
                <option value="">Карточки пока нет / оставить только ФИО</option>
                {matchingPeople.map((person) => <option key={person.employee_id} value={person.employee_id}>{person.employee_name}</option>)}
              </select>
            </label>}
            <div className="grid gap-3 sm:grid-cols-3">
              <label>Должность<select value={positionId} onChange={(event) => { setPositionId(event.target.value); setAddPreview(null); }} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
                <option value="">Выберите должность</option>{preview.positions.map((position) => <option key={position.position_id} value={position.position_id}>{position.name}</option>)}
              </select></label>
              <label>Ставка<input type="number" min="0.01" max="2" step="0.01" value={rate} onChange={(event) => { setRate(event.target.value); setAddPreview(null); }} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
              <label>Дата начала<input type="date" value={startDate} onChange={(event) => { setStartDate(event.target.value); setAddPreview(null); }} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900" /></label>
            </div>
            <p>Строка останется в графике без назначения; без выбранной карточки сохранится только ФИО. Часы в табель не переносятся.</p>
          </div>}
          {previewingAdd && <p>Определяем группу и место строки…</p>}
          {addPreview && addPreviewKey === addKey && <div aria-label="Предпросмотр новой строки" className="space-y-1 rounded border border-blue-400 p-3">
            <p className="font-semibold">{addPreview.candidate.employee_name} · {addPreview.candidate.position_name} · {addPreview.candidate.rate} ставки</p>
            <p>Группа: <strong>{addPreview.group}</strong>.</p>
            <p>Перед строкой: {addPreview.before ? `${addPreview.before.employee_name} · ${addPreview.before.position_name}` : "начало списка"}.</p>
            <p>После строки: {addPreview.after ? `${addPreview.after.employee_name} · ${addPreview.after.position_name}` : "конец списка"}.</p>
            {addPreview.already_added && <p role="alert" className="text-amber-700">Назначение или такой черновик уже есть в графике. Повторное добавление отключено.</p>}
          </div>}
        </div>}
        {mode === "remove" && preview && <div className="space-y-3 text-sm">
          <label className="block">Строка графика<select value={rowKey} onChange={(event) => setRowKey(event.target.value)} className="mt-1 block w-full rounded border p-2 dark:bg-zinc-900">
            <option value="">Выберите строку</option>{rows.map((row) => <option key={(row as { row_key: string }).row_key} value={(row as { row_key: string }).row_key}>
              {row.employee_name} · {row.position_name} · № {row.row_number}
            </option>)}
          </select></label>
          {removePreview && <div className="rounded border p-3">
            <p>{removePreview.employee_name} · {removePreview.position_name}</p>
            <p>Заполненные даты графика: {removePreview.filled_dates.length ? removePreview.filled_dates.map(dateText).join(", ") : "нет"}.</p>
            <p>Даты, которых коснётся изменение состава: {removePreview.affected_dates.length ? removePreview.affected_dates.map(dateText).join(", ") : "нет"}.</p>
            {removePreview.transferred_dates.length > 0 && <p className="text-amber-700">В табеле уже есть данные: {removePreview.transferred_dates.map(dateText).join(", ")}. Расхождение появится в следующем предпросмотре переноса.</p>}
            <p>Строка будет скрыта только в {grid.month}; сохранённые клетки и кадровая история останутся.</p>
          </div>}
        </div>}
        <div className="flex gap-2 border-t pt-3"><button type="button" disabled={busy || !preview || (mode === "remove" && !removePreview) || (mode === "add" && !addReady)}
          onClick={() => void submit()} className="rounded bg-blue-700 px-4 py-2 font-semibold text-white disabled:opacity-50">
          {mode === "remove" ? "Подтвердить удаление из графика" : mode === "add" ? "Добавить строку" : "Применить обновление состава"}
        </button><button type="button" className="rounded border px-4 py-2" onClick={() => setMode(null)}>Отмена</button></div>
      </div>
    </div>}
  </>;
}
