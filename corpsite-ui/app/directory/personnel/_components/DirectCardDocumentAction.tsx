"use client";

import * as React from "react";
import { attachCardRecordDocument, type ApprovedCardRecord } from "../_lib/pprQueryApi.client";

export default function DirectCardDocumentAction({ personId, section, recordId, onSaved }: {
  personId: number; section: ApprovedCardRecord["section"]; recordId: number; onSaved: () => Promise<void>;
}) {
  const [open, setOpen] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem("file") as HTMLInputElement | null;
    const file = input?.files?.[0];
    if (!file || busy) return;
    setBusy(true); setError("");
    try {
      await attachCardRecordDocument(personId, section, recordId, file);
      await onSaved();
      setOpen(false);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Не удалось прикрепить документ.");
    } finally { setBusy(false); }
  }
  return <span className="inline-block" data-testid={`direct-document-${section}-${recordId}`}>
    <button type="button" className="text-xs text-blue-700 underline" onClick={() => setOpen((value) => !value)}>
      Прикрепить файл
    </button>
    {open && <form onSubmit={(event) => void submit(event)} className="mt-1 min-w-56 rounded border p-2">
      <input name="file" type="file" required accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
        aria-label="PDF, JPEG или PNG" className="block w-full text-xs" />
      {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
      <button type="submit" disabled={busy} className="mt-2 rounded bg-blue-700 px-2 py-1 text-xs text-white disabled:opacity-50">
        {busy ? "Сохраняем…" : "Сохранить"}
      </button>
    </form>}
  </span>;
}
