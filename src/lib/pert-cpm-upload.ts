// Rules of the manager's PERT-CPM uploads (no framework imports, so they are unit-tested): the
// optional file in "Create project", and the baseline uploaded later on the project page. The
// backend checks the same rules again (PROJECT_DOCUMENT_UPLOADERS).
import type { NewProjectPayload } from "./project-assignment";

/** Only managers upload the PERT-CPM (they verify the contractor's schedule beforehand). */
export const canUploadPertCpm = (role: string) => role === "manager";

/** The file types the existing document upload accepts (ALLOWED_FILE_TYPES). */
export const PERT_CPM_ACCEPT = ".pdf,.docx,.doc,.txt,.pptx,.xlsx,.csv,.jpg,.jpeg,.png";

/** This app's server route for a PERT-CPM submission (creates the project). */
export const PERT_CPM_SUBMIT_URL = "/api/projects/pert-cpm";
/** This app's server route for creating a project without a file. */
export const PROJECTS_URL = "/api/projects";

/** The baseline upload of an existing project (refused when it already has one). */
export function baselineUploadUrl(projectId: string): string {
  return `/api/projects/${encodeURIComponent(projectId)}/documents`;
}

/** The multipart body of a baseline upload: the document type and the original file. */
export function buildBaselineUpload(file: Blob, filename: string): FormData {
  const body = new FormData();
  body.append("document_type", "pert_cpm");
  body.append("file", file, filename);
  return body;
}

/** "Create project": with a file, the project and its baseline in one request; without one,
 *  the project only (the baseline can be uploaded later on the project page). */
export function createProjectRequest(payload: NewProjectPayload, file: File | null): { url: string; init: RequestInit } {
  if (file) return { url: PERT_CPM_SUBMIT_URL, init: { method: "POST", body: buildPertCpmSubmission(payload, file, file.name) } };
  return { url: PROJECTS_URL, init: { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) } };
}

/** The multipart body: the typed project details plus the original file (never read here). */
export function buildPertCpmSubmission(payload: NewProjectPayload, file: Blob, filename: string): FormData {
  const body = new FormData();
  for (const [key, value] of Object.entries(payload)) {
    if (value !== null && value !== "") body.append(key, String(value));
  }
  body.append("file", file, filename);
  return body;
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
