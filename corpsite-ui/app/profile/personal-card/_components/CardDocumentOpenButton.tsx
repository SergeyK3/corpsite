"use client";

import * as React from "react";
import { openCardDocumentInNewTab, type CardDocument } from "../_lib/selfPersonalCardApi.client";

export default function CardDocumentOpenButton({ document, label = "Открыть документ", compact = false }: {
  document: CardDocument; label?: string; compact?: boolean;
}) {
  const [error, setError] = React.useState("");
  return <span className="inline-flex flex-col items-start gap-1">
    <button type="button" className={`rounded border border-blue-600 font-medium text-blue-700 hover:bg-blue-50 dark:border-blue-400 dark:text-blue-300 dark:hover:bg-zinc-800 ${compact ? "whitespace-nowrap px-1.5 py-1 text-[11px]" : "px-3 py-1.5 text-sm"}`}
      onClick={() => { setError(""); void openCardDocumentInNewTab(document.document_id).catch((reason: unknown) =>
        setError(reason instanceof Error ? reason.message : "Не удалось открыть документ.")); }}>
      {label}
    </button>
    {error && <span role="alert" className="text-sm text-red-700">{error}</span>}
  </span>;
}
