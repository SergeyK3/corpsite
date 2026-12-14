"use client";

import type { ScheduleLanguage } from "./scheduleLayout";

export default function ScheduleTransferPreviewButton({ busy, language, onClick }: {
  busy: boolean;
  language: ScheduleLanguage;
  onClick: () => void;
}) {
  return <div className="min-w-0 max-w-full" data-testid="schedule-transfer-action">
    <button type="button" onClick={onClick} disabled={busy}
      className="w-full rounded bg-violet-700 px-1.5 py-1.5 text-center font-semibold leading-tight whitespace-normal text-white disabled:opacity-50">
      {language === "ru" ? "Просмотр переноса дат" : "Күндерді көшіруді қарау"}
    </button>
  </div>;
}
