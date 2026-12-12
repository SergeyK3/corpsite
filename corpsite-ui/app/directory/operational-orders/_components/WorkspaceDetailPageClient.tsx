"use client";

import * as React from "react";
import Link from "next/link";

import { apiAuthMe } from "@/lib/api";
import { loadWithTimeout } from "@/lib/loadWithTimeout";
import type { MeInfo } from "@/lib/types";
import ConfirmDialog from "@/app/admin/system/_components/shared/ConfirmDialog";
import ErrorBanner, { SuccessBanner } from "@/app/admin/system/_components/shared/ErrorBanner";

import {
  addDraftBlock,
  getDocument,
  getWorkspace,
  getMemoOrderSources,
  mapOoApiError,
  markReadyForEditorial,
  markEditorialPackageReady,
  promoteWorkspace,
  resolveClarification,
  validateEditorialPackage,
  validateWorkspace,
  patchBlockEffectiveText,
  previewWorkspaceDeletion,
  type WorkspaceDeletePreview,
} from "../_lib/api";
import type { MemoOrderSources } from "../_lib/api";
import { downloadMemoOrderFile, getMemoOrderWorkflow, reviseMemoOrderMaterials } from "../_lib/memoOrderApi";
import type { MemoOrderWorkflow } from "../_lib/memoOrderApi";
import { isVersionConflictError } from "../_lib/errors";
import {
  canOperateWorkspace,
  canPromoteWorkspace,
  getOperationalOrdersPermissions,
} from "../_lib/permissions";
import { formatDateTime, formatPartyReference } from "../_lib/mappers";
import { draftingPathLabel, isWorkspaceFrozen } from "../_lib/status";
import { buildWorkspaceTimeline } from "../_lib/workspaceTimeline";
import type { DocumentDetail, DraftBlock, WorkspaceDetail } from "../_lib/types";
import AuditSections from "./AuditSections";
import BilingualReconciliationsSection from "./BilingualReconciliationsSection";
import ContentConfirmationsSection from "./ContentConfirmationsSection";
import FrozenWorkspaceBanner from "./FrozenWorkspaceBanner";
import TranslationAssignmentsSection from "./TranslationAssignmentsSection";
import ValidationPanel from "./ValidationPanel";
import WorkspaceProgressTimeline from "./WorkspaceProgressTimeline";
import WorkspaceStageBadge from "./WorkspaceStageBadge";
import WorkspaceTestOriginControl from "./WorkspaceTestOriginControl";
import MemoOrderWorkflowSection from "./MemoOrderWorkflowSection";
import TravelersSection from "./TravelersSection";

type Props = { workspaceId: number };

function validationStatus(validation: WorkspaceDetail["validation"] | null): string {
  if (!validation) return "Не проверено";
  if (validation.has_errors) return "Нужны исправления";
  if (validation.has_warnings) return "Есть предупреждения";
  return "Готово";
}

function EditorialStep({ id, title, status, action, active = false, children }: {
  id?: string; title: string; status: string; action: string; active?: boolean; children: React.ReactNode;
}) {
  return <details id={id} className={`rounded-lg border ${active ? "border-amber-400 bg-amber-50 dark:bg-amber-950/20" : "dark:border-zinc-700"}`}>
    <summary className="flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-sm">
      <span className="min-w-40 font-medium">{title}</span>
      <span className={active ? "font-semibold text-amber-900 dark:text-amber-200" : "text-zinc-600 dark:text-zinc-300"}>— {status.toLowerCase()}</span>
      <span className="ml-auto text-blue-700 underline dark:text-blue-300">{action}</span>
    </summary>
    <div className="space-y-3 border-t p-3 dark:border-zinc-700">{children}</div>
  </details>;
}

function titleFromOrderText(blocks: DraftBlock[]): string | null {
  const body = blocks.find(block => block.locale === "ru" && block.block_type === "BODY");
  const text = body?.workspace_effective_text ?? body?.submitted_text;
  return text?.split(/\r?\n/).slice(0, 14).map(line => line.trim())
    .find(line => /^(Об|О)\s+[А-ЯЁа-яё]/i.test(line) && line.length <= 250) || null;
}

