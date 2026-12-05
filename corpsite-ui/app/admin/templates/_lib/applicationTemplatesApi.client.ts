import { apiFetchJson } from "@/lib/api";
import type { ApplicationTemplateDraft } from "./applicationTemplateDraft";

export const APPLICATION_TYPE_CODE = "LEAVE.ANNUAL.GRANT";
export const UNPAID_APPLICATION_TYPE_CODE = "LEAVE.UNPAID.REQUEST";
export const TRANSFER_APPLICATION_TYPE_CODE = "TRANSFER.REQUEST";
export const CONCURRENT_APPLICATION_TYPE_CODE = "CONCURRENT_DUTY.REQUEST";
export type ApplicationTypeCode = typeof APPLICATION_TYPE_CODE | typeof UNPAID_APPLICATION_TYPE_CODE | typeof TRANSFER_APPLICATION_TYPE_CODE | typeof CONCURRENT_APPLICATION_TYPE_CODE;

export type ApplicationTemplateVersion = ApplicationTemplateDraft & {
  version_id: number;
  template_id: number;
  version_number: number;
  revision: number;
  status: "DRAFT" | "PUBLISHED" | "ARCHIVED";
  published_at: string | null;
  copied_from_version_id: number | null;
};

export type ApplicationTemplateState = {
  template_id: number;
  type_code: ApplicationTypeCode;
  name_ru: string;
  name_kk: string;
  is_default: boolean;
  publication_issues?: string[];
  draft: ApplicationTemplateVersion | null;
  published: ApplicationTemplateVersion | null;
};

export type ApplicationTemplateCatalogItem = Pick<ApplicationTemplateState, "template_id" | "type_code" | "name_ru" | "name_kk" | "is_default"> & {
  has_draft: boolean;
  has_published: boolean;
};

const base = (typeCode: ApplicationTypeCode) => `/admin/application-templates/${typeCode}`;

export function listApplicationTemplates() {
  return apiFetchJson<ApplicationTemplateCatalogItem[]>("/admin/application-templates");
}

export function getApplicationTemplate(typeCode: ApplicationTypeCode = APPLICATION_TYPE_CODE) {
  return apiFetchJson<ApplicationTemplateState>(base(typeCode));
}

const variantBase = (templateId: number) => `/admin/application-template-variants/${templateId}`;

export function getApplicationTemplateById(templateId: number) {
  return apiFetchJson<ApplicationTemplateState>(variantBase(templateId));
}

export function renameApplicationTemplateDraft(templateId: number, names: { nameRu: string; nameKk: string },
  expected: { versionId: number; revision: number }) {
  return apiFetchJson<{ template_id: number; name_ru: string; name_kk: string; draft: ApplicationTemplateVersion }>(
    `${variantBase(templateId)}/name`, { method: "PUT", body: {
      name_ru: names.nameRu, name_kk: names.nameKk,
      expected_version_id: expected.versionId, expected_revision: expected.revision,
    } });
}

export function listApplicationTemplateVersions(templateId: number) {
  return apiFetchJson<ApplicationTemplateVersion[]>(`${variantBase(templateId)}/versions`);
}

export function createApplicationTemplateFromVersion(input: {
  sourceVersionId: number; expectedRevision: number; targetTypeCode: ApplicationTypeCode;
  nameRu: string; nameKk: string;
}, values: ApplicationTemplateDraft) {
  return apiFetchJson<{ template_id: number; draft: ApplicationTemplateVersion; publication_issues: string[] }>(
    "/admin/application-template-variants/copies", {
      method: "POST",
      body: { ...values, source_version_id: input.sourceVersionId, expected_revision: input.expectedRevision,
        target_type_code: input.targetTypeCode, name_ru: input.nameRu, name_kk: input.nameKk },
    });
}

export function saveApplicationTemplateDraftById(templateId: number, values: ApplicationTemplateDraft,
  expected: { versionId: number | null; revision: number | null; publishedVersionId: number | null }) {
  return apiFetchJson<ApplicationTemplateVersion>(`${variantBase(templateId)}/draft`, { method: "PUT", body: {
    ...values, expected_version_id: expected.versionId, expected_revision: expected.revision,
    expected_published_version_id: expected.publishedVersionId,
  } });
}

export function publishApplicationTemplateDraftById(templateId: number, draft: ApplicationTemplateVersion) {
  return apiFetchJson<ApplicationTemplateVersion>(`${variantBase(templateId)}/draft/publish`, {
    method: "POST", body: { version_id: draft.version_id, expected_revision: draft.revision },
  });
}

export function getPublishedApplicationTemplate(typeCode: ApplicationTypeCode = APPLICATION_TYPE_CODE) {
  return apiFetchJson<ApplicationTemplateVersion | null>(`${base(typeCode)}/published`);
}

export function saveApplicationTemplateDraft(
  values: ApplicationTemplateDraft,
  expected: { versionId: number | null; revision: number | null; publishedVersionId: number | null },
  typeCode: ApplicationTypeCode = APPLICATION_TYPE_CODE,
) {
  return apiFetchJson<ApplicationTemplateVersion>(`${base(typeCode)}/draft`, {
    method: "PUT",
    body: {
      ...values,
      expected_version_id: expected.versionId,
      expected_revision: expected.revision,
      expected_published_version_id: expected.publishedVersionId,
    },
  });
}

export function publishApplicationTemplateDraft(draft: ApplicationTemplateVersion, typeCode: ApplicationTypeCode = APPLICATION_TYPE_CODE) {
  return apiFetchJson<ApplicationTemplateVersion>(`${base(typeCode)}/draft/publish`, {
    method: "POST",
    body: { version_id: draft.version_id, expected_revision: draft.revision },
  });
}

export function copyApplicationTemplate(
  targetTypeCode: ApplicationTypeCode,
  source: { typeCode: ApplicationTypeCode; versionId: number; revision: number },
) {
  return apiFetchJson<ApplicationTemplateVersion>(`${base(targetTypeCode)}/copies`, {
    method: "POST",
    body: { source_type_code: source.typeCode, source_version_id: source.versionId, expected_revision: source.revision },
  });
}
