"use client";

import Link from "next/link";

import { formatDateTime } from "../_lib/mappers";

type Props = {
  documentId?: number | null;
  promotedAt?: string | null;
  workspaceDriftDetected?: boolean;
  revisionRecommended?: boolean;
};

export default function FrozenWorkspaceBanner({
  documentId,
  promotedAt,
  workspaceDriftDetected,
  revisionRecommended,
}: Props) {
  return (
    <div
      className="rounded-xl border border-purple-200 bg-purple-50 px-4 py-3 text-sm dark:border-purple-900 dark:bg-purple-950/30"
      data-testid="workspace-frozen-banner"
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-purple-900 dark:text-purple-100">
        <strong>Официальный проект создан</strong>
        {documentId ? (
          <span>
            {"Приказ "}
            <Link
              href={`/directory/operational-orders/documents/${documentId}`}
              className="font-medium text-blue-700 underline hover:no-underline dark:text-blue-300"
            >
              № {documentId}
            </Link>
          </span>
        ) : null}
        {promotedAt ? <span>Создан: {formatDateTime(promotedAt)}</span> : null}
        {workspaceDriftDetected ? <span className="text-amber-800">Рабочий текст отличается от официальной версии</span> : null}
      </div>
      <details className="mt-1 text-xs text-purple-900 dark:text-purple-200"><summary className="cursor-pointer">О зафиксированной версии</summary>
        <p className="mt-1">После создания официального документа рабочий текст, переводы и согласования доступны только для просмотра.</p>
      </details>
      {revisionRecommended ? (
        <p className="mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900" data-testid="revision-advisory">
          Содержимое рабочего пространства отличается от официального снимка. Создание новой редакции пока не
          реализовано.
        </p>
      ) : null}
    </div>
  );
}