export default function WorkspaceDetailPageClient({ workspaceId }: Props) {
  const [me, setMe] = React.useState<MeInfo | null>(null);
  const [detail, setDetail] = React.useState<WorkspaceDetail | null>(null);
  const [linkedDocument, setLinkedDocument] = React.useState<DocumentDetail | null>(null);
  const [memoSources, setMemoSources] = React.useState<MemoOrderSources | null>(null);
  const [memoWorkflow, setMemoWorkflow] = React.useState<MemoOrderWorkflow | null>(null);
  const [kkDocx, setKkDocx] = React.useState<File>();
  const kkDocxInput = React.useRef<HTMLInputElement>(null);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState<string | null>(null);
  const [toast, setToast] = React.useState<string | null>(null);
  const [actionPending, setActionPending] = React.useState(false);
  const [editorialValidation, setEditorialValidation] = React.useState<WorkspaceDetail["validation"] | null>(null);
  const [promoteOpen, setPromoteOpen] = React.useState(false);
  const [kkTitle, setKkTitle] = React.useState("");
  const [kkBody, setKkBody] = React.useState("");
  const [promotionResult, setPromotionResult] = React.useState<{
    documentId: number;
    replay: boolean;
    revisionRecommended: boolean;
  } | null>(null);
  const [cleanupPreview, setCleanupPreview] = React.useState<WorkspaceDeletePreview | null>(null);

  const reload = React.useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await loadWithTimeout(getWorkspace(workspaceId), "Не удалось загрузить проект приказа");
      setDetail(data);
      try { setMemoSources(await loadWithTimeout(getMemoOrderSources(workspaceId), "Не удалось загрузить основание проекта")); }
      catch { setMemoSources(null); }
      try { setMemoWorkflow(await loadWithTimeout(getMemoOrderWorkflow(workspaceId), "Не удалось загрузить материалы проекта")); }
      catch { setMemoWorkflow(null); }
      setEditorialValidation(null);
      if (data.workspace.document_id && isWorkspaceFrozen(data.workspace.stage)) {
        try {
          const doc = await loadWithTimeout(getDocument(data.workspace.document_id), "Не удалось загрузить документ");
          setLinkedDocument(doc);
        } catch {
          setLinkedDocument(null);
        }
      } else {
        setLinkedDocument(null);
      }
    } catch (e) {
      setDetail(null);
      setLinkedDocument(null);
      setMemoSources(null);
      setMemoWorkflow(null);
      const status = Number((e as { status?: number })?.status || 0);
      setError(status >= 500
        ? "Не удалось загрузить проект приказа. Сервер временно недоступен."
        : mapOoApiError(e, "Не удалось загрузить проект приказа"));
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

  React.useEffect(() => {
    apiAuthMe().then(setMe).catch(() => setMe(null));
  }, []);

  React.useEffect(() => {
    void reload();
  }, [reload]);

  React.useEffect(() => {
    if (me?.role_id !== 2) return;
    let active = true;
    void previewWorkspaceDeletion(workspaceId).then((preview) => {
      if (active) setCleanupPreview(preview);
    }).catch(() => { if (active) setCleanupPreview(null); });
    return () => { active = false; };
  }, [me?.role_id, workspaceId]);

  const frozen = detail ? isWorkspaceFrozen(detail.workspace.stage) : false;
  const canOperate = detail ? canOperateWorkspace(me, detail.workspace.record_creator_user_id) : false;
  const perms = getOperationalOrdersPermissions(me);

  async function runAction(fn: () => Promise<void>) {
    setActionPending(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      if (isVersionConflictError(e)) {
        setError("Рабочее пространство изменилось. Обновите страницу.");
      } else {
        setError(mapOoApiError(e, "Не удалось выполнить действие"));
      }
    } finally {
      setActionPending(false);
    }
  }

  function handleSectionError(err: unknown) {
    setError(mapOoApiError(err, "Не удалось выполнить действие"));
  }

  async function saveBlock(block: DraftBlock, text: string) {
    if (!detail) return;
    await runAction(async () => {
      const updated = await patchBlockEffectiveText(workspaceId, block.block_id, text, detail.workspace.version);
      setDetail(updated);
      setToast("Текст блока сохранён");
    });
  }

  async function handlePromote() {
    if (!detail) return;
    await runAction(async () => {
      const result = await promoteWorkspace(workspaceId, detail.workspace.version);
      setPromotionResult({
        documentId: result.document.document.document_id,
        replay: result.idempotent_replay,
        revisionRecommended: result.revision_recommended,
      });
      setToast(result.idempotent_replay ? "Официальный проект уже существует" : "Официальный проект создан");
      await reload();
    });
    setPromoteOpen(false);
  }

  if (loading && !detail) {
    return <div className="py-8 text-center text-sm text-zinc-500">Загрузка…</div>;
  }

  if (error && !detail) {
    return <div role="alert" className="space-y-3"><ErrorBanner message={error} />
      <button type="button" onClick={() => void reload()} className="rounded-lg border px-3 py-1.5 text-sm dark:border-zinc-700">Повторить</button>
    </div>;
  }

  if (!detail) return null;

  const ws = detail.workspace;
  const ruBlocks = detail.blocks.filter((b) => b.locale === "ru");
  const displayTitle = titleFromOrderText(detail.blocks) || ws.proposed_title || "Название пока не указано";
  const kkBlocks = detail.blocks.filter((b) => b.locale === "kk");
  const missingKkKinds = (["TITLE", "BODY"] as const).filter(kind =>
    ruBlocks.some(block => block.block_type === kind) && !kkBlocks.some(block => block.block_type === kind));
  const needsKazakhText = missingKkKinds.length > 0;
  const openClarifications = detail.clarifications.filter((c) => c.status === "OPEN");
  const timeline = buildWorkspaceTimeline(ws.stage);
  const revisionRecommended =
    promotionResult?.revisionRecommended ||
    linkedDocument?.revision_recommended ||
    false;

  return (
    <div className="space-y-6" data-testid="workspace-detail">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link href="/directory/operational-orders" className="text-sm text-blue-600 hover:underline">
            ← К списку
          </Link>
          <h2 className="mt-1 text-xl font-semibold">Проект приказа № {ws.workspace_id}</h2>
          <p className="mt-1 text-base">{displayTitle}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <WorkspaceStageBadge stage={ws.stage} />
            <span className="text-xs text-zinc-500">Версия текста {ws.version}</span>
          </div>
        </div>
        <button type="button" onClick={() => void reload()} className="rounded-lg border px-3 py-1.5 text-sm dark:border-zinc-700">
          Обновить
        </button>
      </div>

      <TravelersSection workspaceId={workspaceId} />
      <MemoOrderWorkflowSection key={workspaceId} workspaceId={workspaceId} workspaceStage={ws.stage}
        workspaceVersion={ws.version} canAcceptWorkspace={Boolean(detail.can_edit)}
        needsKazakhText={needsKazakhText} canEnterKazakh={canOperate && !frozen}
        canAssignTranslation={Boolean(perms.translation_assign) && !frozen}
        canStartEditorial={canOperate && !frozen} editorialPending={actionPending}
        onStartEditorial={() => void runAction(async () => {
          const updated = await markReadyForEditorial(workspaceId, detail.workspace.version);
          setDetail(updated);
        })}
        onOpenTranslation={() => {
          const target = document.getElementById("editorial-translation") as HTMLDetailsElement | null;
          if (target) { target.open = true; target.scrollIntoView({ behavior: "smooth", block: "start" }); }
        }}
        sources={memoSources} onChanged={() => void reload()} />

      {frozen ? (
        <FrozenWorkspaceBanner
          documentId={ws.document_id}
          promotedAt={linkedDocument?.promotion?.promoted_at}
          workspaceDriftDetected={linkedDocument?.workspace_drift_detected}
          revisionRecommended={revisionRecommended}
        />
      ) : null}

      <ErrorBanner message={error} />
      <SuccessBanner message={toast} />

      {me?.role_id === 2 && cleanupPreview ? <section className="rounded-xl border p-4 text-sm dark:border-zinc-800" data-testid="oo-workspace-test-origin-section">
        <h3 className="font-semibold">Тестовое происхождение</h3>
        {cleanupPreview.blockers.length ? <ul className="mt-2 list-disc pl-5 text-amber-700">
          {cleanupPreview.blockers.map((blocker) => <li key={blocker.code}>{blocker.message}</li>)}
        </ul> : <p className="mt-2">Проект готов к пакетному удалению.</p>}
        <WorkspaceTestOriginControl workspaceId={workspaceId} title={cleanupPreview.title || ws.proposed_title || `Проект ID ${workspaceId}`}
          preview={cleanupPreview} onMarked={(updated) => setCleanupPreview(updated)} />
      </section> : null}

      <WorkspaceProgressTimeline steps={timeline} />

      <BlockSection title="Текст приказа · Русский" blocks={ruBlocks} frozen={frozen} canEdit={canOperate && !frozen} onSave={saveBlock} pending={actionPending} />
      {kkBlocks.length ? <BlockSection title="Текст приказа · Қазақша" blocks={kkBlocks} frozen={frozen} canEdit={canOperate && !frozen} onSave={saveBlock} pending={actionPending} />
        : <p className="text-sm text-zinc-500">Казахский текст пока не добавлен.</p>}

      <section className="space-y-2 rounded-xl border p-4 dark:border-zinc-800" aria-label="Редакционная подготовка и проверки">
        <h3 className="font-semibold">Редакционная подготовка и проверки</h3>

      <EditorialStep title="Проверка рабочего текста" status={validationStatus(detail.validation)} action="Открыть проверку">
      <ValidationPanel
        title="Проверка рабочего текста"
        validation={detail.validation}
        onRevalidate={
          canOperate && !frozen
            ? () =>
                void runAction(async () => {
                  const updated = await validateWorkspace(workspaceId, detail.workspace.version);
                  setDetail(updated);
                })
            : undefined
        }
        revalidateDisabled={actionPending}
        revalidatePending={actionPending}
      />
      </EditorialStep>

      <EditorialStep title="Проверка редакционного пакета" status={validationStatus(editorialValidation)} action="Открыть проверку">
      <ValidationPanel
        title="Проверка редакционного пакета"
        validation={editorialValidation}
        onRevalidate={
          canOperate || perms.intake_read || perms.intake_operate
            ? () =>
                void runAction(async () => {
                  const res = await validateEditorialPackage(workspaceId, detail.workspace.version);
                  setEditorialValidation(res.validation);
                })
            : undefined
        }
        revalidateDisabled={actionPending}
        revalidatePending={actionPending}
      />
      </EditorialStep>

      <EditorialStep title="Уточнения" status={openClarifications.length ? `${openClarifications.length} открыто` : "Нет открытых"} action="Открыть">
      <section className="rounded-xl border p-4 dark:border-zinc-800" id="section-clarifications">
        <h3 className="mb-3 text-sm font-semibold">Уточнения</h3>
        {!openClarifications.length ? (
          <p className="text-sm text-zinc-500" data-testid="clarifications-empty">
            Открытых уточнений нет
          </p>
        ) : (
          <ul className="space-y-2 text-sm">
            {detail.clarifications.map((c) => (
              <li key={c.clarification_id} className="rounded-lg border px-3 py-2 dark:border-zinc-700">
                <div className="font-medium">
                  Уточнение · {c.status === "OPEN" ? "Открыто" : "Закрыто"}
                </div>
                <div>{c.message}</div>
                {c.status === "OPEN" && canOperate && !frozen ? (
                  <button
                    type="button"
                    className="mt-2 rounded border px-2 py-1 text-xs"
                    disabled={actionPending}
                    onClick={() =>
                      void runAction(async () => {
                        const updated = await resolveClarification(workspaceId, c.clarification_id, "Resolved via UI", detail.workspace.version);
                        setDetail(updated);
                      })
                    }
                  >
                    Закрыть уточнение
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
      </EditorialStep>

      <EditorialStep id="editorial-translation" title="Перевод"
        status={needsKazakhText ? "Отсутствует казахский текст" : detail.translation_assignments.some(item => ["REQUESTED", "ACCEPTED", "IN_PROGRESS"].includes(item.status)) ? "Перевод в работе" : "Казахский текст добавлен"}
        action={needsKazakhText && ws.stage !== "ACCEPTED" && perms.translation_assign && !frozen ? "Назначить переводчика" : needsKazakhText && canOperate && !frozen ? "Внести текст" : "Открыть"}
        active={needsKazakhText}>
      {memoWorkflow && <div className="space-y-2 rounded-lg border p-3 text-sm dark:border-zinc-700">
        <h4 className="font-medium">Казахская версия DOCX</h4>
        {memoWorkflow.material.kk_order_file_name ? <p>{memoWorkflow.material.kk_order_file_name}{" "}
          <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoOrderFile(
            `/${workspaceId}/materials/kk-order/file`, memoWorkflow.material.kk_order_file_name!,
          ).catch(handleSectionError)}>Скачать DOCX</button></p> : <p className="text-zinc-500">Файл не загружен</p>}
        {memoWorkflow.can_prepare && !frozen && <div className="space-y-2">
          <label className="block">{memoWorkflow.material.kk_order_file_name ? "Заменить казахский DOCX" : "Загрузить готовую казахскую версию DOCX"}
            <input ref={kkDocxInput} type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
              className="mt-1 block" onChange={event => setKkDocx(event.target.files?.[0])} /></label>
          {kkDocx && <div className="flex flex-wrap items-center gap-3">
            <span>{kkDocx.name}</span>
            <button type="button" className="text-blue-700 underline" onClick={() => { setKkDocx(undefined); if (kkDocxInput.current) kkDocxInput.current.value = ""; }}>Убрать</button>
            <button type="button" disabled={actionPending} className="rounded bg-blue-700 px-3 py-1.5 text-white disabled:opacity-50"
              onClick={() => void runAction(async () => {
                const result = await reviseMemoOrderMaterials(workspaceId, undefined, undefined, kkDocx);
                setKkDocx(undefined);
                if (kkDocxInput.current) kkDocxInput.current.value = "";
                await reload();
                setToast(result.approval ? "Новая версия сохранена и отправлена на повторное согласование" : "Казахский DOCX сохранён в новой версии материалов");
              })}>Сохранить DOCX</button>
          </div>}
          <p className="text-xs text-zinc-500">Текст и таблицы будут взяты из файла. Заполнять поле полного текста ниже необязательно.</p>
        </div>}
      </div>}
      {needsKazakhText && canOperate && !frozen && <div className="space-y-3 rounded-lg border p-3 text-sm dark:border-zinc-700">
        <h4 className="font-medium">Внести готовую казахскую версию</h4>
        {missingKkKinds.includes("TITLE") && <label className="block">Заголовок на казахском языке
          <textarea aria-label="Заголовок на казахском языке" value={kkTitle} onChange={event => setKkTitle(event.target.value)}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-950" rows={2} /></label>}
        {missingKkKinds.includes("BODY") && <label className="block">Полный текст на казахском языке
          <textarea aria-label="Полный текст на казахском языке" value={kkBody} onChange={event => setKkBody(event.target.value)}
            className="mt-1 w-full rounded border p-2 dark:bg-zinc-950" rows={8} /></label>}
        <button type="button" className="rounded bg-blue-700 px-3 py-2 font-medium text-white disabled:opacity-50"
          disabled={actionPending || (missingKkKinds.includes("TITLE") && !kkTitle.trim()) || (missingKkKinds.includes("BODY") && !kkBody.trim())}
          onClick={() => void runAction(async () => {
            const current = await getWorkspace(workspaceId);
            if (current.workspace.version !== detail.workspace.version) throw new Error("Проект изменился. Обновите страницу перед сохранением перевода.");
            for (const kind of missingKkKinds) {
              const updated = await addDraftBlock(workspaceId, {
                locale: "kk", block_type: kind, submitted_text: kind === "TITLE" ? kkTitle.trim() : kkBody.trim(),
                sequence: 1, source_type: "SUBMITTED",
              });
              setDetail(updated);
            }
            setKkTitle(""); setKkBody(""); setToast("Казахский текст сохранён");
          })}>Сохранить казахский текст</button>
      </div>}
      <TranslationAssignmentsSection
        detail={detail}
        frozen={frozen}
        perms={perms}
        me={me}
        pending={actionPending}
        onUpdated={setDetail}
        onError={handleSectionError}
      />
      </EditorialStep>

      <EditorialStep title="Подтверждение текста" status={detail.content_confirmations.length ? "Есть подтверждения" : "Не подтверждён"} action="Открыть">
      <ContentConfirmationsSection
        detail={detail}
        frozen={frozen}
        perms={perms}
        pending={actionPending}
        onUpdated={setDetail}
        onError={handleSectionError}
      />
      </EditorialStep>

      <EditorialStep title="Сверка языковых версий" status={detail.bilingual_reconciliations.length ? "Есть сверка" : "Не выполнена"} action="Открыть">
      <BilingualReconciliationsSection
        detail={detail}
        frozen={frozen}
        perms={perms}
        pending={actionPending}
        onUpdated={setDetail}
        onError={handleSectionError}
      />
      </EditorialStep>

      <EditorialStep title="Официальный проект" status={ws.document_id ? "Создан" : "Не создан"} action="Открыть">
      {memoWorkflow && <div className="grid gap-3 sm:grid-cols-2" aria-label="Приложения редакционного пакета RU и KK">
        <div className="rounded-lg border p-3 text-sm dark:border-zinc-700">
          <div className="font-semibold">RU · Русское приложение</div>
          <div className="break-all">{memoWorkflow.material.regulation_file_name || "Файл не загружен"}</div>
          {memoWorkflow.material.regulation_file_name && <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoOrderFile(
            `/${workspaceId}/materials/regulation/file`, memoWorkflow.material.regulation_file_name!,
          ).catch(handleSectionError)}>Скачать RU DOCX</button>}
        </div>
        <div className="rounded-lg border p-3 text-sm dark:border-zinc-700">
          <div className="font-semibold">KK · Приложение на казахском</div>
          <div className="break-all">{memoWorkflow.material.kk_regulation_file_name || "Файл не загружен"}</div>
          {memoWorkflow.material.kk_regulation_file_name && <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoOrderFile(
            `/${workspaceId}/materials/kk-regulation/file`, memoWorkflow.material.kk_regulation_file_name!,
          ).catch(handleSectionError)}>Скачать KK DOCX</button>}
        </div>
      </div>}
      {memoWorkflow?.material.kk_order_file_name && <p className="text-sm">Казахская версия приказа: {memoWorkflow.material.kk_order_file_name}{" "}
        <button type="button" className="text-blue-700 underline" onClick={() => void downloadMemoOrderFile(
          `/${workspaceId}/materials/kk-order/file`, memoWorkflow.material.kk_order_file_name!,
        ).catch(handleSectionError)}>Скачать DOCX</button></p>}
      {!frozen ? (
        <section className="rounded-xl border p-4 dark:border-zinc-800">
          <h3 className="mb-3 text-sm font-semibold">Официальный проект</h3>
          {ws.stage === "EDITORIAL_PACKAGE_READY" && canPromoteWorkspace(me) ? (
            <button
              type="button"
              data-testid="promote-button"
              className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              disabled={actionPending}
              onClick={() => setPromoteOpen(true)}
            >
              Создать официальный проект
            </button>
          ) : (
            <p className="text-sm text-zinc-500">
              {ws.document_id ? `Документ № ${ws.document_id} создан` : "Доступен после редакционной подготовки"}
            </p>
          )}
          {canOperate && perms.editorial_ready && ws.stage !== "EDITORIAL_PACKAGE_READY" ? (
            <button
              type="button"
              className="mt-2 block rounded-lg border px-3 py-1.5 text-sm dark:border-zinc-700"
              disabled={actionPending}
              onClick={() =>
                void runAction(async () => {
                  const updated = await markEditorialPackageReady(workspaceId, detail.workspace.version);
                  setDetail(updated);
                  setToast("Редакционный пакет готов");
                })
              }
            >
              Отметить редакционный пакет готовым
            </button>
          ) : null}
        </section>
      ) : null}
      </EditorialStep>
      </section>

      <details className="rounded-xl border p-4 text-sm dark:border-zinc-800">
        <summary className="cursor-pointer font-semibold">Подробности</summary>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          <div>Подразделение: {ws.submitting_org_unit_name || `№ ${ws.submitting_org_unit_id}`}</div>
          <div>Автор: {ws.content_author_display_name || formatPartyReference(ws.content_author_type, ws.content_author_reference)}</div>
          <div>Создатель записи: № {ws.record_creator_user_id}</div>
          <div>Путь: {draftingPathLabel(ws.drafting_path)}</div>
          <div>Создан: {formatDateTime(ws.created_at)}</div>
          <div>Обновлён: {formatDateTime(ws.updated_at)}</div>
        </div>
        <div className="mt-4"><AuditSections audit={detail.audit} provenance={detail.provenance} /></div>
      </details>

      <ConfirmDialog
        open={promoteOpen}
        title="Создать официальный проект"
        message="Рабочая версия будет зафиксирована. На её основе создастся первая версия официального документа."
        confirmLabel="Создать"
        onCancel={() => setPromoteOpen(false)}
        onConfirm={() => void handlePromote()}
      />
    </div>
  );
}

function BlockSection({
  title,
  blocks,
  frozen,
  canEdit,
  onSave,
  pending,
}: {
  title: string;
  blocks: DraftBlock[];
  frozen: boolean;
  canEdit: boolean;
  onSave: (block: DraftBlock, text: string) => Promise<void>;
  pending: boolean;
}) {
  return (
    <section className="rounded-xl border p-4 dark:border-zinc-800">
      <h3 className="mb-3 text-sm font-semibold">{title}</h3>
      {!blocks.length ? (
        <p className="text-sm text-zinc-500">Текст ещё не добавлен.</p>
      ) : (
        <div className="space-y-4">
          {blocks.map((block) => (
            <BlockEditor key={block.block_id} block={block} frozen={frozen} canEdit={canEdit} onSave={onSave} pending={pending} />
          ))}
        </div>
      )}
    </section>
  );
}

function BlockEditor({
  block,
  frozen,
  canEdit,
  onSave,
  pending,
}: {
  block: DraftBlock;
  frozen: boolean;
  canEdit: boolean;
  onSave: (block: DraftBlock, text: string) => Promise<void>;
  pending: boolean;
}) {
  const [text, setText] = React.useState(block.workspace_effective_text ?? block.submitted_text);

  React.useEffect(() => {
    setText(block.workspace_effective_text ?? block.submitted_text);
  }, [block]);

  return (
    <div className="rounded-lg border p-3 dark:border-zinc-700" data-testid={`block-${block.block_id}`}>
      <label className="block text-sm font-medium">{block.block_type === "TITLE" ? "Заголовок" : block.block_type === "BODY" ? "Основной текст" : "Раздел документа"}</label>
      <textarea
        readOnly={!canEdit || frozen}
        className="mt-1 w-full rounded border p-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
        rows={block.block_type === "BODY" ? 8 : 3}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <details className="mt-2 text-xs text-zinc-500"><summary className="cursor-pointer text-blue-700">Показать исходный текст</summary>
        <p className="mt-2 whitespace-pre-wrap rounded border bg-zinc-50 p-2 dark:bg-zinc-900">{block.submitted_text}</p>
      </details>
      {canEdit && !frozen ? (
        <button type="button" className="mt-2 rounded border px-2 py-1 text-xs disabled:opacity-50" disabled={pending} onClick={() => void onSave(block, text)}>
          Сохранить
        </button>
      ) : null}
      <details className="mt-2 text-xs text-zinc-500"><summary className="cursor-pointer">Технические сведения о блоке</summary>
        <p>Тип: {block.block_type} · Порядок: {block.sequence} · Версия: {block.version} · Проверка: {block.review_state}</p>
      </details>
    </div>
  );
}
